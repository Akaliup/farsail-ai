"""Isolated WSL Ubuntu storage services. Run with python -m backend.local_stack."""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CONFIG = DATA / "stack.json"
PACKAGES = Path(__file__).with_name("ubuntu-packages.json")


def configuration(check=False):
    cfg = json.loads(CONFIG.read_text(encoding="utf8"))
    if check:
        cfg["SAIL_DATABASE_URL"] += "_check"
        cfg["SAIL_REDIS_URL"] = cfg["SAIL_REDIS_URL"].rsplit("/", 1)[0] + "/1"
    return cfg


def fetch(item):
    name, pkg = item
    file = DATA / "ubuntu" / (name + ".deb")
    if file.exists() and hashlib.sha256(file.read_bytes()).hexdigest() == pkg["SHA256"]:
        return
    import requests

    for host in ("mirrors.aliyun.com", "archive.ubuntu.com"):
        try:
            res = requests.get(f"https://{host}/ubuntu/{pkg['Filename']}", timeout=60)
            res.raise_for_status()
            if hashlib.sha256(res.content).hexdigest() == pkg["SHA256"]:
                file.write_bytes(res.content)
                return
        except requests.RequestException:
            pass
    raise RuntimeError(f"Missing or invalid Ubuntu package: {name}")


def ready(cfg):
    import psycopg
    import redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    try:
        with psycopg.connect(cfg["SAIL_DATABASE_URL"], connect_timeout=2) as c:
            c.execute("SELECT 1::int, vector_dims('[1]'::vector)")
        with redis.Redis.from_url(
            cfg["SAIL_REDIS_URL"], socket_timeout=2, retry=Retry(NoBackoff(), 0)
        ) as client:
            return client.ping()
    except (psycopg.Error, redis.RedisError):
        return False


