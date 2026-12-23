"""Deterministic research calculators. Monetary columns share one currency per SKU."""

from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING, ROUND_FLOOR, localcontext
import re
from statistics import median
import unicodedata
from pydantic import BaseModel, ConfigDict, Field
from .sourcing_io import NAMES


class Policy(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, validate_default=True
    )
    growth: float = Field(30, ge=-100, le=100000)
    margin: float = Field(20, ge=0, lt=100)
    sellers: int = Field(50, ge=1, le=1000000)
    top: int = Field(10, ge=1, le=100)
    lead: int = Field(30, ge=1, le=365)
    ontime: float = Field(90, ge=0, le=100)


def interpret(text, policy):
    """Restricted grammar prevents silent omissions and unsupported operators."""
    q = unicodedata.normalize("NFKC", text).strip()
    if len(q) > 300:
        raise ValueError("请缩短筛选要求")
    values = policy.model_dump()
    seen = set()
    for field, pattern in [
        ("growth", r"(?:近30天)?销量增长(?:率)?(?:超过|高于|>)(\d+(?:\.\d+)?)%"),
        ("margin", r"(?:预计)?(?:净)?利润率(?:超过|高于|>)(\d+(?:\.\d+)?)%"),
        ("sellers", r"(?:同类)?卖家(?:数)?(?:不超过|<=)(\d+)(?:家)?"),
        ("top", r"(?:推荐|取|前|top)(?:最值得开发的|前)?(\d+)(?:款|个)?(?:商品)?"),
    ]:
        hits = list(re.finditer(pattern, q, re.I))
        if len(hits) > 1:
            raise ValueError("同一指标只允许一个条件")
        if hits:
            seen.add(field)
            values[field] = (
                float(hits[0][1]) if field in ("growth", "margin") else int(hits[0][1])
            )
            q = q[: hits[0].start()] + " " + q[hits[0].end() :]
    q = re.sub(
        r"[\s,。、《》;]|分析这批商品|请|筛选出|的商品|结合供应链成本和市场趋势|并生成产品立项报告|竞争相对较低|且|并且",
        "",
        q,
    )
    if q or not seen:
        raise ValueError("未识别全部条件，请使用示例句式或直接调整筛选参数")
    try:
        return Policy.model_validate(values)
    except ValueError:
        raise ValueError("阈值超出范围，请检查推荐数量、增长和利润率") from None


def dec(n):
    return Decimal(str(n))


def money(n, mode=ROUND_HALF_UP):
    with localcontext() as context:
        context.prec = 60
        return float(n.quantize(Decimal("0.01"), rounding=mode))


def clipped(x):
    return min(100, max(0, x))


FIXED = ("cost", "domestic", "freight", "storage", "other")
RATES = ("commission", "ads", "returns")


def unit_net(p):
    with localcontext() as context:
        context.prec = 60
        rates = sum(dec(p[k]) for k in RATES) / 100
        return (dec(p["price"]) * (1 - rates) - sum(dec(p[k]) for k in FIXED)) * dec(
            p["fx"]
        )


def profit(p, policy):
    needed = [NAMES[k] for k in (*FIXED, *RATES, "fx") if p.get(k) is None]
    if needed:
        return {"missing": needed, "profit": None, "margin": None, "pass_margin": False}
    rate = sum(dec(p[k]) for k in RATES) / 100
    fx = dec(p["fx"])
    price = dec(p["price"]) * fx
    fixed = sum(dec(p[k]) for k in FIXED) * fx
    net = unit_net(p)
    margin = net * 100 / price
    target = dec(policy.margin) / 100
    maximum = price * (1 - rate - target) - (fixed - dec(p["cost"]) * fx)
    split = {NAMES[k]: money(dec(p[k]) * fx) for k in FIXED}
    split.update(
        {NAMES[k].removesuffix("率"): money(price * dec(p[k]) / 100) for k in RATES}
    )
    return dict(
        price_usd=money(price),
        costs=split,
        profit=money(net),
        margin=money(margin),
        pass_margin=margin > dec(policy.margin),
        missing=[],
        break_even=money(fixed / (1 - rate), ROUND_CEILING) if rate < 1 else None,
        max_ads=money(
            100 * (1 - fixed / price) - dec(p["commission"]) - dec(p["returns"]),
            ROUND_FLOOR,
        ),
        max_purchase=money(maximum, ROUND_FLOOR) if maximum >= 0 else None,
        scenarios=[money(price * dec(x) * (1 - rate) - fixed) for x in (0.9, 1, 1.1)],
    )


