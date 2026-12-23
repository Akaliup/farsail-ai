"""Read-only, deterministic checks on current business data. No LLM calls."""

import math
from typing import Literal

from fastapi import APIRouter, Request
from . import analytics, forecast
from .security import require_site
from .store import db, now, rows

router = APIRouter(prefix="/api/quality")
Site = Literal["US", "DE", "GB", "MY"]


def catalog():
    for key, (name, meaning, unit, _) in analytics.METRICS.items():
        formula = meaning
        if key in analytics.RATIOS:
            a, b, factor = analytics.RATIOS[key]
            formula = (
                f"周期{analytics.METRICS[a][0]} ÷ 周期{analytics.METRICS[b][0]}"
                + (" × 100%" if factor == 100 else "")
                + "，分母为零时不计算"
            )
        yield dict(
            key=key,
            name=name,
            meaning=formula,
            unit=unit,
            scope="商品快照" if key in analytics.STATIC else "周期汇总",
        )


@router.get("")
def overview(request: Request, site: Site):
    require_site(request, site)
    with db() as c:
        logs = rows(
            c,
            "SELECT elapsed,status,input_tokens,output_tokens,cost FROM traces WHERE site=? ORDER BY created DESC,id DESC LIMIT 100",
            site,
        )
        timings = sorted(i["elapsed"] for i in logs)
        billed = [float(i["cost"]) for i in logs if i["cost"] is not None]
        return dict(
            metrics=list(catalog()),
            count=len(logs),
            degraded=sum(i["status"] == "降级" for i in logs),
            failed=sum(i["status"] == "失败" for i in logs),
            p95=timings[math.ceil(0.95 * len(logs)) - 1] if logs else None,
            tokens=sum(i["input_tokens"] + i["output_tokens"] for i in logs),
            priced=len(billed),
            cost=sum(billed) if billed else None,
        )


def checks(c, site):
    cases = []

    def check(name, ok, detail):
        cases.append(
            dict(
                name=name,
                status="跳过" if ok is None else "通过" if ok else "失败",
                detail=detail,
            )
        )

    try:
        analytics.resolve_plan("明天会下雨吗", site, 30, "", False)
    except ValueError:
        check("无关问题拒答", True, "未匹配经营指标，终止查询")
    else:
        check("无关问题拒答", False, "天气问题被接受，请检查指标匹配")
    count = c.execute(
        """SELECT count(*) FROM (SELECT sku,agent FROM decisions WHERE site=? AND status='待审批'
        GROUP BY sku,agent HAVING count(*)>1) AS duplicates""",
        (site,),
    ).fetchone()[0]
    check(
        "待审批建议唯一性", count == 0, f"同商品、同专员存在 {count} 组重复待审批建议"
    )
    has_data = c.execute("SELECT 1 FROM daily WHERE site=? LIMIT 1", (site,)).fetchone()
    if not has_data:
        for name in ("销售额与利润核对", "预算与整箱约束"):
            check(name, None, "没有日报，导入后再运行")
    else:
        query = "近30天全店销售额和利润"
        try:
            result = analytics.query_data(c, site, query, 30)
            ref = c.execute(
                "SELECT SUM(revenue) AS revenue,SUM(profit) AS profit FROM daily WHERE site=? AND day BETWEEN ? AND ?",
                (site, result["start"], result["end"]),
            ).fetchone()
            first = (
                {
                    col["label"]: result["rows"][0].get(col["key"])
                    for col in result["columns"]
                }
                if result["rows"]
                else {}
            )
            ok = result["scope"] == "store" and all(
                first.get(k) is not None and abs(first[k] - float(ref[i])) < 0.006
                for i, k in enumerate(("销售额", "利润"))
            )
            check(
                "销售额与利润核对",
                ok,
                f"{query} · 日报合计 {float(ref[0]):.2f} / {float(ref[1]):.2f} USD · 查询 {first.get('销售额')} / {first.get('利润')}",
            )
        except ValueError as exc:
            check("销售额与利润核对", False, str(exc))
        try:
            f = forecast.build_forecast(c, site, budget=2000)
            total = f["totals"]["spend"]
            ok = (
                0 <= total <= 2000
                and abs(sum(p["spend"] for p in f["plan"]) - total) < 0.005
                and all(
                    0 <= p["qty"] <= p["need"] and p["qty"] % forecast.CASE == 0
                    for p in f["plan"]
                )
            )
            check(
                "预算与整箱约束",
                ok,
                f"预算 2,000 USD · 计划 {total:,.2f} USD · 每箱 {forecast.CASE} 件 · 核对 {len(f['plan'])} 款",
            )
        except ValueError as exc:
            check("预算与整箱约束", False, str(exc))
    return {"created": now(), "cases": cases}


@router.post("/evaluate")
def evaluate(request: Request, site: Site):
    require_site(request, site)
    with db() as c:
        return checks(c, site)
