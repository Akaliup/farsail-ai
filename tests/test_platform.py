from datetime import date

import pytest
from fastapi.testclient import TestClient

from backend import agents, main, store


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "isolated.db")
    monkeypatch.setattr(agents, "URL", "")
    monkeypatch.setattr(main, "READ_ONLY", False)
    with TestClient(main.app) as app:
        yield app


def state(c, site="US", days=30):
    r = c.get("/api/state", params={"site": site, "days": days})
    assert r.status_code == 200
    return r.json()


def test_overview_matches_readonly_query(client):
    d = state(client)
    assert len(d["series"]) == len(d["previous"]) == 30
    r = client.post("/api/query", json={"site": "US", "text": "全店销售额"}).json()
    assert r["rows"][0]["value"] == pytest.approx(
        sum(x["revenue"] for x in d["series"])
    )
    r = client.post(
        "/api/query", json={"site": "US", "text": "近7天利润最高的3款商品"}
    ).json()
    vals = [x["value"] for x in r["rows"]]
    assert len(vals) == 3 and vals == sorted(vals, reverse=True)
    assert (
        client.post("/api/query", json={"site": "US", "text": "平台表现"}).status_code
        == 422
    )
    assert len(state(client, "DE", 90)["previous"]) == 90
    assert state(client, "MY")["items"] == []


def test_routing_idempotence_and_provenance(client):
    before = state(client)
    assert len(before["runs"][0]["trace"]) == 5
    req = {"site": "US", "focus": "库存规划", "sku": "WH-100"}
    for _ in range(2):
        assert client.post("/api/runs", json=req).status_code == 200
    after = state(client)
    assert len(after["decisions"]) == len(before["decisions"])
    trace = after["runs"][0]["trace"]
    assert len(trace) == 1 and trace[0]["checked"] == 1 and len(trace[0]["hits"]) == 1
    hit = trace[0]["hits"][0]
    assert hit["facts"]["建议件数"] % 10 == 0
    assert "规则分析" in after["runs"][0]["engine"]
    assert client.post("/api/runs", json={"site": "MY"}).status_code == 422
    assert (
        client.post("/api/runs", json={"site": "US", "focus": "未知"}).status_code
        == 422
    )


def test_transactional_approvals_and_feedback(client):
    d = state(client)["decisions"][0]
    path = f"/api/decisions/{d['id']}"

    def op(name, note=""):
        return client.post(path, json={"op": name, "run_id": d["run_id"], "note": note})

    assert op("完成", "提前执行").status_code == 409
    assert op("驳回").status_code == 422
    assert op("批准").json()["status"] == "待执行"
    assert op("批准").status_code == 409
    client.post("/api/runs", json={"site": "US"})
    assert not any(
        x["sku"] == d["sku"] and x["agent"] == d["agent"] and x["status"] == "待审批"
        for x in state(client)["decisions"]
    )
    assert op("完成", "记录实测结果").json()["status"] == "已完成"
    assert op("无效", "样本不充分").status_code == 200
    assert op("有效").status_code == 409
    client.post("/api/runs", json={"site": "US"})
    assert any(r["cases"] == 1 for r in state(client)["runs"][0]["trace"])
    with store.db() as c:
        assert c.execute("select count(*) from ledger").fetchone()[0] == 1


def test_stale_review(client):
    d = state(client)["decisions"][0]
    client.post("/api/runs", json={"site": "US"})
    assert (
        client.post(
            "/api/decisions/" + str(d["id"]), json={"op": "批准", "run_id": d["run_id"]}
        ).status_code
        == 409
    )


HEADER = "sku,name,title,cost,price,stock,inbound,lead,rival,day,orders,revenue,profit,ad,attributed,visits,rating,review"
ROW = f"S-1,测试商品,Test,20,50,7,0,10,38,{date.today()},8,400,60,40,100,90,2,broken"


def test_import_validation_and_scope(client):
    def upload(*parts):
        return client.post("/api/import", json={"content": "\n".join([HEADER, *parts])})

    assert upload(ROW, ROW).status_code == 422
    assert (
        upload(ROW, ROW.replace("S-1", "S-2").replace("20,50", "NaN,50")).status_code
        == 422
    )
    assert state(client, "MY")["items"] == []
    assert upload(ROW).json()["count"] == 1
    assert upload(ROW).status_code == 200
    d = state(client, "MY")
    assert len(d["items"]) == 1 and len(d["items"][0]["reviews"]) == 1
    assert len([x for x in d["decisions"] if x["status"] == "待审批"]) == 4
    assert not d["previous"]
    assert len(state(client)["items"]) == 8


def test_settings_and_threshold(client):
    before = state(client)
    req = {"site": "US", "acos": 95, "safety": 5, "schedule": False}
    assert client.post("/api/settings", json=req).status_code == 200
    assert not any(
        d["agent"] == "广告优化" and d["status"] == "待审批"
        for d in state(client)["decisions"]
    )
    assert state(client, "DE")["settings"]["acos"] == 28
    assert len(state(client)["runs"]) == len(before["runs"]) + 1


