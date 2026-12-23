"""Account-scoped question history and revision-checked approval proposals."""

import asyncio
import json
import logging
from fastapi.responses import StreamingResponse
import re
import time
import uuid
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import agents, analytics, forecast, operations
from .observability import span, trace
from .security import require_role, require_site
from .store import audit, db, dump, now, operating_data, rows

router = APIRouter(prefix="/api/copilot", tags=["运营 Copilot"])
Site = Literal["US", "GB", "DE", "MY"]
BUDGET = re.compile(
    r"(?:采购|补货)?预算\s*(?:降低到|下调至|提高到|提升到|调整为|降到|降至|提高至|改为|改成|变成|设为|控制在|不超过|为|是|[:=])?\s*(?:USD|美元|\$)?\s*(\d+(?:\.\d+)?)\s*([万千kK]?)\s*(?:美元|元|USD)?"
    r"|(?:USD|美元|\$)?\s*(\d+(?:\.\d+)?)\s*([万千kK]?)\s*(?:美元|元|USD)?\s*(?:的)?(?:采购|补货)?预算",
    re.IGNORECASE,
)
FOLLOW = re.compile(
    r"^(?:如果|那么|那|假如|换成|再看|只看|在|仅|请|把|将|调整|改为|降到|现在|呢|的|话|内|[，。,.?？\s])*$"
)


