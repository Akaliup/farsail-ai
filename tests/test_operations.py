"""Exercise permissions and safety invariants in a disposable workspace."""

import secrets

import pytest
from fastapi.testclient import TestClient

from backend import agents, forecast, main, observability, store


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "isolated.db")
    monkeypatch.setattr(agents, "URL", "")
    monkeypatch.setattr(main, "READ_ONLY", False)
    with TestClient(main.app) as c:
        yield c


def test_account_permissions_and_revocation(client):
    c = client
    admin = {"username": "manager1", "password": secrets.token_urlsafe(24)}
    assert c.post("/api/auth/bootstrap", json=admin).is_success
    assert c.post("/api/auth/bootstrap", json=admin).status_code == 409
    users = {}
    for role in ["operator", "viewer", "manager"]:
        user = {"username": role, "password": secrets.token_urlsafe(24)}
        assert c.post(
            "/api/auth/users", json={**user, "role": role, "sites": ["DE"]}
        ).is_success
        users[role] = user
    de = c.get("/api/state?site=DE").json()["decisions"][0]
    us = c.get("/api/state?site=US").json()["decisions"][0]

    def op(d, action="批准"):
        return c.post(
            "/api/decisions/" + str(d["id"]),
            json={"run_id": d["run_id"], "op": action, "note": "记录"},
        )

    c.post("/api/auth/logout")
    assert c.get("/api/state?site=DE").status_code == 401
    for role, cred in users.items():
        assert c.post("/api/auth/login", json=cred).is_success
        for path in (
            "state",
            "state?site=US",
            "forecast?site=US",
            "traces?site=US",
            "copilot/history?site=US",
            "auth/users",
        ):
            assert c.get("/api/" + path).status_code == 403
        for path in ["runs", "compose", "query", "search", "copilot/ask"]:
            assert (
                c.post(
                    "/api/" + path,
                    json={"site": "US", "text": "库存"}
                    if path not in ("runs", "compose")
                    else {"site": "US"},
                ).status_code
                == 403
            )
        assert c.post("/api/docs", json={"title": "t", "body": "d"}).status_code == 403
        assert c.post("/api/import", json={"content": "a"}).status_code == 403
        assert op(us).status_code == 403
        assert c.post(
            "/api/query", json={"site": "DE", "text": "库存低于100件的商品"}
        ).is_success
        assert c.get("/api/state?site=DE").json()["readonly"] == (role == "viewer")
        assert op(de).status_code == (200 if role == "manager" else 403)
        assert c.post(
            "/api/runs", json={"site": "DE", "focus": "评论洞察"}
        ).status_code == (403 if role == "viewer" else 200)
        if role == "operator":
            operator_token = c.cookies.get("sail_session")
        c.post("/api/auth/logout")
    c.post("/api/auth/login", json=users["operator"])
    assert op(de, "完成").is_success
    assert op(de, "无效").status_code == 403
    operator_token = c.cookies.get("sail_session")
    c.post("/api/auth/login", json=admin)
    assert c.put(
        "/api/auth/users/operator",
        json={"enabled": False, "role": "viewer", "sites": ["GB"]},
    ).is_success
    c.cookies.clear()
    c.cookies.set("sail_session", operator_token)
    assert c.get("/api/state?site=DE").status_code == 401


def test_forecast_no_leakage_and_sparse_history(client):
    series = [8, 9, 12, 13, 14, 3, 4] * 15
    y = forecast.evaluate_series(series)
    assert y["windows"] == 8 and y["selected"] == "weekly"
    extreme = forecast.evaluate_series(series[:-7] + [120] * 7)
    assert extreme["selected"] == y["selected"] and extreme["folds"] == y["folds"]
    assert all(v["test"]["mae"] > 80 for v in extreme["models"])
    assert forecast.evaluate_series(series[:41])["windows"] == 0
    assert forecast.evaluate_series(series[:42])["windows"] == 2
    r = client.get(
        "/api/forecast?site=US&sku=WH-100&budget=1250.01&shock=20&delay=3"
    ).json()
    assert len(r["forecast"]) == 28 and r["totals"]["spend"] <= 1250.01
    assert all(p["qty"] % 10 == 0 and 0 <= p["qty"] <= p["need"] for p in r["plan"])
    assert (
        r["folds"][-1]["end"]
        < r["holdout"][0]["day"]
        <= r["end"]
        < r["forecast"][0]["day"]
    )
    assert client.get("/api/forecast?site=US&budget=-1").status_code == 422
    assert client.get("/api/forecast?site=MY").status_code == 422


def test_allocation_optimum_and_exclusions(client):
    items = [
        {"cost": k, "need": 20, "gap": 20, "urgent": u, "unit_profit": 1}
        for k, u in [(6, 10), (10, 20), (4, 0)]
    ]
    result = forecast._allocate(items, 16000, "risk")
    assert result["method"] == "exact" and result["spend"] <= 160

    def score(n, u):
        return n + min(n, u)

    best = max(
        sum(score(q, r["urgent"]) for q, r in zip((a, b, c), items))
        for a in (0, 10, 20)
        for b in (0, 10, 20)
        for c in (0, 10, 20)
        if 6 * a + 10 * b + 4 * c <= 160
    )
    assert best == sum(score(p["qty"], p["urgent"]) for p in items)
    with store.db(True) as db:
        db.execute(
            "DELETE FROM daily WHERE site='US' AND sku='WH-100' AND day=(SELECT max(day) FROM daily WHERE site='US')"
        )
        assert forecast.build_forecast(db, "US")["excluded"] == ["WH-100"]


