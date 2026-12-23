"""Local bootstrap, session authentication and store-scoped role checks."""

import hashlib
import json
import os
import secrets
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .runtime import production
from .store import SITES, audit, db, dump, now, rows

router = APIRouter(prefix="/api/auth", tags=["账号与授权"])
COOKIE = (
    "sail_demo_v31"
    if os.getenv("SAIL_DEMO_V31") == "1"
    else "sail_demo_v3"
    if os.getenv("SAIL_DEMO_V3") == "1"
    else "sail_session"
)
TTL = 8 * 60 * 60
ph = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=2)
attempts = defaultdict(deque)
lock = Lock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(username TEXT PRIMARY KEY,hashed TEXT NOT NULL,role TEXT NOT NULL,
 sites TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,username TEXT NOT NULL REFERENCES accounts(username) ON DELETE CASCADE,expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS session_ttl ON sessions(expires);
"""


def init(c):
    for sql in SCHEMA.split(";"):
        if sql.strip():
            c.execute(sql)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def cookie_name():
    return "__Host-sail_session" if production() else COOKIE


def has_admin(c):
    return bool(
        c.execute(
            "SELECT 1 FROM accounts WHERE enabled=1 AND role='admin' LIMIT 1"
        ).fetchone()
    )


def identity(request):
    with db() as c:
        if (
            not production()
            and not c.execute("SELECT 1 FROM accounts LIMIT 1").fetchone()
        ):
            return {
                "username": "本机主管",
                "role": "admin",
                "sites": list(SITES),
                "local": True,
            }
        token = request.cookies.get(cookie_name(), "")
        user = c.execute(
            """SELECT a.username,a.role,a.sites FROM accounts a JOIN sessions s
            ON a.username=s.username WHERE s.token=? AND s.expires>? AND a.enabled=1""",
            (digest(token), int(time.time())),
        ).fetchone()
        if not user:
            return None
        return {
            "username": user["username"],
            "role": user["role"],
            "sites": json.loads(user["sites"]),
            "local": False,
        }


def require_site(request: Request, site: str):
    if site not in request.state.user["sites"]:
        raise HTTPException(403, "此账号没有该站点的权限")
    return request.state.user


def require_role(request, *roles):
    if request.state.user["role"] not in roles:
        raise HTTPException(403, "当前角色无权执行此操作")


def policy(request):
    path = request.url.path.rstrip("/")
    method = request.method
    if production() and path == "/api/auth/bootstrap":
        raise HTTPException(403, "生产管理员须离线初始化")
    if production() and path == "/api/health" and not request.state.user:
        raise HTTPException(401, "请登录工作区")
    public = path in {
        "/api/health",
        "/api/auth/login",
        "/api/auth/me",
        "/api/auth/logout",
        "/api/auth/bootstrap",
    }
    if not request.state.user:
        if public:
            return
        raise HTTPException(401, "请登录工作区")
    if public:
        return
    if path.startswith("/api/auth/"):
        require_role(request, "admin")
    if "site" in request.query_params:
        require_site(request, request.query_params["site"])
    if method in ("GET", "HEAD", "OPTIONS") or path in ("/api/search", "/api/query"):
        return
    if getattr(request.app.state, "read_only", False):
        raise HTTPException(403, "当前工作区只读")
    if path.startswith(("/api/docs", "/api/knowledge/", "/api/auth/")):
        require_role(request, "admin")
    if path in ("/api/settings", "/api/copilot/evaluate", "/api/quality/evaluate"):
        require_role(request, "admin", "manager")
    if path == "/api/import":
        require_site(request, "MY")
    require_role(request, "admin", "manager", "operator")


class Login(BaseModel):
    username: str = Field(min_length=2, max_length=40, pattern=r"^[\w.-]+$")
    password: str = Field(min_length=10, max_length=128)


class Account(Login):
    role: Literal["admin", "manager", "operator", "viewer"]
    sites: list[Literal["US", "GB", "DE", "MY"]] = Field(min_length=1, max_length=4)


class Update(BaseModel):
    enabled: bool
    role: Literal["admin", "manager", "operator", "viewer"]
    sites: list[Literal["US", "GB", "DE", "MY"]] = Field(min_length=1, max_length=4)
    password: str | None = Field(None, min_length=10, max_length=128)


def issue(c, response, username):
    token = secrets.token_urlsafe(36)
    t = int(time.time())
    c.execute("DELETE FROM sessions WHERE expires<=?", (t,))
    c.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), username, t + TTL))
    response.set_cookie(
        cookie_name(),
        token,
        secure=production(),
        httponly=True,
        samesite="strict",
        max_age=TTL,
        path="/",
    )
    return {"ok": True}


@router.get("/me")
def me(request: Request):
    return {"user": request.state.user}


@router.post("/bootstrap")
def bootstrap(data: Login, response: Response, request: Request):
    if request.app.state.read_only:
        raise HTTPException(403, "当前工作区只读")
    with db(True) as c:
        if c.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
            raise HTTPException(409, "工作区已启用登录")
        c.execute(
            "INSERT INTO accounts(username,hashed,role,sites,created) VALUES(?,?,'admin',?,?)",
            (data.username, ph.hash(data.password), dump(SITES), now()),
        )
        audit(c, "*", "开启账号登录", data.username)
        return issue(c, response, data.username)


@router.post("/login")
def login(data: Login, response: Response, request: Request):
    key = request.client.host if request.client else "local"
    with lock:
        q = attempts[key]
        while q and time.monotonic() - q[0] > 60:
            q.popleft()
        if len(q) >= 10:
            raise HTTPException(429, "登录尝试过多，请一分钟后重试")
        q.append(time.monotonic())
    with db() as c:
        record = c.execute(
            "SELECT hashed FROM accounts WHERE username=? AND enabled=1",
            (data.username,),
        ).fetchone()
    try:
        if not record or not ph.verify(record[0], data.password):
            raise HTTPException(401, "账号或密码不正确")
    except VerificationError:
        raise HTTPException(401, "账号或密码不正确")
    with db(True) as c:
        if not c.execute(
            "SELECT 1 FROM accounts WHERE username=? AND hashed=? AND enabled=1",
            (data.username, record[0]),
        ).fetchone():
            raise HTTPException(401, "账号状态已更新，请重新登录")
        with lock:
            attempts.pop(key, None)
        return issue(c, response, data.username)


@router.post("/logout")
def logout(request: Request, response: Response):
    with db(True) as c:
        c.execute(
            "DELETE FROM sessions WHERE token=?",
            (digest(request.cookies.get(cookie_name(), "")),),
        )
    response.delete_cookie(
        cookie_name(), path="/", secure=production(), httponly=True, samesite="strict"
    )
    return {"ok": True}


@router.get("/users")
def users():
    with db() as c:
        accounts = rows(
            c,
            "SELECT username,role,sites,enabled,created FROM accounts ORDER BY created",
        )
    for a in accounts:
        a["sites"] = json.loads(a["sites"])
    return {"users": accounts}


@router.post("/users")
def create(data: Account, request: Request):
    if request.state.user["local"]:
        raise HTTPException(409, "请先启用登录")
    with db(True) as c:
        if c.execute(
            "SELECT 1 FROM accounts WHERE username=?", (data.username,)
        ).fetchone():
            raise HTTPException(409, "账号已存在")
        c.execute(
            "INSERT INTO accounts(username,hashed,role,sites,created) VALUES(?,?,?,?,?)",
            (
                data.username,
                ph.hash(data.password),
                data.role,
                dump(SITES if data.role == "admin" else sorted(set(data.sites))),
                now(),
            ),
        )
        audit(c, "*", "创建账号", data.username + " · " + data.role)
    return {"ok": True}


@router.put("/users/{name}")
def change(name: str, data: Update, request: Request):
    if name == request.state.user["username"]:
        raise HTTPException(409, "不可通过成员管理修改本人权限")
    with db(True) as c:
        old = c.execute(
            "SELECT hashed FROM accounts WHERE username=?", (name,)
        ).fetchone()
        if not old:
            raise HTTPException(404, "成员不存在")
        c.execute(
            "UPDATE accounts SET enabled=?,role=?,sites=?,hashed=? WHERE username=?",
            (
                int(data.enabled),
                data.role,
                dump(SITES if data.role == "admin" else sorted(set(data.sites))),
                ph.hash(data.password) if data.password else old[0],
                name,
            ),
        )
        c.execute("DELETE FROM sessions WHERE username=?", (name,))
        audit(
            c,
            "*",
            "调整账号授权",
            name + " · " + data.role + (" · 已停用" if not data.enabled else ""),
        )
    return {"ok": True}
