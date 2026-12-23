import json
import math
import os
import random
import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from pathlib import Path

from .runtime import production
from .storage import PG_URL, check_workspace, pg_db

actor = ContextVar("actor", default="系统")

ROOT = Path(__file__).resolve().parents[1]
DB = Path(os.environ.get("SAIL_DB", ROOT / "data" / "operations.db"))
SITES = ("US", "GB", "DE", "MY")
SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS products(
 site TEXT,sku TEXT,name TEXT,title TEXT,image TEXT,cost REAL,price REAL,stock INTEGER,
 inbound INTEGER, lead INTEGER, rival REAL, PRIMARY KEY(site,sku));
CREATE TABLE IF NOT EXISTS daily(
 site TEXT,sku TEXT,day TEXT,orders INTEGER, revenue REAL,profit REAL,ad REAL,attributed REAL,
 visits INTEGER,PRIMARY KEY(site,sku,day),FOREIGN KEY(site,sku) REFERENCES products(site,sku));
CREATE INDEX IF NOT EXISTS ix_daily ON daily(site,day);
CREATE TABLE IF NOT EXISTS reviews(
 site TEXT,sku TEXT,day TEXT,rating INTEGER,body TEXT,PRIMARY KEY(site,sku,day,body));
CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY,title TEXT UNIQUE,body TEXT,created TEXT);
CREATE TABLE IF NOT EXISTS drafts(id INTEGER PRIMARY KEY,site TEXT,sku TEXT,kind TEXT,body TEXT,engine TEXT,created TEXT,refs TEXT);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY,site TEXT,focus TEXT,sku TEXT,goal TEXT,
 created TEXT,status TEXT,trace TEXT DEFAULT '[]',summary TEXT DEFAULT '',engine TEXT DEFAULT '',elapsed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS decisions(id INTEGER PRIMARY KEY,site TEXT,sku TEXT,agent TEXT,
 title TEXT,priority INTEGER,reason TEXT,action TEXT,impact TEXT,details TEXT,run_id INTEGER,
 created TEXT,status TEXT DEFAULT '待审批',note TEXT DEFAULT '',updated TEXT,feedback TEXT DEFAULT '',
 FOREIGN KEY(run_id) REFERENCES runs(id));
CREATE UNIQUE INDEX IF NOT EXISTS uq_active ON decisions(site,sku,agent) WHERE status='待审批';
CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY,decision INTEGER UNIQUE,site TEXT,sku TEXT,
 task TEXT,created TEXT,completed TEXT,result TEXT,FOREIGN KEY(decision) REFERENCES decisions(id));
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,site TEXT,created TEXT,event TEXT,body TEXT);
CREATE TABLE IF NOT EXISTS settings(site TEXT PRIMARY KEY,safety INTEGER DEFAULT 7,acos REAL DEFAULT 28,
 schedule INTEGER DEFAULT 0,last_day TEXT DEFAULT '',revision INTEGER DEFAULT 0);
