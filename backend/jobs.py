"""Durable, local analysis queue. Claims and terminal effects share the store write lock."""

import asyncio
import json
import time
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import StreamingResponse

from .security import require_site
from .store import audit, db, dump, now, rows

router = APIRouter(prefix="/api/runs")
LIMIT = 3
LEASE = 1800
SCHEMA = """
CREATE TABLE IF NOT EXISTS analysis_jobs(
 run_id INTEGER PRIMARY KEY REFERENCES runs(id), site TEXT NOT NULL,
 model INTEGER NOT NULL, scheduled_day TEXT NOT NULL, attempts INTEGER DEFAULT 0,
 token TEXT DEFAULT '', due INTEGER DEFAULT 0, digest TEXT DEFAULT '', checkpoint TEXT DEFAULT '{}');
CREATE UNIQUE INDEX IF NOT EXISTS uq_daily_job ON analysis_jobs(site,scheduled_day) WHERE scheduled_day<>'';
CREATE TABLE IF NOT EXISTS inspection_reports(
 run_id INTEGER PRIMARY KEY REFERENCES runs(id), body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS analysis_events(
 id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id), created TEXT, stage TEXT, message TEXT);
CREATE INDEX IF NOT EXISTS ix_events ON analysis_events(run_id,id);
"""


def init(c):
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            c.execute(stmt)


class Superseded(Exception):
    pass


def event(c, rid, stage, message):
    c.execute(
        "INSERT INTO analysis_events(run_id,created,stage,message) VALUES(?,?,?,?)",
        (rid, now(), stage, message),
    )


def enqueue(c, rid, site, model=True, day=""):
    c.execute(
        "INSERT INTO analysis_jobs(run_id,site,model,scheduled_day) VALUES(?,?,?,?)",
        (rid, site, int(model), day),
    )
    event(c, rid, "已入队", "每日巡检" if day else "分析任务已保存")


def finalize(c, rid, token, success):
    job = guard(c, rid, token)
    if success and job["scheduled_day"]:
        daily = rows(
            c,
            """SELECT day,count(*) AS coverage,sum(orders) AS orders,sum(revenue) AS sales,
            sum(profit) AS earnings,sum(ad) AS ads FROM daily WHERE site=? GROUP BY day ORDER BY day DESC LIMIT 1""",
            job["site"],
        )
        if not daily:
            raise ValueError("当前站点暂无日报")
        day = daily[0]
        total = c.execute(
            "SELECT count(*) FROM products WHERE site=?", (job["site"],)
        ).fetchone()[0]
        flags = rows(
            c,
            "SELECT sku,title,action FROM decisions WHERE site=? AND status='待审批' ORDER BY priority DESC,id DESC LIMIT 10",
            job["site"],
        )
        body = [
            f"巡检日期 {job['scheduled_day']} · 数据截至 {day['day']} · 商品覆盖 {day['coverage']}/{total}",
            f"销售额 USD {day['sales']:,.2f} · 订单 {day['orders']} · 净利润 USD {day['earnings']:,.2f} · 广告花费 USD {day['ads']:,.2f}",
            "巡检时待审批事项（最多 10 条）" if flags else "暂无待审批事项",
        ]
        body.extend(f"{p['sku']} · {p['title']} · {p['action']}" for p in flags)
        c.execute("INSERT INTO inspection_reports VALUES(?,?)", (rid, "\n".join(body)))
        c.execute(
            "UPDATE settings SET last_day=? WHERE site=? AND last_day<?",
            (job["scheduled_day"], job["site"], job["scheduled_day"]),
        )
    c.execute(
        "UPDATE analysis_jobs SET token='',due=0,checkpoint='{}' WHERE run_id=?", (rid,)
    )
    event(
        c,
        rid,
        "已完成" if success else "已取消",
        "建议已保存，等待人工处理" if success else "终止本次任务，不再写入建议",
    )


def recover(c):
    # The launcher supports a single application process. A process restart revokes old claims.
    c.execute("""UPDATE runs SET status='失败',summary='旧版任务中断，请重新分析'
                 WHERE status='运行中' AND NOT EXISTS (SELECT 1 FROM analysis_jobs j WHERE j.run_id=runs.id)""")
    for j in rows(
        c,
        """SELECT j.* FROM analysis_jobs j JOIN runs r ON r.id=j.run_id
                       WHERE r.status='运行中' AND j.token<>''""",
    ):
        fail(c, j["run_id"], j["token"], "进程中断", immediate=True)


def ready(c):
    return [
        r[0]
        for r in c.execute(
            """SELECT j.run_id FROM analysis_jobs j JOIN runs r ON r.id=j.run_id
        WHERE r.status='运行中' AND j.due<=? ORDER BY j.run_id""",
            (int(time.time()),),
        )
    ]


def claim(c, rid):
    job = c.execute(
        """SELECT j.* FROM analysis_jobs j JOIN runs r ON r.id=j.run_id
                     WHERE j.run_id=? AND r.status='运行中' AND j.due<=?""",
        (rid, int(time.time())),
    ).fetchone()
    if not job:
        return None
    if job["attempts"] >= LIMIT:
        fail(c, rid, job["token"], "任务超时")
        return None
    token = uuid.uuid4().hex
    c.execute(
        "UPDATE analysis_jobs SET token=?,attempts=attempts+1,due=? WHERE run_id=?",
        (token, int(time.time()) + LEASE, rid),
    )
    c.execute("UPDATE runs SET summary='' WHERE id=?", (rid,))
    event(c, rid, "领取任务", f"第 {job['attempts'] + 1} 次执行")
    return token, bool(job["model"])


