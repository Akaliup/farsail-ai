"""Local stateless stdio tools. No account, database, filename or URL inputs."""

from typing import Any
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from . import selection
from .research import analyze
from .sourcing_io import parse
from .workforce import configuration

app = FastMCP("FarSail Research", log_level="WARNING")
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)


def inputs(csv_text):
    configuration()
    return parse(csv_text.encode(), "caller.csv", "通用")["items"]


def product(csv_text, sku):
    p = next((p for p in inputs(csv_text) if p["sku"] == sku), None)
    if p is None:
        raise ValueError("未找到该商品编码")
    return p


@app.tool(annotations=READ, structured_output=True)
def search_products(csv_text: str, query: str = "", page: int = 1) -> dict[str, Any]:
    """Search 20 rows at a time. Supply inline UTF-8 CSV with sku,name,category,price,currency,sales. Never provide paths or credentials."""
    if page < 1:
        raise ValueError("页码无效")
    hits = [
        p
        for p in inputs(csv_text)
        if query.casefold() in (p["sku"] + " " + p["name"]).casefold()
    ]
    return dict(total=len(hits), items=hits[(page - 1) * 20 : page * 20])


@app.tool(annotations=READ, structured_output=True)
def analyze_market(csv_text: str) -> dict[str, Any]:
    """Summarize category demand and price medians in caller-provided CSV. This is a sample, not the whole market."""
    return selection.market(inputs(csv_text))


@app.tool(annotations=READ, structured_output=True)
def compare_competitors(
    csv_text: str, sku: str, max_sellers: int = 50
) -> dict[str, Any]:
    """Measure seller competition for one SKU from the supplied sellers column."""
    return selection.compete(
        product(csv_text, sku), selection.Policy(sellers=max_sellers)
    )


@app.tool(annotations=READ, structured_output=True)
def get_search_trends(csv_text: str, sku: str) -> dict[str, Any]:
    """Compare supplied sales, prior, trend and trend_prev. No live search request."""
    return selection.trend(product(csv_text, sku), selection.Policy())


@app.tool(annotations=READ, structured_output=True)
def calculate_profit(csv_text: str, sku: str, margin: float = 20) -> dict[str, Any]:
    """Calculate USD profit and sensitivity from fx,cost,domestic,freight,storage,other,commission,ads,returns. Rates in percentage points."""
    return selection.profit(product(csv_text, sku), selection.Policy(margin=margin))


@app.tool(annotations=READ, structured_output=True)
def evaluate_supplier(csv_text: str, sku: str) -> dict[str, Any]:
    """Evaluate moq, lead, ontime and opening order value for an inline candidate."""
    return selection.supply(product(csv_text, sku), selection.Policy())


@app.tool(annotations=READ, structured_output=True)
def generate_product_report(
    csv_text: str, policy: selection.Policy | None = None
) -> dict[str, Any]:
    """Run five local analysts and return recommendation evidence. Includes all gate counts. No proposals or transactions."""
    cfg = configuration()
    rules = policy or selection.Policy()
    result = analyze(inputs(csv_text), rules, cfg)
    return dict(
        policy=rules.model_dump(),
        counts=result["counts"],
        config=cfg["digest"],
        recommendations=[r for r in result["rows"] if r["status"] == "推荐"],
        exceptions=[
            dict(sku=r["product"]["sku"], reasons=r["reasons"])
            for r in result["rows"]
            if r["reasons"]
        ][:10],
    )


if __name__ == "__main__":
    app.run(transport="stdio")
