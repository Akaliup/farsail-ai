import csv
import io
import re
from datetime import date

from pydantic import ValidationError, BaseModel, ConfigDict, Field, model_validator

from .agents import MODEL, infer, retrieve, topic
from .store import audit, dump


class Record(BaseModel):
    model_config = ConfigDict(
        str_strip_whitespace=True, allow_inf_nan=False, extra="forbid"
    )
    sku: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,47}$")
    name: str = Field(min_length=1, max_length=90)
    title: str = Field(min_length=1, max_length=300)
    cost: float = Field(ge=0, le=1e6)
    price: float = Field(gt=0, le=1e6)
    stock: int = Field(ge=0, le=1e7)
    inbound: int = Field(ge=0, le=1e7)
    lead: int = Field(ge=1, le=365)
    rival: float = Field(ge=0, le=1e6)
    day: date
    orders: int = Field(ge=0, le=1e7)
    revenue: float = Field(ge=0, le=1e9)
    profit: float = Field(ge=-1e9, le=1e9)
    ad: float = Field(ge=0, le=1e9)
    attributed: float = Field(ge=0, le=1e9)
    visits: int = Field(ge=0, le=1e9)
    rating: int | None = Field(default=None, ge=1, le=5)
    review: str = Field(default="", max_length=1500)

    @model_validator(mode="after")
    def validate_row(self):
        if bool(self.review) != bool(self.rating):
            raise ValueError("评论和评分需配对填写")
        if self.day > date.today():
            raise ValueError("日期不能晚于今天")
        return self


def invalidate(c, site):
    c.execute("UPDATE settings SET revision=revision+1 WHERE site=?", (site,))
    c.execute(
        "UPDATE decisions SET status='已失效' WHERE site=? AND status='待审批'", (site,)
    )


ERP_HEADERS = dict(
    zip(
        (
            "商品编码",
            "商品名",
            "英文标题",
            "单件成本",
            "售价",
            "可售库存",
            "在途",
            "采购天数",
            "竞品价",
            "日期",
            "订单量",
            "销售额",
            "净利润",
            "广告费",
            "广告归因销售额",
            "访问量",
            "星级",
            "评论",
        ),
        Record.model_fields,
        strict=True,
    )
)
ERP_HEADERS.update(
    {
        "SKU": "sku",
        "商品名称": "name",
        "成本": "cost",
        "库存": "stock",
        "在途库存": "inbound",
        "采购周期": "lead",
        "利润": "profit",
        "广告花费": "ad",
        "归因销售额": "attributed",
        "评分": "rating",
    }
)


def _records(content, mapping=None):
    if len(content.encode("utf-8")) > 6_000_000:
        raise ValueError("文件过大，请控制在 6 MB 内")
    if "\x00" in content or "\ufffd" in content:
        raise ValueError("文件含无效字符，请用 UTF-8 重新导出")
    reader = csv.DictReader(
        io.StringIO(content.lstrip("\ufeff"), newline=""), strict=True
    )
    try:
        fields = reader.fieldnames or []
        if mapping is not None:
            mapped = [ERP_HEADERS.get(k.strip(), k.strip().lower()) for k in fields]
            mapping.update(zip(fields, mapped))
            fields = reader.fieldnames = mapped
        if len(fields) != len(set(fields)):
            raise ValueError("CSV 表头重复，请确保每个字段只出现一次")
        allowed = set(Record.model_fields)
        if not allowed - {"rating", "review"} <= set(fields):
            raise ValueError("缺少必填字段，请对照 CSV 模板")
        if set(fields) - allowed:
            raise ValueError("表头包含未知字段，请对照 CSV 模板")
        for index, row in enumerate(reader, 1):
            n = reader.line_num
            if index > 20000:
                raise ValueError("每次最多 20000 行")
            if None in row or None in row.values():
                raise ValueError(f"第 {n} 行列数与表头不一致")
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["day"].strip()):
                raise ValueError(f"第 {n} 行 day 请填写 YYYY-MM-DD 日期")
            if row.get("rating", "").strip() == "":
                row["rating"] = None
            try:
                record = Record.model_validate(row)
            except ValidationError as exc:
                msg = exc.errors()[0]
                raise ValueError(
                    f"第 {n} 行 {'.'.join(map(str, msg['loc']))} 字段有误 · {msg['msg']}"
                ) from exc
            # Leave room for 365-day queries and their comparison periods.
            if record.day.year < 3:
                raise ValueError(f"第 {n} 行 day 日期超出可分析范围")
            yield n, record
    except csv.Error as exc:
        raise ValueError(
            f"CSV 格式有误，请检查第 {reader.reader.line_num} 行附近的引号或字段长度"
        ) from exc


