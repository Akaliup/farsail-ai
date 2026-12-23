import asyncio
import hmac
import json
import os
import secrets
from contextlib import asynccontextmanager, nullcontext, suppress
from uuid import uuid4
from datetime import date, datetime
from typing import Literal
from urllib.parse import urlparse

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import (
    copilot,
    forecast,
    jobs,
    knowledge_api,
    mission,
    model_gateway,
    operations,
    observability,
    quality,
    research,
    runtime,
    security,
    storage,
)
from .agents import AGENTS, create_run, execute
from .analytics import query_data
from .observability import span, trace
from .security import require_role, require_site
from .services import compose, ingest, invalidate, preview_erp
from .store import ROOT, actor, audit, db, init, now, rows, snapshot

Site = Literal["US", "GB", "DE", "MY"]
READ_ONLY = os.getenv("SAIL_READ_ONLY") == "1"


def scheduled():
    if READ_ONLY:
        return
    day = date.today().isoformat()
    with db(True) as c:
        if datetime.now().hour >= 8:
            for row in rows(
                c,
                """SELECT site FROM settings s WHERE schedule=1 AND last_day<>?
                AND NOT EXISTS(SELECT 1 FROM analysis_jobs j WHERE j.site=s.site AND j.scheduled_day=?)""",
                day,
                day,
            ):
                try:
                    create_run(
                        c, row["site"], goal="每日巡检，优先复核断货和利润风险", day=day
                    )
                except ValueError:
                    continue
        pending = jobs.ready(c)
    for rid in pending:
        execute(rid)


async def ticker():
    while True:
        try:
            await asyncio.to_thread(scheduled)
        except Exception:
            import logging

            logging.getLogger(__name__).exception("Analysis queue failed")
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan(app):
    runtime.validate()
    app.state.production = runtime.production()
    with storage.production_lock() if app.state.production else nullcontext() as lease:
        app.state.lease = lease
        initialize()
        task = asyncio.create_task(ticker())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


def initialize():
    storage.prepare_pg()
    init()
    with db(True) as c:
        security.init(c)
        if runtime.production() and not security.has_admin(c):
            raise RuntimeError("请先执行 python -m backend.provision 初始化生产管理员")
        observability.init(c)
        knowledge_api.init(c)
        copilot.init(c)
        jobs.init(c)
        operations.init(c)
        research.init(c)
        mission.init(c)
        if (
            runtime.production()
            and c.execute(
                "SELECT 1 FROM studies WHERE source='演示样本' LIMIT 1"
            ).fetchone()
        ):
            raise RuntimeError("生产工作区含演示调研，请核对数据来源")
        if not READ_ONLY:
            jobs.recover(c)
    if runtime.production():
        return
    for s in ["US", "GB", "DE"]:
        with db(True) as c:
            rid = (
                None
                if c.execute("SELECT 1 FROM runs WHERE site=?", (s,)).fetchone()
                else create_run(c, s, model=False)
            )
        if rid:
            execute(rid, False)


app = FastAPI(title="远帆 · 跨境运营决策 API", version="3.2", lifespan=lifespan)
app.state.read_only = READ_ONLY
for module in (
    mission,
    security,
    quality,
    research,
    operations,
    jobs,
    forecast,
    observability,
    knowledge_api,
    copilot,
):
    app.include_router(module.router)


