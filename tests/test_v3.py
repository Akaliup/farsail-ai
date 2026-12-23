from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from backend import agents, jobs, main, store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "v3.db")
    monkeypatch.setattr(agents, "URL", "")
    monkeypatch.setattr(main, "READ_ONLY", False)
    with TestClient(main.app) as c:
        yield c


def state(c, site="US"):
    return c.get("/api/state", params={"site": site}).json()


def test_restart_and_cancel(client, monkeypatch):
    with store.db(True) as c:
        rid = agents.create_run(c, "US", model=False)
        token, _ = jobs.claim(c, rid)
        assert jobs.claim(c, rid) is None
        jobs.recover(c)
    agents.execute(rid)
    assert state(client)["runs"][0]["attempts"] == 2
    with store.db(True) as c:
        with pytest.raises(jobs.Superseded):
            jobs.guard(c, rid, token)
        rid = agents.create_run(c, "US", model=False)
        token, _ = jobs.claim(c, rid)
    assert client.post(f"/api/runs/{rid}/cancel").status_code == 200
    agents.execute(rid)
    assert state(client)["runs"][0]["status"] == "已取消"
    assert client.post(f"/api/runs/{rid}/retry").status_code == 200
    assert client.post(f"/api/runs/{rid}/retry").status_code == 409
    events = client.get(f"/api/runs/{rid}/events").json()["events"]
    assert events[-1]["stage"] == "已完成"
    replay = client.get(
        f"/api/runs/{rid}/events?live=true",
        headers={"Last-Event-ID": str(events[-2]["id"])},
    )
    assert replay.text.count("id: ") == 1 and "event: end" in replay.text


def test_resume_checkpoint_and_daily(client, monkeypatch):
    monkeypatch.setattr(
        main, "datetime", SimpleNamespace(now=lambda: datetime(2026, 1, 1, 12))
    )
    original = agents.graph.stream

    def crash(*a, **kw):
        for value in original(*a, **kw):
            yield value
            raise RuntimeError("interrupt")

    with store.db(True) as c:
        c.execute("UPDATE settings SET schedule=1 WHERE site='US'")
    monkeypatch.setattr(agents.graph, "stream", crash)
    main.scheduled()
    s = state(client)
    r = s["runs"][0]
    assert client.get(f"/api/runs/{r['id']}/daily-report").status_code == 404
    assert not s["settings"]["last_day"] and "重试" in r["summary"]
    with store.db(True) as c:
        c.execute("UPDATE analysis_jobs SET due=0 WHERE run_id=?", (r["id"],))
    monkeypatch.setattr(agents.graph, "stream", original)
    main.scheduled()
    main.scheduled()
    s = state(client)
    assert (
        s["settings"]["last_day"] == r["scheduled_day"]
        and s["runs"][0]["id"] == r["id"]
    )
    assert "商品覆盖 8/8" in client.get(f"/api/runs/{r['id']}/daily-report").text
    assert any(
        "复用 1 个" in e["message"]
        for e in client.get(f"/api/runs/{r['id']}/events").json()["events"]
    )


def test_bounded_failure(client, monkeypatch):
    with store.db(True) as c:
        rid = agents.create_run(c, "DE")

    def fail(*a, **kw):
        raise RuntimeError("broken")

    monkeypatch.setattr(agents.graph, "stream", fail)
    for _ in range(4):
        with store.db(True) as c:
            c.execute("UPDATE analysis_jobs SET due=0 WHERE run_id=?", (rid,))
        agents.execute(rid)
    r = state(client, "DE")["runs"][0]
    assert r["status"] == "失败" and r["attempts"] == 3


def test_scoped_memory_gate_and_metadata(client):
    d = next(
        d
        for d in state(client)["decisions"]
        if d["sku"] == "WH-100" and d["agent"] == "库存规划"
    )
    assert any(p["signals"] for p in state(client)["items"])
    m = client.post(
        "/api/memories",
        json=dict(site="US", sku="WH-100", body="供应商暂时停产", rule="暂停补货"),
    ).json()["id"]
    assert not state(client)["decisions"][0]["hold"]
    path = "/api/memories/" + m
    assert client.post(path, json={"op": "确认"}).is_success
    assert client.post(path, json={"op": "确认"}).status_code == 409
    assert not state(client, "GB")["memories"]
    assert (
        client.post(
            f"/api/decisions/{d['id']}", json=dict(op="批准", run_id=d["run_id"])
        ).status_code
        == 409
    )
    response = client.post(
        "/api/copilot/ask",
        json={
            "site": "US",
            "text": "库存低于200件，采购预算2000美元",
            "use_model": False,
        },
    ).json()
    assert (
        response["count"] == response["allocation"]["qty"] == 0
        and "暂停补货" in response["warnings"][0]
    )
    assert client.post(path, json={"op": "撤销"}).is_success
    profile = dict(site="US", sku="WH-100", asin="B012345678", supplier="样品供方")
    assert client.post("/api/product-info", json=profile).is_success
    assert client.post("/api/product-info", json=profile).status_code == 409
    assert (
        next(p for p in state(client)["items"] if p["sku"] == "WH-100")["profile"][
            "supplier"
        ]
        == "样品供方"
    )
    assert client.post(
        f"/api/decisions/{d['id']}", json=dict(op="批准", run_id=d["run_id"])
    ).is_success
    assign = dict(
        owner="运营甲", deadline=str(datetime.now().date()), run_id=d["run_id"]
    )
    assert client.post(f"/api/assign/{d['id']}", json=assign).is_success
    assert client.post(f"/api/assign/{d['id']}", json=assign).status_code == 409
    for op in ("完成", "有效"):
        assert client.post(
            f"/api/decisions/{d['id']}",
            json=dict(op=op, run_id=d["run_id"], note="模拟复核"),
        ).is_success
    assert any(
        m["status"] == "待审核" and "复盘" in m["source"]
        for m in state(client)["memories"]
    )


