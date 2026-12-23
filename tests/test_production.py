import secrets
from contextlib import nullcontext
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from backend import main, runtime, security, storage, store

ORIGIN = "https://ops.example.org"


def test_production_entry_has_no_local_fallback(monkeypatch):
    from backend.production import create_app

    monkeypatch.delenv("SAIL_ENV", raising=False)
    with pytest.raises(RuntimeError, match="SAIL_ENV"):
        create_app()


@pytest.fixture
def production(tmp_path, monkeypatch):
    monkeypatch.setenv("SAIL_ENV", "production")
    monkeypatch.setenv("SAIL_ORIGIN", ORIGIN)
    monkeypatch.setattr(store, "DB", tmp_path / "workspace.db")


@pytest.mark.parametrize(
    "mode,url,origin,demo",
    [
        ("prod", "", ORIGIN, ""),
        ("production", "", ORIGIN, ""),
        ("production", "postgresql://localhost/test", "http://example.org", ""),
        ("production", "postgresql://localhost/test", "https://*.example.org", ""),
        ("production", "postgresql://localhost/test", ORIGIN + "/path", ""),
        ("production", "postgresql://localhost/test", ORIGIN, "1"),
        ("production", "postgresql://database.example.org/test", ORIGIN, ""),
        ("production", "postgresql://localhost/test?hostaddr=192.0.2.1", ORIGIN, ""),
    ],
)
def test_bad_configuration_before_db(production, monkeypatch, mode, url, origin, demo):
    monkeypatch.setenv("SAIL_ENV", mode)
    monkeypatch.setenv("SAIL_ORIGIN", origin)
    monkeypatch.setenv("SAIL_DEMO_V32", demo)
    monkeypatch.setattr(storage, "PG_URL", url)
    monkeypatch.setattr(
        storage, "production_lock", lambda: pytest.fail("opened connection")
    )
    monkeypatch.setattr(storage, "prepare_pg", lambda: pytest.fail("touched database"))
    with pytest.raises(RuntimeError), TestClient(main.app):
        pass


def test_remote_database_requires_verified_tls(production, monkeypatch):
    monkeypatch.setattr(
        storage, "PG_URL", "postgresql://database.example.org/test?sslmode=verify-full"
    )
    runtime.validate()
    monkeypatch.setenv("SAIL_REPORT_MAX_AGE_DAYS", "-1")
    with pytest.raises(RuntimeError, match="SAIL_REPORT_MAX_AGE_DAYS"):
        runtime.validate()


def test_production_has_no_local_admin_or_seed(production):
    from types import SimpleNamespace

    store.init()
    with store.db(True) as c:
        security.init(c)
        for table in ("products", "daily", "docs", "runs"):
            assert not c.execute(f"SELECT 1 FROM {table}").fetchone()
    assert security.identity(SimpleNamespace(cookies={})) is None


def test_cannot_mix_local_and_production(production, monkeypatch):
    monkeypatch.setenv("SAIL_ENV", "local")
    store.init()
    monkeypatch.setenv("SAIL_ENV", "production")
    with pytest.raises(RuntimeError):
        store.init()


def test_operating_import_and_freshness(production, monkeypatch):
    from backend.provision import provision

    monkeypatch.setattr(runtime, "validate", lambda: None)
    monkeypatch.setattr(storage, "production_lock", nullcontext)
    admin = {"username": "owner", "password": secrets.token_urlsafe(20)}
    peer = {"username": "reviewer", "password": secrets.token_urlsafe(20)}
    provision(**admin)
    with TestClient(main.app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as c:
        assert c.post("/api/auth/login", json=admin).is_success
        assert c.post(
            "/api/auth/users", json=dict(peer, role="manager", sites=["MY"])
        ).is_success
        header = "sku,name,title,cost,price,stock,inbound,lead,rival,day,orders,revenue,profit,ad,attributed,visits"

        def report(offset):
            day = date.today() + timedelta(days=offset)
            return {
                "content": f"{header}\nS-1,测试商品,Test,20,50,0,0,10,38,{day},8,400,60,40,100,90"
            }

        assert c.post("/api/import/preview", json=report(1)).status_code == 422
        assert c.post("/api/import", json=report(0)).status_code == 403
        p = c.post("/api/import/preview", json=report(-10)).json()
        proof = {"revision": p["revision"], "confirmation": p["confirmation"]}
        assert (
            c.post("/api/import/erp", json=dict(report(0), **proof)).status_code == 409
        )
        assert c.post("/api/auth/login", json=peer).is_success
        assert (
            c.post("/api/import/erp", json=dict(report(-10), **proof)).status_code
            == 409
        )
        assert c.post("/api/auth/login", json=admin).is_success
        assert (
            c.post("/api/import/erp", json=dict(report(-10), **proof)).json()["changed"]
            == 1
        )
        assert (
            c.post("/api/import/erp", json=dict(report(-10), **proof)).status_code
            == 409
        )
        assert c.post("/api/auth/login", json=peer).is_success
        state = c.get("/api/state?site=MY").json()
        d = state["decisions"][0]
        response = c.post(
            f"/api/decisions/{d['id']}", json={"run_id": d["run_id"], "op": "批准"}
        )
        assert response.status_code == 409 and "日报" in response.text


def test_login_validation_never_echoes_password(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "local.db")
    with TestClient(main.app) as client:
        r = client.post(
            "/api/auth/login", json={"username": "alice", "password": "sensitive"}
        )
        assert r.status_code == 422 and "sensitive" not in r.text


def test_probes_and_authority(production, monkeypatch):
    from backend.provision import provision

    monkeypatch.setattr(runtime, "validate", lambda: None)
    monkeypatch.setattr(storage, "production_lock", nullcontext)
    with (
        pytest.raises(RuntimeError, match="provision"),
        TestClient(main.app, base_url=ORIGIN),
    ):
        pass
    password = secrets.token_urlsafe(20)
    assert provision("alice", password)
    assert not provision("alice", secrets.token_urlsafe(20))
    with TestClient(main.app, base_url=ORIGIN) as client:
        assert client.get("/readyz").status_code == 200
        assert client.get("/api/state").status_code == 401
        assert client.get("/api/auth/me").json() == {"user": None}
        assert client.get("/openapi.json").status_code == 404
        assert (
            client.get("/livez", headers={"Host": "other.example.org"}).status_code
            == 400
        )
        assert client.get("http://ops.example.org/livez").status_code == 400
        login = {"username": "alice", "password": password}
        for origin in ("", "http://ops.example.org", "https://elsewhere.org"):
            r = client.post("/api/auth/login", json=login, headers={"Origin": origin})
            assert r.status_code == 403 and r.headers["cache-control"] == "no-store"
        client.headers["Origin"] = ORIGIN
        assert client.post("/api/auth/bootstrap", json=login).status_code == 403
        r = client.post("/api/auth/login", json=login)
        assert r.status_code == 200
        cookie = r.headers["set-cookie"].lower()
        assert all(
            s in cookie for s in ("__host-", "secure", "httponly", "samesite=strict")
        )
        assert client.get("/api/state").json()["items"] == []
        assert client.post("/api/auth/logout").status_code == 200
        assert client.get("/api/state").status_code == 401
        with store.db(True) as c:
            c.execute("UPDATE accounts SET enabled=0")
        assert client.get("/readyz").status_code == 503

        def unavailable():
            raise RuntimeError("sensitive error")

        monkeypatch.setattr(main, "db", unavailable)
        assert client.get("/livez").status_code == 200
        r = client.get("/readyz")
        assert r.status_code == 503 and "sensitive" not in r.text
