"""Exercise production backup against two disposable databases, never a user DSN."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_remote_ssl_and_no_connection_fallback(monkeypatch):
    from backend.backup import client_env

    name = "SAIL_RESTORE_URL"
    url = "postgresql://restore@db.example.org/drill"
    monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SAIL_DATABASE_URL", url)
    with pytest.raises(ValueError, match=name):
        client_env(name)
    monkeypatch.setenv(name, url)
    with pytest.raises(ValueError, match="verify-full"):
        client_env(name)
    monkeypatch.setenv("PGSERVICE", "other")
    monkeypatch.setenv("PGHOSTADDR", "127.0.0.1")
    monkeypatch.setenv(name, url + "?sslmode=verify-full")
    env = client_env(name)
    assert env["PGSSLMODE"] == "verify-full"
    assert env["PGDATABASE"] == "drill"
    assert not {"PGSERVICE", "PGHOSTADDR", name, "SAIL_DATABASE_URL"}.intersection(env)


def test_reject_incomplete_or_changed_archive(tmp_path):
    from backend.backup import verify

    with pytest.raises(FileNotFoundError):
        verify(tmp_path)
    (tmp_path / "workspace.dump").write_bytes(b"changed")
    (tmp_path / "sha256").write_text("0" * 64)
    with pytest.raises(ValueError, match="SHA-256"):
        verify(tmp_path)


def test_reject_overwrite(tmp_path):
    from backend.backup import backup

    file = tmp_path / "existing"
    file.write_text("keep")
    with pytest.raises(FileExistsError):
        backup(tmp_path)
    assert file.read_text() == "keep"


@pytest.mark.skipif(
    os.getenv("SAIL_TEST_BACKUP") != "1", reason="requires a new WSL drill cluster"
)
def test_pg_drill():
    import psycopg

    cfg = json.loads((ROOT / "data/pg-drill-ephemeral.json").read_text())
    base = urlsplit(cfg["SAIL_DATABASE_URL"])
    if (base.hostname, base.username, base.path, base.query) != (
        "127.0.0.1",
        "drill",
        "/farsail_api",
        "",
    ):
        pytest.fail("Expected a disposable drill cluster")
    source = base._replace(path="/farsail_source").geturl()
    target = base._replace(path="/farsail_drill").geturl()
    for dsn in (source, target):
        with psycopg.connect(dsn) as con:
            if con.execute("SELECT to_regnamespace('farsail')").fetchone()[0]:
                pytest.fail("Both drill databases must be fresh")
    seed = """
import secrets
from backend.provision import provision
from backend import main, storage, store
assert provision("drill_admin", secrets.token_urlsafe(26))
with storage.production_lock():
    main.initialize()
    with store.db(True) as c:
        c.execute("INSERT INTO sessions VALUES('old','drill_admin',2000000000)")
        store.audit(c, "MY", "drill", "recover-me")
        c.execute("INSERT INTO docs(title, body, created) VALUES('guide', 'retained', '2026-12-22')")
"""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PG", "SAIL_", "LANGSMITH_", "LANGCHAIN_"))
    }
    env.update(
        SAIL_ENV="production",
        SAIL_ORIGIN="https://localhost",
        SAIL_DATABASE_URL=source,
        SAIL_OLLAMA="",
    )
    subprocess.run([sys.executable, "-c", seed], cwd=ROOT, env=env, check=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "data") as folder:
        probe = """
import json, os, runpy, subprocess, sys
from pathlib import Path
drill = runpy.run_path('tests/pg_drill_cluster.py')
drill['configure']()
base = json.loads(drill['INFO'].read_text())['SAIL_DATABASE_URL'].rsplit('/',1)[0]
os.environ.update(SAIL_DATABASE_URL=base+'/farsail_source', SAIL_RESTORE_URL=base+'/farsail_drill')
path = Path('data') / sys.argv[1] / 'backup'
cmd = [sys.executable, '-m', 'backend.backup']
subprocess.run([*cmd, 'backup', path], check=True)
subprocess.run([*cmd, 'verify', path], check=True)
subprocess.run([*cmd, 'restore', path], check=True)
duplicate = subprocess.run([*cmd, 'restore', path], stderr=subprocess.PIPE)
assert duplicate.returncode and '已有'.encode() in duplicate.stderr
"""
        subprocess.run(
            ["wsl.exe", "-d", "Ubuntu", "--", "python3", "-", Path(folder).name],
            input=probe.encode(),
            cwd=ROOT,
            check=True,
        )
    with psycopg.connect(source) as src, psycopg.connect(target) as dst:
        sql = "SELECT tablename FROM pg_tables WHERE schemaname='farsail' ORDER BY 1"
        tables = src.execute(sql).fetchall()
        assert tables == dst.execute(sql).fetchall()
        assert ("production_workspace",) in tables
        for (table,) in tables:
            if table == "sessions":
                continue
            query = psycopg.sql.SQL("SELECT * FROM farsail.{}").format(
                psycopg.sql.Identifier(table)
            )
            assert sorted(src.execute(query).fetchall(), key=repr) == sorted(
                dst.execute(query).fetchall(), key=repr
            )
        assert src.execute("SELECT count(*) FROM farsail.sessions").fetchone()[0] == 1
        assert dst.execute("SELECT count(*) FROM farsail.sessions").fetchone()[0] == 0
        assert dst.execute("SELECT body FROM farsail.docs").fetchone()[0] == "retained"
        assert (
            dst.execute(
                "INSERT INTO farsail.docs(title) VALUES('next') RETURNING id"
            ).fetchone()[0]
            == 2
        )
        print(
            f"Restored {len(tables)} tables, compared all non-session rows, verified session isolation, sequence and overwrite refusal."
        )