def market(items):
    groups = defaultdict(list)
    for p in items:
        groups[p["category"]].append(p)
    result = {}
    for cat, group in groups.items():
        total = sum(p["sales"] for p in group)
        prices = [dec(p["price"]) * dec(p["fx"]) for p in group if p["fx"] is not None]
        issues = Counter(p["issue"] for p in group if p["issue"])
        result[cat] = dict(
            count=len(group),
            sales=total,
            priced=len(prices),
            median=money(median(prices)) if prices else None,
            top3=round(
                sum(sorted((p["sales"] for p in group), reverse=True)[:3])
                * 100
                / total,
                2,
            )
            if total
            else None,
            issues=issues.most_common(3),
        )
    return result


def trend(p, policy):
    prev = p["prior"]
    growth = (dec(p["sales"]) - prev) * 100 / prev if prev else None
    delta = (
        None
        if p["trend"] is None or p["trend_prev"] is None
        else money(dec(p["trend"]) - dec(p["trend_prev"]))
    )
    return dict(
        growth=money(growth) if growth is not None else None,
        pass_growth=growth is not None and growth > dec(policy.growth),
        delta=delta,
    )


def compete(p, policy):
    n = p["sellers"]
    return dict(
        pass_sellers=n is not None and n <= policy.sellers,
        competition=round(100 / (1 + n / 50), 2) if n else None,
    )


def supply(p, policy):
    missing = [NAMES[k] for k in ("moq", "lead", "ontime") if p[k] is None]
    start = (
        money(dec(p["cost"]) * p["moq"] * dec(p["fx"]))
        if p["cost"] is not None and p["fx"] and p["moq"]
        else None
    )
    if missing:
        return dict(supply=None, missing=missing, capital=start, pass_supply=False)
    score = (
        0.5 * p["ontime"]
        + 0.25 * clipped(100 - p["lead"] * 2)
        + 0.25 * clipped(100 - 100 * p["moq"] / max(1, p["sales"]))
    )
    return dict(
        supply=round(score, 2),
        capital=start,
        missing=[],
        pass_supply=p["lead"] <= policy.lead
        and p["ontime"] >= policy.ontime
        and p["moq"] <= p["sales"],
    )


def combine(items, results, policy, weights):
    output = []
    for i, p in enumerate(items):
        t = results["trend"][i]
        f = results["profit"][i]
        s = results["supply"][i]
        c = results["competition"][i]
        reasons = []
        if p["risk"] != "通过":
            reasons.append("合规禁止" if p["risk"] == "禁止" else "合规待核实")
        missing = f["missing"] + s["missing"]
        if missing:
            reasons.append("缺少" + "、".join(missing))
        if t["growth"] is None:
            reasons.append("上期销量缺失或为零")
        elif not t["pass_growth"]:
            reasons.append("增长未过线")
        if t["delta"] is None:
            reasons.append("缺少两期搜索热度")
        if not c["pass_sellers"]:
            reasons.append("缺少同类卖家数" if p["sellers"] is None else "卖家数超限")
        if not f["missing"] and not f["pass_margin"]:
            reasons.append("利润率未过线")
        if not s["missing"]:
            if p["lead"] > policy.lead:
                reasons.append("交期超限")
            if p["ontime"] < policy.ontime:
                reasons.append("准时率未过线")
            if p["moq"] > p["sales"]:
                reasons.append("起订量高于本期销量")
        score = None
        dimensions = {}
        if not missing and None not in (t["growth"], t["delta"], c["competition"]):
            cat = results["market"][p["category"]]
            dimensions = dict(
                market=round(
                    clipped(p["sales"] * 50 * cat["count"] / max(1, cat["sales"])), 2
                ),
                trend=round(
                    0.7 * clipped(t["growth"]) + 0.3 * clipped(50 + t["delta"]), 2
                ),
                competition=c["competition"],
                profit=round(clipped(f["margin"] * 2), 2),
                supply=s["supply"],
            )
            score = round(sum(dimensions[k] * w for k, w in weights.items()) / 100, 2)
        status = (
            "待补全"
            if (score is None or p["risk"] in (None, "待核实")) and p["risk"] != "禁止"
            else "未通过"
            if reasons
            else "候补"
        )
        output.append(
            dict(
                product=p,
                finance=f,
                trend=t,
                supply=s,
                competition=c,
                dimensions=dimensions,
                score=score,
                reasons=reasons,
                status=status,
            )
        )
    output.sort(
        key=lambda r: (
            {"候补": 0, "待补全": 1, "未通过": 2}[r["status"]],
            -(r["score"] or 0),
            -r["product"]["sales"],
            r["product"]["sku"],
        )
    )
    for rank, r in enumerate(output[: policy.top], 1):
        if r["status"] == "候补":
            r.update(status="推荐", rank=rank)
    return output
