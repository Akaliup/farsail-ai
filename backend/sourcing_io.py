"""File-only adapters. Never infer an unknown commercial term as zero."""

import csv
import hashlib
from functools import lru_cache
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from zipfile import ZipFile
from openpyxl import load_workbook
from .store import dump

LIMIT = 5000
MAX_BYTES = 6_000_000
SOURCES = ("通用", "FastMoss", "Shopee", "演示样本")
NAMES = dict(
    zip(
        "sku name category price currency fx sales prior sellers cost domestic freight storage other commission ads returns moq lead ontime trend trend_prev keyword issue risk".split(),
        "商品编码 商品名称 类目 售价 币种 折美元汇率 近30天销量 前30天销量 同类卖家数 采购成本 国内物流 国际物流 仓储费 其他费用 佣金率 广告费率 退货损失率 起订量 交期天数 准时率 搜索热度 上期搜索热度 关键词 差评摘要 合规状态".split(),
        strict=True,
    )
)
TEXT = {"sku", "name", "category", "currency", "keyword", "issue", "risk"}
REQUIRED = {"sku", "name", "category", "price", "currency", "sales"}
INTS = {"sales", "prior", "sellers", "moq", "lead"}
PCT = {"commission", "ads", "returns", "ontime"}
ALIASES = {
    "通用": {
        "SKU": "sku",
        "商品ID": "sku",
        "产品ID": "sku",
        "商品名": "name",
        "品类": "category",
        "价格": "price",
        "MOQ": "moq",
        "运费": "freight",
        "采购价": "cost",
        "上期销量": "prior",
        "近30日销量": "sales",
        "交期": "lead",
        "平台佣金率": "commission",
        "广告成本率": "ads",
    },
    "FastMoss": {
        "商品标题": "name",
        "商品类目": "category",
        "商品价格": "price",
        "30天销量": "sales",
        "近30天销量(件)": "sales",
        "Product ID": "sku",
        "Product Name": "name",
        "Sales (30d)": "sales",
    },
    "Shopee": {
        "Item ID": "sku",
        "Item Name": "name",
        "商品货号": "sku",
        "商品分类": "category",
        "商品售价": "price",
        "Units Sold (30 Days)": "sales",
        "销量(近30天)": "sales",
    },
}


def key(x):
    return re.sub(
        r"\s+", "", str(x).strip().lower().replace("（", "(").replace("）", ")")
    )


def clean(x):
    if x is None:
        return ""
    if isinstance(x, (date, datetime, bool)):
        raise ValueError("请核对日期或布尔值格式")
    text = str(x).strip()
    if len(text) > 500 or re.search(r"[\x00-\x08\x0b-\x1f\ufffd]", text):
        raise ValueError("文本过长或含非法字符")
    return text


def number(value, k):
    # Excel numeric cells can surface as 1e-05 even for ordinary currency rates.
    text = (
        format(Decimal(str(value)), "f") if isinstance(value, float) else clean(value)
    )
    if not text:
        return None
    if k in PCT:
        text = text.removesuffix("%")
    if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,8})?", text):
        raise ValueError(f"{NAMES[k]} 需要非负数字，百分比按 12 或 12% 填写")
    try:
        n = Decimal(text.replace(",", ""))
    except InvalidOperation:
        raise ValueError("数值无效") from None
    cap = (
        100
        if k in PCT | {"trend", "trend_prev"}
        else 3650
        if k == "lead"
        else 1_000_000_000
    )
    if (
        n > cap
        or (k in {"price", "moq", "fx", "sellers"} and n == 0)
        or (k in INTS and n != int(n))
    ):
        raise ValueError(f"{NAMES[k]} 超出范围或需要整数")
    return int(n) if k in INTS else float(n)