"""
CATALOG = [
    (
        "WH-100",
        "无线降噪耳机",
        "Auralink Wireless Over-Ear Headphones, Active Noise Cancellation, Black",
        "headphones",
        59.99,
        23,
        104,
        0,
        19,
        61.99,
        28,
        "ear pads feel tight",
    ),
    (
        "BT-024",
        "不锈钢保温水杯",
        "Nord Stainless Steel Insulated Water Bottle, 24 oz, Leak Resistant Lid",
        "bottle",
        28.99,
        10,
        1280,
        120,
        12,
        25.99,
        33,
        "lid leaks",
    ),
    (
        "BP-320",
        "轻量旅行双肩包",
        "Roam Lightweight Travel Backpack, Padded Laptop Compartment, 32 L",
        "bag",
        45.99,
        17,
        1150,
        0,
        15,
        46.99,
        18,
        "zipper sticks",
    ),
    (
        "DL-08",
        "可调光桌面台灯",
        "Luma Adjustable Desk Lamp",
        "lamp",
        32.99,
        11,
        790,
        100,
        14,
        32,
        16,
        "light flickers",
    ),
    (
        "EB-210",
        "真无线蓝牙耳机",
        "Auralink Wireless Bluetooth Earbuds with Charging Case, White",
        "buds",
        39.99,
        14,
        790,
        0,
        17,
        34.99,
        23,
        "pairing disconnects",
    ),
    (
        "MS-60",
        "静音无线鼠标",
        "Swift Silent Wireless Mouse, Compact Ergonomic Design, USB Receiver",
        "mouse",
        19.99,
        6,
        289,
        120,
        12,
        21.99,
        26,
        "scroll wheel is noisy",
    ),
    (
        "WT-510",
        "极简石英腕表",
        "Morrow Minimalist Quartz Watch with Adjustable Strap, Classic Dial",
        "watch",
        49.99,
        19,
        850,
        0,
        15,
        51.99,
        13,
        "strap feels stiff",
    ),
    (
        "CM-12",
        "便携数码相机",
        "Vista Compact Digital Camera, Travel Edition with Carrying Strap",
        "camera",
        89.99,
        35,
        390,
        0,
        16,
        91,
        8,
        "battery drains fast",
    ),
]
POLICIES = [
    (
        "FBA 补货与安全库存",
        "按连续日报滚动回测选出需求预测模型，样本不足 42 天时按最近至多 14 天日均订单估算。预测采购交期与安全期内的总需求，扣除可售库存和已在途数量，整箱按 10 件向上取整。交期前有缺口时先核对加急渠道。",
    ),
    (
        "广告预算与利润保护",
        "ACoS 为广告花费除以广告归因销售额。超出站点阈值时优先检查搜索词和低转化广告组，小幅调整后观察 7 天。库存不足时禁止建议扩量。",
    ),
    (
        "商品详情与评论合规",
        "Listing 标题仅使用已经验证的商品事实。禁止虚构认证和排名。低星评论应聚类复核，客服回复不得以补偿换取好评，先核实订单与问题。",
    ),
    (
        "竞品与选品评审",
        "比价前确认规格、优惠和配送渠道一致。价格差超过 10% 时检查贡献利润空间，先小范围实验，避免直接全店降价。",
    ),
]


def now():
    return datetime.now().isoformat(timespec="seconds")


def dump(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False)


@contextmanager
def db(write=False):
    if PG_URL:
        with pg_db(write) as pg:
            yield pg
        return
    con = sqlite3.connect(DB, timeout=12)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        if not write:
            con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def rows(c, query, *params):
    return [dict(x) for x in c.execute(query, params)]


def audit(c, site, event, body):
    c.execute(
        "INSERT INTO audit(site,created,event,body) VALUES(?,?,?,?)",
        (site, now(), event, f"{actor.get()} · {body}"),
    )


def seed(c, site):
    rng = random.Random(site)
    scale = {"US": 1, "GB": 0.65, "DE": 0.48}[site]
    # Daily demand multipliers give each market a repeatable, non-flat history.
    wave = [
        0.78,
        0.87,
        0.84,
        0.95,
        1.04,
        0.92,
        0.88,
        1.02,
        1.12,
        1.05,
        1.21,
        1.1,
        0.97,
        1.01,
        1.18,
        1.29,
        1.16,
        1.08,
        1.22,
        1.31,
        1.24,
        1.13,
        1.17,
        1.35,
        1.26,
        1.41,
        1.32,
        1.19,
        1.36,
        1.45,
    ]
    for j, item in enumerate(CATALOG):
        (
            sku,
            name,
            title,
            img,
            costprice,
            cost,
            stock,
            transit,
            lead,
            rival,
            base,
            issue,
        ) = item
        c.execute(
            "INSERT INTO products VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                site,
                sku,
                name,
                title,
                img,
                cost,
                costprice,
                round(stock * scale),
                round(transit * scale),
                lead,
                rival,
            ),
        )
        for i in range(180):
            day = (date.today() - timedelta(days=179 - i)).isoformat()
            demand = (
                wave[i - 150]
                if i >= 150
                else 0.90
                + 0.13 * math.sin(i / 2.4)
                + 0.08 * math.cos(i / 4.2)
                + rng.uniform(-0.1, 0.1)
            )
            units = max(1, round(demand * base * scale * rng.uniform(0.81, 1.19)))
            sales = round(units * costprice, 2)
            attr = round(sales * rng.uniform(0.30, 0.52), 2)
            ad = round(
                attr * rng.uniform(*((0.36, 0.52) if j == 1 else (0.15, 0.255))), 2
            )
            profit = round(sales * 0.68 - cost * units - ad, 2)
            c.execute(
                "INSERT INTO daily VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    site,
                    sku,
                    day,
                    units,
                    sales,
                    profit,
                    ad,
                    attr,
                    round(units * rng.uniform(6.5, 10.5)),
                ),
            )
            if i >= 150:
                bad = i % 3 == 0 if j == 2 else i % 14 == 0
                body = (
                    rng.choice(
                        ["After a week the ", "My ", "Disappointed because the "]
                    )
                    + issue
                    + "."
                    if bad
                    else rng.choice(
                        [
                            "Good value, works as expected.",
                            "Arrived on time. Very happy with the design.",
                            "Easy to use, great for daily use.",
                            "The quality feels great.",
                        ]
                    )
                )
                c.execute(
                    "INSERT INTO reviews VALUES(?,?,?,?,?)",
                    (
                        site,
                        sku,
                        day,
                        rng.randint(1, 3) if bad else rng.randint(4, 5),
                        body,
                    ),
                )


def init():
    if not PG_URL:
        DB.parent.mkdir(parents=True, exist_ok=True)
    with db(True) as c:
        if PG_URL:
            check_workspace(c.conn, production())
        else:
            marked = c.execute(
                "SELECT 1 FROM sqlite_master WHERE name='production_workspace'"
            ).fetchone()
            occupied = c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1"
            ).fetchone()
            if occupied and bool(marked) != production():
                raise RuntimeError("工作区环境不匹配，请使用独立的空数据库")
        if production():
            c.execute(
                "CREATE TABLE IF NOT EXISTS production_workspace(version INTEGER NOT NULL)"
            )
        c.executescript(SCHEMA)
        if not PG_URL:
            c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM settings").fetchone():
            for site in SITES:
                c.execute("INSERT INTO settings(site) VALUES(?)", (site,))
                if not production() and site != "MY":
                    seed(c, site)
            if production():
                return
            c.executemany(
                "INSERT INTO docs(title,body,created) VALUES(?,?,?)",
                [(a, b, now()) for a, b in POLICIES],
            )


def sku_filter(skus, prefix=""):
    if skus is None:
        return "", ()
    if not skus:
        return " AND 1=0", ()
    params = tuple(sorted(skus))
    return f" AND {prefix}sku IN ({','.join('?' for _ in params)})", params


def snapshot(c, site, days=30):
    data, _ = operating_data(c, site, days)
    return data


def operating_data(c, site, days, *, skus=None, forecast_needed=True):
    """Return operating metrics and reusable demand rows in the same read transaction."""
    from .forecast import demand_plan

    product_clause, params = sku_filter(skus, "p.")
    clause, _ = sku_filter(skus)
    end = c.execute("SELECT max(day) FROM daily WHERE site=?", (site,)).fetchone()[0]
    end = date.fromisoformat(end) if end else date.today()
    start = (end - timedelta(days=days - 1)).isoformat()
    past = (end - timedelta(days=days * 2 - 1)).isoformat()
    series = rows(
        c,
        """SELECT day,sum(orders) orders,round(sum(revenue),2) revenue,round(sum(profit),2) profit,
      round(sum(ad),2) ad,sum(visits) visits,round(100.0*sum(orders)/nullif(sum(visits),0),2) conversion,
      round(100.0*sum(ad)/nullif(sum(attributed),0),2) acos FROM daily WHERE site=? AND day>=? GROUP BY day ORDER BY day""",
        site,
        past,
    )
    items = rows(
        c,
        """SELECT p.*,count(d.day) samples,coalesce(sum(orders),0) orders,round(sum(revenue),2) revenue,
      round(sum(profit),2) profit,round(sum(ad),2) ad,round(100.0*sum(ad)/nullif(sum(attributed),0),1) acos,round(1.0*sum(attributed)/nullif(sum(ad),0),2) roas,
      round(100.0*sum(orders)/nullif(sum(visits),0),2) conversion,
      (SELECT round(avg(v.orders),2) FROM daily v WHERE v.site=p.site AND v.sku=p.sku AND v.day>=?) velocity
      FROM products p LEFT JOIN daily d ON d.site=p.site AND d.sku=p.sku AND d.day>=?
      WHERE p.site=?"""
        + product_clause
        + " GROUP BY p.site,p.sku ORDER BY revenue DESC NULLS LAST",
        (end - timedelta(days=13)).isoformat(),
        start,
        site,
        *params,
    )
    settings = dict(
        c.execute("SELECT * FROM settings WHERE site=?", (site,)).fetchone()
    )
    demand = []
    if items and series and forecast_needed:
        demand, _, _ = demand_plan(c, site, items, end, settings["safety"], skus=skus)
    plan = {r["sku"]: r for r in demand}
    priors = {
        r["sku"]: r
        for r in c.execute(
            """SELECT sku,count(*) n,sum(revenue) sales FROM daily
               WHERE site=? AND day>=? AND day<?"""
            + clause
            + " GROUP BY sku",
            (site, past, start, *params),
        )
    }
    reviews = defaultdict(list)
    for r in c.execute(
        "SELECT sku,day,body,rating FROM reviews WHERE site=? AND day>=?"
        + clause
        + " ORDER BY sku,day DESC,body DESC",
        (site, start, *params),
    ):
        reviews[r["sku"]].append({key: r[key] for key in ("day", "body", "rating")})
    for p in items:
        entry = plan.get(p["sku"])
        p["forecast"] = (
            {
                k: entry[k]
                for k in ("model", "need", "urgent", "target_demand", "samples")
            }
            if entry
            else None
        )
        prior = priors.get(p["sku"])
        p["growth"] = (
            round(100 * (p["revenue"] / prior["sales"] - 1), 1)
            if prior and prior["sales"] and prior["n"] == days and p["samples"] == days
            else None
        )
        p["margin"] = (
            round(100 * p["profit"] / p["revenue"], 1) if p["revenue"] else None
        )
        p["cover"] = round(p["stock"] / p["velocity"], 1) if p["velocity"] else None
        p["reviews"] = reviews[p["sku"]]
    return {
        "series": [x for x in series if x["day"] >= start],
        "previous": [x for x in series if x["day"] < start],
        "items": items,
        "end": end.isoformat(),
        "start": start,
        "settings": settings,
    }, demand
