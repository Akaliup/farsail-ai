"""Scoped operating knowledge, manual assignments and live SKU risk signals."""

import json
from datetime import date, datetime, timedelta
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Request, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .runtime import production, report_max_age
from .security import require_role, require_site
from .store import SITES, actor, audit, db, now, rows

router = APIRouter(prefix="/api")
SCHEMA = """
CREATE TABLE IF NOT EXISTS memories(
 uid TEXT PRIMARY KEY, site TEXT NOT NULL, sku TEXT NOT NULL, body TEXT NOT NULL,
 rule TEXT NOT NULL, source TEXT NOT NULL, created TEXT NOT NULL, author TEXT NOT NULL,
 status TEXT NOT NULL, expires TEXT NOT NULL, reviewer TEXT DEFAULT '', updated TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_memory ON memories(site,status,sku);
CREATE TABLE IF NOT EXISTS run_submitters(
 run_id BIGINT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE, author TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decision_actors(
 decision BIGINT PRIMARY KEY REFERENCES decisions(id) ON DELETE CASCADE,
 approver TEXT NOT NULL, executor TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS assignments(
 decision INTEGER PRIMARY KEY REFERENCES decisions(id), owner TEXT NOT NULL, deadline TEXT NOT NULL, version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS product_info(
 site TEXT,sku TEXT,asin TEXT,supplier TEXT,version INTEGER NOT NULL,
 PRIMARY KEY(site,sku), FOREIGN KEY(site,sku) REFERENCES products(site,sku));
"""
RULES = {"库存规划": "暂停补货", "竞品分析": "暂停调价", "广告优化": "暂停投放调整"}


def init(c):
    for sql in SCHEMA.split(";"):
        if sql.strip():
            c.execute(sql)


def memory_rows(c, site, active=False):
    sql = "SELECT * FROM memories WHERE site IN (?, '*')"
    if active:
        sql += " AND status='已确认'"
    items = rows(c, sql + " ORDER BY created DESC,uid DESC", site)
    today = date.today().isoformat()
    for m in items:
        if (
            m["expires"]
            and m["expires"] < today
            and m["status"] in ("已确认", "待审核")
        ):
            m["status"] = "已过期"
    return [m for m in items if not active or m["status"] == "已确认"]


def matches(memories, sku):
    return [m for m in memories if not m["sku"] or m["sku"] == sku]


def restriction(memories, sku, agent):
    return next(
        (
            m["rule"] + " · " + m["body"]
            for m in matches(memories, sku)
            if m["rule"] == RULES.get(agent)
        ),
        "",
    )


def require_independent(author):
    if production() and author == actor.get():
        raise HTTPException(403, "请由另一位有权限的同事审核")


def validate_decision(c, decision, op):
    """Check duties and persist the acting user in the same transaction as review."""
    did = decision["id"]
    if production() and op in ("批准", "完成"):
        latest = c.execute(
            "SELECT MAX(day) FROM daily WHERE site=? AND sku=?",
            (decision["site"], decision["sku"]),
        ).fetchone()[0]
        if (
            not latest
            or not 0
            <= (date.today() - date.fromisoformat(latest)).days
            <= report_max_age()
        ):
            raise HTTPException(409, "商品日报缺失或已过期，请先核对最新日报并重新分析")
    if op in ("批准", "驳回"):
        submitter = c.execute(
            "SELECT author FROM run_submitters WHERE run_id=?", (decision["run_id"],)
        ).fetchone()
        if submitter:
            require_independent(submitter["author"])
        elif production() and op == "批准":
            raise HTTPException(409, "历史任务缺少发起人，请重新分析后再审批")
        if op == "批准":
            c.execute(
                "INSERT INTO decision_actors(decision,approver) VALUES(?,?)",
                (did, actor.get()),
            )
        return

    if production():
        record = c.execute(
            """SELECT da.approver,da.executor,a.owner FROM decision_actors da
            LEFT JOIN assignments a ON a.decision=da.decision WHERE da.decision=?""",
            (did,),
        ).fetchone()
        if not record:
            raise HTTPException(409, "历史工单缺少审批记录，请先核实并补录")
        if op == "完成":
            if not record["owner"]:
                raise HTTPException(409, "请先指派工单负责人")
            if record["owner"] != actor.get() or record["approver"] == actor.get():
                raise HTTPException(403, "仅可由审批人以外的工单负责人登记完成")
            hold = restriction(
                memory_rows(c, decision["site"], True),
                decision["sku"],
                decision["agent"],
            )
            if hold:
                raise HTTPException(409, "运营规则已拦截 · " + hold)
        else:
            if not record["executor"]:
                raise HTTPException(409, "历史工单缺少执行人，请先核实并补录")
            require_independent(record["executor"])
    if op == "完成":
        c.execute(
            "UPDATE decision_actors SET executor=? WHERE decision=?",
            (actor.get(), did),
        )