def test_traces_costs_and_memory(client, monkeypatch):
    monkeypatch.setenv("SAIL_INPUT_USD_M", "1.5")
    monkeypatch.setenv("SAIL_OUTPUT_USD_M", "2")
    with (
        observability.trace("GB", "测试模型计量"),
        observability.span("规划"),
        observability.span("推理", model="unit-test") as e,
    ):
        e.update(input_tokens=100, output_tokens=20)
    items = client.get("/api/traces?site=GB").json()["items"]
    t = next(x for x in items if x["name"] == "测试模型计量")
    assert t["cost"] == pytest.approx(0.00019) and t["input_tokens"] == 100
    assert t["events"][1]["parent"] == t["events"][0]["id"]
    assert all(
        x["name"] != "测试模型计量"
        for x in client.get("/api/traces?site=US").json()["items"]
    )
    agent = "广告优化"
    cases = [
        {
            "id": i,
            "agent": agent,
            "sku": sku,
            "note": note,
            "action": "复查",
            "updated": str(i),
            "feedback": "有效",
        }
        for i, (sku, note) in enumerate(
            [("A", "推广成本"), ("B", "推广成本"), ("A", "转化率")]
        )
    ]
    assert [
        r["id"] for r in agents.recall(cases, agent, [{"sku": "A"}], "推广成本")
    ] == [0, 2]


def test_rerun_replenishment_consistency(client):
    d = client.get("/api/state?site=US").json()
    r = client.get("/api/forecast?site=US").json()
    plan = {p["sku"]: p["need"] for p in r["plan"]}
    assert {x["sku"]: x["forecast"]["need"] for x in d["items"]} == plan
    assert {
        x["sku"]: x["details"]["facts"]["建议件数"]
        for x in d["decisions"]
        if x["agent"] == "库存规划"
    } == {k: q for k, q in plan.items() if q}


def test_langfuse_export_is_opt_in_and_redacted(client, monkeypatch):
    events = []

    class Recorder:
        def start_observation(self, **kwargs):
            events.append(kwargs)
            return self

        def update(self, **kwargs):
            events.append(kwargs)

        def end(self):
            events.append("end")

    monkeypatch.setattr(observability, "client", Recorder)
    assert not observability.enabled()
    monkeypatch.setattr(observability, "enabled", lambda: True)
    with (
        observability.trace("US", "展现耗时"),
        observability.span("生成", model="local") as usage,
    ):
        usage.update(input_tokens=5, output_tokens=10)
    assert events[0]["metadata"]["site"] == "US"
    assert events[2]["usage_details"] == {"input": 5, "output": 10}
    assert events.count("end") == 2
    assert not any(
        "input" in ev or "output" in ev for ev in events if isinstance(ev, dict)
    )


def test_profit_decomposition_and_compound_filters(client):
    with store.db(True) as c:
        # Keep the first period and lift advertising in the second, so exactly one SKU qualifies.
        c.execute("""UPDATE daily SET profit=profit-500, ad=ad+500
            WHERE site='US' AND sku='WH-100' AND day IN (SELECT day FROM daily
            WHERE site='US' AND sku='WH-100' ORDER BY day DESC LIMIT 30)""")
    data = client.post(
        "/api/copilot/ask",
        json={
            "site": "US",
            "use_model": False,
            "text": "近30天销售额增长超过20%但净利润下降的商品，分析原因，采购预算为5000美元",
        },
    ).json()
    assert [r["sku"] for r in data["result"]["rows"]] == ["WH-100"]
    assert "广告费变化" in data["result"]["explanation"]
    assert data["allocation"]["spend"] <= 5000
    assert {r["agent"] for r in data["reports"]} == {"库存规划", "竞品分析", "广告优化"}


def test_batched_snapshot_and_reused_forecasts(client, monkeypatch):
    calls = []
    original = forecast._series

    def counted(product, *args):
        calls.append(product["sku"])
        return original(product, *args)

    monkeypatch.setattr(forecast, "_series", counted)
    with store.db() as db:
        sql = []
        db.set_trace_callback(sql.append)
        all_data = store.snapshot(db, "US", 30)
        assert len(sql) <= 7 and len(calls) == len(set(calls)) == 8
        sql.clear()
        calls.clear()
        selection, demand = store.operating_data(db, "US", 30, skus={"WH-100"})
        assert len(sql) <= 7 and calls == ["WH-100"]
        assert selection["items"] == [
            p for p in all_data["items"] if p["sku"] == "WH-100"
        ]
        assert len(demand) == 1
        calls.clear()
        plan = forecast.build_forecast(db, "US")
        assert len(calls) == len(set(calls)) == 8
        assert plan == forecast.build_forecast(db, "US", sku=plan["sku"])
        assert store.operating_data(db, "US", 30, skus=set())[0]["items"] == []
    for question, expected in [
        ("库存低于200件，采购预算5000美元", ["WH-100"]),
        ("广告花费", []),
    ]:
        calls.clear()
        response = client.post(
            "/api/copilot/ask",
            json={"site": "US", "text": question, "use_model": False},
        )
        assert response.is_success, response.text
        assert calls == expected
