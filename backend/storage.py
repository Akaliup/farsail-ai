"""PostgreSQL adapter for this application's fixed SQL vocabulary."""

import hashlib
import json
import os
import re
from contextlib import contextmanager
from decimal import Decimal
from functools import lru_cache

from redis.exceptions import RedisError

from .runtime import production

PG_URL = os.getenv("SAIL_DATABASE_URL", "")
REDIS_URL = os.getenv("SAIL_REDIS_URL", "")
_lease_pid = None


class LeaseLost(RuntimeError):
    pass


class MappingRow(dict):
    def __getitem__(self, k):
        if isinstance(k, int):
            return tuple(self.values())[k]
        return super().__getitem__(k)


def row_factory(cursor):
    keys = [d.name for d in cursor.description] if cursor.description else []
    # PostgreSQL returns NUMERIC for AVG(int) and decimal literals. SQLite
    # uses floats here. Keep calculations and JSON encoding consistent.
    return lambda values: MappingRow(
        zip(keys, (float(v) if isinstance(v, Decimal) else v for v in values))
    )


def prepare(sql):
    sql = sql.strip().rstrip(";")
    if re.match(r"CREATE\s+TABLE\b", sql, re.IGNORECASE):
        sql = re.sub(
            r"\bINTEGER PRIMARY KEY(?: AUTOINCREMENT)?\b",
            "BIGSERIAL PRIMARY KEY",
            sql,
            flags=re.IGNORECASE,
        )
        sql = re.sub(r"\bREAL\b", "DOUBLE PRECISION", sql, flags=re.IGNORECASE)
    if re.match("INSERT OR IGNORE ", sql, re.IGNORECASE):
        sql = (
            re.sub("INSERT OR IGNORE ", "INSERT ", sql, flags=re.IGNORECASE)
            + " ON CONFLICT DO NOTHING"
        )
    if re.match("INSERT OR REPLACE INTO daily ", sql, re.IGNORECASE):
        sql = (
            sql.replace("INSERT OR REPLACE", "INSERT")
            + " ON CONFLICT(site,sku,day) DO UPDATE SET "
            + ",".join(
                f"{k}=excluded.{k}"
                for k in ["orders", "revenue", "profit", "ad", "attributed", "visits"]
            )
        )
    return re.sub(
        r"""'(?:''|[^'])*'|"(?:""|[^"])*"|\?""",
        lambda m: "%s" if m[0] == "?" else m[0],
        sql.replace("%", "%%"),
    )


class Cursor:
    def __init__(self, cur, lastrowid=None):
        self.cur = cur
        self.lastrowid = lastrowid

    def __iter__(self):
        return iter(self.cur)

    def __getattr__(self, name):
        return getattr(self.cur, name)


class Pg:
    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=()):
        sql = prepare(sql)
        get_id = (
            re.match(
                r"INSERT\s+INTO\s+(runs|docs|drafts|decisions|ledger|audit|quality_runs)\b",
                sql,
                re.IGNORECASE,
            )
            and "RETURNING" not in sql.upper()
        )
        if get_id:
            sql += " RETURNING id"
        cur = self.conn.execute(sql, params)
        row = cur.fetchone() if get_id else None
        return Cursor(cur, row[0] if row else None)

    def executemany(self, sql, values):
        return self.conn.cursor().executemany(prepare(sql), values)

    def executescript(self, sql):
        for s in sql.split(";"):
            if s.strip() and not s.strip().startswith("PRAGMA"):
                self.execute(s)

    def __getattr__(self, name):
        return getattr(self.conn, name)


@contextmanager
def pg_db(write):
    import psycopg

    with psycopg.connect(
        PG_URL,
        connect_timeout=5,
        row_factory=row_factory,
        options="-c search_path=farsail,public -c statement_timeout=30000 -c lock_timeout=12000",
    ) as con:
        if write:
            con.execute("SELECT pg_advisory_xact_lock(724866311)")
            if production() and (
                _lease_pid is None
                or not con.execute(
                    """SELECT 1 FROM pg_locks WHERE locktype='advisory' AND granted
                AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
                AND classid=0 AND objid=724866312 AND objsubid=1 AND pid=%s""",
                    (_lease_pid,),
                ).fetchone()
            ):
                raise LeaseLost("实例锁已丢失，请重启服务")
        else:
            con.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        yield Pg(con)


