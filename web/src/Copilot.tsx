import { example, isMission, useMission } from "./Mission";
import { RunFeed, streamQuestion } from "./RunFeed";
import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  ArrowUpRight,
  ArrowRight,
  Bot,
  CheckCheck,
  ChevronRight,
  CirclePlus,
  Download,
  FileSearch,
  GitBranch,
  History,
  LoaderCircle,
  PackageSearch,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  TrendingUp,
  Wallet,
} from "lucide-react";
import {
  api,
  csv,
  number,
  pct,
  providerName,
  sites,
  time,
  usd,
  type AppCtx,
  type Row,
} from "./lib";
import { AgentIcon } from "./Dashboard";
import "./copilot.css";

function format(value: number, unit: string) {
  if (value == null) return "—";
  return unit === "USD"
    ? usd(value)
    : unit === "%"
      ? pct(value)
      : number(value, Number.isInteger(value) ? 0 : 2) + unit;
}

export function QueryResults({ result: r }: { result: Row }) {
  const cols: Row[] = r.columns,
    list: Row[] = r.rows,
    max = Math.max(1, ...list.map((v) => Math.abs(v.value)));
  const dim =
    r.scope === "day" ? "日期" : r.scope === "store" ? "站点" : "商品";
  return (
    <section className="card pad stack cp-result">
      <div className="flex">
        <h2>
          <FileSearch size={18} />
          {cols.length === 1 ? r.metric : "经营指标"} · {list.length} 条结果
        </h2>
        <button
          className="btn"
          disabled={!list.length}
          onClick={() =>
            csv(
              "查询结果",
              [
                dim,
                ...cols.map(
                  (col) => col.label + (col.unit ? " (" + col.unit + ")" : ""),
                ),
              ],
              list.map((v) => [v.label, ...cols.map((col) => v[col.key])]),
            )
          }
        >
          <Download size={15} />
          导出 CSV
        </button>
      </div>
      <small>
        {sites[r.site]}　{r.start} 至 {r.end}
        {r.previous_start &&
          "　对照 " + r.previous_start + " 至 " + r.previous_end}
      </small>
      {r.warnings.map((s: string) => (
        <p key={s} className="hint">
          {s}
        </p>
      ))}
      {cols.length === 1
        ? list.map((v) => (
            <div className="barRow" key={v.label}>
              <b>{v.label}</b>
              <div>
                <i
                  style={{
                    width: (Math.abs(v.value) / max) * 100 + "%",
                    background: v.value < 0 ? "#d94e50" : "",
                  }}
                />
              </div>
              <strong>{format(v.value, cols[0].unit)}</strong>
            </div>
          ))
        : list.length > 0 && (
            <div className="cp-scroll">
              <table>
                <thead>
                  <tr>
                    <th>{dim}</th>
                    {cols.map((col) => (
                      <th key={col.key}>{col.label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {list.map((v) => (
                    <tr key={v.label}>
                      <td>{v.label}</td>
                      {cols.map((col) => (
                        <td key={col.key}>{format(v[col.key], col.unit)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      <details>
        <summary>查看只读 SQL 与参数</summary>
        <pre>{r.sql + "\n" + JSON.stringify(r.params)}</pre>
      </details>
    </section>
  );
}

const examples = [
  {
    name: "增长与成本",
    Icon: TrendingUp,
    text: "近30天销售额增长超过20%的商品，分析原因并在5000美元预算内给出优化方案",
  },
  {
    name: "采购缺口",
    Icon: PackageSearch,
    text: "库存低于500件的商品，采购预算为3000美元",
  },
  {
    name: "投放表现",
    Icon: SlidersHorizontal,
    text: "近30天 ACoS 超过28%的商品，查看广告花费和转化率",
  },
];
export function Copilot(c: AppCtx) {
  return <Conversation key={c.data.site + ":" + c.data.user.username} {...c} />;
}

function Conversation(c: AppCtx) {
  const { site, days, readonly, user } = c.data;
  const mission = useMission(c);
  const [text, setText] = useState(
      () => sessionStorage.getItem("mission:" + site) || "",
    ),
    [model, setModel] = useState(false),
    [answer, setAnswer] = useState<Row>(),
    [history, setHistory] = useState<Row[]>([]),
    [steps, record] = useState<string[]>([]),
    [waiting, setWaiting] = useState(false);
  const disabled = readonly || user.role === "viewer";
  const modelReady = !c.data.demo && c.data.model_ready;
  const modelName = providerName(c.data.model_provider);
  const selection = isMission(text);
  useEffect(() => {
    sessionStorage.removeItem("mission:" + site);
    sessionStorage.removeItem("batch:" + site);
  }, [site]);
  useEffect(() => {
    let live = true;
    api("copilot/history?site=" + site)
      .then((rows) => {
        if (live) setHistory(rows);
      })
      .catch((e) => {
        if (live) c.notify(e.message);
      });
    return () => {
      live = false;
    };
  }, [site, answer?.id]);
  function ask(input: string) {
    if (disabled || waiting || c.busy || !input.trim()) return;
    setText(input);
    if (isMission(input)) {
      setAnswer(undefined);
      record([]);
      if (c.sku) {
        c.notify("请先清除单品范围再执行批量选品");
        return;
      }
      mission.run(input);
      return;
    }
    mission.clear();
    void c.act(async () => {
      setWaiting(true);
      try {
        record([]);
        const next = await streamQuestion(
          {
            sku: c.sku,
            site,
            days,
            text: input,
            parent: answer?.id || "",
            use_model: modelReady && model,
          },
          (step) => record((old) => [...old, step]),
        );
        if (next.plan.sku) c.pick(next.plan.sku);
        setAnswer(next);
        setText("");
      } finally {
        setWaiting(false);
      }
    });
  }
  function submit(a: Row) {
    void c.act(async () => {
      const r = await api("copilot/submit", { site, id: a.id });
      setAnswer({ ...a, submitted: r.run });
      c.notify("已提交至决策中心 · 任务 #" + r.run);
      await c.reload();
    });
  }
  function open(id: string) {
    void c.act(async () => {
      const saved = await api("copilot/history?site=" + site + "&id=" + id);
      c.pick(saved.plan.sku || "");
      mission.clear();
      setAnswer(saved);
      setText("");
    });
  }
  const a = answer,
    t = a?.allocation;
  return (
    <div className="v3desk">
      <div className="stack cp">
        <section className="card pad stack cp-hero">
          <div className="flex">
            <div className="inline">
              <div className="cp-logo">
                <Bot size={24} />
              </div>
              <div>
                <h2>Agent 工作台</h2>
                <small>
                  {sites[site]} ·{" "}
                  {selection
                    ? "新品选品与人工立项"
                    : "按美元测算采购预算 · 不自动执行"}
                </small>
              </div>
            </div>
            <div className="actions">
              {history.length > 0 && (
                <label className="select">
                  <History size={15} />
                  <span>历史提问</span>
                  <select
                    aria-label="历史提问"
                    value=""
                    disabled={c.busy}
                    onChange={(e) => open(e.target.value)}
                  >
                    <option value="" disabled>
                      选择历史提问
                    </option>
                    {history.map((h) => (
                      <option key={h.id} value={h.id}>
                        {time(h.created)} · {h.question.slice(0, 48)}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {a && (
                <button
                  className="btn"
                  disabled={c.busy}
                  onClick={() => {
                    setAnswer(undefined);
                    setText("");
                  }}
                >
                  <CirclePlus size={15} />
                  新问题
                </button>
              )}
            </div>
          </div>
          {!disabled && (
            <div className="msQuick">
              <button
                className="link"
                disabled={c.busy}
                onClick={() => {
                  c.pick("");
                  setText(example.replace("美国站", sites[site]));
                  setAnswer(undefined);
                  mission.clear();
                }}
              >
                <Sparkles size={15} />
                填入一句话选品示例
              </button>
              <button className="link" onClick={() => c.go("架构导览")}>
                架构概览 <ArrowRight size={14} />
              </button>
            </div>
          )}
          {selection && !disabled && !c.sku ? (
            mission.source
          ) : (
            <div className="v3filters">
              <b>分析范围</b>
              <select
                aria-label="工作台商品范围"
                value={c.sku}
                disabled={c.busy}
                onChange={(e) => {
                  c.pick(e.target.value);
                  setAnswer(undefined);
                  record([]);
                }}
              >
                <option value="">全部商品</option>
                {c.data.items.map((p) => (
                  <option key={p.sku} value={p.sku}>
                    {p.sku} · {p.name}
                  </option>
                ))}
              </select>
              {c.sku && (
                <button
                  className="link"
                  disabled={c.busy}
                  onClick={() => {
                    c.pick("");
                    setAnswer(undefined);
                  }}
                >
                  清除范围
                </button>
              )}
            </div>
          )}
          {waiting && (
            <section role="status" className="v3feed">
              <b>正在分析</b>
              {steps.map((s, i) => (
                <p key={i}>
                  {i + 1}　{s}
                </p>
              ))}
            </section>
          )}
          {disabled ? (
            <p className="hint">当前为只读访问，可以通过智能问数查询指标。</p>
          ) : (
            <>
              <form
                className="cp-form"
                onSubmit={(e) => {
                  e.preventDefault();
                  ask(text);
                }}
              >
                <textarea
                  maxLength={500}
                  rows={selection ? 4 : 2}
                  aria-label="运营问题"
                  disabled={waiting || mission.busy}
                  value={text}
                  onChange={(e) => {
                    setText(e.target.value);
                    mission.clear();
                  }}
                  placeholder={
                    a
                      ? "继续追问，例如「如果预算降至 2000 美元呢」"
                      : "哪些商品销售额增长超过 20%，但净利润下降？"
                  }
                  onKeyDown={(e) => {
                    if (
                      e.key === "Enter" &&
                      !e.shiftKey &&
                      !e.nativeEvent.isComposing
                    ) {
                      e.preventDefault();
                      ask(text);
                    }
                  }}
                />
                <div className="flex">
                  {selection ? (
                    <small>仅送人工审核 · 不采购或上架</small>
                  ) : (
                    <label className="inline">
                      <input
                        type="checkbox"
                        disabled={!modelReady}
                        checked={modelReady && model}
                        onChange={(e) => setModel(e.target.checked)}
                      />
                      <Sparkles size={15} />
                      {c.data.demo
                        ? "离线演示 · 规则规划"
                        : !c.data.model_ready
                          ? modelName + "模型配置未完成 · 使用规则规划"
                          : model
                            ? modelName +
                              "模型规划 · " +
                              (c.data.model_provider === "dsapi"
                                ? "等待服务响应"
                                : "加载可能需几分钟")
                            : "启用" + modelName + "模型规划"}
                    </label>
                  )}
                  <button
                    className="btn primary"
                    disabled={c.busy || !text.trim()}
                  >
                    {waiting ? (
                      <LoaderCircle className="spin" size={16} />
                    ) : (
                      <ArrowUpRight size={16} />
                    )}
                    {mission.busy
                      ? "选品处理中"
                      : selection
                        ? "生成报告并送审"
                        : waiting
                          ? "分析中"
                          : "分析问题"}
                  </button>
                </div>
              </form>
              {mission.feedback}
              {selection ? null : !a ? (
                <div className="cp-samples">
                  {examples.map(({ name, Icon, text }) => (
                    <button
                      key={name}
                      disabled={c.busy}
                      onClick={() => ask(text)}
                    >
                      <b className="inline">
                        <Icon size={17} />
                        {name}
                        <ArrowRight className="right" size={14} />
                      </b>
                      <p>{text}</p>
                    </button>
                  ))}
                </div>
              ) : (
                <div className="actions">
                  <small>沿用本轮条件</small>
                  {["预算改为 2000 美元", "近 7 天呢"].map((s) => (
                    <button
                      className="btn"
                      key={s}
                      onClick={() => ask(s)}
                      disabled={c.busy}
                    >
                      {s}
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
        </section>
        <AnimatePresence mode="wait" initial={false}>
          {a && !selection && !waiting && (
            <motion.div
              key={a.id}
              className="stack"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.2 }}
            >
              <section className="card pad stack">
                <div>
                  <small>
                    {time(a.created)}　{a.engine} · {number(a.elapsed)} ms
                  </small>
                  <h2 className="cp-q">{a.question}</h2>
                  {a.parent && (
                    <p>
                      沿用筛选 ·{" "}
                      {a.result.columns.map((col: Row) => col.label).join("、")}
                      　当前周期 {a.plan.days} 天
                    </p>
                  )}
                </div>
                <div className="cp-steps">
                  <GitBranch size={16} />
                  {[
                    "主管规划",
                    "数据查询",
                    ...a.reports.map((r: Row) => r.agent),
                    ...(a.reports.length ? ["风控复核"] : []),
                    "汇总",
                  ].map((v, i) => (
                    <span key={v}>
                      {i > 0 && <ChevronRight size={14} />}
                      {v}
                    </span>
                  ))}
                </div>
                <div className="summary">
                  <b>{a.summary}</b>
                  {a.result.explanation && <p>{a.result.explanation}</p>}
                  <p>
                    {a.schema_mode} · 候选指标 {a.schema.join("、")}
                  </p>
                </div>
                {t && (
                  <div className="cp-money">
                    {[
                      [
                        "采购预算",
                        a.budget == null ? "未设上限" : usd(a.budget),
                      ],
                      ["预计支出", usd(t.spend)],
                      ["采购数量", number(t.qty) + " 件"],
                      ["未覆盖需求", number(t.shortage) + " 件"],
                    ].map(([k, v]) => (
                      <div key={k}>
                        <small>{k}</small>
                        <b>{v}</b>
                      </div>
                    ))}
                  </div>
                )}
                {t && (
                  <small>
                    <Wallet size={14} /> 仅分配给查询命中的商品 ·{" "}
                    {t.method === "exact"
                      ? "按缺货风险优化"
                      : "按风险与成本比近似分配"}{" "}
                    · 10 件一箱 · 未含运费及税费
                  </small>
                )}
                {[...a.warnings, ...a.conflicts].map((s: string) => (
                  <p key={s} className="alert">
                    {s}
                  </p>
                ))}
                {a.evidence.length > 0 && (
                  <details>
                    <summary>
                      核对 {a.plan.days} 天经营数据与最新价格、采购测算
                    </summary>
                    <div className="cp-scroll">
                      <table>
                        <thead>
                          <tr>
                            {[
                              "SKU",
                              "利润",
                              "广告花费",
                              "ACoS",
                              "转化率",
                              "本店价",
                              "竞品价",
                              "采购量",
                              "支出",
                              "预测模型",
                            ].map((k) => (
                              <th key={k}>{k}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {a.evidence.map((v: Row) => (
                            <tr key={v.sku}>
                              {[
                                v.sku,
                                usd(v.profit),
                                usd(v.ad),
                                pct(v.acos),
                                pct(v.conversion),
                                usd(v.price),
                                usd(v.rival),
                                number(v.qty),
                                usd(v.spend),
                                v.model || "—",
                              ].map((x, i) => (
                                <td key={i}>{x}</td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </details>
                )}
              </section>
              <QueryResults result={a.result} />
              {a.reports.length > 0 && (
                <section className="card pad stack">
                  <h2>
                    <ShieldCheck size={19} />
                    行动建议 <em>{a.count}</em>
                  </h2>
                  {a.reports.map((r: Row) => (
                    <div key={r.agent} className="cp-node">
                      <div className="inline">
                        <AgentIcon name={r.agent} small />
                        <b>{r.agent}</b>
                        <small>
                          核对 {r.checked} 款 · {r.count} 项建议
                        </small>
                      </div>
                      {r.hits.map((h: Row) => (
                        <div className="cp-hit" key={h.sku}>
                          <b>
                            {h.sku} · {h.action}
                          </b>
                          <p>{h.reason}</p>
                          <small>{h.impact}</small>
                          {h.memory && <p className="hint">{h.memory}</p>}
                        </div>
                      ))}
                    </div>
                  ))}
                  {a.submitted ? (
                    <button className="btn" onClick={() => c.go("决策中心")}>
                      <CheckCheck size={16} />
                      已提交 #{a.submitted} · 查看决策
                    </button>
                  ) : (
                    a.count > 0 &&
                    !disabled && (
                      <div className="flex">
                        <small>
                          提交会替代同商品、同专员的待审批建议，旧版留档，仍需主管批准
                        </small>
                        <button
                          className="btn primary"
                          disabled={c.busy}
                          onClick={() => submit(a)}
                        >
                          提交 {a.count} 项审批
                          <ArrowRight size={16} />
                        </button>
                      </div>
                    )
                  )}
                </section>
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
      <div
        role="complementary"
        aria-label="工作台上下文"
        className="stack v3context"
      >
        <section className="card v3box stack">
          <div className="flex">
            <h2>任务上下文</h2>
            <span className="badge">{disabled ? "只读" : "人工审批"}</span>
          </div>
          <b>
            {waiting || selection
              ? text
              : a?.question || text || "选择场景或输入经营问题"}
          </b>
          {selection ? (
            <>
              <p>{sites[site]} · 本期 30 天与前 30 天对比</p>
              <small>选品任务独立使用候选表，不读取店铺采购预算</small>
              <button className="link" onClick={() => c.go("待我处理")}>
                新品待审核 ·{" "}
                {c.data.proposals.filter((p) => p.status === "待立项").length}
              </button>
              <button className="link" onClick={() => c.go("新品选品")}>
                候选数据与历史调研 <ArrowRight size={14} />
              </button>
            </>
          ) : (
            <>
              <p>
                {sites[site]} · {a?.plan.days || days} 天 ·{" "}
                {a?.plan.sku || c.sku || "全部商品"}
              </p>
              <small>
                采购预算　{a?.budget == null ? "未设定" : usd(a.budget)}
              </small>
              <button className="link" onClick={() => c.go("运营记忆")}>
                生效记忆与约束 ·{" "}
                {
                  c.data.memories.filter(
                    (m) =>
                      m.status === "已确认" &&
                      (!c.sku || !m.sku || m.sku === c.sku),
                  ).length
                }
              </button>
              <button className="link" onClick={() => c.go("待我处理")}>
                站点待审批 ·{" "}
                {c.data.decisions.filter((d) => d.status === "待审批").length}
              </button>
              <button
                className="btn"
                onClick={() =>
                  disabled ? c.go("智能问数") : c.show("new", { sku: c.sku })
                }
              >
                {disabled ? "只读问数" : "发起多智能体诊断"}
                <ArrowRight size={14} />
              </button>
            </>
          )}
        </section>
        <section className="card v3box stack">
          <div className="flex">
            <h2>最近协作</h2>
            <button className="link" onClick={() => c.go("智能体协作")}>
              查看全部
            </button>
          </div>
          {c.data.runs.slice(0, 3).map((r) => (
            <div key={r.id}>
              <button className="link" onClick={() => c.show("run", r)}>
                #{r.id} · {r.focus} · {r.status}
              </button>
              {r.status === "运行中" && r.attempts != null && (
                <RunFeed c={c} run={r} />
              )}
            </div>
          ))}
          {!c.data.runs.length && <small>暂无分析任务</small>}
        </section>
      </div>
    </div>
  );
}