def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS copilot_turns (
        id TEXT PRIMARY KEY,site TEXT NOT NULL,owner TEXT NOT NULL,created TEXT NOT NULL,
        question TEXT NOT NULL,answer TEXT NOT NULL,revision INTEGER NOT NULL,
        submitted INTEGER REFERENCES runs(id))""")
    c.execute(
        "CREATE INDEX IF NOT EXISTS copilot_recent ON copilot_turns(site,owner,created)"
    )


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site: Site
    text: str = Field(min_length=1, max_length=500)
    days: int = Field(30, ge=1, le=365)
    sku: str = Field("", max_length=48)
    parent: str = Field("", max_length=32)
    use_model: bool = True


class Submit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site: Site
    id: str = Field(pattern=r"^[0-9a-f]{32}$")


def owner(request, site):
    user = require_site(request, site)
    return ":local" if user["local"] else user["username"]


def get_turn(c, site, who, uid):
    row = c.execute(
        "SELECT * FROM copilot_turns WHERE id=? AND site=? AND owner=?",
        (uid, site, who),
    ).fetchone()
    if not row:
        raise HTTPException(404, "无法访问该轮分析，请开启新问题")
    return row


@router.get("/history")
def history(request: Request, site: Site, id: str = ""):
    who = owner(request, site)
    with db() as c:
        if id:
            row = get_turn(c, site, who, id)
            return dict(**json.loads(row["answer"]), submitted=row["submitted"])
        return rows(
            c,
            """SELECT id,created,question,submitted FROM copilot_turns
            WHERE site=? AND owner=? ORDER BY created DESC,id DESC LIMIT 12""",
            site,
            who,
        )


def interpret(question, previous):
    """Keep procurement caps separate from metric thresholds."""
    text = analytics.normalize(question)
    if re.search(r"人民币|CNY|RMB|欧元|英镑|[¥￥€£]", text, re.IGNORECASE):
        raise ValueError("预算和经营数据统一使用美元，请先折算再提问")
    match = list(BUDGET.finditer(text))
    budget = None
    if match:
        if len(match) != 1 or re.search("广告预算|投放预算", text):
            raise ValueError("每次只支持一个采购预算，广告调整按站点 ACoS 目标测算")
        m = match[0]
        raw = Decimal(m[1] or m[3]) * analytics.MUL[m[2] or m[4] or ""]
        if not 0 <= raw <= 10**9 or raw.as_tuple().exponent < -2:
            raise ValueError("采购预算须在 0 至 10 亿美元之间，最多两位小数")
        budget = float(raw)
        text = text[: m.start()] + " " + text[m.end() :]
    if match:
        text = re.sub(r"并?在\s+内", "", text)
    if "预算" in text:
        raise ValueError("请明确采购预算，例如「预算改为 3000 美元」")
    period = re.fullmatch(
        r"(?:如果|那|换成|改为|改成|只看|看看|再看|看|最近|近|过去|\s)*(\d+)\s*天(?:呢|[?？,。.\s])*",
        text,
    )
    follow = bool((match and FOLLOW.fullmatch(text)) or period)
    if follow and previous:
        plan = analytics.Plan.model_validate(previous["plan"])
        if period:
            if not 1 <= int(period[1]) <= 365:
                raise ValueError("请选择 1 至 365 天")
            plan.days = int(period[1])
        return (
            previous["intent"],
            previous["budget"] if budget is None else budget,
            plan.checked(),
        )
    if not analytics.MATCH.search(text) and (
        re.search("补货|采购|断货|缺货", text) or (follow and match)
    ):
        text += " 库存"
    return text.strip(), budget, None


def routes(plan, intent, budget):
    keys = set(plan.metrics)
    selection = set()
    if keys & {"profit", "margin", "revenue", "orders"} or re.search(
        "原因|优化方案|综合分析", intent
    ):
        selection.update((0, 1, 2))
    if (
        budget is not None
        or keys & {"stock", "lead", "cover", "inbound"}
        or re.search("补货|采购|库存", intent)
    ):
        selection.add(0)
    if (
        keys & {"ad", "acos", "roas", "attributed", "conversion", "visits"}
        or "广告" in intent
    ):
        selection.add(1)
    if keys & {"rival", "price"} or "竞品" in intent:
        selection.add(2)
    if "评论" in intent or "低星" in intent:
        selection.add(3)
    if re.search("listing|文案", intent, re.IGNORECASE):
        selection.add(4)
    return sorted(selection)


def supply(demand, wanted, budget):
    # Other products must never consume the allocation for the selected rows.
    selected = [dict(r) for r in demand if r["sku"] in wanted]
    cap = (
        forecast._money(budget, ROUND_FLOOR)
        if budget is not None
        else sum(
            forecast._money(Decimal(str(p["cost"])) * 10, ROUND_CEILING)
            * (p["need"] // 10)
            for p in selected
        )
    )
    totals = forecast._allocate(selected, cap, "risk")
    if budget is None:
        totals.update(budget=None, remaining=None)
    return {p["sku"]: p for p in selected}, totals


def procurement(p, f):
    if not f or not f["qty"]:
        return None
    qty = f["qty"]
    return {
        "agent": agents.AGENTS[0],
        "sku": p["sku"],
        "title": "预测补货方案",
        "priority": 3 if f["urgent"] else 2,
        "reason": f"{f['model']}预测未来 {f['target']} 天需求 {f['target_demand']:g} 件，扣除可售与在途后整箱需求 {f['need']} 件。",
        "action": f"建议补货 {qty} 件"
        + (
            f"，其中 {min(qty, f['urgent'])} 件先核实加急时效"
            if f["urgent"]
            else "，到货前核实在途"
        ),
        "impact": f"采购预算 USD {f['spend']:,.2f}",
        "facts": {
            "需求模型": f["model"],
            "连续样本天数": f["samples"],
            "覆盖目标天数": f["target"],
            "建议件数": qty,
            "采购单价": p["cost"],
            "可售库存": p["stock"],
            "在途数量": p["inbound"],
            "未覆盖整箱需求": f["shortage"],
            "交期内缺口": f["urgent"],
        },
    }


def explain_profit(c, site, plan, items, end):
    """Reconcile profit change without claiming causal attribution."""
    _, _, lo, hi = analytics.periods(date.fromisoformat(end), plan)
    prior = {
        p["sku"]: p
        for p in rows(
            c,
            """SELECT sku,count(*) AS n,sum(revenue) AS revenue,
            sum(profit) AS profit,sum(ad) AS ad FROM daily WHERE site=? AND day BETWEEN ? AND ?
            GROUP BY sku""",
            site,
            lo.isoformat(),
            hi.isoformat(),
        )
    }
    changes = []
    for item in items:
        p = prior.get(item["sku"])
        if item["samples"] != plan.days or not p or p["n"] != (hi - lo).days + 1:
            continue
        sales, profit, ad = (
            round(item[k] - p[k], 2) for k in ("revenue", "profit", "ad")
        )
        changes.append(
            (
                profit,
                f"{item['sku']} 的净利润变化为 {profit:+,.2f} 美元。销售额变化 {sales:+,.2f}，广告费变化 {ad:+,.2f}，其他成本及调整项的推算变化 {sales - ad - profit:+,.2f}。",
            )
        )
    if not changes:
        return ""
    base = "去年同期" if plan.comparison == "year" else "前一等长周期"
    return f"对照{base}，命中商品中净利润变动额最低的 {min(changes)[1]}"


def tool_run(c, site, plan, intent, result, budget, progress=None):
    wanted = {r["sku"] for r in result["rows"] if r["sku"]}
    ids = routes(plan, intent, budget) if wanted else []
    reports, warnings, evidence, totals, allocation = [], [], [], None, {}
    if not ids:
        if result["scope"] != "sku":
            warnings.append("汇总与趋势仅用于观察，按商品查询后可生成审批建议")
        return reports, warnings, evidence, totals, []
    with span("商品经营快照"):
        data, demand = operating_data(
            c,
            site,
            plan.days,
            skus=wanted,
            forecast_needed=0 in ids or 2 in ids,
        )
        items = data["items"]
        policies = operations.memory_rows(c, site, True)
        blocked = {
            (p["sku"], agents.AGENTS[i]): reason
            for p in items
            for i in ids
            if (reason := operations.restriction(policies, p["sku"], agents.AGENTS[i]))
        }
        warnings.extend(f"{sku} · {reason}" for (sku, _), reason in blocked.items())
        cases = rows(
            c,
            """SELECT sku,agent,note,feedback FROM decisions WHERE site=?
            AND feedback IN ('有效','无效') ORDER BY updated DESC LIMIT 300""",
            site,
        )
        pending = {
            (v["sku"], v["agent"])
            for v in rows(
                c,
                "SELECT sku,agent FROM decisions WHERE site=? AND status='待执行'",
                site,
            )
        }
        if plan.comparison != "none" or "原因" in intent:
            with span("利润变动拆解"):
                result["explanation"] = explain_profit(
                    c, site, plan, items, data["end"]
                )
    cfg = data["settings"]
    if 0 in ids:
        with span("整箱预算分配"):
            available = {
                key
                for key in wanted
                if (key, agents.AGENTS[0]) not in pending
                and (key, agents.AGENTS[0]) not in blocked
            }
            allocation, totals = supply(demand, available, budget)
        if len(allocation) < len(available):
            warnings.append("缺少最新日报的商品未参与采购测算")
        if totals["shortage"]:
            warnings.append(
                f"仍有 {totals['shortage']} 件整箱需求未覆盖，请核实预算与单件成本"
            )
        if any(f["samples"] < 14 for f in allocation.values()):
            warnings.append("部分商品连续历史不足 14 天，补货前请人工复核")
    for p in items:
        f = allocation.get(p["sku"])
        evidence.append(
            {
                "sku": p["sku"],
                "name": p["name"],
                "acos": p["acos"],
                "conversion": p["conversion"],
                "price": p["price"],
                "rival": p["rival"] or None,
                "profit": p["profit"],
                "ad": p["ad"],
                "qty": f["qty"] if f else None,
                "need": f["need"] if f else None,
                "spend": f["spend"] if f else None,
                "model": f["model"] if f else None,
            }
        )
    conflicts = []
    for idx in ids:
        name = agents.AGENTS[idx]
        if progress:
            progress(name)
        start = time.perf_counter()
        hits = []
        with span(name):
            for p in items:
                if (p["sku"], name) in blocked:
                    continue
                if (p["sku"], name) in pending:
                    warnings.append(
                        f"{p['sku']} 已有{name}工单待执行，本次不重复分配或提交"
                    )
                    continue
                hit = (
                    procurement(p, allocation.get(p["sku"]))
                    if idx == 0
                    else agents.analyse(idx, p, cfg)
                )
                if not hit:
                    continue
                if "近 30 天订单" in hit["facts"]:
                    hit["facts"][f"近 {plan.days} 天订单"] = hit["facts"].pop(
                        "近 30 天订单"
                    )
                if idx == 2:
                    hold = agents.price_hold(p, (p["sku"], agents.AGENTS[0]) in pending)
                    if hold:
                        hit["action"] = hold
                        conflicts.append(p["sku"] + " · " + hold)
                memory = next(
                    (h for h in cases if h["agent"] == name and h["sku"] == p["sku"]),
                    None,
                )
                hit["memory"] = (
                    f"上次评价{memory['feedback']} · {memory['note'][:150]}"
                    if memory
                    else ""
                )
                notes = operations.matches(policies, p["sku"])
                if notes:
                    hit["facts"]["已确认经验"] = " · ".join(
                        m["body"] for m in notes[:3]
                    )
                    hit["memory"] = (
                        hit["memory"] + " " + hit["facts"]["已确认经验"]
                    ).strip()
                hits.append(hit)
        reports.append(
            {
                "agent": name,
                "checked": len(items),
                "hits": hits,
                "count": len(hits),
                "cases": sum(bool(h["memory"]) for h in hits),
                "source": "",
                "opinion": "",
                "ms": round((time.perf_counter() - start) * 1000, 2),
            }
        )
    with span("风控复核"):
        if totals and budget is not None and totals["spend"] > budget:
            raise ValueError("分配超出预算，请重新测算")
        for h in (hit for node in reports for hit in node["hits"]):
            if h["sku"] not in wanted:
                raise ValueError("发现范围外商品，已停止生成方案")
            if h["memory"].startswith("上次评价无效"):
                h["action"] += "。同类方案曾无效，复核上次原因后再执行"
                conflicts.append(h["sku"] + " 需先核对历史无效原因")
    return reports, warnings, evidence, totals, conflicts


def decision_versions(c, site, reports):
    """Read within the same transaction as the analysis or submission."""
    keys = {(h["sku"], h["agent"]) for r in reports for h in r["hits"]}
    if not keys:
        return []
    latest = c.execute(
        """SELECT sku,agent,id,run_id,status,feedback FROM decisions
           WHERE id IN (SELECT MAX(id) FROM decisions
                        WHERE site=? AND status<>'已失效' GROUP BY sku,agent)
           ORDER BY id""",
        (site,),
    )
    return [
        [r["id"], r["run_id"], r["status"], r["feedback"]]
        for r in latest
        if (r["sku"], r["agent"]) in keys
    ]


def answer(data, who, progress=lambda step: None):
    progress("核对站点与商品范围")
    start = time.perf_counter()
    with db() as c:
        previous = (
            json.loads(get_turn(c, data.site, who, data.parent)["answer"])
            if data.parent
            else None
        )
        intent, budget, reused = interpret(data.text, previous)
        analytics.validate_text(intent, data.site)
        explicit = analytics.find_sku(c, data.site, intent)
        sku = data.sku or (reused.sku if reused else explicit)
        if (explicit and sku != explicit) or (reused and reused.sku != sku):
            raise ValueError("商品范围冲突，请切换商品后开启新问题")
        if (
            sku
            and not c.execute(
                "SELECT 1 FROM products WHERE site=? AND sku=?", (data.site, sku)
            ).fetchone()
        ):
            raise ValueError("当前站点没有这款商品")
    progress("规划查询与核对指标口径")
    with span("主管规划与指标检索"):
        if reused:
            plan, engine, schema, mode = (
                reused,
                "沿用上轮条件",
                previous["schema"],
                previous["schema_mode"],
            )
        else:
            plan, engine, keys, mode = analytics.resolve_plan(
                intent, data.site, data.days, sku, data.use_model
            )
            schema = [analytics.METRICS[k][0] for k in keys]
    with db() as c:
        progress("校验并执行只读查询")
        with span("只读 SQL 校验与执行"):
            revision = c.execute(
                "SELECT revision FROM settings WHERE site=?", (data.site,)
            ).fetchone()[0]
            result = analytics.execute_plan(c, data.site, plan)
        progress(f"返回 {len(result['rows'])} 条记录，检查经营约束")
        reports, warnings, evidence, totals, conflicts = tool_run(
            c, data.site, plan, intent, result, budget, progress
        )
        progress("检查建议冲突与审批版本")
        versions = decision_versions(c, data.site, reports)
    n = sum(t["count"] for t in reports)
    summary = f"查询返回 {len(result['rows'])} 条记录"
    if reports:
        summary += f"，{len(reports)} 位专员提出 {n} 项建议"
    if totals:
        summary += (
            f"。本次可采购 {totals['qty']} 件，预计支出 USD {totals['spend']:,.2f}"
        )
    if result["rows"] and plan.scope == "sku" and not n:
        summary += "。未触发可提交的行动条件"
    created, uid = now(), uuid.uuid4().hex
    payload = {
        "id": uid,
        "question": data.text,
        "created": created,
        "site": data.site,
        "intent": intent,
        "plan": plan.model_dump(),
        "parent": data.parent if reused else "",
        "engine": engine,
        "schema": schema,
        "schema_mode": mode,
        "budget": budget,
        "result": result,
        "reports": reports,
        "decision_versions": versions,
        "warnings": warnings,
        "evidence": evidence,
        "allocation": totals,
        "conflicts": conflicts,
        "summary": summary,
        "count": n,
        "elapsed": round((time.perf_counter() - start) * 1000),
    }
    with db(True) as c:
        c.execute(
            """INSERT INTO copilot_turns(id,site,owner,created,question,answer,revision)
            VALUES(?,?,?,?,?,?,?)""",
            (uid, data.site, who, created, data.text, dump(payload), revision),
        )
        c.execute(
            """DELETE FROM copilot_turns WHERE site=? AND owner=? AND id NOT IN
            (SELECT id FROM copilot_turns WHERE site=? AND owner=? ORDER BY created DESC,id DESC LIMIT 50)
            AND id<>?""",
            (data.site, who, data.site, who, uid),
        )
    return payload


@router.post("/ask")
def ask(data: Question, request: Request):
    who = owner(request, data.site)
    require_role(request, "admin", "manager", "operator")
    with trace(data.site, "运营 Copilot"):
        return answer(data, who)


@router.post("/stream")
async def stream_answer(data: Question, request: Request):
    who = owner(request, data.site)
    require_role(request, "admin", "manager", "operator")
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()

    def send(message):
        loop.call_soon_threadsafe(queue.put_nowait, message)

    def work():
        try:
            with trace(data.site, "运营 Copilot"):
                result = answer(data, who, lambda step: send({"step": step}))
            send({"result": result})
        except (ValueError, HTTPException) as exc:
            send({"error": exc.detail if isinstance(exc, HTTPException) else str(exc)})
        except Exception:
            logging.getLogger(__name__).exception("Copilot failed")
            send({"error": "本次分析未完成，请查看历史记录后重试"})

    async def messages():
        task = asyncio.create_task(asyncio.to_thread(work))
        try:
            while True:
                message = await queue.get()
                yield dump(message) + "\n"
                if "step" not in message:
                    break
        finally:
            await asyncio.shield(task)

    return StreamingResponse(
        messages(),
        media_type="application/x-ndjson",
        headers={"X-Accel-Buffering": "no"},
    )


@router.post("/submit")
def submit(data: Submit, request: Request):
    who = owner(request, data.site)
    require_role(request, "admin", "manager", "operator")
    with db(True) as c:
        row = get_turn(c, data.site, who, data.id)
        if row["submitted"]:
            return {"run": row["submitted"], "duplicate": True}
        current = c.execute(
            "SELECT revision FROM settings WHERE site=?", (data.site,)
        ).fetchone()[0]
        if current != row["revision"]:
            raise HTTPException(409, "站点数据或策略已变化，请重新提问")
        a = json.loads(row["answer"])
        if not a["count"]:
            raise ValueError("当前没有可提交的建议")
        if a.get("decision_versions") != decision_versions(c, data.site, a["reports"]):
            raise HTTPException(
                409, "相关决策已更新或方案缺少版本信息，请重新提问后再提交"
            )
        rid = agents.create_run(
            c, data.site, "运营 Copilot", a["plan"]["sku"], a["question"]
        )
        active = operations.memory_rows(c, data.site, True)
        for report in a["reports"]:
            for h in report["hits"]:
                if operations.restriction(active, h["sku"], h["agent"]):
                    raise HTTPException(409, "运营规则发生变化，请重新分析")
                prior = c.execute(
                    """SELECT status,details,action FROM decisions
                    WHERE site=? AND sku=? AND agent=? AND status NOT IN ('待审批','已失效')
                    ORDER BY id DESC LIMIT 1""",
                    (data.site, h["sku"], h["agent"]),
                ).fetchone()
                if prior and (
                    prior["status"] == "待执行"
                    or (
                        json.loads(prior["details"])["end"] == a["result"]["end"]
                        and prior["action"] == h["action"]
                    )
                ):
                    raise HTTPException(
                        409, f"{h['sku']} 有待执行或已处理的同类建议，本次未提交"
                    )
                details = dump(
                    {
                        "facts": h["facts"],
                        "sources": ["运营 Copilot · " + a["engine"]],
                        "opinion": h["memory"],
                        "end": a["result"]["end"],
                        "turn": data.id,
                    }
                )
                # Preserve earlier proposals and their evidence for audit and review.
                c.execute(
                    """UPDATE decisions SET status='已失效',updated=?,note=?
                       WHERE site=? AND sku=? AND agent=? AND status='待审批'""",
                    (
                        now(),
                        f"由运营 Copilot 任务 #{rid} 替代",
                        data.site,
                        h["sku"],
                        h["agent"],
                    ),
                )
                c.execute(
                    """INSERT INTO decisions(site,sku,agent,title,priority,reason,action,impact,details,run_id,created)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        data.site,
                        h["sku"],
                        h["agent"],
                        h["title"],
                        h["priority"],
                        h["reason"],
                        h["action"],
                        h["impact"],
                        details,
                        rid,
                        now(),
                    ),
                )
        c.execute(
            "UPDATE runs SET status='已完成',trace=?,summary=?,engine=?,elapsed=? WHERE id=?",
            (dump(a["reports"]), a["summary"], a["engine"], a["elapsed"], rid),
        )
        c.execute("UPDATE copilot_turns SET submitted=? WHERE id=?", (rid, data.id))
        audit(c, data.site, "Copilot 提交审批", f"任务 #{rid} · {a['count']} 项建议")
    return {"run": rid, "duplicate": False}