def candidate(c, site, sku, body, source, rule="经验", expires=""):
    uid = uuid4().hex
    c.execute(
        """INSERT INTO memories(uid,site,sku,body,rule,source,created,author,status,expires)
        VALUES(?,?,?,?,?,?,?,?,'待审核',?)""",
        (uid, site, sku, body, rule, source, now(), actor.get(), expires),
    )
    audit(c, site, "提报记忆", f"{sku or site} · {rule} · {uid[:8]}")
    return uid


def scope(request, site):
    if site == "*":
        require_role(request, "admin")
        if not set(SITES) <= set(request.state.user["sites"]):
            raise HTTPException(403, "工作区规则需全部站点的管理权限")
    else:
        require_site(request, site)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Note(Input):
    site: Literal["US", "GB", "DE", "MY", "*"]
    sku: str = Field("", max_length=48)
    body: str = Field(min_length=2, max_length=500)
    rule: Literal["经验", "暂停补货", "暂停调价", "暂停投放调整"] = "经验"
    expires: date | None = None


@router.post("/memories")
def propose(data: Note, request: Request):
    scope(request, data.site)
    if data.expires and data.expires < date.today():
        raise ValueError("有效期不能早于今天")
    if "\x00" in data.body:
        raise ValueError("内容含非法字符")
    with db(True) as c:
        if (
            data.sku
            and not c.execute(
                "SELECT 1 FROM products WHERE site=? AND sku=?", (data.site, data.sku)
            ).fetchone()
        ):
            raise ValueError("请选择该站点的商品")
        uid = candidate(
            c,
            data.site,
            data.sku,
            data.body,
            "人工提报",
            data.rule,
            str(data.expires or ""),
        )
        return {"id": uid}


class Review(Input):
    op: Literal["确认", "忽略", "撤销"]


@router.post("/memories/{uid}")
def confirm(uid: str, data: Review, request: Request):
    require_role(request, "admin", "manager")
    with db(True) as c:
        m = c.execute("SELECT * FROM memories WHERE uid=?", (uid,)).fetchone()
        if not m:
            raise HTTPException(404, "记录不存在")
        scope(request, m["site"])
        expected, status = {
            "确认": ("待审核", "已确认"),
            "忽略": ("待审核", "已忽略"),
            "撤销": ("已确认", "已撤销"),
        }[data.op]
        if m["status"] != expected or (
            m["expires"] and m["expires"] < date.today().isoformat()
        ):
            raise HTTPException(409, "记忆状态已变化或已过期")
        require_independent(m["author"])
        c.execute(
            "UPDATE memories SET status=?,reviewer=?,updated=? WHERE uid=?",
            (status, actor.get(), now(), uid),
        )
        if data.op != "忽略":
            c.execute(
                "UPDATE settings SET revision=revision+1 WHERE site=? OR ?='*'",
                (m["site"], m["site"]),
            )
        audit(
            c,
            m["site"],
            data.op + "记忆",
            f"{m['sku'] or m['site']} · {m['rule']} · {uid[:8]}",
        )
        return {"status": status}


class Assignment(Input):
    owner: str = Field(min_length=1, max_length=40)
    deadline: date
    version: int = Field(0, ge=0)
    run_id: int


@router.post("/assign/{did}")
def assign(did: int, data: Assignment, request: Request):
    require_role(request, "manager", "admin")
    with db(True) as c:
        r = c.execute(
            """SELECT d.site,d.run_id,d.status,da.approver,coalesce(a.version,0) AS version
               FROM decisions d LEFT JOIN assignments a ON d.id=a.decision
               LEFT JOIN decision_actors da ON da.decision=d.id WHERE d.id=?""",
            (did,),
        ).fetchone()
        if not r:
            raise HTTPException(404, "未找到决策")
        require_site(request, r["site"])
        if (
            r["status"] != "待执行"
            or r["version"] != data.version
            or r["run_id"] != data.run_id
        ):
            raise HTTPException(409, "工单已更新，请重新打开")
        if data.deadline < date.today() or "\x00" in data.owner:
            raise ValueError("请填写负责人和有效的截止日期")
        if production():
            if not r["approver"]:
                raise HTTPException(409, "历史工单缺少审批记录，请先核实并补录")
            if data.owner == r["approver"]:
                raise ValueError("请指派审批人以外的执行人")
            account = c.execute(
                """SELECT sites FROM accounts WHERE username=? AND enabled=1
                   AND role IN ('admin','manager','operator')""",
                (data.owner,),
            ).fetchone()
            if not account or r["site"] not in json.loads(account["sites"]):
                raise ValueError("请指派有本站点执行权限的在用账号")
        c.execute(
            """INSERT INTO assignments VALUES(?,?,?,?) ON CONFLICT(decision) DO UPDATE SET
                   owner=excluded.owner,deadline=excluded.deadline,version=excluded.version""",
            (did, data.owner, str(data.deadline), data.version + 1),
        )
        audit(c, r["site"], "指派工单", f"#{did} · {data.owner} · {data.deadline}")
    return {"ok": True}


