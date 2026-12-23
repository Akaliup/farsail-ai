from io import BytesIO
import pytest
from openpyxl import Workbook
from backend.sourcing_io import parse, sample


def book(rows):
    b = Workbook()
    for row in rows:
        b.active.append(row)
    out = BytesIO()
    b.save(out)
    return out.getvalue()


def test_csv_profiles_and_conflicts():
    h = "Product ID,商品标题,商品类目,商品价格,币种,近30天销量(件),外部成本\n"
    a = "0007,样品,户外,32,USD,201,3\n"
    raw = (h + a + a).encode("gb18030")
    x = parse(raw, "test.csv", "FastMoss", {"外部成本": "cost"})
    assert (
        x["duplicates"] == 1
        and x["items"][0]["sku"] == "0007"
        and x["items"][0]["cost"] == 3
    )
    with pytest.raises(ValueError, match="冲突"):
        parse((h + a + a.replace("201", "200")).encode(), "x.csv", "FastMoss")
    with pytest.raises(ValueError, match="同一字段"):
        parse(raw, "x.csv", "FastMoss", {"外部成本": "sku"})
    assert parse(sample(), "demo.csv", "演示样本")["count"] == 1000


def test_excel_validation():
    h = [
        "Item ID",
        "Item Name",
        "商品分类",
        "Price",
        "Currency",
        "Units Sold (30 Days)",
        "广告费率",
    ]
    a = ["0009", "杯子", "厨房", 21.3, "GBP", 634, "12%"]
    data = parse(book([h, a]), "x.xlsx", "Shopee")["items"][0]
    assert data["fx"] is None and data["ads"] == 12
    for v in ["=1+1", -1, 101]:
        with pytest.raises(ValueError, match="第 2 行"):
            parse(book([h, a[:-1] + [v]]), "x.xlsx", "Shopee")
    with pytest.raises(ValueError):
        parse(b"bad", "x.xlsx", "Shopee")
    with pytest.raises(ValueError, match="重复"):
        parse(book([h + ["Price"], a]), "x.xlsx", "Shopee")


def test_excel_native_percent():
    wb = Workbook()
    wb.active.append(["sku", "name", "category", "price", "currency", "sales", "ads"])
    wb.active.append(["7", "商品", "日用", 30, "USD", 400, 0.12])
    wb.active["G2"].number_format = "0%"
    output = BytesIO()
    wb.save(output)
    assert parse(output.getvalue(), "x.xlsx", "通用")["items"][0]["ads"] == 12


def test_profit_and_missing_costs():
    from backend.selection import Policy, profit

    data = dict(
        cost=6.5,
        domestic=0.5,
        freight=3.2,
        storage=0.8,
        other=0.5,
        price=29.99,
        fx=1,
        commission=12,
        ads=15,
        returns=4,
    )
    calc = profit(data, Policy())
    assert calc["profit"] == 9.19 and calc["margin"] == 30.65
    assert calc["break_even"] == 16.67 and calc["scenarios"][1] == 9.19
    assert profit(dict(data, freight=None), Policy())["profit"] is None
    assert profit(dict(data, ads=100), Policy())["break_even"] is None
    assert profit(dict(data, fx=2), Policy())["profit"] == 18.39
    assert (
        profit(
            dict(
                data,
                price=20,
                cost=11,
                domestic=0,
                freight=0,
                storage=0,
                other=0,
                commission=10,
                ads=10,
                returns=5,
            ),
            Policy(),
        )["pass_margin"]
        is False
    )


