"""PostgreSQL logical backup and isolated restoration of the FarSail schema."""

import argparse
import hashlib
import os
import subprocess
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit


def client_env(variable):
    raw = os.environ.get(variable)
    if not raw:
        raise ValueError(f"请设置 {variable}")
    try:
        url = urlsplit(raw)
        params = parse_qsl(url.query, strict_parsing=True, keep_blank_values=True)
        port = url.port
    except ValueError:
        raise ValueError(f"请检查 {variable} 的 PostgreSQL 地址") from None
    if (
        url.scheme not in ("postgresql", "postgres")
        or not url.hostname
        or not url.username
        or url.fragment
    ):
        raise ValueError(f"请检查 {variable} 的 PostgreSQL 地址")
    name = unquote(url.path[1:])
    if not name or "/" in name or "=" in name:
        raise ValueError("请明确指定数据库名")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "SAIL_"))}
    env.update(
        PGHOST=url.hostname,
        PGPORT=str(port or 5432),
        PGUSER=unquote(url.username),
        PGDATABASE=name,
        PGCONNECT_TIMEOUT="8",
    )
    if url.password:
        env["PGPASSWORD"] = unquote(url.password)
    for key, val in params:
        if key not in ("sslmode", "sslrootcert", "sslcert", "sslkey"):
            raise ValueError("不支持此 PostgreSQL 连接参数")
        env["PG" + key.upper()] = val
    if (
        url.hostname not in ("127.0.0.1", "localhost", "::1")
        and env.get("PGSSLMODE") != "verify-full"
    ):
        raise ValueError("远程生产数据库需配置 sslmode=verify-full")
    return env


def sql(env, statement):
    return subprocess.check_output(
        ["psql", "-XAtw", "-v", "ON_ERROR_STOP=1", "-c", statement], env=env
    ).strip()


def digest(path):
    with (path / "workspace.dump").open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path):
    expected = (path / "sha256").read_text(encoding="ascii").strip()
    if digest(path) != expected:
        raise ValueError("SHA-256 校验失败，请从可信存储重新获取备份")
    subprocess.run(
        ["pg_restore", "--list", path / "workspace.dump"],
        stdout=subprocess.DEVNULL,
        check=True,
    )
    return expected


def backup(path):
    path.mkdir(mode=0o700)
    env = client_env("SAIL_DATABASE_URL")
    if (
        sql(
            env,
            "SELECT to_regclass('farsail.sessions') IS NOT NULL AND to_regclass('farsail.production_workspace') IS NOT NULL",
        )
        != b"t"
    ):
        raise ValueError("需要已初始化的生产工作区")
    subprocess.run(
        [
            "pg_dump",
            "-w",
            "-Fc",
            "--schema=farsail",
            "--exclude-table-data=farsail.sessions",
            "--file",
            path / "workspace.dump",
        ],
        env=env,
        check=True,
    )
    with (path / "sha256").open("x", encoding="ascii") as out:
        out.write(digest(path) + "\n")
    return verify(path)


def restore(path):
    checksum = verify(path)
    env = client_env("SAIL_RESTORE_URL")
    if sql(env, "SELECT to_regnamespace('farsail') IS NOT NULL") != b"f":
        raise ValueError("目标已有 farsail 架构，拒绝覆盖")
    if (
        sql(env, "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname='vector')")
        != b"t"
    ):
        raise ValueError("请先在目标库安装 vector 扩展")
    subprocess.run(
        [
            "pg_restore",
            "-w",
            "--single-transaction",
            "--exit-on-error",
            "--no-owner",
            "--no-privileges",
            "--dbname",
            env["PGDATABASE"],
            path / "workspace.dump",
        ],
        env=env,
        check=True,
    )
    if (
        sql(
            env,
            """SELECT NOT EXISTS(SELECT 1 FROM farsail.sessions)
        AND to_regclass('farsail.production_workspace') IS NOT NULL
        AND EXISTS(SELECT 1 FROM farsail.accounts WHERE enabled=1 AND role='admin')""",
        )
        != b"t"
    ):
        raise ValueError("还原后校验失败，请隔离该库并核实管理员、会话及生产标识")
    return checksum


def main():
    parser = argparse.ArgumentParser(description="远帆生产 PostgreSQL 备份与隔离还原")
    commands = {"backup": backup, "verify": verify, "restore": restore}
    parser.add_argument("action", choices=commands)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        result = commands[args.action](args.directory.resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(args.action, "ok", result)


if __name__ == "__main__":
    main()
