"""Production approval workflows over authenticated HTTP and disposable SQLite."""

import secrets
from datetime import date

import pytest
from fastapi.testclient import TestClient

from backend import agents, main, storage, store
from backend.sourcing_io import sample


@pytest.fixture
def team(tmp_path, monkeypatch):
    # Provision an isolated local sample, then exercise the production policy.
    monkeypatch.delenv("SAIL_ENV", raising=False)
    monkeypatch.delenv("SAIL_ORIGIN", raising=False)
    monkeypatch.setattr(store, "DB", tmp_path / "approvals.db")
    monkeypatch.setattr(store, "PG_URL", "")
    monkeypatch.setattr(storage, "PG_URL", "")
    monkeypatch.setattr(storage, "REDIS_URL", "")
    monkeypatch.setattr(agents, "URL", "")
    monkeypatch.setattr(main, "READ_ONLY", False)
    origin = "https://testserver"
    with TestClient(main.app, base_url=origin, headers={"Origin": origin}) as c:
        passwords = {}

        def credentials(name):
            return {"username": name, "password": passwords[name]}

        def login(name):
            assert c.post("/api/auth/login", json=credentials(name)).is_success

        passwords["lead"] = secrets.token_urlsafe(24)
        assert c.post("/api/auth/bootstrap", json=credentials("lead")).is_success
        for name, role, site in [
            ("peer", "manager", "US"),
            ("worker", "operator", "US"),
            ("observer", "viewer", "US"),
            ("remote", "manager", "DE"),
        ]:
            passwords[name] = secrets.token_urlsafe(24)
            user = dict(**credentials(name), role=role, sites=[site])
            assert c.post("/api/auth/users", json=user).is_success
        monkeypatch.setenv("SAIL_ENV", "Production")
        monkeypatch.setenv("SAIL_ORIGIN", origin)
        monkeypatch.setattr(main.app.state, "production", True)
        login("lead")
        yield c, login


def test_production_rejects_builtin_sample_even_when_renamed(team):
    c, _ = team
    assert c.get("/api/research/sample").status_code == 404
    for source, content in (("通用", sample()), ("演示样本", sample(100))):
        files = {"file": ("study.csv", content, "text/csv")}
        data = {"site": "US", "source": source}
        for endpoint in ("parse", "run"):
            if endpoint == "run":
                data.update(fingerprint="unused", policy="{}")
            response = c.post("/api/research/" + endpoint, data=data, files=files)
            assert response.status_code == 403
    assert c.get("/api/research?site=US").json() == []


def test_selection_requires_an_independent_reviewer(team):
    c, login = team
    files = {"file": ("study.csv", sample(100), "text/csv")}
    data = {"site": "US", "source": "通用"}
    preview = c.post("/api/research/parse", data=data, files=files).json()
    data.update(policy="{}", fingerprint=preview["fingerprint"])
    uid = c.post("/api/research/run", data=data, files=files).json()["id"]
    path = f"/api/research/{uid}"

    def first():
        return c.get(path + "?site=US").json()["rows"][0]

    sku = first()["product"]["sku"]

    def act(op, **values):
        payload = dict(site="US", sku=sku, note="核对渠道与采购依据", op=op, **values)
        return c.post(path + "/decision", json=payload)

    assert act("提报").is_success
    for op in ("批准", "驳回"):
        assert act(op).status_code == 403
    assert first()["project"]["status"] == "待立项"
    login("peer")
    assert act("批准").is_success
    assert act("驳回").status_code == 409
    assert first()["project"]["reviewer"] == "peer"
    assert act("试销", units=True).status_code == 422
    assert act("试销", units="8").is_success
    assert act("复盘", units=9, net=30).status_code == 422
    assert act("复盘", units=8, net=False).status_code == 422
    assert act("复盘", units=8, net=30).status_code == 403
    login("lead")
    assert act("复盘", units="8", net="30.5").is_success
    assert first()["project"]["status"] == "已复盘"


def test_memory_proposer_cannot_review_or_revoke(team):
    c, login = team
    item = c.post("/api/memories", json={"site": "US", "body": "供应商暂停供货"})
    path = "/api/memories/" + item.json()["id"]
    for op in ("确认", "忽略"):
        assert c.post(path, json={"op": op}).status_code == 403
    login("peer")
    assert c.post(path, json={"op": "确认"}).is_success
    login("lead")
    assert c.post(path, json={"op": "撤销"}).status_code == 403
    login("peer")
    assert c.post(path, json={"op": "撤销"}).is_success


