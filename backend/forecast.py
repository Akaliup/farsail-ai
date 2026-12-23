"""Read-only, as-of demand forecasting and whole-case budget allocation."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from itertools import pairwise
from math import ceil, exp, isfinite
from statistics import fmean
from typing import Literal

from fastapi import APIRouter, Query, Request

from .store import db, rows, sku_filter

router = APIRouter(prefix="/api/forecast", tags=["Demand forecasting"])
METHODS = {
    "mean14": "近两周均值",
    "naive": "昨日基线",
    "weekly": "上周同期",
    "trend": "趋势与周季节性",
}
CASE = 10
TRAIN = 21
BLOCK = 7
MAX_WINDOWS = 8


def _predict(y, horizon, method):
    """Fit only the supplied training prefix. y is contiguous and calendar ordered."""
    if method == "naive":
        return [float(y[-1])] * horizon
    if method == "mean14":
        return [fmean(y[-14:])] * horizon
    if method == "weekly":
        return [float(y[-7 + h % 7]) for h in range(horizon)]
    # Estimate the slope on whole weeks. Weekday effects cannot bias this slope.
    n = min(8, len(y) // 7)
    recent = y[-n * 7 :]
    weekly = [fmean(recent[i : i + 7]) for i in range(0, len(recent), 7)]
    mid = (n - 1) / 2
    level = fmean(weekly)
    slope = (
        sum((i - mid) * v for i, v in enumerate(weekly))
        / sum((i - mid) ** 2 for i in range(n))
        / 7
    )
    slope = max(-level * 0.05, min(level * 0.05, slope))
    center = (len(recent) - 1) / 2
    residuals = [v - level - (i - center) * slope for i, v in enumerate(recent)]
    weekday = [fmean(residuals[k::7]) for k in range(7)]
    # Flatten long-term extrapolation when lead times are long.
    return [
        max(
            0.0,
            level + slope * (center + 14 * (1 - exp(-(h + 1) / 14))) + weekday[h % 7],
        )
        for h in range(horizon)
    ]


def _score(actual, fitted):
    residuals = [abs(a - f) for a, f in zip(actual, fitted, strict=True)]
    volume = sum(actual)
    return {
        "mae": round(fmean(residuals), 3) if residuals else None,
        "wape": round(sum(residuals) * 100 / volume, 2) if volume else None,
        "bias": round((sum(fitted) - volume) / len(actual), 3) if actual else None,
    }


def evaluate_series(y, horizon=28):
    """Use earlier rolling windows to select a model, leave the last week untouched."""
    if not y:
        raise ValueError("当前商品没有连续日报")
    n = len(y)
    count = min(MAX_WINDOWS, max(0, (n - TRAIN - BLOCK) // BLOCK))
    if count < 2:
        return {
            "selected": "mean14",
            "models": [],
            "folds": [],
            "holdout": [],
            "windows": 0,
            "radius": None,
            "predictions": _predict(y, horizon, "mean14"),
        }
    origins = list(range(n - (count + 1) * BLOCK, n - BLOCK, BLOCK))
    actual = y[origins[0] : -BLOCK]
    fitted = {name: [] for name in METHODS}
    folds = []
    for origin in origins:
        metrics = {}
        test = y[origin : origin + BLOCK]
        for name in METHODS:
            pred = _predict(y[:origin], BLOCK, name)
            fitted[name].extend(pred)
            metrics[name] = _score(test, pred)
        folds.append({"origin": origin, "metrics": metrics})
    selected = min(
        METHODS,
        key=lambda k: sum(abs(a - b) for a, b in zip(actual, fitted[k], strict=True)),
    )
    errors = sorted(abs(a - b) for a, b in zip(actual, fitted[selected], strict=True))
    radius = errors[ceil(len(errors) * 0.8) - 1]
    holdout = [{"actual": v} for v in y[-BLOCK:]]
    metrics = []
    for name, title in METHODS.items():
        pred = _predict(y[:-BLOCK], BLOCK, name)
        for entry, value in zip(holdout, pred, strict=True):
            entry[name] = round(value, 2)
        metrics.append(
            {
                "key": name,
                "name": title,
                "validation": _score(actual, fitted[name]),
                "test": _score(y[-BLOCK:], pred),
            }
        )
    return {
        "selected": selected,
        "models": metrics,
        "folds": folds,
        "holdout": holdout,
        "predictions": _predict(y, horizon, selected),
        "radius": radius,
        "windows": count,
    }


def _money(value, rounding):
    return int((Decimal(str(value)) * 100).to_integral_value(rounding=rounding))


def _allocate(plan, budget, strategy):
    """Bounded integer knapsack with a strict work cap and feasible greedy fallback."""
    # Split maximum quantities into binary groups. The final partial case can be
    # purchased independently, with utility limited to the actual projected need.
    bundles = []
    for idx, row in enumerate(plan):
        row["qty"] = 0
        cents = _money(Decimal(str(row["cost"])) * CASE, ROUND_CEILING)
        if not cents or not row["need"]:
            continue
        # Risk is measured in units with 2x weight before expected arrival, 1x after.
        # Profit uses observed positive per-unit margin, in cents.
        early = row["urgent"]
        gap = row["gap"]

        def utility(units, gap=gap, early=early, row=row):
            if strategy == "profit":
                return min(gap, units) * max(0, round(100 * row["unit_profit"]))
            return min(gap, units) + min(early, units)

        # Separate runs of identical utility so the optimizer can still buy any
        # exact whole-case quantity and never overvalue the final partial case.
        marks = sorted(
            {0, early // CASE, ceil(early / CASE), gap // CASE, ceil(gap / CASE)}
        )
        for left, right in pairwise(marks):
            value = utility((left + 1) * CASE) - utility(left * CASE)
            if not value:
                continue
            remaining = right - left
            block = 1
            while remaining:
                amount = min(block, remaining)
                bundles.append((idx, cents * amount, value * amount, amount * CASE))
                remaining -= amount
                block *= 2
    method = "exact"
    if sum(b[1] for b in bundles) <= budget:
        for idx, _, _, units in bundles:
            plan[idx]["qty"] += units
    else:
        # State -> (utility, chosen bundles as a bitset). Dominated states never win.
        states = {0: (0, 0)}
        work = 0
        if len(bundles) > 1024:
            method = "greedy"
        for bit, (_, cost, gain, _) in enumerate(bundles):
            work += len(states)
            if method == "greedy" or work > 240000:
                method = "greedy"
                break
            if cost > budget:
                continue
            candidates = states.copy()
            for spent, (score, mask) in states.items():
                new = spent + cost
                if new <= budget and score + gain > candidates.get(new, (-1, 0))[0]:
                    candidates[new] = (score + gain, mask | (1 << bit))
            states = {}
            best = -1
            for spent in sorted(candidates):
                if candidates[spent][0] > best:
                    states[spent] = candidates[spent]
                    best = candidates[spent][0]
        if method == "exact":
            mask = states[max(states)][1]
            for bit, (idx, _, _, units) in enumerate(bundles):
                if mask & (1 << bit):
                    plan[idx]["qty"] += units
        else:
            available = budget
            for idx, cost, gain, units in sorted(
                bundles, key=lambda b: (-b[2] / b[1], b[0], b[1])
            ):
                pack_cost = cost // (units // CASE)
                packs = min(units // CASE, available // pack_cost)
                available -= packs * pack_cost
                plan[idx]["qty"] += packs * CASE
    spent = 0
    for row in plan:
        cents = _money(Decimal(str(row["cost"])) * CASE, ROUND_CEILING) * (
            row["qty"] // CASE
        )
        spent += cents
        row["spend"] = cents / 100
        row["shortage"] = row["need"] - row["qty"]
        row["uncovered_urgent"] = max(0, row["urgent"] - row["qty"])
    return dict(
        budget=budget / 100,
        spend=spent / 100,
        remaining=(budget - spent) / 100,
        method=method,
        **{
            k: sum(p[k] for p in plan)
            for k in ("qty", "need", "shortage", "urgent", "uncovered_urgent")
        },
    )


def _days_of_supply(demand, stock):
    remaining = stock
    for i, units in enumerate(demand):
        if units > remaining:
            return round(i + remaining / units, 1)
        remaining -= units
    return None


def _series(product, by_day, end, horizon, factor, delay, safety):
    days = []
    cursor = end
    while cursor in by_day:
        days.append(cursor)
        cursor -= timedelta(days=1)
    days.reverse()
    y = [by_day[d]["orders"] for d in days]
    # No synthetic zeros and no imputation across a gap.
    arrival = product["lead"] + delay
    target = arrival + safety
    result = evaluate_series(y, max(horizon, target))
    selected = result["selected"]
    predicted = [v * factor for v in result.pop("predictions")]
    available = product["stock"] + product["inbound"]
    gap = max(0, ceil(round(sum(predicted[:target]), 6)) - available)
    urgent = max(0, ceil(round(sum(predicted[:arrival]), 6)) - available)
    order_count = sum(y[-30:])
    unit_profit = (
        sum(by_day[d]["profit"] for d in days[-30:]) / order_count if order_count else 0
    )
    row = dict(
        **product,
        days=_days_of_supply(predicted, available),
        need=ceil(gap / CASE) * CASE,
        urgent=urgent,
        gap=gap,
        unit_profit=round(unit_profit, 2),
        model=METHODS[selected],
        target=target,
        samples=len(y),
        target_demand=round(sum(predicted[:target]), 1),
        forecast_total=round(sum(predicted[:horizon]), 1),
    )

    # Defer chart construction until the requested or highest-risk SKU is known.
    def make_detail():
        radius = result["radius"]
        forecast = []
        for i, v in enumerate(predicted[:horizon]):
            # Empirical one-week absolute errors are a scenario band, not calibrated
            # prediction probabilities for all horizons.
            spread = None if radius is None else radius * factor
            forecast.append(
                {
                    "day": (end + timedelta(days=i + 1)).isoformat(),
                    "value": round(v, 2),
                    "low": round(max(0, v - spread), 2) if spread is not None else None,
                    "high": round(v + spread, 2) if spread is not None else None,
                }
            )
        for f in result["folds"]:
            i = f.pop("origin")
            f.update(
                cutoff=days[i - 1].isoformat(),
                start=days[i].isoformat(),
                end=days[i + BLOCK - 1].isoformat(),
            )
        for i, v in enumerate(result["holdout"]):
            v["day"] = days[i - BLOCK].isoformat()
        history = [
            {"day": d.isoformat(), "value": by_day[d]["orders"]} for d in days[-42:]
        ]
        quality = {
            "samples": len(y),
            "available": len(by_day),
            "discarded": len(by_day) - len(y),
            "first": days[0].isoformat(),
            "fallback": not bool(result["windows"]),
            "safety": safety,
            "lead": product["lead"],
            "target": target,
            "model": METHODS[selected],
            "stock": product["stock"],
            "inbound": product["inbound"],
        }
        return dict(**result, history=history, forecast=forecast, quality=quality)

    return row, make_detail


def _risk_order(row):
    return -row["urgent"], -row["gap"], row["sku"]


def demand_plan(
    c,
    site,
    products,
    end,
    safety,
    *,
    skus=None,
    sku="",
    horizon=28,
    shock=0,
    delay=0,
    with_detail=False,
):
    """Build unallocated demand once, using the caller's snapshot and cutoff."""
    start = (end - timedelta(days=364)).isoformat()
    data = defaultdict(dict)
    clause, params = sku_filter(skus)
    for entry in rows(
        c,
        "SELECT sku,day,orders,profit FROM daily WHERE site=? AND day>=?"
        + clause
        + " ORDER BY sku,day",
        site,
        start,
        *params,
    ):
        data[entry["sku"]][date.fromisoformat(str(entry["day"]))] = entry
    factor = (100 + shock) / 100
    plan = []
    excluded = []
    best = detail = None
    for product in products:
        key = product["sku"]
        p = {k: product[k] for k in ("sku", "name", "cost", "stock", "inbound", "lead")}
        if end not in data[key]:
            excluded.append(key)
            continue
        row, make_detail = _series(p, data[key], end, horizon, factor, delay, safety)
        if with_detail and (not sku or key == sku):
            rank = _risk_order(row)
            if best is None or rank < best:
                best, detail = rank, make_detail
        plan.append(row)
    plan.sort(key=_risk_order)
    return plan, excluded, detail() if detail else None


