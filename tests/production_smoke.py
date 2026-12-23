"""Run the HTTPS workflow only on a fresh loopback PostgreSQL drill database."""

import argparse
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit, urlunsplit

import httpx
import psycopg
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
COMMAND = "帮我分析美国站最近30天的商品数据，找出销量增长超过30%、预计净利率超过20%、竞争较低的3款商品，分析供应链风险，生成选品报告并提交人工审核。"


def certificate(folder):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    pem = folder / "cert.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / "key.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return ssl.create_default_context(cafile=str(pem))


@contextmanager
def server(folder, session, port):
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.production:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
            "--no-proxy-headers",
            "--ssl-certfile",
            str(folder / "cert.pem"),
            "--ssl-keyfile",
            str(folder / "key.pem"),
        ],
        cwd=folder,
        env=dict(os.environ, PYTHONPATH=""),
    )
    try:
        for _ in range(150):
            if proc.poll() is not None:
                raise RuntimeError("API startup failed")
            try:
                if session.get("/readyz").is_success:
                    break
            except httpx.TransportError:
                pass
            time.sleep(0.2)
        else:
            raise TimeoutError("readiness")
        yield
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=15)


def check(response, expected=200):
    if response.status_code != expected:
        raise AssertionError(
            (
                response.request.url.path,
                response.status_code,
                expected,
                response.text[:180],
            )
        )
    return response


def operating_workflow(a, b):
    today = datetime.now().date()
    header = "sku,name,title,cost,price,stock,inbound,lead,rival,day,orders,revenue,profit,ad,attributed,visits"
    data = {
        "content": f"{header}\nS-1,验收商品,Test,20,50,0,0,10,38,{today},8,400,60,40,100,90"
    }
    check(a.post("/api/import", json=data), 403)
    preview = check(a.post("/api/import/preview", json=data)).json()
    data.update(revision=preview["revision"], confirmation=preview["confirmation"])
    check(a.post("/api/import/erp", json=data))
    check(a.post("/api/import/erp", json=data), 409)
    for _ in range(50):
        state = check(a.get("/api/state?site=MY")).json()
        if state["decisions"]:
            break
        time.sleep(0.2)
    d = state["decisions"][0]
    assert d["submitter"] == "owner"
    path = f"/api/decisions/{d['id']}"
    op = {"run_id": d["run_id"], "op": "批准", "note": "隔离验收"}
    check(a.post(path, json=op), 403)
    check(b.post(path, json=op))
    check(
        b.post(
            f"/api/assign/{d['id']}",
            json={"owner": "owner", "deadline": str(today), "run_id": d["run_id"]},
        )
    )
    check(a.post(path, json=dict(op, op="完成")))
    check(a.post(path, json=dict(op, op="有效")), 403)
    check(b.post(path, json=dict(op, op="有效")))
    print(
        "PASS preview confirmation, revision check, assignment, execution and independent review",
        flush=True,
    )