def test_review_does_not_expand_site_access(team):
    c, login = team
    d = c.get("/api/state?site=US").json()["decisions"][0]
    rule = c.post("/api/memories", json={"site": "*", "body": "全站暂停补货"})
    path = "/api/memories/" + rule.json()["id"]
    login("remote")
    assert review(c, d, "批准").status_code == 403
    assert c.post(path, json={"op": "确认"}).status_code == 403
    # Legacy restricted administrators must still respect their site scope.
    with store.db(True) as db:
        db.execute("UPDATE accounts SET role='admin' WHERE username='remote'")
    assert review(c, d, "批准").status_code == 403
    assert c.post(path, json={"op": "确认"}).status_code == 403
    login("peer")
    assert review(c, d, "批准").is_success


def decision(c, run):
    options = c.get("/api/state?site=US").json()["decisions"]
    return next(d for d in options if d["run_id"] == run and d["agent"] == "库存规划")


def review(c, d, op):
    return c.post(
        f"/api/decisions/{d['id']}",
        json={"run_id": d["run_id"], "note": "核对库存与采购单", "op": op},
    )


def test_decision_assignment_execution_and_feedback(team):
    c, login = team
    run = c.post("/api/runs", json={"site": "US", "sku": "WH-100"}).json()["id"]
    d = decision(c, run)
    assert d["submitter"] == "lead"
    for op in ("批准", "驳回"):
        assert review(c, d, op).status_code == 403
    assert decision(c, run)["status"] == "待审批"
    login("peer")
    assert review(c, d, "批准").is_success
    assert decision(c, run)["approver"] == "peer"
    assert review(c, d, "完成").status_code == 409

    def assign(owner, version=0):
        return c.post(
            f"/api/assign/{d['id']}",
            json={
                "owner": owner,
                "version": version,
                "deadline": str(date.today()),
                "run_id": run,
            },
        )

    for name in ("unknown", "observer", "remote", "peer"):
        assert assign(name).status_code == 422
    assert assign("worker").is_success
    assert assign("lead").status_code == 409
    assert assign("lead", 1).is_success
    login("worker")
    assert review(c, d, "完成").status_code == 403
    login("lead")
    rule = {"site": "US", "sku": d["sku"], "body": "供应商暂停供货", "rule": "暂停补货"}
    uid = c.post("/api/memories", json=rule).json()["id"]
    login("peer")
    assert c.post(f"/api/memories/{uid}", json={"op": "确认"}).is_success
    login("lead")
    assert review(c, d, "完成").status_code == 409
    assert decision(c, run)["status"] == "待执行"
    login("peer")
    assert c.post(f"/api/memories/{uid}", json={"op": "撤销"}).is_success
    login("lead")
    assert review(c, d, "完成").is_success
    assert decision(c, run)["executor"] == "lead"
    for op in ("有效", "无效"):
        assert review(c, d, op).status_code == 403
    login("peer")
    assert review(c, d, "有效").is_success
    assert review(c, d, "无效").status_code == 409
    assert decision(c, run)["feedback"] == "有效"


def test_copilot_submission_uses_actual_submitter(team):
    c, login = team
    question = {
        "site": "US",
        "text": "库存低于200件，采购预算2000美元",
        "use_model": False,
    }
    turn = c.post("/api/copilot/ask", json=question).json()["id"]
    payload = {"site": "US", "id": turn}
    run = c.post("/api/copilot/submit", json=payload).json()["run"]
    d = decision(c, run)
    assert review(c, d, "批准").status_code == 403
    assert c.post("/api/copilot/submit", json=payload).json()["duplicate"]
    login("peer")
    assert c.post("/api/copilot/submit", json=payload).status_code == 404
    assert review(c, d, "批准").is_success


def test_legacy_submitters_and_disabled_assignees_fail_closed(team):
    c, login = team
    d = next(
        item
        for item in c.get("/api/state?site=US").json()["decisions"]
        if item["agent"] == "库存规划"
    )
    # Simulate upgrading from a database without submitter metadata.
    with store.db(True) as db:
        db.execute("DELETE FROM run_submitters WHERE run_id=?", (d["run_id"],))
    assert review(c, d, "批准").status_code == 409
    assert review(c, d, "驳回").is_success
    update = {"enabled": False, "role": "operator", "sites": ["US"]}
    assert c.put("/api/auth/users/worker", json=update).is_success
    run = c.post("/api/runs", json={"site": "US"}).json()["id"]
    new = next(
        item
        for item in c.get("/api/state?site=US").json()["decisions"]
        if item["run_id"] == run
    )
    login("peer")
    assert review(c, new, "批准").is_success
    assignment = {"owner": "worker", "deadline": str(date.today()), "run_id": run}
    assert c.post(f"/api/assign/{new['id']}", json=assignment).status_code == 422
    with store.db(True) as db:
        db.execute("DELETE FROM decision_actors WHERE decision=?", (new["id"],))
    assignment["owner"] = "lead"
    assert c.post(f"/api/assign/{new['id']}", json=assignment).status_code == 409
    assert review(c, new, "完成").status_code == 409