def build_forecast(
    c, site, sku="", horizon=28, budget=15000.0, shock=0, delay=0, strategy="risk"
):
    """Return a store plan plus detail for one SKU. All amounts are in USD."""
    if not isfinite(budget) or not 0 <= budget <= 1e9 or not -50 <= shock <= 100:
        raise ValueError("预算或需求变化超出范围")
    if (
        not 0 <= delay <= 30
        or not 1 <= horizon <= 90
        or strategy not in ("risk", "profit")
    ):
        raise ValueError("交期、预测天数或预算策略不合法")
    cfg = rows(c, "SELECT safety FROM settings WHERE site=?", site)
    if not cfg:
        raise ValueError("无效的站点")
    products = rows(
        c,
        "SELECT sku,name,cost,stock,inbound,lead FROM products WHERE site=? ORDER BY sku",
        site,
    )
    if sku and not any(p["sku"] == sku for p in products):
        raise ValueError("当前站点没有该商品")
    cutoff = rows(c, "SELECT max(day) AS last_day FROM daily WHERE site=?", site)[0][
        "last_day"
    ]
    if not cutoff:
        raise ValueError("暂无日报，请先导入经营数据")
    end = date.fromisoformat(str(cutoff))
    plan, excluded, detail = demand_plan(
        c,
        site,
        products,
        end,
        cfg[0]["safety"],
        sku=sku,
        horizon=horizon,
        shock=shock,
        delay=delay,
        with_detail=True,
    )
    if not plan:
        raise ValueError("没有截至最新日期的有效商品日报")
    if not sku:
        sku = plan[0]["sku"]
    if not detail:
        raise ValueError("此商品缺少站点最近一天的日报，请补齐或选择其他商品")
    totals = _allocate(plan, _money(budget, ROUND_FLOOR), strategy)
    return dict(
        site=site,
        sku=sku,
        end=end.isoformat(),
        horizon=horizon,
        shock=shock,
        delay=delay,
        strategy=strategy,
        plan=plan,
        excluded=excluded,
        totals=totals,
        **detail,
    )


@router.get("")
def forecast(
    request: Request,
    site: str = Query(..., min_length=1, max_length=20),
    sku: str = Query("", max_length=48),
    horizon: int = Query(28, ge=1, le=90),
    budget: float = Query(15000, ge=0, le=1e9, allow_inf_nan=False),
    shock: int = Query(0, ge=-50, le=100),
    delay: int = Query(0, ge=0, le=30),
    strategy: Literal["risk", "profit"] = "risk",
):
    from .security import require_site

    require_site(request, site)
    from .storage import cached

    with db() as c:
        rev = c.execute(
            "SELECT revision FROM settings WHERE site=?", (site,)
        ).fetchone()[0]
        return cached(
            ["forecast", site, rev, sku, horizon, budget, shock, delay, strategy],
            lambda: build_forecast(
                c, site, sku, horizon, budget, shock, delay, strategy
            ),
        )
