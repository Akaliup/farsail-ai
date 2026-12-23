"""Selection lease, interrupted export and replay on a disposable workspace."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from backend import agents, main, mission, store

URL = "/api/selection/run"
CMD = {
    "site": "US",
    "text": "分析美国站最近30天的商品数据，找出销量增长超过30%、预计净利率超过20%、竞争较低的1款商品，分析供应链风险，生成选品报告并提交人工审核。",
}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "selection.db")
    monkeypatch.setattr(agents, "URL", "")
    monkeypatch.setenv("SAIL_DEMO_V32", "1")
    monkeypatch.setenv("SAIL_SELECTION_QWEN", "1")
    calls = []

    def review(metrics, sources):
        calls.append(metrics)
        return {"priority": "profit", "1": "supply"}, 25, 8

    monkeypatch.setattr(mission, "infer", review)
    return calls


def test_export_retry_after_restart_keeps_completed_model_review(
    workspace, monkeypatch
):
    def fail(*args):
        raise ValueError("导出中断")

    with TestClient(main.app) as c, monkeypatch.context() as patch:
        patch.setattr(mission, "workbook", fail)
        assert c.post(URL, json=CMD).status_code == 422
        assert not c.get("/api/state").json()["proposals"]
    with TestClient(main.app) as c:
        result = c.post(URL, json=CMD).json()
        assert result["pending"] == 1 and not result["reused"]
        assert result["mission"]["review"]["status"] == "ok"
        assert len(workspace) == 1
        uid = result["id"]
        item = c.get(f"/api/research/{uid}?site=US").json()["rows"][0]
        assert "供应商" in item["advice"]
        assert c.get(f"/api/selection/{uid}/snapshot?site=US").content.startswith(b"PK")
        replay = c.post(URL, json=CMD).json()
        assert replay["reused"] and replay["id"] == uid
        assert len(c.get("/api/state").json()["proposals"]) == 1


def test_concurrent_retry_and_stale_worker(workspace, monkeypatch):
    entered, resume = Event(), Event()
    infer = mission.infer

    def slow(*args):
        if not entered.is_set():
            entered.set()
            assert resume.wait(30)
        return infer(*args)

    monkeypatch.setattr(mission, "infer", slow)
    with TestClient(main.app) as c, ThreadPoolExecutor(1) as pool:
        first = pool.submit(c.post, URL, json=CMD)
        try:
            assert entered.wait(15)
            blocked = c.post(URL, json=CMD)
            assert blocked.status_code == 409
            assert int(blocked.headers["retry-after"]) > 0
            assert not workspace
            with store.db(True) as db:
                db.execute("UPDATE selection_jobs SET lease_until=0")
            winner = c.post(URL, json=CMD).json()
            assert winner["pending"] == 1 and not winner["reused"]
        finally:
            resume.set()
        assert first.result(timeout=15).status_code == 409
        assert len(c.get("/api/state").json()["proposals"]) == 1
        assert c.post(URL, json=CMD).json()["id"] == winner["id"]


def test_process_crash_before_export(workspace):
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import json, os, sys
from fastapi.testclient import TestClient
from backend import main, mission
mission.infer = lambda *args: ({"priority":"profit","1":"supply"},25,8)
mission.workbook = lambda *args: os._exit(73)
with TestClient(main.app) as client:
    client.post("/api/selection/run", json=json.loads(sys.argv[1]))
""",
            json.dumps(CMD),
        ],
        check=False,
        cwd=store.ROOT,
        env=dict(
            os.environ,
            SAIL_DB=str(store.DB),
            SAIL_DATABASE_URL="",
            SAIL_REDIS_URL="",
            SAIL_OLLAMA="",
        ),
        timeout=60,
    )
    assert proc.returncode == 73
    with TestClient(main.app) as c:
        assert not c.get("/api/state").json()["proposals"]
        assert c.post(URL, json=CMD).status_code == 409
        with store.db(True) as db:
            db.execute("UPDATE selection_jobs SET lease_until=0")
        recovered = c.post(URL, json=CMD).json()
        assert recovered["pending"] == 1 and not workspace
        assert recovered["mission"]["review"]["recovered_from"]
        assert c.post(URL, json=CMD).json()["id"] == recovered["id"]
