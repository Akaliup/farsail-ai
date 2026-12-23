"""Copy an existing FarSail SQLite snapshot to an unused PostgreSQL schema."""

import argparse
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .local_stack import DATA

BASE = (
    "settings",
    "products",
    "daily",
    "reviews",
    "docs",
    "drafts",
    "runs",
    "decisions",
    "ledger",
    "audit",
)


def fingerprint(records):
    """Order-independent multiset digest across different database collations."""
    count = total = 0
    for row in records:
        raw = json.dumps(tuple(row), ensure_ascii=False, allow_nan=False).encode()
        total += int.from_bytes(hashlib.sha256(raw).digest(), "big")
        count += 1
    return count, total % (1 << 256)


def copy_table(source, target, name):
    from psycopg import sql

    table = sql.Identifier("farsail", name)
    columns = [
        r[0]
        for r in target.conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema='farsail' AND table_name=%s ORDER BY ordinal_position",
            (name,),
        )
    ]
    # Use only identifiers from our PostgreSQL schema. Never replay SQLite DDL.
    original = source.execute(f'SELECT * FROM "{name}"')
    if [col[0] for col in original.description] != columns:
        raise ValueError(f"{name} 字段不匹配，请检查数据库版本")
    with target.conn.cursor().copy(
        sql.SQL("COPY {} FROM STDIN").format(table)
    ) as stream:
        for row in original:
            stream.write_row(row)
    before = fingerprint(source.execute(f'SELECT * FROM "{name}"'))
    after = fingerprint(
        r.values()
        for r in target.conn.execute(sql.SQL("SELECT * FROM {}").format(table))
    )
    if before != after:
        raise ValueError(f"{name} 校验不一致，取消迁移")
    if "id" in columns:
        seq = target.conn.execute(
            "SELECT pg_get_serial_sequence(%s, 'id')", ("farsail." + name,)
        ).fetchone()[0]
        if seq and before[0]:
            target.conn.execute(
                sql.SQL("SELECT setval(%s, MAX(id), true) FROM {}").format(table),
                (seq,),
            )
    return before[0]


def migrate(path):
    from . import storage, store

    if not storage.PG_URL:
        raise ValueError("请提供 SAIL_DATABASE_URL 或使用 --local")
    counts = {}
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as source:
        source.execute("BEGIN")
        if (
            source.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or source.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("源数据库完整性检查失败")
        names = {
            r[0]
            for r in source.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        if (
            not set(BASE) <= names
            or not source.execute("SELECT 1 FROM settings").fetchone()
        ):
            raise ValueError("源数据库缺少远帆基础数据")
        if source.execute("SELECT 1 FROM runs WHERE status='运行中'").fetchone():
            raise ValueError("请等待分析任务结束后再迁移")
        if (
            "selection_jobs" in names
            and source.execute(
                "SELECT 1 FROM selection_jobs WHERE lease_until>?", (int(time.time()),)
            ).fetchone()
        ):
            raise ValueError("请等待选品任务结束或租约到期后再迁移")
        storage.prepare_pg()
        with storage.pg_db(True) as target:
            if target.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_schema='farsail'"
            ).fetchone():
                raise ValueError("目标 farsail 架构已有表，拒绝覆盖")
            target.executescript(store.SCHEMA)
            if names - set(BASE):
                from . import (
                    copilot,
                    jobs,
                    knowledge_api,
                    mission,
                    operations,
                    research,
                    observability,
                    security,
                )

                for mod in (
                    security,
                    knowledge_api,
                    observability,
                    copilot,
                    jobs,
                    operations,
                    research,
                    mission,
                ):
                    mod.init(target)
            available = [
                r[0]
                for r in target.execute(
                    "SELECT relname FROM pg_class WHERE relnamespace='farsail'::regnamespace "
                    "AND relkind='r' ORDER BY oid"
                )
            ]
            if names - set(available):
                raise ValueError("发现未知表，取消迁移，防止丢失数据")
            for name in available:
                if name in names and name != "sessions":
                    counts[name] = copy_table(source, target, name)
            if "knowledge_chunks" in names:
                storage.setup_vectors(target)
            for site in store.SITES:
                json.dumps(store.snapshot(target, site), allow_nan=False)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DATA / "operations.db")
    parser.add_argument(
        "--local", action="store_true", help="start the isolated WSL stack"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="migrate to the separate local validation database",
    )
    parser.add_argument(
        "--enable",
        action="store_true",
        help="switch the launcher to the local stack after success",
    )
    args = parser.parse_args()
    if args.enable and (args.check or not args.local):
        parser.error("--enable requires --local without --check")
    if args.local or args.check:
        from . import local_stack

        local_stack.start()
        os.environ.update(local_stack.configuration(args.check))
    counts = migrate(args.source)
    print("迁移完成，所有行已校验", counts)
    if args.enable:
        (DATA / "stack.enabled").touch()


if __name__ == "__main__":
    main()