def guard(c, rid, token):
    j = c.execute(
        """SELECT j.* FROM analysis_jobs j JOIN runs r ON r.id=j.run_id
        WHERE j.run_id=? AND j.token=? AND r.status='运行中'""",
        (rid, token),
    ).fetchone()
    if not j:
        raise Superseded()
    return j


def restore(rid, token, digest):
    with db(True) as c:
        j = guard(c, rid, token)
        saved = json.loads(j["checkpoint"]) if digest == j["digest"] else {}
        c.execute(
            "UPDATE analysis_jobs SET digest=?,checkpoint=? WHERE run_id=?",
            (digest, dump(saved), rid),
        )
        event(
            c,
            rid,
            "经营快照",
            f"复用 {len(saved)} 个已完成节点" if saved else "已核对站点数据和策略",
        )
        return saved


def progress(rid, token, stage, report=None):
    with db(True) as c:
        j = guard(c, rid, token)
        message = "节点完成"
        if report:
            saved = json.loads(j["checkpoint"])
            saved[stage] = report
            c.execute(
                "UPDATE analysis_jobs SET checkpoint=? WHERE run_id=?",
                (dump(saved), rid),
            )
            message = f"检查 {report['checked']} 款商品 · {report['count']} 项建议"
        c.execute(
            "UPDATE analysis_jobs SET due=? WHERE run_id=?",
            (int(time.time()) + LEASE, rid),
        )
        event(c, rid, stage, message)


def fail(c, rid, token, reason, immediate=False):
    try:
        job = guard(c, rid, token)
    except Superseded:
        return
    exhausted = job["attempts"] >= LIMIT
    delay = 0 if immediate else 60 * max(1, job["attempts"])
    msg = reason + ("，请人工复核" if exhausted else f"，{delay} 秒后可重试")
    c.execute(
        "UPDATE analysis_jobs SET token='',due=? WHERE run_id=?",
        (int(time.time()) + delay, rid),
    )
    c.execute(
        "UPDATE runs SET status=?,summary=? WHERE id=?",
        ("失败" if exhausted else "运行中", msg, rid),
    )
    event(c, rid, "失败" if exhausted else "等待重试", msg)
    audit(c, job["site"], "分析异常", f"#{rid} · {msg}")


def lookup(c, request, rid):
    r = c.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "任务不存在")
    require_site(request, r["site"])
    return r


@router.get("/{rid}/daily-report")
def daily_report(rid: int, request: Request):
    from fastapi.responses import Response

    with db() as c:
        lookup(c, request, rid)
        r = c.execute(
            "SELECT body FROM inspection_reports WHERE run_id=?", (rid,)
        ).fetchone()
        if not r:
            raise HTTPException(404, "该任务未生成经营日报")
    return Response(
        r[0].encode("utf-8-sig"),
        media_type="text/plain",
        headers={"Content-Disposition": f"attachment; filename=daily-{rid}.txt"},
    )


@router.post("/{rid}/cancel")
def cancel(rid: int, request: Request):
    with db(True) as c:
        r = lookup(c, request, rid)
        j = c.execute(
            "SELECT token FROM analysis_jobs WHERE run_id=?", (rid,)
        ).fetchone()
        if not j or r["status"] != "运行中":
            raise HTTPException(409, "任务已结束")
        finalize(c, rid, j["token"], False)
        c.execute(
            "UPDATE runs SET status='已取消',summary='由用户取消' WHERE id=?", (rid,)
        )
        audit(c, r["site"], "取消分析", f"#{rid}")
    return {"ok": True}


@router.post("/{rid}/retry")
def retry(rid: int, request: Request, bg: BackgroundTasks):
    from .agents import execute

    with db(True) as c:
        r = lookup(c, request, rid)
        j = c.execute("SELECT * FROM analysis_jobs WHERE run_id=?", (rid,)).fetchone()
        if not j or r["status"] not in ("失败", "已取消"):
            raise HTTPException(409, "仅可重试已失败或取消的分析")
        if c.execute(
            "SELECT 1 FROM runs WHERE site=? AND status='运行中'", (r["site"],)
        ).fetchone():
            raise HTTPException(409, "该站点有其他任务正在执行")
        c.execute(
            "UPDATE analysis_jobs SET due=0,attempts=0,token='' WHERE run_id=?", (rid,)
        )
        c.execute("UPDATE runs SET status='运行中',summary='' WHERE id=?", (rid,))
        event(c, rid, "重新入队", "由用户发起重试")
        audit(c, r["site"], "重试分析", f"#{rid}")
    bg.add_task(execute, rid)
    return {"id": rid}


def read_events(request, rid, after):
    with db() as c:
        r = lookup(c, request, rid)
        events = rows(
            c,
            "SELECT id,created,stage,message FROM analysis_events WHERE run_id=? AND id>? ORDER BY id",
            rid,
            after,
        )
        return {"events": events, "status": r["status"]}


@router.get("/{rid}/events")
def events(rid: int, request: Request, after: int = 0, live: bool = False) -> Any:
    initial = read_events(request, rid, after)
    if not live:
        return initial
    cursor = (
        max(after, int(request.headers.get("last-event-id", "0") or 0))
        if request.headers.get("last-event-id", "0").isdigit()
        else after
    )

    async def stream():
        nonlocal cursor
        data = initial
        for i in range(60):
            if await request.is_disconnected():
                return
            for e in data["events"]:
                if e["id"] > cursor:
                    cursor = e["id"]
                    yield f"id: {cursor}\ndata: {dump(e)}\n\n"
            if data["status"] != "运行中":
                yield "event: end\ndata: " + dump(data["status"]) + "\n\n"
                return
            if i % 12 == 0:
                yield ": heartbeat\n\n"
            await asyncio.sleep(0.6)
            data = await asyncio.to_thread(read_events, request, rid, cursor)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )
