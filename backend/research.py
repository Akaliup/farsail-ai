"""Store-scoped, immutable product studies with separate human decisions."""

import hashlib
import json
import time
import uuid
from collections import Counter
from typing import Literal, TypedDict

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from langgraph.graph import START, END, StateGraph

from . import agents, model_gateway, selection as calc
from .workforce import configuration
from .sourcing_io import MAX_BYTES, parse, sample, attach_trends
from .security import require_site, require_role
from .store import actor, db, audit, dump, now, rows
from .observability import trace, span
from .operations import require_independent
from .runtime import production

router = APIRouter(prefix="/api/research", tags=["新品选品"])
Site = Literal["US", "GB", "DE", "MY"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS studies(
 uid TEXT PRIMARY KEY,site TEXT NOT NULL,fingerprint TEXT NOT NULL,created TEXT NOT NULL,
 author TEXT NOT NULL,title TEXT NOT NULL,source TEXT NOT NULL,summary TEXT NOT NULL,
 result TEXT NOT NULL,UNIQUE(site,fingerprint));
CREATE INDEX IF NOT EXISTS studies_by_site ON studies(site,created);
CREATE TABLE IF NOT EXISTS proposals(
 uid TEXT PRIMARY KEY,study TEXT NOT NULL REFERENCES studies(uid),site TEXT NOT NULL,source TEXT NOT NULL,
 sku TEXT NOT NULL,name TEXT NOT NULL,status TEXT NOT NULL,created TEXT NOT NULL,author TEXT NOT NULL,
 reviewer TEXT DEFAULT '',reviewed TEXT DEFAULT '',note TEXT DEFAULT '',actual TEXT DEFAULT '',updated TEXT DEFAULT '',
 UNIQUE(study,sku));
CREATE TABLE IF NOT EXISTS selection_exports(
 study TEXT PRIMARY KEY REFERENCES studies(uid), content TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_project ON proposals(site,source,sku) WHERE status IN ('待立项','已立项');
"""


def init(c):
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            c.execute(stmt)


NODES = {
    "market": "市场调研",
    "trend": "趋势分析",
    "competition": "竞争分析",
    "profit": "利润测算",
    "supply": "供应链评估",
}

CALC = {
    "profit": calc.profit,
    "supply": calc.supply,
    "trend": calc.trend,
    "competition": calc.compete,
}


class Study(TypedDict, total=False):
    items: list
    policy: calc.Policy
    market: dict
    trend: list
    competition: list
    supply: list
    profit: list
    ranked: list
    config: dict


def analyst(key):
    def run(state):
        role = next(r for r in state["config"]["roles"] if r["skill"] == key)
        with span(role["role"], tool=role["tool"]):
            items = state["items"]
            values = (
                calc.market(items)
                if key == "market"
                else [CALC[key](p, state["policy"]) for p in items]
            )
            return {key: values}

    return run


def lead(state):
    with span("选品主管复核"):
        return {
            "ranked": calc.combine(
                state["items"], state, state["policy"], state["config"]["weights"]
            )
        }


def graph():
    g = StateGraph(Study)
    for name in NODES:
        g.add_node("run_" + name, analyst(name))
        g.add_edge(START, "run_" + name)
    g.add_node("lead", lead)
    g.add_edge(["run_" + name for name in NODES], "lead")
    g.add_edge("lead", END)
    return g.compile()


workflow = graph()


def analyze(items, policy, config):
    start = time.perf_counter()
    state = workflow.invoke(dict(items=items, policy=policy, config=config))
    result = state["ranked"]
    return dict(
        market=state["market"],
        rows=result,
        elapsed=round((time.perf_counter() - start) * 1000),
        counts=dict(Counter(r["status"] for r in result)),
    )


def load(c, site, uid):
    row = c.execute(
        "SELECT * FROM studies WHERE site=? AND uid=?", (site, uid)
    ).fetchone()
    if not row:
        raise HTTPException(404, "未找到该站点的调研记录")
    return dict(row)


def active(c, site):
    return rows(
        c,
        "SELECT uid,study,sku,name,CASE WHEN status='已立项' AND actual<>'' THEN '试销中' ELSE status END AS status,created,author,source,EXISTS(SELECT 1 FROM selection_exports e WHERE e.study=proposals.study) AS batch FROM proposals WHERE site=? AND status IN ('待立项','已立项') ORDER BY created DESC",
        site,
    )


def preview(parsed):
    return {
        **{k: v for k, v in parsed.items() if k != "items"},
        "sample": parsed["items"][:3],
        "missing": {
            k: n
            for k, n in Counter(
                k for p in parsed["items"] for k, v in p.items() if v is None
            ).items()
        },
    }


@router.get("/sample")
def sample_csv():
    if production():
        raise HTTPException(404, "生产环境不提供演示样本")
    return Response(
        sample(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=research-demo.csv"},
    )


@router.post("/parse")
def parse_file(
    request: Request,
    site: Site = Form(...),
    source: str = Form(...),
    file: UploadFile = File(...),
    mapping: str = Form("{}"),
    headers: bool = Form(False),
    trends: UploadFile | None = File(None),
):
    require_site(request, site)
    result = read_input(file, source, mapping, headers)
    if trends and not headers:
        attach_trends(result, trends.file.read(1_000_001))
    return result if headers else preview(result)


def read_input(file, source, mapping, headers=False):
    try:
        overrides = json.loads(mapping)
    except (ValueError, RecursionError):
        raise ValueError("字段映射格式错误") from None
    if not isinstance(overrides, dict) or not all(
        isinstance(v, str) for v in overrides.values()
    ):
        raise ValueError("请核对字段")
    raw = file.file.read(MAX_BYTES + 1)
    builtin = raw == sample()
    if production() and (source == "演示样本" or builtin):
        raise HTTPException(403, "生产环境禁止导入演示样本")
    if source == "演示样本" and not builtin:
        raise ValueError("请选择实际数据来源")
    if builtin:
        source = "演示样本"
    return parse(raw, file.filename or "", source, overrides, headers)


class Prompt(BaseModel):
    site: Site
    policy: calc.Policy
    text: str = Field(max_length=300)


@router.post("/interpret")
def understand(data: Prompt, request: Request):
    require_site(request, data.site)
    return calc.interpret(data.text, data.policy)


def local_review(result):
    recommendations = [x for x in result["rows"] if x["status"] == "推荐"][:10]
    if not recommendations:
        return "无推荐，跳过模型复核"
    # Only anonymous metrics go to the configured model. Output is one of fixed checks.
    checks = {
        "supply": "先向供应商确认首批交付和最小起订量",
        "profit": "先复核降价情景及广告成本",
        "trend": "先核实近期增长能否持续",
        "competition": "先核实竞品是否同规格及同渠道",
    }
    evidence = [
        dict(
            rank=r["rank"],
            scores=r["dimensions"],
            downside=r["finance"]["scenarios"][0],
            heat=r["trend"]["delta"],
        )
        for r in recommendations
    ]
    prompt = (
        "按候选风险选择一项首要复核，返回 JSON 对象，键为排名字符串，值只能为 supply、profit、trend、competition。不得审批、改分或编写其他内容。"
        + dump(evidence)
    )
    try:
        actions = json.loads(agents.infer(prompt, 360, structured=True) or "{}")
        if not isinstance(actions, dict):
            raise ValueError
        for r in recommendations:
            if actions.get(str(r["rank"])) not in checks:
                raise ValueError
        for r in recommendations:
            r["advice"] = checks[actions[str(r["rank"])]]
        return f"{agents.model_name()} · 复核前 {len(recommendations)} 款"
    except (ValueError, TypeError, KeyError):
        return "模型未返回有效复核，保留规则测算"


@router.post("/run")
def run(
    request: Request,
    site: Site = Form(...),
    source: str = Form(...),
    file: UploadFile = File(...),
    mapping: str = Form("{}"),
    fingerprint: str = Form(...),
    policy: str = Form(...),
    use_model: bool = Form(False),
    trends: UploadFile | None = File(None),
):
    require_site(request, site)
    try:
        rules = calc.Policy.model_validate_json(policy)
    except ValueError:
        raise ValueError("请检查筛选范围及推荐数量") from None
    parsed = read_input(file, source, mapping)
    if trends:
        attach_trends(parsed, trends.file.read(1_000_001))
    if parsed["fingerprint"] != fingerprint:
        raise HTTPException(409, "内容或字段变化，请重新预览")
    cfg = configuration()
    if use_model and not model_gateway.chat_ready():
        raise ValueError("未配置可用文本模型，请关闭模型复核")
    key = hashlib.sha256(
        dump(
            [
                fingerprint,
                rules.model_dump(),
                cfg,
                agents.model_name() if use_model else None,
            ]
        ).encode()
    ).hexdigest()

    def existing(c):
        return c.execute(
            "SELECT uid FROM studies WHERE site=? AND fingerprint=?", (site, key)
        ).fetchone()

    with db() as c:
        found = existing(c)
        if found:
            return {"id": found[0], "reused": True}
    with trace(site, "新品调研"):
        result = analyze(parsed.pop("items"), rules, cfg)
        engine = local_review(result) if use_model else "本地规则测算"
    uid = uuid.uuid4().hex
    summary = dict(
        **parsed,
        engine=engine,
        policy=rules.model_dump(),
        config=cfg,
        counts=result["counts"],
        elapsed=result["elapsed"],
    )
    title = (file.filename or "商品调研")[:128]
    if any(ord(x) < 32 for x in title):
        raise ValueError("文件名含非法字符")
    with db(True) as c:
        found = existing(c)
        if found:
            return {"id": found[0], "reused": True}
        c.execute(
            "INSERT INTO studies VALUES(?,?,?,?,?,?,?,?,?)",
            (
                uid,
                site,
                key,
                now(),
                actor.get(),
                title,
                parsed["source"],
                dump(summary),
                dump(result),
            ),
        )
        audit(c, site, "新品调研", f"{title} · {parsed['count']} 款 · {uid[:8]}")
    return {"id": uid, "reused": False}


@router.get("")
def history(request: Request, site: Site):
    require_site(request, site)
    with db() as c:
        return rows(
            c,
            "SELECT uid,title,source,created,author FROM studies WHERE site=? ORDER BY created DESC,uid DESC",
            site,
        )


@router.get("/{uid}")
def detail(
    uid: str,
    request: Request,
    site: Site,
    page: int = Query(1, ge=1),
    status: str = "",
    q: str = Query("", max_length=120),
    category: str = "",
    sku: str = "",
):
    require_site(request, site)
    with db() as c:
        row = load(c, site, uid)
        result = json.loads(row.pop("result"))
        projects = {
            p["sku"]: p
            for p in rows(
                c, "SELECT * FROM proposals WHERE site=? AND study=?", site, uid
            )
        }
    matched = []
    for r in result["rows"]:
        p = r["product"]
        r["project"] = projects.get(p["sku"])
        if sku and sku != p["sku"]:
            continue
        if category and category != p["category"]:
            continue
        if (
            status
            and status != r["status"]
            and not (status == "立项记录" and r["project"])
        ):
            continue
        if q.strip().casefold() not in (p["name"] + " " + p["sku"]).casefold():
            continue
        matched.append(r)
    row.pop("fingerprint")
    meta = json.loads(row.pop("summary"))
    return {
        **row,
        **meta,
        "market": result["market"],
        "total": len(matched),
        "rows": matched[(page - 1) * 20 : page * 20],
        "projects": len(projects),
    }


class Decision(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, str_strip_whitespace=True
    )
    site: Site
    sku: str = Field(min_length=1, max_length=90)
    op: Literal["提报", "批准", "驳回", "试销", "复盘"]
    note: str = Field("", max_length=500)
    units: int | None = Field(None, ge=0, le=10**9)
    net: float | None = Field(None, ge=-1e12, le=1e12)

    @field_validator("units", "net", mode="before")
    @classmethod
    def reject_boolean(cls, value):
        # The web form submits numeric strings. Booleans are not quantities.
        if isinstance(value, bool):
            raise ValueError("销量和净利润必须为数字")
        return value


@router.post("/{uid}/decision")
def decide(uid: str, data: Decision, request: Request):
    require_site(request, data.site)
    if data.op != "提报":
        require_role(request, *configuration()["sop"]["reviewers"])
    if (data.op != "提报" and not data.note) or "\x00" in data.note:
        raise ValueError("请填写有效的审核或复盘说明")
    with db(True) as c:
        study = load(c, data.site, uid)
        choice = next(
            (
                r
                for r in json.loads(study["result"])["rows"]
                if r["product"]["sku"] == data.sku
            ),
            None,
        )
        if not choice or choice["status"] != "推荐":
            raise HTTPException(409, "仅可提报本次推荐候选")
        project = c.execute(
            "SELECT * FROM proposals WHERE study=? AND sku=?", (uid, data.sku)
        ).fetchone()
        if data.op == "提报":
            if (
                project
                or c.execute(
                    "SELECT 1 FROM proposals WHERE site=? AND source=? AND sku=? AND status IN ('待立项','已立项')",
                    (data.site, study["source"], data.sku),
                ).fetchone()
            ):
                raise HTTPException(409, "本次已处理或已有进行中的同来源项目")
            c.execute(
                "INSERT INTO proposals(uid,study,site,source,sku,name,status,created,author) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    uuid.uuid4().hex,
                    uid,
                    data.site,
                    study["source"],
                    data.sku,
                    choice["product"]["name"],
                    "待立项",
                    now(),
                    actor.get(),
                ),
            )
        elif data.op in ("批准", "驳回"):
            if not project or project["status"] != "待立项":
                raise HTTPException(409, "立项状态已变化")
            require_independent(project["author"])
            c.execute(
                "UPDATE proposals SET status=?,reviewed=?,reviewer=?,note=? WHERE uid=?",
                (
                    "已立项" if data.op == "批准" else "已驳回",
                    now(),
                    actor.get(),
                    data.note,
                    project["uid"],
                ),
            )
        elif data.op == "试销":
            if not project or project["status"] != "已立项" or project["actual"]:
                raise HTTPException(409, "仅已批准且未开始试销的项目可登记")
            if data.units is None or data.units < 1 or data.net is not None:
                raise ValueError("请填写正整数试销件数，净利润留到复盘时填写")
            trial = dict(
                units=data.units, note=data.note, owner=actor.get(), created=now()
            )
            c.execute(
                "UPDATE proposals SET actual=? WHERE uid=?",
                (dump(dict(trial=trial)), project["uid"]),
            )
        else:
            if not project or project["status"] != "已立项":
                raise HTTPException(409, "仅已立项商品可复盘")
            if data.units is None or data.net is None:
                raise ValueError("请填写实际销量和净利润")
            trial = json.loads(project["actual"] or "{}").get("trial")
            if not trial and "mission" in json.loads(study["summary"]):
                raise HTTPException(409, "请先登记线下试销，再提交复盘")
            if trial and data.units > trial["units"]:
                raise ValueError("本批实际销量不能高于登记试销件数")
            if trial:
                require_independent(trial["owner"])
            actual = dict(
                trial=trial,
                units=data.units,
                net=data.net,
                note=data.note,
                owner=actor.get(),
                expected=calc.money(data.units * calc.unit_net(choice["product"])),
            )
            c.execute(
                "UPDATE proposals SET status='已复盘',actual=?,updated=? WHERE uid=?",
                (dump(actual), now(), project["uid"]),
            )
        audit(c, data.site, "新品" + data.op, f"{data.sku} · {uid[:8]} · {data.note}")
    return {"ok": True}


@router.get("/{uid}/report")
def export(uid: str, site: Site, request: Request):
    from .research_report import workbook

    require_site(request, site)
    with db() as c:
        study = load(c, site, uid)
        projects = rows(
            c,
            "SELECT * FROM proposals WHERE site=? AND study=? ORDER BY created",
            site,
            uid,
        )
    return Response(
        workbook(study, projects),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename=research-{study['uid'][:10]}.xlsx"
        },
    )
