"""Printable, formula-free XLSX export of an immutable study and its review snapshot."""

from io import BytesIO
import json
import re
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from .selection import FIXED, RATES
from .sourcing_io import NAMES


# XML 1.0 excludes some controls that a pasted note or filename can contain.
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def workbook(study, projects):
    title = study["title"]
    meta = json.loads(study["summary"])
    cfg = meta["config"]
    report = json.loads(study["result"])
    wb = Workbook(write_only=True)
    names = iter(cfg["sheets"])

    def table(header, widths, data):
        ws = wb.create_sheet(next(names))
        ws.freeze_panes = "B2"
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.print_title_rows = "1:1"
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width

        def append(values, head=False):
            row = []
            for v in values:
                if isinstance(v, str):
                    v = _INVALID_XML.sub("�", v)
                cell = WriteOnlyCell(ws, value=v)
                if isinstance(v, str):
                    cell.data_type = "s"
                if head:
                    cell.font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF")
                    cell.fill = PatternFill("solid", fgColor="204AAD")
                    cell.alignment = Alignment(vertical="center")
                elif isinstance(v, float):
                    cell.number_format = "#,##0.00;[Red]-#,##0.00;0.00"
                row.append(cell)
            ws.append(row)

        ws.row_dimensions[1].height = 26
        append(header, True)
        n = 1
        for record in data:
            append(record)
            n += 1
        ws.auto_filter.ref = f"A1:{get_column_letter(len(header))}{n}"

    def overview():
        yield ["调研文件", title]
        yield ["来源与站点", study["source"] + " · " + study["site"]]
        yield ["生成记录", study["created"] + " · " + study["author"]]
        yield [
            "适用范围",
            "仅代表导入样本，演示样本不代表真实市场表现。金额以美元计，百分比以百分点列示。",
        ]
        yield ["复核模式", meta.get("engine", "规则测算")]
        yield ["候选数量", meta["count"]]
        for status in ("推荐", "候补", "待补全", "未通过"):
            yield [status, meta["counts"].get(status, 0)]
        yield [
            "筛选条件",
            "增长率 > {growth}% · 利润率 > {margin}% · 卖家 ≤ {sellers} · 交期 ≤ {lead} 天 · 准时率 ≥ {ontime}% · 前 {top} 款".format(
                **meta["policy"]
            ),
        ]
        yield [
            "硬性条件",
            "合规通过，热度及成本完整，起订量不高于近 30 天销量。按未舍入利润率和增长率筛选。",
        ]
        if task := meta.get("mission"):
            yield ["选品指令", task["text"]]
            yield ["数据窗口", "导入表近30天销量与前30天销量，同类卖家数代表竞争强度"]
            yield ["模型复核", task["review"].get("priority", meta["engine"])]
            yield [
                "送审时快照",
                f"新增 {task['submitted']} 款待审核，跳过 {len(task['skipped'])} 款已有项目。未自动审批。",
            ]
        yield ["推荐清单", "立项须人工审核。空白金额代表数据不足或无法达到目标。"]
        for r in report["rows"]:
            if r["status"] == "推荐":
                p = r["product"]
                yield [
                    f"第 {r['rank']} 名 · {p['sku']}",
                    f"{p['name']} · {r['score']} 分 · 预计单件利润 USD {r['finance']['profit']} · 首批货值 USD {r['supply']['capital']} "
                    + r.get("advice", ""),
                ]

    table(["远帆 AI · 新品立项", "调研结果与决策边界"], [32, 125], overview())

    def candidates():
        for r in report["rows"]:
            p = r["product"]
            f = r["finance"]
            yield [
                p["sku"],
                p["name"],
                p["category"],
                r["status"],
                r.get("rank"),
                r["score"],
                p["sales"],
                p["prior"],
                r["trend"]["growth"],
                p["sellers"],
                f["profit"],
                f["margin"],
                p["moq"],
                p["lead"],
                p["ontime"],
                r["supply"]["capital"],
                p["risk"],
                p["keyword"],
                p["trend_prev"],
                p["trend"],
                p["issue"],
                "、".join(r["reasons"]),
                p["line"],
                *[
                    r["dimensions"].get(k)
                    for k in ("market", "trend", "competition", "profit", "supply")
                ],
            ]

    table(
        "编码 名称 类目 结论 排名 综合分 本期销量 上期销量 增长率% 卖家数 净利USD 净利率% 起订量 交期 准时率% 首批货值USD 合规状态 关键词 上期热度 本期热度 差评摘要 未推荐原因 原始行 需求分 趋势分 竞争分 利润分 供货分".split(),
        [22, 34, 20, 14, 10, 12] + [15] * 11 + [28, 14, 14, 42, 65, 12] + [12] * 5,
        candidates(),
    )
    table(
        [
            "样本类目",
            "商品数",
            "销量",
            "前三款占比%",
            "可计价款数",
            "中位价USD",
            "常见差评摘要",
        ],
        [26, 15, 16, 18, 16, 18, 70],
        (
            [
                k,
                m["count"],
                m["sales"],
                m["top3"],
                m["priced"],
                m["median"],
                "、".join(f"{x} × {n}" for x, n in m["issues"]),
            ]
            for k, m in report["market"].items()
        ),
    )

    def finance():
        for r in report["rows"]:
            p = r["product"]
            f = r["finance"]
            yield [
                p["sku"],
                p["currency"],
                p["fx"],
                p["price"],
                *[p[k] for k in (*FIXED, *RATES)],
                f.get("price_usd"),
                f.get("break_even"),
                f.get("max_ads"),
                f.get("max_purchase"),
                *f.get("scenarios", [None] * 3),
            ]

    table(
        [
            "编码",
            "原币",
            "折美元汇率",
            "售价原币",
            *[NAMES[k] + "原币" for k in FIXED],
            *[NAMES[k] + "%" for k in RATES],
            "售价USD",
            "保本价USD",
            "保本广告率%",
            "采购上限USD",
            "降价10%净利",
            "原价净利",
            "涨价10%净利",
        ],
        [22] + [17] * 18,
        finance(),
    )

    def reviews():
        for p in projects:
            a = json.loads(p["actual"] or "{}")
            trial = a.get("trial") or {}
            yield [
                p["sku"],
                p["name"],
                "试销中" if trial and p["status"] == "已立项" else p["status"],
                p["author"],
                p["created"],
                p["reviewer"],
                p["reviewed"],
                p["note"],
                a.get("units"),
                a.get("net"),
                a.get("expected"),
                a.get("note"),
                a.get("owner"),
                p["updated"],
                trial.get("units"),
                trial.get("created"),
                trial.get("owner"),
                trial.get("note"),
            ]

    table(
        "编码 名称 状态 提报人 提报时间 审核人 审核时间 审核依据 实际销量 实际净利USD 同销量预计净利USD 复盘结论 复盘人 复盘时间 试销件数 登记时间 登记人 试销说明".split(),
        [22, 32, 15, 15, 25, 15, 25, 55, 15, 18, 25, 55, 18, 25, 15, 25, 18, 55],
        reviews(),
    )
    evidence = [
        ["文件 SHA-256", meta["sha256"]],
        ["规则版本", cfg["version"]],
        ["配置 SHA-256", cfg["digest"]],
        ["去重 / 空行", f"{meta['duplicates']} / {meta['blank']}"],
        [
            "利润公式",
            "(原币售价 × (1 − 佣金率 − 广告费率 − 退货损失率) − 固定成本合计) × 汇率",
        ],
        ["供货分", "准时率 50% · 交期分 25% · 起订量压力 25%"],
        ["排序", "综合分降序，销量降序，编码升序"],
    ]
    if meta.get("external"):
        evidence.append(["外部热度", json.dumps(meta["external"], ensure_ascii=False)])
    for role in cfg["roles"]:
        evidence.append(
            [
                role["role"],
                role["task"]
                + " 权重 "
                + str(cfg["weights"].get(role["skill"], 0))
                + "%",
            ]
        )
    if task := meta.get("mission"):
        evidence.append(["检索方式", task["knowledge"]["mode"]])
        for doc in task["knowledge"]["sources"]:
            evidence.append([doc["title"], doc["snippet"]])
            evidence.append(["引用片段", doc["chunk_id"]])
        evidence.append(["任务追踪", task["trace"]])
    evidence.extend([k, NAMES.get(v, "忽略")] for k, v in meta["mapping"].items())
    table(["源字段或口径", "标准字段及依据"], [36, 122], evidence)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