def workflow(folder, origin, port):
    from backend import storage
    from backend.provision import provision
    from backend.sourcing_io import sample

    for directory in ("backend", "ai-workforce"):
        shutil.copytree(
            ROOT / directory,
            folder / directory,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
    subprocess.run(
        [
            "node",
            "node_modules/vite/bin/vite.js",
            "build",
            "--outDir",
            str(folder / "web/dist"),
        ],
        check=True,
        cwd=ROOT / "web",
        stdout=subprocess.DEVNULL,
    )
    admin = {"username": "owner", "password": secrets.token_urlsafe(20)}
    manager = {"username": "reviewer", "password": secrets.token_urlsafe(20)}
    assert provision(**admin)
    assert not provision(admin["username"], secrets.token_urlsafe(20))
    options = {
        "base_url": origin,
        "verify": certificate(folder),
        "trust_env": False,
        "headers": {"Origin": origin},
        "timeout": 45,
    }
    with httpx.Client(**options) as a, httpx.Client(**options) as b:
        with server(folder, a, port):
            try:
                with storage.production_lock():
                    raise AssertionError("second worker admitted")
            except RuntimeError as exc:
                assert "worker" in str(exc)
            check(a.get("/api/state"), 401)
            check(a.get("/api/health"), 401)
            check(a.post("/api/auth/bootstrap", json=admin), 403)
            check(a.post("/api/auth/login", json=admin))
            assert check(a.get("/api/health")).json()["version"] == "3.2"
            for site in ("US", "GB", "DE", "MY"):
                state = check(a.get("/api/state", params={"site": site})).json()
                assert not any(state[k] for k in ("items", "runs", "docs", "decisions"))
            check(
                a.post(
                    "/api/auth/users",
                    json=dict(manager, role="manager", sites=["US", "MY"]),
                )
            )
            check(b.post("/api/auth/login", json=manager))
            check(b.get("/api/state?site=GB"), 403)
            subprocess.run(
                ["node", "production-qa.mjs"],
                cwd=ROOT / "web",
                input=json.dumps(admin),
                text=True,
                check=True,
                env={k: v for k, v in os.environ.items() if k != "SAIL_DATABASE_URL"},
            )
            operating_workflow(a, b)
            print(
                "PASS TLS, single worker, clean workspace, login and site permissions",
                flush=True,
            )
            files = {"file": ("fixture.csv", sample(240), "text/csv")}
            data = {"site": "US", "source": "通用"}
            preview = check(
                a.post("/api/research/parse", data=data, files=files)
            ).json()
            data.update(fingerprint=preview["fingerprint"], policy="{}")
            study = check(a.post("/api/research/run", files=files, data=data)).json()[
                "id"
            ]
            cmd = {"site": "US", "study": study, "text": COMMAND}
            result = check(a.post("/api/selection/run", json=cmd)).json()
            assert result["pending"] == 3 and not result["reused"]
            uid = result["id"]
            snapshot = f"/api/selection/{uid}/snapshot?site=US"
            content = check(a.get(snapshot)).content
            assert content.startswith(b"PK")
            proposals = check(a.get("/api/state")).json()["proposals"]
            assert len(proposals) == 3
            path = f"/api/research/{uid}/decision"
            op = {
                "site": "US",
                "sku": proposals[0]["sku"],
                "note": "隔离演练",
                "op": "批准",
            }
            check(a.post(path, json=op), 403)
            check(b.post(path, json=op))
            print(
                "PASS 240 fixture rows, 3 proposals, Excel snapshot and independent approval",
                flush=True,
            )
        with server(folder, a, port):
            replay = check(a.post("/api/selection/run", json=cmd)).json()
            assert replay["id"] == uid and replay["reused"]
            assert check(a.get(snapshot)).content == content
            assert len(check(a.get("/api/state")).json()["proposals"]) == 3
            check(b.post(path, json=op), 409)
            check(a.post("/api/auth/logout"))
            check(a.get("/api/state"), 401)
            print(
                "PASS process restart, stable snapshot, deduplication, status conflict and logout",
                flush=True,
            )
            with psycopg.connect(storage.PG_URL, autocommit=True) as con:
                owners = con.execute(
                    """SELECT pid FROM pg_locks WHERE locktype='advisory' AND granted
                    AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
                    AND classid=0 AND objid=724866312 AND objsubid=1"""
                ).fetchall()
                assert len(owners) == 1
                assert con.execute(
                    "SELECT pg_terminate_backend(%s,5000)", owners[0]
                ).fetchone()[0]
            with storage.production_lock():
                check(b.get("/livez"))
                check(b.get("/readyz"), 503)
                check(b.post("/api/auth/logout"), 503)
                assert (
                    check(b.get("/api/auth/me")).json()["user"]["username"]
                    == "reviewer"
                )
            print(
                "PASS stale instance rejected writes after PostgreSQL lease loss",
                flush=True,
            )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", default="farsail_api")
    args = parser.parse_args()
    cfg = json.loads((ROOT / "data/pg-drill-ephemeral.json").read_text("utf-8-sig"))
    url = urlsplit(cfg["SAIL_DATABASE_URL"])
    if (
        not re.fullmatch("farsail_api[0-9]*", args.database)
        or (url.hostname, url.username, url.path)
        != ("127.0.0.1", "drill", "/farsail_api")
        or url.query
    ):
        raise RuntimeError("Requires an isolated local drill cluster")
    dsn = urlunsplit(url._replace(path="/" + args.database))
    with psycopg.connect(dsn, connect_timeout=5) as con:
        if con.execute("SELECT to_regnamespace('farsail')").fetchone()[0]:
            raise RuntimeError("Refusing to reuse a nonempty drill workspace")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"https://127.0.0.1:{port}"
    for k in list(os.environ):
        if k.startswith(("SAIL_", "LANGCHAIN_", "LANGSMITH_")):
            del os.environ[k]
    os.environ.update(
        SAIL_ENV="production", SAIL_ORIGIN=origin, SAIL_DATABASE_URL=dsn, SAIL_OLLAMA=""
    )
    with TemporaryDirectory() as tmp:
        workflow(Path(tmp), origin, port)


if __name__ == "__main__":
    main()