def test_knowledge_and_drafts(client):
    doc = {"title": "工厂复检", "body": "遇到拉链故障请安排返工复检"}
    assert client.post("/api/docs", json=doc).status_code == 200
    assert client.post("/api/docs", json=doc).status_code == 422
    results = client.post("/api/search", json={"site": "GB", "text": "返工复检"}).json()
    assert results["docs"][0]["title"] == "工厂复检"
    assert (
        client.delete("/api/docs/" + str(results["docs"][0]["id"])).status_code == 200
    )
    res = client.post(
        "/api/compose", json={"site": "US", "sku": "BP-320", "focus": "评论分析"}
    ).json()
    assert "拉链" in res["body"] and "模板" in res["engine"]
    assert state(client)["drafts"][0]["body"] == res["body"]


def test_readonly_and_origin(client, monkeypatch):
    assert (
        client.post(
            "/api/runs",
            json={"site": "US"},
            headers={"origin": "https://invalid.example"},
        ).status_code
        == 403
    )
    monkeypatch.setattr(main, "READ_ONLY", True)
    assert state(client)["readonly"]
    assert client.post("/api/runs", json={"site": "US"}).status_code == 403
    assert (
        client.post("/api/query", json={"site": "US", "text": "库存"}).status_code
        == 200
    )


def test_no_untrusted_model_numbers(client, monkeypatch):
    monkeypatch.setattr(agents, "infer", lambda *args: "建议下调 99%")
    client.post("/api/runs", json={"site": "US"})
    r = state(client)["runs"][0]
    assert "99%" not in r["summary"]
    assert all(not t["opinion"] for t in r["trace"])


def test_import_rejects_malformed_batches(client):
    for content in [
        HEADER + ",stock\n" + ROW + ",999",
        HEADER
        + "\n"
        + ROW
        + "\n"
        + ROW.replace("S-1", "S-2").replace(str(date.today()), "0001-01-01"),
        HEADER + "\n" + ROW.replace(str(date.today()), "0"),
        HEADER + "\n" + ROW + ",extra",
        HEADER + "\n" + ROW.rsplit(",", 1)[0],
        HEADER + "\n" + ROW.replace("broken", '"broken'),
        HEADER + "\n" + ROW.replace("broken", "abc\x00"),
        "汉" * 2_000_001,
    ]:
        assert client.post("/api/import", json={"content": content}).status_code == 422
    s = state(client, "MY")
    assert not s["items"] and not s["runs"] and s["settings"]["revision"] == 0


def test_import_retry_and_revision(client):
    from datetime import timedelta

    def upload(*rows):
        r = client.post(
            "/api/import", json={"content": "\ufeff" + "\r\n".join((HEADER, *rows))}
        )
        assert r.status_code == 200, r.text
        return r.json()["changed"]

    old = ROW.replace(str(date.today()), str(date.today() - timedelta(days=1))).replace(
        ",7,0,", ",77,0,"
    )
    assert upload(ROW, old) == 2
    before = state(client, "MY")
    assert upload(old, ROW) == 0
    after = state(client, "MY")
    for key in ("settings", "decisions", "runs", "audit"):
        assert before[key] == after[key]
    assert after["items"][0]["stock"] == 7
    assert upload(old, ROW.replace("2,broken", "4,broken")) == 1
    assert state(client, "MY")["items"][0]["reviews"][0]["rating"] == 4
    assert upload(ROW.replace("2,broken", "4,broken").replace(",7,0,", ",17,0,")) == 1
    assert state(client, "MY")["items"][0]["stock"] == 17
    assert upload(old.replace(",400,", ",401,")) == 1
    final = state(client, "MY")
    assert final["items"][0]["revenue"] == 801 and final["items"][0]["stock"] == 17
    assert final["settings"]["revision"] == len(final["runs"]) == 4


def test_ad_attribution_and_competitor_safety(client):
    from datetime import timedelta

    def upload(*lines):
        r = client.post("/api/import", json={"content": "\n".join([HEADER, *lines])})
        assert r.status_code == 200, r.text

    def ask(text):
        r = client.post(
            "/api/copilot/ask", json={"site": "MY", "text": text, "use_model": False}
        )
        assert r.status_code == 200, r.text
        return r.json()

    row = ROW.replace(",7,0,10,", ",120,0,10,").replace(
        "8,400,60,40,100", "10,500,100,75,0"
    )
    idle = (
        row.replace("S-1", "S-2").replace(",75,0,", ",0,0,").replace(",120,", ",300,")
    )
    stale = idle.replace("S-2", "S-3").replace(
        str(date.today()), str(date.today() - timedelta(days=1))
    )
    upload(row, idle, stale)
    s = state(client, "MY")
    ad = [d for d in s["decisions"] if d["agent"] == "广告优化"]
    assert len(ad) == 1 and ad[0]["sku"] == "S-1" and ad[0]["title"] == "广告归因复核"
    assert "预算降幅" not in ad[0]["details"]["facts"]
    assert all(p["acos"] is None for p in s["items"])
    a = ask("广告花费")
    assert a["count"] == 1 and a["reports"][0]["hits"][0]["action"] == ad[0]["action"]
    b = ask("竞品价")
    assert len(b["reports"]) == 1 and len(b["conflicts"]) == 2
    actions = {h["sku"]: h["action"] for h in b["reports"][0]["hits"]}
    assert (
        "暂缓" in actions["S-1"]
        and "小范围" in actions["S-2"]
        and "缺少最新日报" in actions["S-3"]
    )
    assert actions == {
        d["sku"]: d["action"] for d in s["decisions"] if d["agent"] == "竞品分析"
    }
    upload(row.replace(",75,0,", ",75,400,"))
    assert not any(
        d["agent"] == "广告优化" and d["status"] == "待审批"
        for d in state(client, "MY")["decisions"]
    )
