import json
import os
import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend import storage
from backend.migrate_storage import fingerprint


def test_pg_sql_and_numeric_conversion():
    stmt = storage.prepare("SELECT '?' AS text, '10%' AS sample, ? AS value;")
    assert stmt == "SELECT '?' AS text, '10%%' AS sample, %s AS value"
    assert "ON CONFLICT DO NOTHING" in storage.prepare(
        "INSERT OR IGNORE INTO reviews VALUES(?)"
    )
    assert "ON CONFLICT(site,sku,day)" in storage.prepare(
        "INSERT OR REPLACE INTO daily VALUES(?)"
    )
    cur = SimpleNamespace(description=[SimpleNamespace(name="velocity")])
    row = storage.row_factory(cur)([Decimal("1.75")])
    assert row[0] == row["velocity"] == 1.75
    assert json.loads(json.dumps(row)) == {"velocity": 1.75}


def test_verification_detects_changes_and_duplicates():
    rows = [(1, "US"), (2, "德国"), (3, None)]
    assert fingerprint(rows) == fingerprint(reversed(rows))
    assert fingerprint(rows) != fingerprint(rows + rows[:1])
    assert fingerprint(rows) != fingerprint([*rows[:2], (3, "")])


def test_cache_fallback_and_isolation(monkeypatch):
    backing = {}
    client = SimpleNamespace(
        get=backing.get, setex=lambda k, ttl, value: backing.update({k: value})
    )
    monkeypatch.setattr(storage, "redis_conn", lambda: client)
    assert storage.cached(["snapshot", "US", 30, 0], lambda: 1) == 1
    assert storage.cached(["snapshot", "US", 30, 0], lambda: 2) == 1
    assert storage.cached(["snapshot", "GB", 30, 0], lambda: 3) == 3
    assert storage.cached(["snapshot", "US", 30, 1], lambda: 4) == 4

    def unavailable(*args):
        raise OSError("disconnected")

    client.get = unavailable
    assert storage.cached("data", lambda: 5) == 5
    client.get = backing.get
    client.setex = unavailable
    assert storage.cached("data", lambda: 6) == 6


@pytest.mark.skipif(
    os.getenv("SAIL_TEST_LOCAL_STACK") != "1",
    reason="opt-in isolated WSL integration test",
)
def test_local_pgvector_redis_and_readonly(monkeypatch):
    import psycopg

    from backend import knowledge, local_stack, services, store

    cfg = local_stack.configuration(check=True)
    assert cfg["SAIL_DATABASE_URL"].endswith("/farsail_check")
    monkeypatch.setattr(storage, "PG_URL", cfg["SAIL_DATABASE_URL"])
    monkeypatch.setattr(storage, "REDIS_URL", cfg["SAIL_REDIS_URL"])
    storage.redis_conn.cache_clear()
    try:
        assert storage.storage_status()["redis"] == "已连接"
        token = uuid.uuid4().hex
        assert storage.cached(token, lambda: 13, ttl=10) == 13
        assert storage.cached(token, lambda: 15, ttl=10) == 13
        with (
            pytest.raises(psycopg.errors.ReadOnlySqlTransaction),
            storage.pg_db(False) as c,
        ):
            c.execute("UPDATE settings SET revision=revision WHERE 1=0")
        with storage.pg_db(True) as c:
            from backend import jobs, operations, quality, agents, research

            knowledge.init(c)
            operations.init(c)
            jobs.init(c)
            research.init(c)
            c.execute(
                "INSERT INTO studies VALUES(?,?,?,?,?,?,?,?,?)",
                (token, "US", token, store.now(), "qa", "test", "通用", "{}", "{}"),
            )
            assert research.load(c, "US", token)["uid"] == token
            c.execute(
                "INSERT INTO proposals(uid,study,site,source,sku,name,status,created,author) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    token,
                    token,
                    "US",
                    "通用",
                    token,
                    "test",
                    "待立项",
                    store.now(),
                    "qa",
                ),
            )
            assert any(r["sku"] == token for r in research.active(c, "US"))
            assert all(
                case["status"] == "通过" for case in quality.checks(c, "US")["cases"]
            )
            rid = agents.create_run(c, "US", model=False)
            lease, _ = jobs.claim(c, rid)
            jobs.guard(c, rid, lease)
            assert all(
                m["site"] in ("US", "*") for m in operations.memory_rows(c, "US")
            )
            doc = knowledge.add_document(c, token, "补货与物流")
            knowledge.index_document(c, doc, token, "补货与物流")
            key = c.execute(
                "SELECT chunk_id FROM knowledge_chunks WHERE doc_id=?", (doc,)
            ).fetchone()[0]
            vector = [1.0] + [0.0] * 1023
            storage.vector_save(c, key, vector)
            assert storage.vector_lookup(c, vector, 1)[0] == (key, pytest.approx(1.0))
            c.execute("DELETE FROM docs WHERE id=?", (doc,))
            assert not c.execute(
                "SELECT 1 FROM chunk_embeddings WHERE chunk_id=?", (key,)
            ).fetchone()
            json.dumps(store.snapshot(c, "US"), allow_nan=False)

            header = "sku,name,title,cost,price,stock,inbound,lead,rival,day,orders,revenue,profit,ad,attributed,visits,rating,review"
            row = f"{token},test,Product,5,10,20,0,12,10,{date.today()},3,30,6,1,2,55,2,broken"
            batch = header + "\n" + row
            assert services.ingest(c, batch)["changed"] == 1
            assert services.ingest(c, batch)["changed"] == 0
            assert (
                services.ingest(c, batch.replace("2,broken", "3,broken"))["changed"]
                == 1
            )
            data, demand = store.operating_data(c, "MY", 30, skus={token})
            assert data["items"][0]["reviews"][0]["rating"] == 3
            assert demand[0]["sku"] == token
            c.rollback()
    finally:
        storage.redis_conn.cache_clear()