def preview_erp(content):
    mapping = {}
    seen = set()
    sample = []
    for n, r in _records(content, mapping):
        key = (r.sku, r.day)
        if key in seen:
            raise ValueError(f"第 {n} 行 SKU 与日期重复")
        seen.add(key)
        if len(sample) < 3:
            sample.append(
                {"sku": r.sku, "day": r.day, "name": r.name, "revenue": r.revenue}
            )
    if not seen:
        raise ValueError("文件中没有数据")
    return {
        "mapping": mapping,
        "count": len(seen),
        "products": len({k[0] for k in seen}),
        "sample": sample,
    }


def ingest(c, content, *, erp=False):
    seen = set()
    changed = 0
    for n, r in _records(content, {} if erp else None):
        key = (r.sku, r.day)
        if key in seen:
            raise ValueError(f"第 {n} 行 SKU 与日期重复")
        seen.add(key)
        day = r.day.isoformat()
        last = c.execute(
            "SELECT max(day) FROM daily WHERE site='MY' AND sku=?", (r.sku,)
        ).fetchone()[0]
        modified = 0
        if not last or last <= day:
            modified += c.execute(
                """INSERT INTO products VALUES('MY',?,?,?,'',?,?,?,?,?,?)
                ON CONFLICT(site,sku) DO UPDATE SET name=excluded.name,title=excluded.title,cost=excluded.cost,
                price=excluded.price,stock=excluded.stock,inbound=excluded.inbound,lead=excluded.lead,rival=excluded.rival
                WHERE (products.name,products.title,products.cost,products.price,products.stock,products.inbound,products.lead,products.rival)
                   IS DISTINCT FROM (excluded.name,excluded.title,excluded.cost,excluded.price,excluded.stock,excluded.inbound,excluded.lead,excluded.rival)""",
                (
                    r.sku,
                    r.name,
                    r.title,
                    r.cost,
                    r.price,
                    r.stock,
                    r.inbound,
                    r.lead,
                    r.rival,
                ),
            ).rowcount
        modified += c.execute(
            """INSERT INTO daily VALUES('MY',?,?,?,?,?,?,?,?)
            ON CONFLICT(site,sku,day) DO UPDATE SET orders=excluded.orders,revenue=excluded.revenue,
            profit=excluded.profit,ad=excluded.ad,attributed=excluded.attributed,visits=excluded.visits
            WHERE (daily.orders,daily.revenue,daily.profit,daily.ad,daily.attributed,daily.visits)
               IS DISTINCT FROM (excluded.orders,excluded.revenue,excluded.profit,excluded.ad,excluded.attributed,excluded.visits)""",
            (r.sku, day, r.orders, r.revenue, r.profit, r.ad, r.attributed, r.visits),
        ).rowcount
        if r.review:
            modified += c.execute(
                """INSERT INTO reviews VALUES('MY',?,?,?,?)
                ON CONFLICT(site,sku,day,body) DO UPDATE SET rating=excluded.rating
                WHERE reviews.rating IS DISTINCT FROM excluded.rating""",
                (r.sku, day, r.rating, r.review),
            ).rowcount
        changed += int(modified > 0)
    if not seen:
        raise ValueError("文件中没有数据")
    if changed:
        invalidate(c, "MY")
        audit(c, "MY", "导入经营数据", f"共 {len(seen)} 条日报，变更 {changed} 条")
    return {"count": len(seen), "changed": changed}


def compose(p, kind, goal, docs):
    negative = [r["body"] for r in p["reviews"] if r["rating"] <= 3]
    n, label = topic(p["reviews"])
    if kind == "客服回复":
        task = "针对客户反馈写一封简短英文客服回信，先表达歉意，再提出澄清问题。不能要求个人敏感信息或承诺补偿。"
        fallback = "Thank you for letting us know. We’re sorry about your experience with the product. Could you describe when the problem occurs? We’ll review the details and help you find a solution through your order support channel."
    elif kind == "评论分析":
        task = "用中文归纳评论痛点、原文证据和两项质检建议。仅基于实际评论。"
        fallback = f"共 {len(p['reviews'])} 条评论，其中 {n} 条为低星。" + (
            f"高频问题为{label}。抽查相同批次，逐条复核原文。"
            if n
            else "暂无明确负面样本。"
        )
    else:
        task = "撰写英文 Amazon Listing，给出英文标题和五条简短英文要点。仅使用已知属性，缺失的参数用 [verify] 标注。"
        fallback = (
            p["title"]
            + "\n\nProduct information to verify before publication\n• Dimensions [verify]\n• Material [verify]\n• Use cases [verify]\n• Package contents [verify]\n• Care instructions [verify]"
        )
    refs, mode = retrieve(kind + " " + goal, docs)
    out = infer(
        task
        + " 需求："
        + goal
        + " 商品资料："
        + p["title"]
        + " 低星原文："
        + dump(negative[:8])[:1400]
        + " 规则："
        + dump([d["body"][:300] for d in refs])
    )
    return {
        "body": out or fallback,
        "engine": (MODEL if out else "本地模板") + " · " + mode,
        "sources": [d["title"] for d in refs],
    }