@contextmanager
def production_lock():
    import psycopg

    global _lease_pid
    with psycopg.connect(PG_URL, connect_timeout=5, autocommit=True) as con:
        if not con.execute("SELECT pg_try_advisory_lock(724866312)").fetchone()[0]:
            raise RuntimeError("该工作区已有运行实例，请使用单个 worker")
        _lease_pid = con.info.backend_pid
        try:
            yield con
        finally:
            _lease_pid = None


def prepare_pg():
    if not PG_URL:
        return
    import psycopg

    with psycopg.connect(PG_URL, connect_timeout=5) as con:
        check_workspace(con, production())
        con.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        con.execute("CREATE SCHEMA IF NOT EXISTS farsail")
        con.execute("""CREATE OR REPLACE FUNCTION farsail.round(double precision,integer)
        RETURNS double precision LANGUAGE SQL IMMUTABLE STRICT AS
        'SELECT pg_catalog.round($1::numeric,$2)::double precision'""")


def check_workspace(con, prod):
    status = con.execute(
        """SELECT EXISTS(SELECT 1 FROM pg_class WHERE relnamespace=to_regnamespace('farsail')
        AND relkind IN ('r','p')), to_regclass('farsail.production_workspace') IS NOT NULL"""
    ).fetchone()
    if status[0] and status[1] != prod:
        raise RuntimeError("工作区环境不匹配，请使用独立的空数据库")


def setup_vectors(c):
    if not isinstance(c, Pg):
        return
    c.execute("""CREATE TABLE IF NOT EXISTS chunk_embeddings(
       chunk_id TEXT PRIMARY KEY REFERENCES knowledge_chunks(chunk_id) ON DELETE CASCADE, embedding vector(1024) NOT NULL)""")
    c.execute(
        "CREATE INDEX IF NOT EXISTS vector_hnsw ON chunk_embeddings USING hnsw(embedding vector_cosine_ops)"
    )
    for row in c.execute("""SELECT k.chunk_id,k.embedding FROM knowledge_chunks k LEFT JOIN chunk_embeddings e USING(chunk_id)
        WHERE k.embedding IS NOT NULL AND e.chunk_id IS NULL"""):
        if row["embedding"]:
            vector_save(c, row["chunk_id"], json.loads(row["embedding"]))


def vector_save(c, chunk_id, embedding):
    if not isinstance(c, Pg) or len(embedding) != 1024:
        return
    c.execute(
        """INSERT INTO chunk_embeddings(chunk_id,embedding) VALUES(?,?::vector)
    ON CONFLICT(chunk_id) DO UPDATE SET embedding=excluded.embedding""",
        (chunk_id, json.dumps(list(map(float, embedding)), allow_nan=False)),
    )


def vector_lookup(c, embedding, limit):
    if not isinstance(c, Pg) or len(embedding) != 1024:
        return None
    vec = json.dumps(list(map(float, embedding)), allow_nan=False)
    return [
        (r[0], r[1])
        for r in c.execute(
            """SELECT chunk_id,1-(embedding <=> ?::vector) AS score
        FROM chunk_embeddings ORDER BY embedding <=> ?::vector LIMIT ?""",
            (vec, vec, int(limit)),
        )
    ]


@lru_cache(maxsize=1)
def redis_conn():
    if not REDIS_URL:
        return None
    from redis import Redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    return Redis.from_url(
        REDIS_URL,
        socket_connect_timeout=0.5,
        socket_timeout=0.8,
        decode_responses=True,
        retry=Retry(NoBackoff(), 0),
    )


def cached(key, fn, ttl=90):
    try:
        redis = redis_conn()
    except (ValueError, TypeError):
        return fn()
    if redis is None:
        return fn()
    key = (
        "sail:v2:"
        + hashlib.sha256(
            json.dumps(
                [PG_URL or os.environ.get("SAIL_DB", "default"), key], sort_keys=True
            ).encode()
        ).hexdigest()
    )
    try:
        raw = redis.get(key)
        if raw:
            return json.loads(raw)
    except (RedisError, ValueError, OSError):
        return fn()
    result = fn()
    try:
        redis.setex(key, ttl, json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (RedisError, TypeError, ValueError, OSError):
        return result
    return result


def storage_status():
    status = "未启用"
    if REDIS_URL:
        try:
            status = "已连接" if redis_conn().ping() else "不可用"
        except (RedisError, TypeError, ValueError, OSError):
            status = "降级到数据库"
    return {
        "database": "PostgreSQL + pgvector" if PG_URL else "SQLite",
        "redis": status,
    }