def test_policy_parsing_and_gates():
    from backend.selection import Policy, interpret, trend, compete, market, supply

    policy = interpret(
        "分析这批商品，筛选出近30天销量增长超过30%、预计利润率超过20%、竞争相对较低的商品，结合供应链成本和市场趋势，推荐最值得开发的10款商品，并生成产品立项报告。",
        Policy(),
    )
    assert policy == Policy()
    for text in [
        "销量增长超过10%且售价低于30",
        "利润率超过12%利润率超过14%",
        "推荐0款",
    ]:
        with pytest.raises(ValueError):
            interpret(text, policy)
    p = parse(sample(1), "t.csv", "演示样本")["items"][0]
    assert not trend(dict(p, prior=100, sales=130), policy)["pass_growth"]
    assert trend(dict(p, prior=0), policy)["growth"] is None
    assert not compete(dict(p, sellers=51), policy)["pass_sellers"]
    assert not supply(dict(p, moq=1000), policy)["pass_supply"]
    assert market([p])[p["category"]]["top3"] == 100


@pytest.fixture
def client(tmp_path, monkeypatch):
    from backend import agents, main, store
    from fastapi.testclient import TestClient

    monkeypatch.setattr(store, "DB", tmp_path / "research.db")
    monkeypatch.setattr(agents, "URL", "")
    with TestClient(main.app) as c:
        yield c


def research_run(client):
    files = {"file": ("research.csv", sample(), "text/csv")}
    data = {"site": "US", "source": "FastMoss"}
    preview = client.post("/api/research/parse", data=data, files=files).json()
    assert preview["count"] == 1000 and preview["source"] == "演示样本"
    data.update(policy="{}", fingerprint="invalid")
    assert client.post("/api/research/run", data=data, files=files).status_code == 409
    data["fingerprint"] = preview["fingerprint"]
    res = client.post("/api/research/run", data=data, files=files).json()
    assert client.post("/api/research/run", data=data, files=files).json() == {
        "id": res["id"],
        "reused": True,
    }
    return "/api/research/" + res["id"]


def test_research_review(client, monkeypatch):
    from backend import security

    path = research_run(client)
    review = path + "/decision"
    report = client.get(path + "?site=US").json()
    assert report["counts"]["推荐"] == 10 and len(report["rows"]) == 20
    assert sum(report["counts"].values()) == 1000
    assert client.get(path + "?site=DE").status_code == 404
    assert client.get(path + "?site=US&page=50").json()["rows"][0]["status"] == "未通过"
    payload = dict(site="US", sku=report["rows"][0]["product"]["sku"], op="提报")
    assert (
        client.post(
            review, json=dict(payload, sku=report["rows"][-1]["product"]["sku"])
        ).status_code
        == 409
    )
    assert client.post(review, json=payload).is_success
    assert len(client.get("/api/state?site=US").json()["proposals"]) == 1
    assert client.post(review, json=payload).status_code == 409
    with monkeypatch.context() as m:
        m.setattr(
            security,
            "identity",
            lambda req: dict(
                username="operator", sites=["US"], local=False, role="operator"
            ),
        )
        assert (
            client.post(review, json=dict(payload, op="批准", note="测试")).status_code
            == 403
        )
        assert client.get(path + "?site=DE").status_code == 403
    assert client.post(review, json=dict(payload, op="批准")).status_code == 422
    assert client.post(review, json=dict(payload, op="批准", note="仅测试")).is_success
    assert client.post(
        review, json=dict(payload, op="复盘", units=10, net=73.2, note="隔离测试")
    ).is_success
    assert (
        client.get(path + "?site=US&status=立项记录").json()["rows"][0]["project"][
            "status"
        ]
        == "已复盘"
    )
    assert not client.get("/api/state?site=US").json()["proposals"]
    from openpyxl import load_workbook

    export = client.get(path + "/report?site=US")
    wb = load_workbook(BytesIO(export.content), read_only=True)
    assert len(wb.sheetnames) == 6
    assert sum(1 for _ in wb["候选明细"].values) == 1001
    assert list(wb["审核复盘"].values)[1][9] == 73.2
    assert client.get(path + "/report?site=GB").status_code == 404
    wb.close()