def sheet(raw, filename):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("请上传 6 MB 以内的非空文件")
    name = filename.lower()
    if name.endswith(".csv"):
        try:
            try:
                s = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                s = raw.decode("gb18030")
            reader = csv.reader(io.StringIO(s, newline=""), strict=True)
            for row in reader:
                if len(row) > 90:
                    raise ValueError("最多支持 90 列")
                yield reader.line_num, row
        except (csv.Error, UnicodeError) as exc:
            raise ValueError("CSV 编码或引号错误，请另存为 UTF-8") from exc
    elif name.endswith(".xlsx"):
        try:
            with ZipFile(io.BytesIO(raw)) as z:
                if (
                    len(z.infolist()) > 300
                    or sum(i.file_size for i in z.infolist()) > 32_000_000
                ):
                    raise ValueError("工作簿展开后过大")
            wb = load_workbook(
                io.BytesIO(raw), read_only=True, data_only=False, keep_links=False
            )
            try:
                if len(wb.worksheets) != 1:
                    raise ValueError("请仅保留一张数据工作表")
                ws = wb.worksheets[0]
                if (ws.max_column or 0) > 90 or (ws.max_row or 0) > LIMIT + 1:
                    raise ValueError("工作表超过 5000 行或 90 列")
                ws.reset_dimensions()
                for i, row in enumerate(ws.iter_rows(), 1):
                    if len(row) > 90 or i > LIMIT + 1:
                        raise ValueError("工作表超出范围")
                    if any(cell.data_type in ("f", "e") for cell in row):
                        raise ValueError(f"第 {i} 行含公式或错误，请粘贴为值")
                    values = []
                    for cell in row:
                        val = cell.value
                        if type(val) in (int, float) and "%" in (
                            cell.number_format or ""
                        ):
                            val = f"{Decimal(str(val)) * 100:f}%"
                        values.append(val)
                    yield i, values
            finally:
                wb.close()
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("无法读取 Excel，请检查文件是否加密或损坏") from exc
    else:
        raise ValueError("只支持 .csv 和 .xlsx")


def parse(raw, filename, source, overrides=None, headers_only=False):
    if source not in SOURCES:
        raise ValueError("未知来源")
    stream = sheet(raw, filename)
    try:
        _, header = next(stream, (0, []))
        fields = [clean(v) for v in header]
        if not fields or not all(fields) or len(set(map(key, fields))) != len(fields):
            raise ValueError("首行需完整、无重复的列名")
        aliases = {key(v): k for k, v in NAMES.items()} | {k: k for k in NAMES}
        for source_name in ("通用", source):
            aliases.update({key(k): v for k, v in ALIASES.get(source_name, {}).items()})
        mapping = {f: aliases.get(key(f), "") for f in fields}
        for k, v in (overrides or {}).items():
            if k not in mapping or (v and v not in NAMES):
                raise ValueError("字段映射无效")
            mapping[k] = v
        meta = dict(mapping=mapping, labels=NAMES, required=sorted(REQUIRED))
        if headers_only:
            return meta
        targets = [v for v in mapping.values() if v]
        if len(targets) != len(set(targets)):
            raise ValueError("多个表头映射到同一字段，请只保留一个")
        missing = REQUIRED - set(targets)
        if missing:
            raise ValueError(
                "缺少必填列 " + "、".join(NAMES[k] for k in sorted(missing))
            )
        seen = {}
        duplicates = 0
        blank = 0
        errors = []
        for line, values in stream:
            if line > LIMIT + 1:
                raise ValueError("每批最多 5000 行")
            if not any(v is not None and str(v).strip() for v in values):
                blank += 1
                continue
            try:
                if len(values) > len(fields) or (
                    filename.lower().endswith(".csv") and len(values) != len(fields)
                ):
                    raise ValueError("列数与表头不符")
                row = {k: None for k in NAMES}
                for k, v in zip(mapping.values(), values):
                    if not k:
                        continue
                    if k == "sku" and isinstance(v, (int, float)) and abs(v) >= 10**15:
                        raise ValueError("长商品编码请改用文本格式")
                    row[k] = (clean(v) or None) if k in TEXT else number(v, k)
                empty = [NAMES[k] for k in sorted(REQUIRED) if row[k] is None]
                if empty:
                    raise ValueError("必填 " + "、".join(empty))
                if (
                    len(row["sku"]) > 90
                    or len(row["name"]) > 160
                    or len(row["category"]) > 90
                ):
                    raise ValueError("商品编码、名称或类目过长")
                cur = row["currency"] = row["currency"].upper()
                if not re.fullmatch("[A-Z]{3}", cur):
                    raise ValueError("币种需为三位代码")
                if cur == "USD":
                    if row["fx"] not in (None, 1):
                        raise ValueError("USD 汇率必须为 1")
                    row["fx"] = 1.0
                if row["risk"] not in (None, "通过", "待核实", "禁止"):
                    raise ValueError("合规状态应为通过、待核实或禁止")
                sku = row["sku"]
                if sku in seen:
                    if row != {k: seen[sku][k] for k in NAMES}:
                        raise ValueError(f"商品编码与第 {seen[sku]['line']} 行冲突")
                    duplicates += 1
                else:
                    seen[sku] = dict(row, line=line)
            except ValueError as e:
                errors.append(f"第 {line} 行 {e}")
                if len(errors) >= 5:
                    break
        if errors:
            raise ValueError(" · ".join(errors))
        if not seen:
            raise ValueError("没有有效商品")
        items = list(seen.values())
        digest = hashlib.sha256(raw).hexdigest()
        return dict(
            meta,
            items=items,
            duplicates=duplicates,
            blank=blank,
            count=len(items),
            source=source,
            sha256=digest,
            fingerprint=hashlib.sha256(
                dump([digest, source, mapping]).encode()
            ).hexdigest(),
        )
    finally:
        stream.close()


