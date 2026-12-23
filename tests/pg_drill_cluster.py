"""Run with wsl.exe -d Ubuntu -- python3 tests/pg_drill_cluster.py start|stop."""

import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INFO = ROOT / "data/pg-drill-ephemeral.json"


def configure():
    tag = hashlib.sha256(str(ROOT).encode()).hexdigest()[:10]
    version = hashlib.sha256(
        (ROOT / "backend/ubuntu-packages.json").read_bytes()
    ).hexdigest()[:10]
    prefix = Path.home() / ".local/share" / ("farsail-" + tag) / version
    if not (prefix / "installed").is_file():
        raise SystemExit("This project has no existing WSL PostgreSQL 18 tools.")
    os.environ["LD_LIBRARY_PATH"] = str(prefix / "usr/lib/x86_64-linux-gnu")
    os.environ["PATH"] = (
        str(prefix / "usr/lib/postgresql/18/bin") + ":" + os.environ["PATH"]
    )


def start():
    INFO.parent.mkdir(exist_ok=True)
    if INFO.exists():
        raise SystemExit("A drill is already registered.")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    directory = Path(tempfile.mkdtemp(prefix="farsail-drill-", dir="/tmp"))
    pg = directory / "pg"
    key = secrets.token_hex(32)
    (directory / "marker").write_text(key)
    subprocess.run(
        [
            "initdb",
            "-D",
            pg,
            "--auth-local=peer",
            "--auth-host=scram-sha-256",
            "--locale=C",
            "--encoding=UTF8",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    subprocess.run(
        [
            "pg_ctl",
            "-D",
            pg,
            "-l",
            directory / "server.log",
            "-w",
            "start",
            "-o",
            f"-h 127.0.0.1 -k {directory} -p {port} -c shared_buffers=32MB",
        ],
        check=True,
    )
    pw = secrets.token_hex(24)
    try:
        cmd = ["psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-h", directory, "-p", str(port)]
        dbs = [
            "farsail_api",
            "farsail_api2",
            "farsail_api3",
            "farsail_source",
            "farsail_drill",
        ]
        sql = f"CREATE ROLE drill LOGIN PASSWORD '{pw}';\n"
        sql += "".join(f"CREATE DATABASE {db} OWNER drill;\n" for db in dbs)
        subprocess.run([*cmd, "-d", "postgres"], input=sql, text=True, check=True)
        for db in dbs:
            subprocess.run(
                [*cmd, "-d", db, "-c", "CREATE EXTENSION vector"], check=True
            )
        with INFO.open("x") as f:
            json.dump(
                {
                    "directory": str(directory),
                    "marker": key,
                    "SAIL_DATABASE_URL": f"postgresql://drill:{pw}@127.0.0.1:{port}/farsail_api",
                },
                f,
            )
    except BaseException:
        subprocess.run(["pg_ctl", "-D", pg, "-w", "stop"], check=True)
        raise
    print("Disposable cluster ready on port", port)


def stop():
    cfg = json.loads(INFO.read_text())
    directory = Path(cfg["directory"]).resolve()
    if (
        directory.parent != Path("/tmp")
        or not directory.name.startswith("farsail-drill-")
        or directory.stat().st_uid != os.getuid()
        or not secrets.compare_digest((directory / "marker").read_text(), cfg["marker"])
        or (directory / "pg").is_symlink()
    ):
        raise SystemExit("Invalid drill marker")
    subprocess.run(["pg_ctl", "-D", directory / "pg", "-w", "stop"], check=True)
    INFO.unlink()
    shutil.rmtree(directory)


if __name__ == "__main__":
    os.umask(0o077)
    configure()
    {"start": start, "stop": stop}[sys.argv[1]]()