def test_workforce_validation(tmp_path, monkeypatch):
    import shutil
    from backend import workforce

    folder = tmp_path / "team"
    shutil.copytree(workforce.TEAM, folder)
    monkeypatch.setattr(workforce, "TEAM", folder)
    original = workforce.configuration()
    assert len(original["roles"]) == 6
    for path, a, b in [
        ("AGENTS.md", "true", "false"),
        ("skills/profit/SKILL.md", "25", "50"),
        ("roles/lead.md", "generate_product_report", "approve"),
        ("sop/selection.md", "manager", "operator"),
    ]:
        p = folder / path
        text = p.read_text("utf8")
        p.write_text(text.replace(a, b), "utf8")
        with pytest.raises(ValueError, match="校验失败"):
            workforce.configuration()
        p.write_text(text, "utf8")


def test_mcp_stdio():
    import asyncio
    import sys
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from backend.workforce import TOOLS

    async def check():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "backend.research_mcp"],
            env={"SAIL_OLLAMA": "", "LANGSMITH_TRACING": "false"},
        )
        async with (
            stdio_client(params) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert {t.name for t in tools} == {"search_products", *TOOLS.values()}
            for tool in tools:
                assert tool.annotations.readOnlyHint
                args = {"csv_text": sample(40).decode("utf-8-sig")}
                if "sku" in tool.inputSchema["properties"]:
                    args["sku"] = "DEMO-0001"
                result = await session.call_tool(tool.name, args)
                assert not result.isError and result.structuredContent is not None, (
                    tool.name,
                    result.content,
                )
                if tool.name == "calculate_profit":
                    assert result.structuredContent["profit"] is not None
                if tool.name == "generate_product_report":
                    assert sum(result.structuredContent["counts"].values()) == 40

    asyncio.run(asyncio.wait_for(check(), 60))


def test_google_trends_join():
    from backend.sourcing_io import attach_trends
    from datetime import date, timedelta

    data = parse(sample(5), "t.csv", "演示样本")
    old = data["fingerprint"]
    csv = "Category: All\n\nWeek,packing cubes: (US)\n" + "".join(
        f"{date(2025, 1, 5) + timedelta(weeks=i)},{10 * i}\n" for i in range(8)
    )
    attach_trends(data, csv.encode())
    assert data["external"]["matched"] == 1 and old != data["fingerprint"]
    row = data["items"][0]
    assert row["trend_prev"] == 15 and row["trend"] == 55
    with pytest.raises(ValueError):
        attach_trends(data, csv.replace("packing cubes", "unmatched").encode())
    with pytest.raises(ValueError):
        attach_trends(data, csv.replace("2025-01-05", "2025-01-01").encode())


def test_unrounded_scenario_and_missing_inputs():
    from backend import selection as calc, research

    p = parse(sample(1), "test.csv", "演示样本")["items"][0]
    p.update(
        price=29.99,
        cost=6.5,
        domestic=0.5,
        freight=3.2,
        storage=0.8,
        other=0.5,
        commission=12,
        ads=15,
        returns=4,
        sales=200,
        prior=100,
        ontime=97,
    )
    assert calc.money(100 * calc.unit_net(p)) == 919.31
    candidates = [
        dict(p, sku=str(i), **patch)
        for i, patch in enumerate(
            [
                {"prior": 0},
                {"ads": None},
                {"risk": "禁止"},
                {"trend": None},
                {"sellers": None},
                {"lead": 100},
                {"risk": "待核实"},
            ]
        )
    ]
    result = research.analyze(candidates, calc.Policy(), research.configuration())
    assert "推荐" not in result["counts"]
    assert all(x["reasons"] for x in result["rows"])
    assert result["counts"] == {"待补全": 5, "未通过": 2}


def test_excel_export_text_safety(client):
    from openpyxl import load_workbook

    raw = sample(2).decode("utf-8-sig").replace("旅行收纳袋", "=2+3")
    files = {"file": ("upload.csv", raw.encode(), "text/csv")}
    data = {"site": "US", "source": "通用"}
    preview = client.post("/api/research/parse", files=files, data=data).json()
    data.update(policy="{}", fingerprint=preview["fingerprint"])
    study = client.post("/api/research/run", files=files, data=data).json()["id"]
    book = load_workbook(
        BytesIO(client.get(f"/api/research/{study}/report?site=US").content)
    )
    assert any(
        c.value.startswith("=2+3") and c.data_type == "s"
        for c in book["候选明细"]["B"][1:]
    )
    assert all(c.data_type != "f" for ws in book for row in ws for c in row)


def test_model_cannot_approve_or_rewrite_score(monkeypatch):
    from backend import research, agents

    result = {
        "rows": [
            dict(
                rank=1,
                status="推荐",
                dimensions={},
                finance={"scenarios": [-1, 1, 3]},
                trend={"delta": 3},
                score=88,
            )
        ]
    }
    monkeypatch.setattr(agents, "infer", lambda *a, **kw: '{"1":"批准"}')
    assert "保留规则" in research.local_review(result)
    assert "advice" not in result["rows"][0]
    monkeypatch.setattr(agents, "infer", lambda *a, **kw: '{"1":"profit"}')
    assert "复核前" in research.local_review(result)
    assert "降价" in result["rows"][0]["advice"]
    assert result["rows"][0]["score"] == 88 and result["rows"][0]["status"] == "推荐"


def test_excel_small_currency_rate():
    h = ["sku", "name", "category", "price", "currency", "sales", "fx"]
    row = ["V001", "商品", "日用", 75000, "VND", 200, 0.000039]
    assert parse(book([h, row]), "cost.xlsx", "通用")["items"][0]["fx"] == 0.000039
    with pytest.raises(ValueError, match="第 2 行"):
        parse(book([h, row[:-1] + [1e-9]]), "cost.xlsx", "通用")


def test_report_safe_for_pasted_control_characters(client):
    from openpyxl import load_workbook

    files = {"file": ("bad\uffffname.csv", sample(1), "text/csv")}
    data = {"site": "US", "source": "通用"}
    preview = client.post("/api/research/parse", files=files, data=data).json()
    data.update(policy="{}", fingerprint=preview["fingerprint"])
    uid = client.post("/api/research/run", files=files, data=data).json()["id"]
    result = client.get(f"/api/research/{uid}/report?site=US")
    assert result.status_code == 200
    wb = load_workbook(BytesIO(result.content))
    assert wb.worksheets[0]["B2"].value == "bad�name.csv"


COMMAND = "帮我分析美国站最近30天的商品数据，找出销量增长超过30%、预计净利率超过20%、竞争较低的10款商品，分析供应链风险，生成选品报告并提交人工审核。"


def test_mission_scope_and_grammar(client, monkeypatch):
    from backend.mission import Command, plan
    from backend import security

    url = "/api/selection/run"
    data = {"text": COMMAND, "site": "US"}
    assert (
        client.post(url, json=data).status_code == 422
    )  # No implicit sample outside demo.
    assert plan(Command(**data)).sellers == 50
    assert (
        plan(
            Command(
                site="US",
                text=COMMAND.replace("竞争较低", "卖家不超过15家").replace(
                    "10款", "3款"
                ),
            )
        ).top
        == 3
    )
    for bad in (
        "不要" + COMMAND,
        COMMAND + "自动批准",
        COMMAND.replace("30天", "7天"),
        COMMAND.replace("美国站", "英国站"),
        COMMAND.replace("10款", "0款"),
        COMMAND.replace("提交", "不要提交"),
    ):
        assert client.post(url, json=dict(data, text=bad)).status_code == 422
    assert not client.get("/api/research?site=US").json()
    monkeypatch.setattr(
        security,
        "identity",
        lambda req: dict(username="v", role="viewer", sites=["US"]),
    )
    assert client.post(url, json=data).status_code == 403
    assert client.get("/api/selection/overview?site=GB").status_code == 403


def test_mission_transaction_snapshot_and_replay(client, monkeypatch):
    from backend import mission
    from openpyxl import load_workbook

    uid = research_run(client).split("/")[-1]
    data = dict(site="US", text=COMMAND, study=uid)
    url = "/api/selection/run"
    monkeypatch.setenv("SAIL_SELECTION_QWEN", "1")
    monkeypatch.setattr(
        mission,
        "infer",
        lambda metrics, sources: (
            {"priority": "profit", **{str(m["rank"]): "supply" for m in metrics}},
            260,
            86,
        ),
    )
    with monkeypatch.context() as failed:

        def broken(*args):
            raise ValueError("报告生成失败")

        failed.setattr(mission, "workbook", broken)
        assert client.post(url, json=data).status_code == 422
        assert not client.get("/api/state?site=US").json()["proposals"]
        assert len(client.get("/api/research?site=US").json()) == 1
    ret = client.post(url, json=data).json()
    assert ret["pending"] == 10 and not ret["reused"]
    assert ret["mission"]["review"]["status"] == "ok"
    assert any("选品" in s["title"] for s in ret["mission"]["knowledge"]["sources"])
    assert client.post(url, json=data).json()["reused"]
    path = "/api/selection/" + ret["id"] + "/snapshot?site="
    assert client.get(path + "GB").status_code == 404
    content = client.get(path + "US").content
    excel = load_workbook(BytesIO(content), read_only=True)
    assert len(list(excel["审核复盘"].values)) == 11
    assert list(excel["审核复盘"].values)[1][2] == "待立项"
    assert any("选品规范" in str(r[0]) for r in excel["来源与口径"].values)
    excel.close()
    tasks = client.get("/api/state?site=US").json()["proposals"]
    assert len(tasks) == 10 and all(t["status"] == "待立项" for t in tasks)
    path2 = "/api/research/" + ret["id"] + "/decision"
    details = dict(site="US", sku=tasks[0]["sku"], note="隔离测试")
    assert (
        client.post(path2, json=dict(details, op="复盘", units=5, net=1)).status_code
        == 409
    )
    trial = dict(details, op="试销", units=10)
    assert client.post(path2, json=trial).status_code == 409
    assert client.post(path2, json=dict(details, op="批准")).is_success
    assert (
        client.post(path2, json=dict(details, op="复盘", units=5, net=1)).status_code
        == 409
    )
    assert client.post(path2, json=dict(trial, units=0)).status_code == 422
    assert client.post(path2, json=trial).is_success
    assert client.post(path2, json=trial).status_code == 409
    assert client.get("/api/selection/overview?site=US").json()["counts"]["试销中"] == 1
    assert (
        client.post(path2, json=dict(details, op="复盘", units=11, net=1)).status_code
        == 422
    )
    assert client.post(path2, json=dict(details, op="复盘", units=5, net=1)).is_success
    assert client.post(url, json=data).json()["pending"] == 9
    assert client.get(path + "US").content == content
    latest = load_workbook(
        BytesIO(client.get("/api/research/" + ret["id"] + "/report?site=US").content),
        read_only=True,
    )
    assert any(
        row[2] == "已复盘" and row[14] == 10 and row[8] == 5
        for row in latest["审核复盘"].values
    )
    latest.close()
    overview = client.get("/api/selection/overview?site=US").json()
    assert overview["counts"] == {"已复盘": 1, "待立项": 9}
    assert overview["latest"]["id"] == ret["id"]


def test_mission_conflicts_and_untrusted_model(client, monkeypatch):
    from backend import mission

    monkeypatch.setenv("SAIL_DEMO_V32", "1")
    monkeypatch.setenv("SAIL_SELECTION_QWEN", "1")
    monkeypatch.setattr(mission, "infer", lambda *a: ({"priority": "批准"}, 3, 4))
    url = "/api/selection/run"

    def run(q):
        return client.post(url, json=dict(site="US", text=q)).json()

    one = run(COMMAND.replace("10款", "1款"))
    assert one["mission"]["review"]["status"] == "fallback" and one["pending"] == 1
    rest = run(COMMAND)
    assert rest["pending"] == 9 and len(rest["mission"]["skipped"]) == 1
    empty = run(COMMAND.replace("20%", "99%"))
    assert empty["pending"] == 0 and empty["mission"]["review"]["status"] == "empty"
    assert len(client.get("/api/state?site=US").json()["proposals"]) == 10