def start():
    if os.name != "nt":
        raise RuntimeError("This launcher requires Windows and WSL Ubuntu 26.04 x86-64")
    DATA.mkdir(exist_ok=True)
    enabled = (DATA / "stack.enabled").is_file()
    if not CONFIG.exists():
        if enabled:
            raise RuntimeError(
                "Missing data/stack.json. Restore the original storage configuration."
            )
        pg, red = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with CONFIG.open("x", encoding="utf8") as out:
            json.dump(
                {
                    "SAIL_DATABASE_URL": f"postgresql://farsail:{pg}@127.0.0.1:55438/farsail",
                    "SAIL_REDIS_URL": f"redis://:{red}@127.0.0.1:56380/0",
                },
                out,
            )
    cfg = configuration()

    def checked():
        if enabled:
            import psycopg

            with psycopg.connect(cfg["SAIL_DATABASE_URL"], connect_timeout=3) as conn:
                if not conn.execute(
                    "SELECT 1 FROM farsail.settings LIMIT 1"
                ).fetchone():
                    raise RuntimeError(
                        "Empty PostgreSQL workspace. Restore the migrated database."
                    )
        return cfg

    if ready(cfg):
        return checked()
    (DATA / "ubuntu").mkdir(exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(fetch, json.loads(PACKAGES.read_text()).items()))
    with (DATA / "stack.log").open("ab") as log:
        proc = subprocess.Popen(
            [
                "wsl.exe",
                "-d",
                "Ubuntu",
                "--",
                "python3",
                "backend/local_stack.py",
                "serve",
            ],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW
            | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    for _ in range(100):
        if ready(cfg):
            return checked()
        if proc.poll() is not None:
            break
        time.sleep(0.5)
    raise RuntimeError("Storage startup failed. See data/stack.log")


def serve():
    """WSL side. Run as the ordinary Linux user, never install system packages."""
    import fcntl
    import platform

    if (
        platform.freedesktop_os_release()["VERSION_ID"] != "26.04"
        or platform.machine() != "x86_64"
    ):
        raise RuntimeError("Ubuntu 26.04 x86-64 is required")
    os.umask(0o077)
    cfg = configuration()
    pg = urllib.parse.urlsplit(cfg["SAIL_DATABASE_URL"])
    red = urllib.parse.urlsplit(cfg["SAIL_REDIS_URL"])
    tag = hashlib.sha256(str(ROOT).encode()).hexdigest()[:10]
    base = Path.home() / ".local/share" / ("farsail-" + tag)
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = (base / "service.lock").open("a")
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
    packages = json.loads(PACKAGES.read_text())
    version = hashlib.sha256(PACKAGES.read_bytes()).hexdigest()[:10]
    prefix = base / version
    if not (prefix / "installed").is_file():
        for name, pkg in packages.items():
            file = DATA / "ubuntu" / (name + ".deb")
            if hashlib.sha256(file.read_bytes()).hexdigest() != pkg["SHA256"]:
                raise RuntimeError(f"Invalid package: {name}")
            subprocess.run(["dpkg-deb", "-x", file, prefix], check=True)
        (prefix / "installed").touch()
    os.environ["LD_LIBRARY_PATH"] = str(prefix / "usr/lib/x86_64-linux-gnu")
    os.environ["PATH"] = (
        f"{prefix}/usr/lib/postgresql/18/bin:{prefix}/usr/bin:" + os.environ["PATH"]
    )
    os.chdir(base)
    print("Storage directory", base, flush=True)
    if not Path("pg/PG_VERSION").exists():
        if (DATA / "stack.enabled").is_file():
            raise RuntimeError(
                "The migrated PostgreSQL directory is missing. Refusing to create an empty cluster."
            )
        subprocess.run(
            [
                "initdb",
                "-D",
                "pg",
                "--auth-local=peer",
                "--auth-host=scram-sha-256",
                "--encoding=UTF8",
                "--locale=C",
                "--no-instructions",
            ],
            check=True,
        )
    if subprocess.run(
        ["pg_ctl", "-D", "pg", "status"], check=False, stdout=subprocess.DEVNULL
    ).returncode:
        subprocess.run(
            [
                "pg_ctl",
                "-D",
                "pg",
                "-l",
                "postgres.log",
                "-w",
                "start",
                "-o",
                f"-p {pg.port} -h 127.0.0.1 -k {base} -c shared_buffers=64MB",
            ],
            check=True,
        )

    def sql(stmt, database="postgres"):
        return subprocess.run(
            [
                "psql",
                "-XAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-p",
                str(pg.port),
                "-h",
                base,
                "-d",
                database,
            ],
            input=stmt,
            text=True,
            stdout=subprocess.PIPE,
            check=True,
        ).stdout.strip()

    if not sql("SELECT 1 FROM pg_roles WHERE rolname='farsail'"):
        if not pg.password or not all(x.isalnum() or x in "_-" for x in pg.password):
            raise RuntimeError("Invalid application credentials")
        sql(f"CREATE ROLE farsail LOGIN PASSWORD '{pg.password}'")
    for dbname in ("farsail", "farsail_check"):
        if not sql(f"SELECT 1 FROM pg_database WHERE datname='{dbname}'"):
            sql(f"CREATE DATABASE {dbname} OWNER farsail")
        sql("CREATE EXTENSION IF NOT EXISTS vector", dbname)
    redis_env = dict(os.environ, REDISCLI_AUTH=red.password)

    def ping():
        return (
            subprocess.run(
                ["redis-cli", "-p", str(red.port), "ping"],
                check=False,
                env=redis_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ).stdout.strip()
            == b"PONG"
        )

    if not ping():
        subprocess.run(
            ["redis-server", "-"],
            check=True,
            text=True,
            input=f"bind 127.0.0.1\nport {red.port}\nrequirepass {red.password}\n"
            'protected-mode yes\nsave ""\nappendonly no\ndaemonize yes\n'
            "pidfile redis.pid\nlogfile redis.log\nmaxmemory 64mb\nmaxmemory-policy allkeys-lru\n",
        )
    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    # Keep a foreground WSL client alive. WSL otherwise suspends detached services.
    while True:
        time.sleep(15)
        if not Path("pg/postmaster.pid").exists() or not ping():
            break


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"] and sys.platform == "linux":
        serve()
    else:
        start()
        print("PostgreSQL + pgvector and Redis are ready on 127.0.0.1")
