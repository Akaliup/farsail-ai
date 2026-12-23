const Guide = lazy(() =>
  import("./Quality").then((m) => ({ default: m.Guide })),
);
const Quality = lazy(() =>
  import("./Quality").then((m) => ({ default: m.Quality })),
);
import { lazy, Suspense } from "react";
const Research = lazy(() =>
  import("./Research").then((m) => ({ default: m.Research })),
);
import { RunFeed } from "./RunFeed";
import { MemoryPage, Inbox, RadarPage } from "./Operations";
import { Knowledge } from "./Knowledge";
import { Forecast } from "./Forecast";
import { Copilot, QueryResults } from "./Copilot";
import { Access, Traces, Lessons } from "./Access";
import { roles } from "./lib";
import { useRef, useState } from "react";
import {
  ArrowDownWideNarrow,
  ArrowRight,
  ChartNoAxesColumn,
  ChevronRight,
  CircleCheck,
  CircleAlert,
  Copy,
  Download,
  FileText,
  ListFilter,
  LoaderCircle,
  Minus,
  PackagePlus,
  Plus,
  Search,
  Sparkles,
  Star,
  Tags,
  Upload,
} from "lucide-react";
import {
  api,
  agentNames,
  csv,
  download,
  modelLabel,
  number,
  pct,
  sites,
  sum,
  time,
  usd,
  type AppCtx,
  type Row,
} from "./lib";
import { AgentIcon, Empty, Product, Select } from "./Dashboard";
import { Facts } from "./Drawer";
import { Planning } from "./Planning";
import { Inventory, Leaders, Spend, replenishment } from "./Highlights";
type Props = { c: AppCtx };
function Agents({ c }: Props) {
  const { runs } = c.data;
  return (
    <>
      <section className="card">
        <div className="sectionHead">
          <h2>分析团队</h2>
          <button
            className="link"
            onClick={() =>
              document.getElementById("trace-panel")?.scrollIntoView({
                behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
                  ? "instant"
                  : "smooth",
              })
            }
          >
            查看调用追踪 <ArrowRight size={15} />
          </button>
        </div>
        <div className="team">
          {agentNames.map((a, i) => (
            <button
              key={a}
              disabled={c.data.readonly}
              onClick={() => c.show("new", { focus: a })}
            >
              <AgentIcon name={a} />
              <b>{a}</b>
              <small>
                {
                  [
                    "需求预测与补货",
                    "评估广告效率",
                    "比价与利润测算",
                    "提炼低星痛点",
                    "检查标题质量",
                  ][i]
                }
              </small>
            </button>
          ))}
        </div>
      </section>
      <section className="card">
        <div className="sectionHead">
          <h2>协作记录</h2>
          <small>最近 100 次任务</small>
        </div>
        {runs
          .filter((r) => r.status === "运行中" && r.attempts != null)
          .map((r) => (
            <RunFeed key={r.id} c={c} run={r} />
          ))}
        {runs.map((r) => (
          <button className="run" key={r.id} onClick={() => c.show("run", r)}>
            <div className="inline">
              <b>
                #{r.id} · {r.focus}
              </b>
              <span className="badge">{r.status}</span>
              <small>{time(r.created)}</small>
            </div>
            <p>{r.summary || "分析正在后台运行，页面将自动更新"}</p>
            <div className="flex">
              <small>
                {r.engine || r.sku || "全部商品"}　{r.trace.length} 个分析节点　
                {r.elapsed / 1000} s
              </small>
              <span className="link">
                查看过程
                <ChevronRight size={14} />
              </span>
            </div>
          </button>
        ))}
        {!runs.length && <Empty>暂无协作记录</Empty>}
      </section>
    </>
  );
}
function Products({ page, c }: { page: string; c: AppCtx }) {
  const inv = page === "库存与采购",
    ad = page === "广告分析",
    cfg = c.data.settings;
  const [q, setQ] = useState(""),
    [risk, setRisk] = useState("all"),
    [sort, setSort] = useState(inv ? "cover" : ad ? "ad" : "");
  const queue = new Map<string, Row>();
  for (const d of c.data.decisions)
    if (["待审批", "待执行"].includes(d.status) && !queue.has(d.sku))
      queue.set(d.sku, d);
  const Mark = inv ? PackagePlus : ad ? ChartNoAxesColumn : Tags;
  const flagged = (p: Row) =>
    inv
      ? (replenishment(p, cfg.safety) ?? 0) > 0
      : ad
        ? p.acos == null
          ? p.ad > 0
          : p.acos > cfg.acos
        : p.rival && p.price > p.rival * 1.1;
  const summary = {
    c,
    count: c.data.items.filter(flagged).length,
    filtered: risk === "risk",
    toggle: () => {
      setQ("");
      setRisk(risk === "all" ? "risk" : "all");
    },
  };
  const items = c.data.items.filter(
    (p) =>
      (p.name + p.sku).toLowerCase().includes(q.toLowerCase()) &&
      (risk === "all" ||
        (risk === "attention"
          ? p.signals.length > 0
          : risk === "work"
            ? queue.has(p.sku)
            : flagged(p))),
  );
  if (sort)
    items.sort((a, b) =>
      sort === "cover"
        ? (a.cover ?? Infinity) - (b.cover ?? Infinity)
        : (b[sort] ?? -Infinity) - (a[sort] ?? -Infinity),
    );
  const labels = inv
    ? ["可售库存", "在途", "日均订单", "覆盖天数", "采购交期", "建议补货"]
    : ad
      ? ["广告花费", "销售额", "ACoS", "转化率", "净利润", "效率"]
      : ["销售额", "订单量", "净利润", "库存", "经营风险", "处理进度"];
  function values(p: Row) {
    const need = replenishment(p, cfg.safety);
    return inv
      ? [
          p.stock,
          p.inbound,
          p.velocity ?? "—",
          p.cover == null ? "—" : p.cover + " 天",
          p.lead + " 天",
          need != null ? need + " 件" : "—",
        ]
      : ad
        ? [
            usd(p.ad),
            usd(p.revenue),
            pct(p.acos),
            pct(p.conversion),
            usd(p.profit),
            !p.samples
              ? "缺日报"
              : !p.ad
                ? "无花费"
                : p.acos == null
                  ? "归因待查"
                  : flagged(p)
                    ? "超出目标"
                    : "达标",
          ]
        : [
            usd(p.revenue),
            p.orders,
            usd(p.profit),
            p.stock,
            p.signals[0]?.label || "暂无异常",
            queue.get(p.sku)?.status || "无待办",
          ];
  }
  function cell(p: Row, i: number, v: string | number) {
    if (inv && i === 3 && p.cover != null) {
      const target = p.lead + cfg.safety;
      return (
        <div
          className="coverage"
          title={`可售库存覆盖 ${p.cover} 天 · 目标 ${target} 天（不含在途）`}
        >
          {v}
          <span>
            <i
              style={{
                width: Math.min(100, (100 * p.cover) / target) + "%",
                backgroundColor: p.cover < p.lead ? "#ee8751" : undefined,
              }}
            />
          </span>
        </div>
      );
    }
    if (!inv && !ad && i === 4)
      return (
        <span
          className={
            p.signals.length
              ? p.signals[0].priority === 3
                ? "v3red"
                : "v3amber"
              : ""
          }
          title={p.signals.map((s: Row) => s.detail).join(" · ")}
        >
          {v}
          {p.signals.length > 1 ? " +" + (p.signals.length - 1) : ""}
        </span>
      );
    if (i !== 5) return v;
    if (inv)
      return flagged(p) ? (
        <span className="signal attention">
          <PackagePlus size={15} />
          {v}
        </span>
      ) : (
        <span className="noNeed">{v}</span>
      );
    if (ad) {
      const Status = !p.ad ? Minus : flagged(p) ? CircleAlert : CircleCheck;
      return (
        <span
          className={
            "signal " +
            (!p.ad ? "neutral" : flagged(p) ? "attention" : "positive")
          }
        >
          <Status size={14} />
          {v}
        </span>
      );
    }
    const task = queue.get(p.sku);
    return task ? (
      <button
        className="link"
        onClick={(e) => {
          e.stopPropagation();
          c.show("decision", task);
        }}
      >
        {v}
        <ChevronRight size={13} />
      </button>
    ) : (
      <small>{v}</small>
    );
  }
  return (
    <>
      {c.data.items.length > 0 &&
        (inv ? (
          <Inventory {...summary} />
        ) : ad ? (
          <Spend {...summary} />
        ) : (
          <Leaders c={c} />
        ))}
      <section className="card analysisTable">
        <div className="sectionHead">
          <h2>
            <Mark size={19} className="sectionMark" />
            {inv ? "补货测算" : ad ? "广告表现" : "商品表现"}{" "}
            <em>{items.length}</em>
          </h2>
          {inv && items.length > 0 && (
            <button
              className="link right"
              onClick={() => window.dispatchEvent(new Event("sail:forecast"))}
            >
              预测与回测 <ArrowRight size={15} />
            </button>
          )}
          <button
            className="btn"
            disabled={!items.length}
            onClick={() =>
              csv(
                page,
                [
                  "商品",
                  "SKU",
                  ...labels,
                  ...(ad || inv ? [] : ["售价", "竞品价", "价格偏差"]),
                ],
                items.map((p) => [
                  p.name,
                  p.sku,
                  ...values(p),
                  ...(ad || inv
                    ? []
                    : [
                        p.price,
                        p.rival || "",
                        p.rival ? pct((p.price / p.rival - 1) * 100) : "",
                      ]),
                ]),
              )
            }
          >
            <Download size={15} />
            导出
          </button>
        </div>
        <div className="filters">
          <div className="inputWrap">
            <Search size={16} />
            <input
              placeholder="搜索商品或 SKU"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
          <Select
            label="筛选状态"
            icon={<ListFilter size={15} />}
            value={risk}
            items={{
              all: "全部商品",
              attention: "存在风险",
              work: "有待办",
              risk: inv ? "需要补货" : ad ? "需要复核" : "高于竞品 10%",
            }}
            change={setRisk}
          />
          <Select
            label="排序"
            icon={<ArrowDownWideNarrow size={15} />}
            value={sort}
            items={{
              "": "销售额降序",
              profit: "利润降序",
              orders: "订单降序",
              ad: "广告花费降序",
              acos: "ACoS 降序",
              cover: "库存覆盖升序",
            }}
            change={setSort}
          />
        </div>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>商品</th>
                {labels.map((x) => (
                  <th key={x}>{x}</th>
                ))}
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((p) => (
                <tr key={p.sku} onClick={() => c.show("product", p)}>
                  <td>
                    <Product p={p} />
                  </td>
                  {values(p).map((v, i) => (
                    <td data-field={labels[i]} key={i}>
                      {cell(p, i, v)}
                    </td>
                  ))}
                  <td>
                    <button className="link">
                      详情
                      <ChevronRight size={15} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!items.length && (
          <Empty
            action={
              c.data.items.length ? (
                <button
                  className="link"
                  onClick={() => {
                    setQ("");
                    setRisk("all");
                  }}
                >
                  清除筛选
                </button>
              ) : (
                <button className="link" onClick={() => c.go("数据管理")}>
                  导入数据
                </button>
              )
            }
          >
            暂无匹配商品
          </Empty>
        )}
        <p className="foot">
          {inv
            ? "按历史回测选出的模型预测交期与安全期内的需求（安全期 " +
              cfg.safety +
              " 天），扣除库存和在途后按整箱 10 件取整。可售天数按近 14 天日均订单估算。"
            : ad
              ? "ACoS = 广告花费 ÷ 广告归因销售额，当前站点目标 " +
                cfg.acos +
                "%。有花费但归因销售额为零时，先核对归因窗口和报表同步。"
              : "风险按优先级展示，点击商品查看售价、竞品价、评论与决策时间线。"}
        </p>
      </section>
    </>
  );
}
function Studio({ c }: Props) {
  const { items, drafts } = c.data;
  const [kind, setKind] = useState("英文 Listing"),
    [goal, setGoal] = useState(""),
    [filter, setFilter] = useState("低星评论"),
    [selected, setSelected] = useState<number>();
  const p = items.find((p) => p.sku === c.sku) || items[0];
  if (!p)
    return (
      <div className="card">
        <Empty>请先导入商品</Empty>
      </div>
    );
  const list = drafts.filter((x) => x.sku === p.sku),
    draft = list.find((x) => x.id === selected) || list[0];
  const checks: string[] = [];
  if (draft?.kind === "英文 Listing") {
    const gaps = draft.body.match(/\[verify\]/gi)?.length || 0;
    if (gaps) checks.push(`有 ${gaps} 处 [verify] 占位符需要补充商品事实`);
    const claims = draft.body.match(
      /eye strain|certified|guaranteed|best seller|#1|clinically|waterproof|non-toxic|100%/gi,
    );
    if (claims)
      checks.push(
        "请核实以下表述的证据，无法核实请删除相关措辞 · " +
          [...new Set(claims)].join("、"),
      );
  }
  const reviews = p.reviews.filter(
    (x: Row) => filter !== "低星评论" || x.rating <= 3,
  );
  return (
    <>
      <section className="card pad stack">
        <div className="flex">
          <h2>内容工作台</h2>
          <Select
            label="选择商品"
            value={p.sku}
            items={Object.fromEntries(items.map((x) => [x.sku, x.name]))}
            change={(sku) => {
              setGoal("");
              setSelected(undefined);
              c.pick(sku);
            }}
          />
        </div>
        <p>{p.title}</p>
        <div className="tabs">
          {["英文 Listing", "评论分析", "客服回复"].map((k) => (
            <button
              className={kind === k ? "chosen" : ""}
              key={k}
              onClick={() => setKind(k)}
            >
              {k}
            </button>
          ))}
        </div>
        <textarea
          aria-label="创作要求"
          placeholder={
            kind === "客服回复"
              ? "输入客户反馈与处理要求，生成英文回复草稿"
              : "输入补充要求、产品事实或希望重点分析的问题"
          }
          value={goal}
          onChange={(e) => setGoal(e.target.value)}
          maxLength={500}
        />
        <div className="flex">
          <small>基于近 30 天评论与知识库 · 草稿需人工核对</small>
          <button
            className="btn primary"
            disabled={c.busy || c.data.readonly}
            onClick={() =>
              c.act(async () => {
                await api("compose", {
                  site: c.data.site,
                  sku: p.sku,
                  focus: kind,
                  goal,
                });
                await c.reload();
                setSelected(undefined);
                c.notify("已保存至草稿记录");
              })
            }
          >
            {c.busy ? (
              <LoaderCircle size={16} className="spin" />
            ) : (
              <Sparkles size={16} />
            )}
            {c.busy ? "正在生成" : "生成草稿"}
          </button>
        </div>
        {draft && (
          <>
            <div className="flex">
              <h3>草稿记录</h3>
              <Select
                label="历史草稿"
                items={Object.fromEntries(
                  list.map((x) => [x.id, "#" + x.id + " " + x.kind]),
                )}
                value={String(draft.id)}
                change={(x) => setSelected(+x)}
              />
            </div>
            {!!checks.length && (
              <div className="alert" role="note">
                <b>发布前核对</b>
                {checks.map((msg) => (
                  <p key={msg}>{msg}</p>
                ))}
              </div>
            )}
            <div className="summary pre">{draft.body}</div>
            <small>
              {draft.engine}　{time(draft.created)}　{draft.refs}
            </small>
            <div className="actions">
              <button
                className="btn"
                onClick={() =>
                  c.act(async () => {
                    await navigator.clipboard.writeText(draft.body);
                    c.notify("已复制");
                  })
                }
              >
                <Copy size={15} />
                复制
              </button>
              <button
                className="btn"
                onClick={() =>
                  download(p.sku + "-" + draft.kind + ".txt", draft.body)
                }
              >
                下载草稿
              </button>
            </div>
          </>
        )}
      </section>
      <section className="card">
        <div className="sectionHead">
          <h2>
            买家反馈 <em>{reviews.length}</em>
          </h2>
          <Select
            label="评分"
            items={{ 低星评论: "低星评论", 全部评论: "全部评论" }}
            value={filter}
            change={setFilter}
          />
        </div>
        {reviews.map((r: Row, i: number) => (
          <div className="listRow" key={i}>
            <div>
              <span className="inline warn">
                <Star size={14} fill="currentColor" />
                {r.rating}
              </span>
              　{r.body}
              <small>{r.day}</small>
            </div>
            <button
              className="link"
              onClick={() => {
                setGoal(r.body);
                setKind("客服回复");
                window.scrollTo({ top: 0, behavior: "smooth" });
              }}
            >
              拟回复
            </button>
          </div>
        ))}
        {!reviews.length && <Empty>该周期没有匹配评论</Empty>}
      </section>
    </>
  );
}
function Ask({ c }: Props) {
  const [q, setQ] = useState(""),
    [res, setRes] = useState<Row>();
  function ask(text: string) {
    setQ(text);
    setRes(undefined);
    void c.act(async () => {
      setRes(
        await api("query", { site: c.data.site, text, days: c.data.days }),
      );
    });
  }
  return (
    <>
      <section className="card pad stack">
        <h2 className="inline">
          <Sparkles color="#326bff" size={20} />
          查询经营数据
        </h2>
        <p>
          支持多指标筛选、环比、商品排名和每日趋势。需要分析原因或调整预算时，打开{" "}
          <button className="link" onClick={() => c.go("运营 Copilot")}>
            运营 Copilot
          </button>
          。
        </p>
        <form
          className="actions"
          onSubmit={(e) => {
            e.preventDefault();
            ask(q);
          }}
        >
          <input
            aria-label="经营问题"
            className="grow"
            placeholder="例如 近 30 天利润最高的 5 款商品"
            maxLength={300}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <button className="btn primary" disabled={c.busy || !q.trim()}>
            查询
            <ArrowRight size={15} />
          </button>
        </form>
        <div className="actions">
          {[
            "近 30 天利润最高的 5 款商品",
            "近 7 天销售额趋势",
            "库存低于100件的商品",
            "销售额增长超过20%但净利润下降",
            "库存最低的 3 款商品",
          ].map((s) => (
            <button className="btn" key={s} onClick={() => ask(s)}>
              {s}
            </button>
          ))}
        </div>
      </section>
      {res && <QueryResults result={res} />}
    </>
  );
}
function Data({ c }: Props) {
  const file = useRef<HTMLInputElement>(null);
  const erp = useRef(false);
  const [preview, showPreview] = useState<Row>();
  const blocked =
    c.data.readonly || c.busy || !c.data.user.sites.includes("MY");
  function selectFile(useErp: boolean) {
    erp.current = useErp;
    file.current?.click();
  }
  const [error, setError] = useState("");
  const template =
    "sku,name,title,cost,price,stock,inbound,lead,rival,day,orders,revenue,profit,ad,attributed,visits,rating,review\r\n" +
    (c.data.production
      ? ""
      : "SKU-01,旅行背包,Travel Backpack,12,32,80,20,14,30," +
        c.data.end +
        ",12,384,90,20,110,118,3,The zipper sticks");
  return (
    <>
      <section className="card pad stack">
        <h2>导入经营日报</h2>
        <p>
          使用 UTF-8 CSV，每行对应一天、一个
          SKU。金额统一折算为美元，库存与在途以最新日期为准，评分和评论可留空。相同
          SKU 和日期的日报将被覆盖。
        </p>
        <div className="summary">
          导入只写入「自有数据」区。数据有变更时会重算建议，旧的待审批记录将失效。重复上传相同数据不影响审批。文件最多
          20,000 行，若有错误则整批取消。
        </div>
        <input
          hidden
          type="file"
          accept=".csv"
          ref={file}
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (!f) return;
            setError("");
            showPreview(undefined);
            void c.act(async () => {
              try {
                if (f.size > 6000000) throw Error("文件过大，请控制在 6 MB 内");
                const content = await f.text();
                if (erp.current || c.data.production) {
                  erp.current = false;
                  const result = await api("import/preview", { content });
                  showPreview({ ...result, content, name: f.name });
                  return;
                }
                const r = await api("import", { content });
                await c.reload("MY");
                c.notify(
                  r.changed === 0
                    ? "数据无变化，已保留原审批记录"
                    : "已导入 " +
                        r.changed +
                        " 条日报" +
                        (r.changed < r.count ? "，其余数据无变化" : ""),
                );
              } catch (e) {
                setError((e as Error).message);
              }
            });
          }}
        />
        <div className="actions">
          <button
            className="btn"
            onClick={() => download("商品日报模板.csv", template)}
          >
            <Download size={16} />
            下载模板
          </button>
          <button
            className="btn primary"
            disabled={
              c.data.readonly || c.busy || !c.data.user.sites.includes("MY")
            }
            onClick={() => selectFile(false)}
          >
            <Upload size={16} />
            {c.data.production ? "预览 CSV" : "导入 CSV"}
          </button>
          <button
            className="btn"
            disabled={blocked}
            onClick={() => selectFile(true)}
          >
            预览 ERP 报表
          </button>
          <button
            className="link"
            onClick={() =>
              download(
                "ERP示例.csv",
                "商品编码,商品名,英文标题,单件成本,售价,可售库存,在途,采购天数,竞品价,日期,订单量,销售额,净利润,广告费,广告归因销售额,访问量,星级,评论" +
                  template.slice(template.indexOf("\r")),
              )
            }
          >
            中文字段示例
          </button>
        </div>
        <small>
          ERP
          预览支持中文与标准英文字段自动匹配，确认后才写入自有数据。请先将金额折算为美元。
        </small>
        {preview && (
          <section className="summary stack v3box" aria-label="ERP 预览">
            <b>
              {preview.name} · {preview.products} 款商品 · {preview.count}{" "}
              条日报
            </b>
            <details className="v3detail">
              <summary>核对字段映射</summary>
              {Object.entries(preview.mapping).map(([field, key]) => (
                <p key={field}>
                  {field} → {String(key)}
                </p>
              ))}
            </details>
            {preview.sample.map((row: Row) => (
              <p key={row.sku + row.day}>
                {row.day}　{row.sku} · {row.name}　{usd(row.revenue)}
              </p>
            ))}
            <small>
              仅显示前 3 条。确认会覆盖同一商品同日的日报，变更后需重新审批。
            </small>
            <div className="actions">
              <button
                className="btn"
                disabled={c.busy}
                onClick={() => showPreview(undefined)}
              >
                放弃预览
              </button>
              <button
                className="btn primary"
                disabled={blocked}
                onClick={() =>
                  void c.act(async () => {
                    try {
                      const r = await api("import/erp", {
                        content: preview.content,
                        revision: preview.revision,
                        confirmation: preview.confirmation,
                      });
                      showPreview(undefined);
                      setError("");
                      await c.reload("MY");
                      c.notify("ERP 已导入 · 变更 " + r.changed + " 条日报");
                    } catch (e) {
                      setError((e as Error).message);
                    }
                  })
                }
              >
                确认写入自有数据
              </button>
            </div>
          </section>
        )}
        {error && <p className="alert">{error}</p>}
        <details>
          <summary>查看字段说明</summary>
          <p>
            sku 商品编码，name 商品名，title 英文标题，cost 单件成本，price
            售价，stock 可售库存，inbound 在途，lead 采购天数，rival 竞品价（0
            表示未知），day 日期 YYYY-MM-DD，orders 订单量，revenue
            销售额，profit 净利润，ad 广告费，attributed 广告归因销售额，visits
            访问量，rating 星级 1–5，review 评论。
          </p>
        </details>
      </section>
      <section className="card">
        <div className="sectionHead">
          <h2>操作日志</h2>
          <small>{sites[c.data.site]} · 最近 150 条</small>
        </div>
        {c.data.audit.map((a) => (
          <div className="listRow" key={a.id}>
            <FileText size={17} />
            <div className="grow">
              <b>{a.event}</b>
              <p>{a.body}</p>
            </div>
            <small>{time(a.created)}</small>
          </div>
        ))}
      </section>
    </>
  );
}
function Settings({ c }: Props) {
  const [cfg, set] = useState(c.data.settings);
  return (
    <section className="card pad stack">
      <h2>站点策略 · {sites[c.data.site]}</h2>
      <p>
        调整阈值会使当前站点待审批建议失效，并按最新策略重新计算。已生成的执行工单保持不变。
      </p>
      <label>
        安全库存天数
        <input
          type="number"
          min="1"
          max="90"
          value={cfg.safety}
          onChange={(e) => set({ ...cfg, safety: e.target.value })}
        />
      </label>
      <label>
        目标 ACoS（%）
        <input
          type="number"
          min=".1"
          max="100"
          step=".1"
          value={cfg.acos}
          onChange={(e) => set({ ...cfg, acos: e.target.value })}
        />
      </label>
      <label className="inline">
        <input
          type="checkbox"
          checked={!!cfg.schedule}
          onChange={(e) => set({ ...cfg, schedule: e.target.checked })}
        />
        每日 08:00 自动巡检（本地服务需运行，错过时当日补跑）
      </label>
      <button
        className="btn primary"
        disabled={c.busy || c.data.readonly || c.data.user.role === "operator"}
        onClick={() =>
          c.act(async () => {
            await api("settings", {
              ...cfg,
              site: c.data.site,
              safety: Number(cfg.safety),
              acos: Number(cfg.acos),
            });
            await c.reload();
            c.notify("策略已保存");
          })
        }
      >
        保存并重算
      </button>
      <h3>工作区信息</h3>
      <Facts
        facts={{
          部署: c.data.production ? "生产模式" : "本机工作区",
          使用权限: roles[c.data.user.role],
          数据库: c.data.storage.database,
          Redis: c.data.storage.redis,
          文本模型:
            modelLabel(c.data.model_provider, c.data.model) +
            (c.data.model_ready ? " · 已配置" : " · 配置未完成"),
          向量模型:
            modelLabel(c.data.embed_provider, c.data.embed_model) +
            (c.data.embed_ready ? " · 已配置" : " · BM25 降级"),
          货币: "USD",
          数据来源:
            c.data.site === "MY"
              ? "CSV 日报"
              : c.data.production
                ? "未接入平台日报"
                : "模拟数据",
          执行方式: "本地工单",
        }}
      />
    </section>
  );
}
function Evaluation({ c }: Props) {
  const all = c.data.decisions.filter((d) => d.status !== "已失效"),
    reviewed = all.filter((d) => d.feedback),
    bad = reviewed.filter((x) => x.feedback === "无效");
  const categories: [string, RegExp][] = [
    ["供应与履约", /到货|交期|供应|物流|库存|补货|配送|延误/],
    ["数据与样本", /数据|样本|统计|缺失|口径|归因/],
    ["预算与成本", /预算|成本|价格|亏损|利润/],
    ["执行与时机", /执行|时机|延迟|操作|未落实/],
    ["产品与体验", /质量|评论|售后|体验|差评/],
  ];
  const category = (note: string) =>
    categories.find(([, rule]) => rule.test(note))?.[0] || "待人工归类";
  const processed = all.filter((x) => x.status !== "待审批"),
    accepted = processed.filter((x) => x.status !== "已驳回");
  const done = c.data.runs.filter((r) => r.status === "已完成");
  return (
    <>
      <section className="card pad stack">
        <h2>决策效果</h2>
        <Facts
          facts={{
            累计决策: all.length,
            已审批: processed.length,
            审批采纳率: processed.length
              ? pct((accepted.length / processed.length) * 100)
              : "待审批",
            执行完成: accepted.filter((x) => x.status === "已完成").length,
            已评价: reviewed.length,
            人工有效率: reviewed.length
              ? pct(100 - (bad.length / reviewed.length) * 100)
              : "待评价",
            平均分析耗时: done.length
              ? number(sum(done, "elapsed") / done.length, 0) + " ms"
              : "—",
            运行失败: c.data.runs.filter((r) => r.status === "失败").length,
          }}
        />
        <p>
          采纳率按已审批记录计算。有效率来自执行后人工评价，未评价记录不计入分母。耗时与异常统计最近
          100 次分析。
        </p>
      </section>
      <section className="card">
        <div className="sectionHead">
          <h2>
            Badcase 复盘 <em>{bad.length}</em>
          </h2>
        </div>
        {!!bad.length && (
          <div className="actions" style={{ padding: "0 20px 14px" }}>
            <small>按复盘备注初步归类</small>
            {[...new Set(bad.map((d) => category(d.note)))].map((label) => (
              <em key={label}>
                {label} · {bad.filter((d) => category(d.note) === label).length}
              </em>
            ))}
          </div>
        )}
        {bad.map((d) => (
          <button
            className="listRow"
            key={d.id}
            onClick={() => c.show("decision", d)}
          >
            <Product p={d} />
            <div className="grow">
              <b>
                {d.title}　<em>{category(d.note)}</em>
              </b>
              <p>{d.note}</p>
            </div>
            <ChevronRight size={16} />
          </button>
        ))}
        {!bad.length && (
          <Empty
            action={
              <button className="link" onClick={() => c.go("决策中心")}>
                查看执行记录
              </button>
            }
          >
            执行后标记为无效的决策会在这里汇总
          </Empty>
        )}
      </section>
    </>
  );
}
export function Workspace({ page, c }: { page: string; c: AppCtx }) {
  switch (page) {
    case "新品选品":
      return (
        <Suspense fallback={<p role="status">载入选品中心…</p>}>
          <Research c={c} />
        </Suspense>
      );
    case "架构导览":
      return (
        <Suspense fallback={<p role="status">载入架构概览…</p>}>
          <Guide c={c} />
        </Suspense>
      );
    case "运营记忆":
      return <MemoryPage c={c} />;
    case "待我处理":
      return <Inbox c={c} />;
    case "风险雷达":
      return <RadarPage c={c} />;
    case "运营 Copilot":
      return <Copilot {...c} />;
    case "智能体协作":
      return (
        <>
          <Agents c={c} />
          <Traces c={c} />
        </>
      );
    case "知识库":
      return <Knowledge c={c} />;
    case "评论与文案":
      return <Studio c={c} />;
    case "数据管理":
      return <Data c={c} />;
    case "智能问数":
      return <Ask c={c} />;
    case "系统设置":
      return (
        <>
          <Access c={c} />
          <Settings c={c} />
        </>
      );
    case "效果评估":
      return (
        <>
          <Suspense fallback={<p role="status">载入效果评估…</p>}>
            <Quality c={c} />
          </Suspense>
          <Evaluation c={c} />
          <Lessons c={c} />
        </>
      );
    default:
      return (
        <>
          <Products c={c} page={page} />
          {page === "库存与采购" && <Forecast c={c} />}
          {page === "商品洞察" && <Planning c={c} />}
        </>
      );
  }
}