@app.middleware("http")
async def access_control(req: Request, call_next):
    prod = getattr(req.app.state, "production", runtime.production())
    host = req.headers.get("host", "").lower()
    path = req.scope["path"]
    request_id = uuid4().hex
    try:
        if len(req.headers.getlist("host")) != 1:
            raise HTTPException(400, "请求主机无效")
        if prod:
            if not getattr(req.app.state, "production", False):
                raise HTTPException(503, "生产环境尚未初始化")
            if req.scope["scheme"] != "https" or "https://" + host != runtime.origin():
                raise HTTPException(400, "仅允许配置的 HTTPS 入口")
            if path.rstrip("/") in (
                "/docs",
                "/redoc",
                "/openapi.json",
                "/docs/oauth2-redirect",
            ):
                raise HTTPException(404, "未找到资源")
        elif host.split(":")[0] not in ("127.0.0.1", "localhost", "testserver"):
            raise HTTPException(400, "请求主机无效")
        if req.method not in ("GET", "HEAD", "OPTIONS"):
            origin = req.headers.get("origin")
            if prod:
                if req.headers.getlist("origin") != [runtime.origin()]:
                    raise HTTPException(403, "仅接受本站操作")
            elif origin and urlparse(origin).netloc != host:
                raise HTTPException(403, "仅接受本站操作")
            if READ_ONLY and path not in (
                "/api/query",
                "/api/search",
                "/api/auth/login",
                "/api/auth/logout",
            ):
                raise HTTPException(403, "当前工作区为只读模式，无法执行写入")
        if path.startswith("/api/"):
            req.state.user = await asyncio.to_thread(security.identity, req)
            security.policy(req)
            actor.set((req.state.user or {}).get("username", "访客"))
        response = await call_next(req)
    except storage.LeaseLost:
        response = JSONResponse({"detail": "实例已失去写入权限，请重启服务"}, 503)
    except HTTPException as exc:
        response = JSONResponse({"detail": exc.detail}, exc.status_code)
    except Exception:
        if not prod:
            raise
        import logging

        logging.getLogger(__name__).error("Request failed id=%s", request_id)
        response = JSONResponse({"detail": "服务暂时不可用"}, 500)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if prod:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
        response.headers["Referrer-Policy"] = "no-referrer"
    if path.startswith("/api") or path in ("/livez", "/readyz"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def bad_input(req, exc):
    if req.url.path.startswith("/api/auth/") or runtime.production():
        return JSONResponse({"detail": "请求参数格式有误，请检查输入"}, 422)
    return await request_validation_exception_handler(req, exc)


@app.get("/livez", include_in_schema=False)
def live():
    return {"ok": True}


@app.get("/readyz", include_in_schema=False)
def ready(request: Request):
    try:
        lease = request.app.state.lease
        if lease is not None:
            lease.execute("SELECT 1")
        with db() as c:
            ok = c.execute("SELECT count(*) FROM settings").fetchone()[0] == 4
            c.execute("SELECT 1 FROM analysis_jobs LIMIT 1")
            if runtime.production():
                ok = ok and security.has_admin(c)
    except Exception:
        ok = False
    return JSONResponse({"ok": ok}, 200 if ok else 503)


@app.exception_handler(ValueError)
async def invalid(req, exc):
    return JSONResponse({"detail": str(exc)}, 422)


@app.get("/api/health")
def health():
    model = model_gateway.chat_status()
    with db() as c:
        return {
            "ok": c.execute("SELECT 1").fetchone()[0] == 1,
            "model": model["model"],
            "model_provider": model["provider"],
            "model_ready": model["ready"],
            "version": "3.2"
            if runtime.production() or os.getenv("SAIL_DEMO_V32") == "1"
            else "3.1"
            if os.getenv("SAIL_DEMO_V3") != "1"
            else "3.0",
            "demo": os.getenv("SAIL_DEMO_V32") == "1"
            or os.getenv("SAIL_DEMO_V3") == "1"
            or os.getenv("SAIL_DEMO_V31") == "1",
            "readonly": READ_ONLY,
        }


@app.get("/api/docs")
def documents():
    with db() as c:
        return rows(c, "SELECT * FROM docs ORDER BY id DESC")


@app.get("/api/state")
def state(
    request: Request,
    site: Site = "US",
    days: int = Query(30, ge=1, le=90),
    compact: bool = False,
):
    model = model_gateway.chat_status()
    embed = model_gateway.embed_status()
    with db() as c:
        user = require_site(request, site)
        rev = c.execute(
            "SELECT revision FROM settings WHERE site=?", (site,)
        ).fetchone()[0]
        info = storage.cached(
            ["snapshot-v3", site, days, rev], lambda: snapshot(c, site, days)
        )
        info["decisions"] = rows(
            c,
            """SELECT d.*,p.name,p.image,l.completed,l.result,a.owner,a.deadline,a.version AS assignment_version,
            rs.author AS submitter,da.approver,da.executor FROM decisions d
            JOIN products p ON d.site=p.site AND d.sku=p.sku LEFT JOIN ledger l ON d.id=l.decision LEFT JOIN assignments a ON a.decision=d.id
            LEFT JOIN run_submitters rs ON rs.run_id=d.run_id LEFT JOIN decision_actors da ON da.decision=d.id
            WHERE d.site=? ORDER BY d.priority DESC,d.id DESC""",
            site,
        )
        for d in info["decisions"]:
            d["details"] = json.loads(d["details"])
        operations.augment(c, site, info)
        info["proposals"] = research.active(c, site)
        info["runs"] = rows(
            c,
            "SELECT r.*,j.attempts,j.scheduled_day,j.due,EXISTS(SELECT 1 FROM inspection_reports ir WHERE ir.run_id=r.id) AS has_daily FROM runs r LEFT JOIN analysis_jobs j ON r.id=j.run_id WHERE r.site=? ORDER BY r.id DESC LIMIT 100",
            site,
        )
        for r in info["runs"]:
            r["trace"] = json.loads(r["trace"])
        info["docs"] = rows(
            c,
            "SELECT id,title,created,length(body) AS size FROM docs ORDER BY id DESC"
            if compact
            else "SELECT * FROM docs ORDER BY id DESC",
        )
        info["audit"] = rows(
            c,
            "SELECT * FROM audit WHERE site=? OR (site='*' AND ?='admin') ORDER BY id DESC LIMIT 150",
            site,
            user["role"],
        )
        info["drafts"] = rows(
            c, "SELECT * FROM drafts WHERE site=? ORDER BY id DESC LIMIT 60", site
        )
        info.update(
            site=site,
            days=days,
            readonly=READ_ONLY or user["role"] == "viewer",
            model=model["model"],
            model_provider=model["provider"],
            model_ready=model["ready"],
            embed_provider=embed["provider"],
            embed_model=embed["model"],
            embed_ready=embed["ready"],
            production=runtime.production(),
            selection_demo=os.getenv("SAIL_DEMO_V32") == "1",
            selection_model=model["model"] if mission.configured() else "",
            selection_model_ready=model["ready"] if mission.configured() else False,
            demo=os.getenv("SAIL_DEMO_V32") == "1"
            or os.getenv("SAIL_DEMO_V3") == "1"
            or os.getenv("SAIL_DEMO_V31") == "1",
            user=user,
            storage=storage.storage_status(),
        )
        return info


class Task(BaseModel):
    site: Site
    sku: str = Field("", max_length=48)
    focus: str = "综合分析"
    goal: str = Field("识别风险并按紧急程度排序", max_length=500)


@app.post("/api/runs")
def run(request: Request, data: Task, bg: BackgroundTasks):
    require_site(request, data.site)
    if data.focus not in ["综合分析", *AGENTS]:
        raise ValueError("请选择有效的智能体")
    with db(True) as c:
        rid = create_run(c, data.site, data.focus, data.sku, data.goal)
    bg.add_task(execute, rid)
    return {"id": rid}


class Review(BaseModel):
    op: Literal["批准", "驳回", "完成", "有效", "无效"]
    note: str = Field("", max_length=1000)
    run_id: int


@app.post("/api/decisions/{did}")
def review(request: Request, did: int, data: Review):
    with db(True) as c:
        d = c.execute("SELECT * FROM decisions WHERE id=?", (did,)).fetchone()
        if not d:
            raise HTTPException(404, "决策不存在")
        require_site(request, d["site"])
        op = data.op
        if op in ("批准", "驳回", "有效", "无效"):
            require_role(request, "manager", "admin")
        old, new = {
            "批准": ("待审批", "待执行"),
            "驳回": ("待审批", "已驳回"),
            "完成": ("待执行", "已完成"),
            "有效": ("已完成", "已完成"),
            "无效": ("已完成", "已完成"),
        }[op]
        if d["status"] != old or d["run_id"] != data.run_id or d["feedback"]:
            raise HTTPException(409, "决策已更新，请刷新后核对")
        if op in ["驳回", "完成", "无效"] and not data.note.strip():
            raise ValueError("请填写处理说明")
        operations.validate_decision(c, d, op)
        if op == "批准":
            hold = operations.restriction(
                operations.memory_rows(c, d["site"], True), d["sku"], d["agent"]
            )
            if hold:
                raise HTTPException(409, "运营规则已拦截 · " + hold)
            c.execute(
                "INSERT INTO ledger(decision,site,sku,task,created) VALUES(?,?,?,?,?)",
                (did, d["site"], d["sku"], d["action"], now()),
            )
        if op == "完成":
            c.execute(
                "UPDATE ledger SET completed=?,result=? WHERE decision=?",
                (now(), data.note, did),
            )
        c.execute(
            "UPDATE decisions SET status=?,updated=?,note=?,feedback=? WHERE id=?",
            (
                new,
                now(),
                data.note or d["note"],
                op if op in ["有效", "无效"] else "",
                did,
            ),
        )
        audit(
            c,
            d["site"],
            op + "决策",
            f"#{did} · {d['sku']} · {d['action']} " + data.note,
        )
        if op in ("有效", "无效"):
            operations.candidate(
                c,
                d["site"],
                d["sku"],
                f"{d['title']} · {op} · {data.note.strip() or d['note'] or d['action']}"[
                    :500
                ],
                f"决策 #{did} 复盘",
            )
        return {"status": new}


class Settings(BaseModel):
    site: Site
    safety: int = Field(ge=1, le=90)
    acos: float = Field(gt=0, le=100)
    schedule: bool


@app.post("/api/settings")
def settings(request: Request, data: Settings, bg: BackgroundTasks):
    require_site(request, data.site)
    with db(True) as c:
        if c.execute(
            "SELECT 1 FROM runs WHERE site=? AND status='运行中'", (data.site,)
        ).fetchone():
            raise ValueError("分析中，请稍后保存")
        c.execute(
            "UPDATE settings SET safety=?,acos=?,schedule=? WHERE site=?",
            (data.safety, data.acos, int(data.schedule), data.site),
        )
        invalidate(c, data.site)
        audit(
            c,
            data.site,
            "更新站点策略",
            f"安全库存 {data.safety} 天 · ACoS {data.acos}% · 每日巡检 {data.schedule}",
        )
        if c.execute("SELECT 1 FROM products WHERE site=?", (data.site,)).fetchone():
            bg.add_task(execute, create_run(c, data.site, model=False), False)
    return {"ok": True}


class FileData(BaseModel):
    content: str = Field(max_length=6000000)


class ERPImport(FileData):
    revision: int = Field(ge=0)
    confirmation: str = Field("", max_length=64, pattern="^[a-f0-9]*$")


_preview_key = secrets.token_bytes(32)


def import_confirmation(content, revision):
    payload = f"{actor.get()}\n{revision}\n{content}".encode()
    return hmac.digest(_preview_key, payload, "sha256").hex()


@app.post("/api/import/preview")
def preview_csv(data: FileData, request: Request):
    require_site(request, "MY")
    result = preview_erp(data.content)
    with db() as c:
        result["revision"] = c.execute(
            "SELECT revision FROM settings WHERE site='MY'"
        ).fetchone()[0]
    if runtime.production():
        result["confirmation"] = import_confirmation(data.content, result["revision"])
    return result


@app.post("/api/import/erp")
def confirm_erp(data: ERPImport, request: Request, bg: BackgroundTasks):
    require_site(request, "MY")
    if runtime.production() and not hmac.compare_digest(
        data.confirmation, import_confirmation(data.content, data.revision)
    ):
        raise HTTPException(409, "文件、账号或服务已变化，请重新预览")
    return save_csv(data, bg, True)


@app.post("/api/import")
def import_csv(data: FileData, bg: BackgroundTasks):
    if runtime.production():
        raise HTTPException(403, "生产日报须先预览并确认导入")
    return save_csv(data, bg, False)


def save_csv(data, bg, erp):
    with db(True) as c:
        if (
            erp
            and c.execute("SELECT revision FROM settings WHERE site='MY'").fetchone()[0]
            != data.revision
        ):
            raise HTTPException(409, "经营数据或规则已变化，请重新预览")
        result = ingest(c, data.content, erp=erp)
        if result["changed"]:
            bg.add_task(execute, create_run(c, "MY", model=False), False)
    return result


class Ask(BaseModel):
    site: Site
    text: str = Field(min_length=1, max_length=300)
    days: int = Field(30, ge=1, le=90)


@app.post("/api/query")
def query(request: Request, data: Ask):
    require_site(request, data.site)
    with trace(data.site, "智能问数"), span("指标解析与只读 SQL"), db() as c:
        return query_data(c, data.site, data.text, data.days)


@app.post("/api/compose")
def generate(request: Request, data: Task):
    require_site(request, data.site)
    if data.focus not in ["英文 Listing", "评论分析", "客服回复"]:
        raise ValueError("创作类型无效")
    with db() as c:
        p = next(
            (p for p in snapshot(c, data.site)["items"] if p["sku"] == data.sku), None
        )
        docs = rows(c, "SELECT * FROM docs ORDER BY id DESC")
    if p is None:
        raise ValueError("请先选择商品")
    with trace(data.site, data.focus):
        res = compose(p, data.focus, data.goal, docs)
    with db(True) as c:
        c.execute(
            "INSERT INTO drafts(site,sku,kind,body,engine,created,refs) VALUES(?,?,?,?,?,?,?)",
            (
                data.site,
                data.sku,
                data.focus,
                res["body"],
                res["engine"],
                now(),
                " · ".join(res["sources"]),
            ),
        )
        audit(c, data.site, "生成草稿", data.sku + " · " + data.focus)
    return res


dist = ROOT / "web" / "dist"
if os.getenv("SAIL_DEMO_V32") == "1":
    candidate = ROOT / "web" / "demo-dist32"
    if (candidate / "farsail-v32.txt").is_file():
        dist = candidate
if os.getenv("SAIL_DEMO_V3") == "1":
    demo_dist = ROOT / "web" / "demo-dist"
    if (demo_dist / "farsail-v3.txt").is_file():
        dist = demo_dist
if os.getenv("SAIL_DEMO_V31") == "1":
    candidate = ROOT / "web" / "demo-dist31"
    if (candidate / "farsail-v31.txt").is_file():
        dist = candidate
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True), name="web")
