"""Minimal, local-first traces. Never persist prompts, query parameters or raw errors."""

import json
import logging
import math
import os
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache

from fastapi import APIRouter, Query, Request

from .security import require_site
from .store import db, dump, now, rows

router = APIRouter(prefix="/api/traces", tags=["调用追踪"])
_current = ContextVar("current_trace", default=None)
_parent = ContextVar("parent_span", default=None)
log = logging.getLogger(__name__)


def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS traces(
        id TEXT PRIMARY KEY,site TEXT NOT NULL,name TEXT NOT NULL,created TEXT NOT NULL,
        elapsed INTEGER NOT NULL,status TEXT NOT NULL,input_tokens INTEGER NOT NULL,
        output_tokens INTEGER NOT NULL,cost REAL,events TEXT NOT NULL,run_id INTEGER)""")
    c.execute("CREATE INDEX IF NOT EXISTS trace_site ON traces(site,created DESC)")


def rate(var):
    try:
        n = float(os.getenv(var, ""))
        return n if math.isfinite(n) and 0 <= n < 1e6 else None
    except ValueError:
        return None


def enabled():
    return os.getenv("SAIL_LANGFUSE") == "1" and all(
        os.getenv(k)
        for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL")
    )


@lru_cache(maxsize=1)
def client():
    if enabled():
        from langfuse import Langfuse

        return Langfuse(base_url=os.environ["LANGFUSE_BASE_URL"])


def remote_start(name, parent=None, model=None, **meta):
    if not enabled():
        return None
    try:
        kwargs = {}
        if model:
            kwargs.update(
                as_type="embedding" if name == "向量编码" else "generation", model=model
            )
        if not parent:
            kwargs.update(trace_context={"trace_id": meta.pop("id")}, as_type="chain")
        return (parent or client()).start_observation(
            name=name, metadata=meta, **kwargs
        )
    except Exception:
        log.exception("Could not start Langfuse observation")
        return None


def remote_end(remote, record, duration):
    if remote is None:
        return
    try:
        kwargs = {}
        if record.get("model"):
            kwargs["usage_details"] = {
                "input": record["input_tokens"],
                "output": record["output_tokens"],
            }
            if record["cost"] is not None:
                kwargs["cost_details"] = {"total": record["cost"]}
        remote.update(
            metadata={"duration_ms": duration, "status": record["status"]},
            level={"失败": "ERROR", "降级": "WARNING"}.get(record["status"], "DEFAULT"),
            **kwargs,
        )
        remote.end()
    except Exception:
        log.exception("Could not finish Langfuse observation")


@contextmanager
def span(name, **metadata):
    t = _current.get()
    if t is None:
        yield {}
        return
    start = time.perf_counter()
    event = {
        "id": uuid.uuid4().hex[:16],
        "parent": _parent.get(),
        "name": name,
        "status": "完成",
        "offset": round((start - t["begin"]) * 1000, 3),
        "model": metadata.get("model"),
        "input_tokens": 0,
        "output_tokens": 0,
        "cost": None,
    }
    t["events"].append(event)
    if t["remote"]:
        t["remotes"][event["id"]] = remote_start(
            name, t["remotes"].get(event["parent"]) or t["remote"], event["model"]
        )
    token = _parent.set(event["id"])
    try:
        yield event
    except Exception:
        event["status"] = "失败"
        raise
    finally:
        _parent.reset(token)
        event["ms"] = round((time.perf_counter() - start) * 1000, 3)
        if event["model"]:
            rin = rate("SAIL_EMBED_USD_M" if name == "向量编码" else "SAIL_INPUT_USD_M")
            rout = 0 if name == "向量编码" else rate("SAIL_OUTPUT_USD_M")
            if rin is not None and rout is not None:
                event["cost"] = (
                    rin * event["input_tokens"] + rout * event["output_tokens"]
                ) / 1e6

        remote_end(t["remotes"].get(event["id"]), event, event["ms"])


@contextmanager
def trace(site, name, run_id=None):
    if _current.get() is not None:
        with span(name) as e:
            yield e
        return
    record = {
        "id": uuid.uuid4().hex,
        "site": site,
        "name": name,
        "created": now(),
        "remotes": {},
        "begin": time.perf_counter(),
        "status": "完成",
        "events": [],
        "run_id": run_id,
    }
    record["remote"] = remote_start(name, id=record["id"], site=site, run_id=run_id)
    token = _current.set(record)
    try:
        yield record
    except Exception:
        record["status"] = "失败"
        raise
    finally:
        _current.reset(token)
        events = record["events"]
        record["elapsed"] = round(1000 * (time.perf_counter() - record["begin"]))
        if record["status"] == "完成" and any(e["status"] != "完成" for e in events):
            record["status"] = "降级"
        remote_end(record["remote"], record, record["elapsed"])
        try:
            model_calls = [e for e in events if e.get("model")]
            cost = (
                sum(e["cost"] for e in model_calls)
                if model_calls and all(e["cost"] is not None for e in model_calls)
                else None
            )
            with db(True) as c:
                c.execute(
                    """INSERT INTO traces(id,site,name,created,elapsed,status,input_tokens,output_tokens,cost,events,run_id)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        record["id"],
                        site,
                        name,
                        record["created"],
                        record["elapsed"],
                        record["status"],
                        sum(e["input_tokens"] for e in events),
                        sum(e["output_tokens"] for e in events),
                        cost,
                        dump(events),
                        run_id,
                    ),
                )
                c.execute(
                    """DELETE FROM traces WHERE site=? AND id NOT IN
                    (SELECT id FROM traces WHERE site=? ORDER BY created DESC,id DESC LIMIT 1000)""",
                    (site, site),
                )

        except Exception:
            log.exception("Trace recording failed")


@router.get("")
def recent(request: Request, site: str, limit: int = Query(40, ge=1, le=100)):
    require_site(request, site)
    with db() as c:
        items = rows(
            c,
            "SELECT * FROM traces WHERE site=? ORDER BY created DESC,id DESC LIMIT ?",
            site,
            limit,
        )
    for item in items:
        item["events"] = sorted(json.loads(item["events"]), key=lambda e: e["offset"])
    return {"items": items, "langfuse": enabled()}