@lru_cache(maxsize=3)
def sample(n=1000):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(NAMES.values())
    for i in range(1, n + 1):
        cat, product, keyword = [
            ("户外", "折叠露营灯", "camp lantern"),
            ("收纳", "旅行收纳袋", "packing cubes"),
            ("厨房", "电子量勺", "measuring spoon"),
            ("宠物", "便携饮水杯", "pet bottle"),
            ("数码", "桌面支架", "desk stand"),
        ][i % 5]
        current = 120 + (i * 79) % 3500
        writer.writerow(
            [
                f"DEMO-{i:04}",
                product + f" · {i:04}",
                cat,
                25 + i % 13,
                "USD",
                1,
                current,
                int(current * (0.52 + (i * 37 % 80) / 100)),
                5 + i * 17 % 140,
                5 + i % 9,
                0.5,
                2 + i % 3,
                0.8,
                0.5,
                10,
                8 + i % 9,
                3,
                20 + i % 9 * 10,
                7 + i % 24,
                86 + i % 15,
                48 + i % 51,
                42 + i % 55,
                keyword,
                ["包装易损", "尺寸偏小", "说明不清"][i % 3],
                "禁止" if i % 97 == 0 else "待核实" if i % 43 == 0 else "通过",
            ]
        )
    return out.getvalue().encode("utf-8-sig")


def attach_trends(parsed, raw):
    """Join two adjacent 4-week means by keyword. Never impute censored data."""
    if not raw or len(raw) > 1_000_000:
        raise ValueError("趋势文件需为 1 MB 以内的 CSV")
    rows = iter(sheet(raw, "trends.csv"))
    for i, h in rows:
        if i > 12:
            raise ValueError("未找到趋势表的周日期列")
        if h and key(h[0]) in ("week", "周", "周次", "星期", "日期", "date"):
            break
    else:
        raise ValueError("请提供按周导出的 Google Trends CSV")
    labels = [key(re.split(r"[:：]", clean(x), 1)[0]) for x in h[1:]]
    if not labels or not all(labels) or len(set(labels)) != len(labels):
        raise ValueError("趋势关键词不完整或重复")
    weeks = []
    for i, row in rows:
        if not row:
            continue
        if len(weeks) >= 1000 or len(row) != len(h):
            raise ValueError(f"趋势文件第 {i} 行列数或行数超限")
        try:
            day = date.fromisoformat(row[0].strip())
        except ValueError:
            raise ValueError(f"趋势文件第 {i} 行需为 YYYY-MM-DD 周起始日") from None
        if weeks and (day - weeks[-1][0]).days != 7:
            raise ValueError("趋势数据必须按连续周升序排列")
        weeks.append((day, row[1:]))
    if len(weeks) < 8:
        raise ValueError("请至少提供完整连续 8 周的搜索热度")
    series = {}
    for j, k in enumerate(labels):
        vals = [number(r[j], "trend") for _, r in weeks[-8:]]
        if None in vals:
            raise ValueError("趋势热度存在空值")
        series[k] = [round(sum(vals[:4]) / 4, 4), round(sum(vals[4:]) / 4, 4)]
    matched = 0
    for row in parsed["items"]:
        pair = series.get(key(row["keyword"] or ""))
        if pair is not None:
            row["trend_prev"], row["trend"] = pair
            matched += 1
    if not matched:
        raise ValueError("趋势表没有匹配到候选表的关键词")
    digest = hashlib.sha256(raw).hexdigest()
    parsed["external"] = dict(
        sha256=digest, matched=matched, first=str(weeks[-8][0]), last=str(weeks[-1][0])
    )
    parsed["fingerprint"] = hashlib.sha256(
        (parsed["fingerprint"] + digest).encode()
    ).hexdigest()