def test_copilot_scoped_stream(client):
    import json

    a, b = state(client)["items"][:2]
    data = dict(
        site="US",
        sku=a["sku"],
        text="库存低于500件的商品，采购预算为3000美元",
        use_model=False,
    )
    packets = [
        json.loads(line)
        for line in client.post("/api/copilot/stream", json=data).text.splitlines()
    ]
    result = packets[-1]["result"]
    assert len(packets) >= 5 and result["plan"]["sku"] == a["sku"]
    assert all(row["sku"] == a["sku"] for row in result["result"]["rows"])
    follow = dict(data, parent=result["id"], text="预算改为 2000 美元")
    assert client.post("/api/copilot/ask", json=follow).json()["budget"] == 2000
    for bad in [
        dict(follow, sku=b["sku"]),
        dict(data, text=b["sku"] + " 库存"),
        dict(data, sku="MISSING"),
    ]:
        assert client.post("/api/copilot/ask", json=bad).status_code == 422
    assert "error" in json.loads(
        client.post("/api/copilot/stream", json=bad).text.splitlines()[-1]
    )


def test_erp_and_quality(client):
    from backend import services, analytics

    content = (
        ",".join(list(services.ERP_HEADERS)[:18])
        + "\nZ1,背包,Backpack,20,30,10,2,7,33,2025-01-01,1,30,8,2,5,25,4,good"
    )
    data = dict(content=content)
    preview = client.post("/api/import/preview", json=data).json()
    assert preview["count"] == 1 and preview["mapping"]["商品编码"] == "sku"
    assert not state(client, "MY")["items"]
    for bad in [
        content.replace("商品名", "SKU"),
        content.replace("2025-01-01", "2025-02-30"),
        content + "\n" + content.splitlines()[1],
    ]:
        assert (
            client.post("/api/import/preview", json=dict(content=bad)).status_code
            == 422
        )
    assert client.post("/api/import/erp", json=data).status_code == 422
    data["revision"] = preview["revision"]
    assert client.post("/api/import/erp", json=data).json()["changed"] == 1
    assert client.post("/api/import/erp", json=data).status_code == 409
    assert state(client, "MY")["items"][0]["sku"] == "Z1"
    overview = client.get("/api/quality?site=US").json()
    assert len(overview["metrics"]) == len(analytics.METRICS)
    for site in ("US", "MY"):
        results = client.post("/api/quality/evaluate?site=" + site).json()["cases"]
        assert len(results) == 4 and all(r["status"] == "通过" for r in results), (
            results
        )


def test_no_fake_scores_or_document_payload(client):
    results = client.post("/api/quality/evaluate?site=MY").json()["cases"]
    assert [r["status"] for r in results].count("跳过") == 2
    assert client.get("/api/quality?site=MY").json()["p95"] is None
    compact = client.get("/api/state?compact=true").json()["docs"]
    full = client.get("/api/docs").json()
    assert compact and len(compact) == len(full)
    assert all(
        "body" not in d and d["size"] == len(f["body"]) for d, f in zip(compact, full)
    )


def test_product_trend_reconciles(client):
    p = state(client)["items"][0]
    series = client.get(
        "/api/product-series", params=dict(site="US", sku=p["sku"], days=30)
    ).json()
    assert len(series) == p["samples"]
    assert sum(r["profit"] for r in series) == pytest.approx(p["profit"], abs=0.005)
    assert client.get("/api/product-series?site=MY&sku=WH-100").status_code == 404
    assert (
        client.get("/api/product-series?site=US&sku=WH-100&days=91").status_code == 422
    )


def test_scoped_access_and_expiry(client, monkeypatch):
    from backend import security

    data = dict(site="US", body="暂停测试", rule="暂停投放调整")
    uid = client.post("/api/memories", json=data).json()["id"]
    path = "/api/memories/" + uid
    assert client.post(path, json={"op": "确认"}).is_success
    with store.db(True) as c:
        c.execute("UPDATE memories SET expires='2001-01-01' WHERE uid=?", (uid,))
    expired = state(client)
    assert expired["memories"][0]["status"] == "已过期"
    assert not any(d["hold"] for d in expired["decisions"])
    rid = expired["runs"][0]["id"]
    user = {"username": "ops", "role": "operator", "sites": ["GB"], "local": False}
    monkeypatch.setattr(security, "identity", lambda req: user)
    assert client.get(f"/api/runs/{rid}/events").status_code == 403
    assert client.post(f"/api/runs/{rid}/cancel").status_code == 403
    assert client.post("/api/import/preview", json={"content": "x"}).status_code == 403
    assert client.post("/api/memories", json=dict(data, site="*")).status_code == 403
    assert client.post("/api/quality/evaluate?site=GB").status_code == 403
    assert client.get("/api/quality?site=US").status_code == 403
    assert (
        client.post(
            "/api/copilot/stream", json=dict(site="US", text="库存")
        ).status_code
        == 403
    )
    user["role"] = "viewer"
    assert client.post("/api/memories", json=dict(data, site="GB")).status_code == 403
    assert client.get("/api/quality?site=GB").is_success