class ProductInfo(Input):
    site: str
    sku: str
    asin: str = Field("", pattern="^([A-Z0-9]{10})?$")
    supplier: str = Field("", max_length=120)
    version: int = Field(0, ge=0)


@router.post("/product-info")
def product_info(data: ProductInfo, request: Request):
    require_site(request, data.site)
    require_role(request, "manager", "admin")
    with db(True) as c:
        r = c.execute(
            """SELECT coalesce(i.version,0) FROM products p LEFT JOIN product_info i
                  ON p.site=i.site AND p.sku=i.sku WHERE p.site=? AND p.sku=?""",
            (data.site, data.sku),
        ).fetchone()
        if not r or r[0] != data.version:
            raise HTTPException(409, "档案已更新，请重新打开")
        if "\x00" in data.supplier:
            raise ValueError("供应商名称含非法字符")
        c.execute(
            """INSERT INTO product_info VALUES(?,?,?,?,?) ON CONFLICT(site,sku) DO UPDATE SET
           asin=excluded.asin,supplier=excluded.supplier,version=excluded.version""",
            (data.site, data.sku, data.asin, data.supplier, data.version + 1),
        )
        audit(c, data.site, "更新商品档案", data.sku)
    return {"ok": True}


def signals(p, cfg):
    result = []

    def flag(label, level, detail, agent):
        result.append(dict(label=label, priority=level, detail=detail, agent=agent))

    f = p["forecast"]
    if not f:
        flag("日报缺失", 3, "缺少最新日报，暂不分配采购预算", "数据管理")
    elif f["need"]:
        flag(
            "交期缺货" if f["urgent"] else "需要补货",
            3 if f["urgent"] else 2,
            f"整箱需求 {f['need']} 件 · 交期缺口 {f['urgent']} 件",
            "库存规划",
        )
    elif p["stock"] and f["samples"] >= 14 and (not p["velocity"] or p["cover"] >= 90):
        flag(
            "库存积压",
            1,
            "近 14 天无订单" if not p["velocity"] else f"可售约 {p['cover']} 天",
            "库存规划",
        )
    if not p["samples"]:
        return result
    if p["profit"] < 0:
        flag("经营亏损", 3, f"周期净利润 -${abs(p['profit']):,.2f}", "综合分析")
    if p["acos"] is None and p["ad"]:
        flag("归因待查", 2, f"已花费 ${p['ad']:,.2f} · 归因销售额为零", "广告优化")
    elif p["acos"] is not None and p["acos"] > cfg["acos"]:
        flag(
            "广告超标",
            3 if p["acos"] > 40 else 2,
            f"ACoS {p['acos']}% · 目标 {cfg['acos']:g}%",
            "广告优化",
        )
    if p["rival"] and p["price"] > p["rival"] * 1.1:
        flag(
            "竞品价差",
            2,
            f"高于参考价 {(p['price'] / p['rival'] - 1) * 100:.1f}%",
            "竞品分析",
        )
    bad = sum(r["rating"] <= 3 for r in p["reviews"])
    if bad >= 2 and bad >= len(p["reviews"]) * 0.2:
        flag("低星集中", 2, f"{len(p['reviews'])} 条评论中有 {bad} 条低星", "评论洞察")
    return sorted(result, key=lambda r: -r["priority"])


def augment(c, site, data):
    data["memories"] = memory_rows(c, site)
    active = [m for m in data["memories"] if m["status"] == "已确认"]
    info = {
        r["sku"]: r for r in rows(c, "SELECT * FROM product_info WHERE site=?", site)
    }
    for p in data["items"]:
        p["signals"] = signals(p, data["settings"])
        p["profile"] = info.get(p["sku"], {})
    for d in data["decisions"]:
        d["hold"] = (
            restriction(active, d["sku"], d["agent"])
            if d["status"] in ("待审批", "待执行")
            else ""
        )
        d["overdue"] = bool(
            d["status"] == "待执行"
            and d["deadline"]
            and d["deadline"] < date.today().isoformat()
        )
        try:
            created = datetime.fromisoformat(d["created"])
            d["age_hours"] = max(
                0, int((datetime.now(created.tzinfo) - created).total_seconds() / 3600)
            )
        except (TypeError, ValueError):
            d["age_hours"] = None


@router.get("/product-series")
def series(request: Request, site: str, sku: str, days: int = Query(30, ge=1, le=90)):
    require_site(request, site)
    with db() as c:
        if not c.execute(
            "SELECT 1 FROM products WHERE site=? AND sku=?", (site, sku)
        ).fetchone():
            raise HTTPException(404, "当前站点没有该商品")
        latest = c.execute(
            "SELECT MAX(day) FROM daily WHERE site=?", (site,)
        ).fetchone()[0]
        if not latest:
            return []
        start = (date.fromisoformat(str(latest)) - timedelta(days=days - 1)).isoformat()
        return rows(
            c,
            "SELECT day,revenue,profit,ad,orders FROM daily WHERE site=? AND sku=? AND day>=? ORDER BY day",
            site,
            sku,
            start,
        )
