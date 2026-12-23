import pytest
from fastapi.testclient import TestClient

from backend import agents, analytics, main, store


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "copilot.db")
    monkeypatch.setattr(agents, "URL", "")
    with TestClient(main.app) as app:
        yield app


def ask(c, text, **args):
    r = c.post(
        "/api/copilot/ask",
        json={"site": "US", "text": text, "use_model": False, **args},
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_threshold_and_comparison(client):
    def q(text):
        return client.post("/api/query", json={"site": "US", "text": text})

    assert q("库存低于100件的商品").json()["rows"] == []
    assert [i["sku"] for i in q("库存低于200件的商品").json()["rows"]] == ["WH-100"]
    assert q("全店销售额环比").json()["rows"][0]["revenue_previous"] > 0
    assert q("库存低于100或利润超过10").status_code == 422
    assert q("库存低于X件").status_code == 422
    assert q("库存; drop table daily").status_code == 422
    assert q("近7天广告花费持续上升").status_code == 200
    assert q("转化率大于10%且ACoS低于28%").status_code == 200


def test_constrained_planner(client, monkeypatch):
    monkeypatch.setattr(
        agents, "infer", lambda *a: '{"days":30,"metrics":["stock"],"filters":[]}'
    )
    a = ask(client, "库存低于100件的商品", use_model=True)
    assert a["engine"] == "规则回退" and not a["result"]["rows"]
    with pytest.raises(ValueError):
        analytics.check_sql("SELECT * FROM sessions p WHERE p.site=? LIMIT 1", ["US"])
    with pytest.raises(ValueError):
        analytics.check_sql("DELETE FROM products WHERE site=?", ["US"])


def test_followup_and_approval(client):
    a = ask(client, "近30天销售额增长超过20%的商品，5万元预算内给出优化方案")
    b = ask(client, "如果预算降低到3千元呢？", parent=a["id"])
    assert b["allocation"]["spend"] <= 3000 < a["allocation"]["spend"] <= 50000
    assert b["plan"] == a["plan"] and b["count"] > 0
    assert {x["sku"] for x in b["evidence"]} == {x["sku"] for x in b["result"]["rows"]}
    assert ask(client, "最近7天呢", parent=b["id"])["plan"]["days"] == 7
    target = "/api/copilot/submit"
    req = {"site": "US", "id": b["id"]}
    assert client.post(target, json={**req, "site": "GB"}).status_code == 404
    assert client.post(target, json={**req, "action": "直接批准"}).status_code == 422
    r = client.post(target, json=req)
    assert r.status_code == 200, r.text
    assert client.post(target, json=req).json()["duplicate"]
    with store.db() as c:
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0
        assert (
            c.execute(
                "SELECT count(*) FROM decisions WHERE run_id=? AND status='待审批'",
                (r.json()["run"],),
            ).fetchone()[0]
            == b["count"]
        )


def test_revision_and_empty(client):
    a = ask(
        client,
        "最近30天哪些商品销售额增长超过20%，但净利润下降？帮我分析原因，并在5万元预算内给出优化方案。",
    )
    assert a["plan"]["filters"] == [
        ["revenue_growth", ">", 20],
        ["profit_growth", "<", 0],
    ]
    assert not a["count"] and not a["evidence"]
    b = ask(client, "库存低于200件，采购预算为5000美元")
    assert b["count"] and len(b["reports"]) == 1
    with store.db(True) as c:
        c.execute("UPDATE settings SET revision=revision+1 WHERE site='US'")
    assert (
        client.post(
            "/api/copilot/submit", json={"site": "US", "id": b["id"]}
        ).status_code
        == 409
    )


def test_overlapping_proposals_keep_budget_and_history(client):
    def submit(a):
        return client.post("/api/copilot/submit", json={"site": "US", "id": a["id"]})

    def state():
        return client.get("/api/state?site=US").json()

    def target(s):
        return next(
            d
            for d in s["decisions"]
            if d["sku"] == "WH-100"
            and d["agent"] == "库存规划"
            and d["status"] == "待审批"
        )

    old = ask(client, "销售额排名前8，采购预算5000美元")
    new = ask(client, "库存低于200件，采购预算2000美元")
    assert old["count"] > new["count"] == 1
    original = target(state())
    r = submit(new)
    assert r.status_code == 200
    current = state()
    active = target(current)
    assert active["run_id"] == r.json()["run"]
    assert active["details"]["turn"] == new["id"]
    assert active["details"]["facts"]["建议件数"] * 23 <= 2000
    assert any(
        d["id"] == original["id"] and d["status"] == "已失效"
        for d in current["decisions"]
    )
    assert submit(old).status_code == 409
    assert submit(new).json() == {"run": active["run_id"], "duplicate": True}
    after = state()
    assert (
        after["runs"] == current["runs"] and after["decisions"] == current["decisions"]
    )
    assert (
        client.post("/api/runs", json={"site": "US", "focus": "库存规划"}).status_code
        == 200
    )
    again = state()
    assert again["runs"][0]["status"] == "已完成"
    assert "已保留 1 项" in again["runs"][0]["summary"]
    assert target(again) == active
    replacement = ask(client, "库存低于200件，采购预算3000美元")
    assert submit(replacement).status_code == 200
    assert target(state())["details"]["turn"] == replacement["id"]
    with store.db() as db:
        assert not db.execute("SELECT 1 FROM ledger").fetchone()


def test_proposal_versions_scoped_and_legacy_fails_closed(client):
    a = ask(client, "库存低于200件，采购预算2000美元")
    b = ask(client, "库存低于200件，采购预算2000美元")
    with store.db(True) as db:
        import json

        b.pop("decision_versions")
        db.execute(
            "UPDATE copilot_turns SET answer=? WHERE id=?", (json.dumps(b), b["id"])
        )

    def submit(turn):
        return client.post("/api/copilot/submit", json={"site": "US", "id": turn["id"]})

    assert submit(b).status_code == 409
    for site, sku in [("GB", "WH-100"), ("US", "BT-024")]:
        assert (
            client.post("/api/runs", json={"site": site, "sku": sku}).status_code == 200
        )
    assert submit(a).status_code == 200


@pytest.mark.parametrize(
    "q,expected",
    [
        ("库存不大于104件", ("stock", "<=", 104)),
        ("库存不满200", ("stock", "<", 200)),
        ("库存不到200件", ("stock", "<", 200)),
        ("库存100以下", ("stock", "<=", 100)),
        ("库存 1,000 件以上", ("stock", ">=", 1000)),
        ("广告花费低于1,000.50美元", ("ad", "<", 1000.5)),
        ("ACoS 28%以内", ("acos", "<=", 28)),
        ("销售额增长20%以上", ("revenue_growth", ">=", 20)),
        ("交期 12 天以下", ("lead", "<=", 12)),
    ],
)
def test_natural_thresholds(q, expected):
    analytics.validate_text(q, "US")
    assert analytics.parse(q, 30).filters == [expected]


def test_explicit_sort_and_reject_ambiguous_numbers(client, monkeypatch):
    def query(q):
        return client.post("/api/query", json={"site": "US", "text": q})

    r = query("销售额和利润按利润排名前3").json()
    assert r["metric"] == "利润" and r["columns"][1]["label"] == "销售额"
    assert [v["sku"] for v in r["rows"]] == [
        v["sku"] for v in query("利润最高的3款商品").json()["rows"]
    ]
    assert query("库存不大于104件").json()["rows"][0]["value"] == 104
    assert query("库存100以下").json()["rows"] == []
    for q in [
        "库存100",
        "库存不等于104",
        "库存低于1,00件",
        "库存大于100以下",
        "库存低于100到200",
        "销售额增长100元",
        "广告花费超过100美元且持续上升",
        "库存低于100或库存200以上",
        "销售额和利润按利润增幅排名前3",
    ]:
        assert query(q).status_code == 422, q
    monkeypatch.setattr(
        agents, "infer", lambda *args: pytest.fail("invalid query reached model")
    )
    assert (
        client.post(
            "/api/copilot/ask",
            json={"site": "US", "text": "库存100左右", "use_model": True},
        ).status_code
        == 422
    )
    assert ask(client, "库存低于1,000件，预算2,000美元")["budget"] == 2000
