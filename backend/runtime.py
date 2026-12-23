"""Deployment boundaries shared by the API and the provisioning command."""

import os
import re
from urllib.parse import urlsplit


def production():
    return os.getenv("SAIL_ENV", "local").strip().lower() == "production"


def origin():
    return os.getenv("SAIL_ORIGIN", "").strip().lower()


def report_max_age():
    value = os.getenv("SAIL_REPORT_MAX_AGE_DAYS", "3")
    if not re.fullmatch(r"[0-9]{1,3}", value) or int(value) > 365:
        raise RuntimeError("SAIL_REPORT_MAX_AGE_DAYS 必须为 0 至 365 的整数")
    return int(value)


def validate():
    from . import model_gateway, storage

    if not production():
        if os.getenv("SAIL_ENV", "local").strip().lower() != "local" or origin():
            raise RuntimeError(
                "SAIL_ENV 必须明确使用 local 或 production，SAIL_ORIGIN 仅用于生产"
            )
        model_gateway.validate(production=False)
        return
    if any(
        os.getenv(k) == "1" for k in ("SAIL_DEMO_V3", "SAIL_DEMO_V31", "SAIL_DEMO_V32")
    ):
        raise RuntimeError("生产环境禁止演示模式")
    report_max_age()
    if not storage.PG_URL.startswith(("postgresql://", "postgres://")):
        raise RuntimeError("生产环境必须设置 PostgreSQL SAIL_DATABASE_URL")
    from psycopg import ProgrammingError
    from psycopg.conninfo import conninfo_to_dict

    try:
        params = conninfo_to_dict(storage.PG_URL)
    except ProgrammingError:
        raise RuntimeError("SAIL_DATABASE_URL 格式无效") from None
    if not params.get("dbname") or not params.get("host") or params.get("service"):
        raise RuntimeError("请在数据库地址明确指定主机和库名")
    local = params["host"] in {"127.0.0.1", "localhost", "::1"}
    if (
        not local
        or params.get("hostaddr")
        or os.getenv("PGHOSTADDR")
        or os.getenv("PGSERVICE")
    ) and params.get("sslmode") != "verify-full":
        raise RuntimeError("远程生产数据库需配置 sslmode=verify-full")
    if not re.fullmatch(r"https://[a-z0-9][a-z0-9.-]*(?::[1-9][0-9]{0,4})?", origin()):
        raise RuntimeError("SAIL_ORIGIN 必须为单一 HTTPS 来源，不含路径")
    try:
        port = urlsplit(origin()).port
    except ValueError:
        raise RuntimeError("SAIL_ORIGIN 端口无效") from None
    if port == 443:
        raise RuntimeError("SAIL_ORIGIN 请省略默认端口 443")
    model_gateway.validate(production=True)
