import { RunFeed } from "./RunFeed";
import { Assignment, Profile, MemoryReview } from "./Operations";
import { useEffect, useRef, useState } from "react";
import { motion } from "motion/react";
import {
  ArrowRight,
  Check,
  ChevronRight,
  LoaderCircle,
  Search,
  X,
} from "lucide-react";
import {
  agentNames,
  api,
  modelLabel,
  pages,
  time,
  type Panel,
  type AppCtx,
  type Row,
} from "./lib";
import { AgentIcon, Empty, Product } from "./Dashboard";

const titles: Record<string, string> = {
  memory: "审核运营记忆",
  new: "发起分析",
  decision: "决策详情",
  run: "协作记录",
  product: "商品详情",
  notifications: "消息通知",
  search: "全局搜索",
  help: "工作区指南",
  doc: "新增知识",
  remove: "删除知识",
};
export function Facts({ facts }: { facts: Row }) {
  return (
    <div className="facts">
      {Object.entries(facts).map(([key, val]) => (
        <div key={key}>
          <small>{key}</small>
          <b>{val ?? "—"}</b>
        </div>
      ))}
    </div>
  );
}
export function Drawer({ c, panel }: { c: AppCtx; panel: Panel }) {
  const { data, act, notify, show, close, go } = c,
    { type, value: v = {} } = panel;
  const [note, setNote] = useState(""),
    [title, setTitle] = useState(""),
    [focus, setFocus] = useState(v.focus || "综合分析"),
    [sku, setSku] = useState(v.sku || "");
  const container = useRef<HTMLDivElement>(null),
    rd = data.readonly || c.busy;
  const d = type === "run" ? data.runs.find((r) => r.id === v.id) || v : v;
  const restriction = !data.production
    ? ""
    : d.status === "待审批" && d.submitter === data.user.username
      ? "请由另一位主管审批"
      : d.status === "待执行" && !d.owner
        ? "请先指派工单负责人"
        : d.status === "待执行" && d.owner !== data.user.username
          ? "仅当前负责人可确认执行"
          : d.status === "已完成" && d.executor === data.user.username
            ? "请由另一位主管复盘"
            : "";
  const stale =
    type === "decision" &&
    !data.decisions.some(
      (x) =>
        x.id === v.id &&
        x.run_id === v.run_id &&
        x.status === v.status &&
        x.feedback === v.feedback &&
        x.hold === v.hold &&
        x.assignment_version === v.assignment_version,
    );
  useEffect(() => {
    const prev = document.activeElement as HTMLElement;
    const box = container.current!;
    const old = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    (
      ((type === "search"
        ? box.querySelector("input")
        : null) as HTMLElement) || box
    ).focus({ preventScroll: true });
    function handle(e: KeyboardEvent) {
      if (e.key !== "Tab") return;
      const list = Array.from(
        box.querySelectorAll<HTMLElement>(
          "button:not(:disabled),input,select,textarea,a[href]",
        ),
      );
      const first = list[0],
        last = list.at(-1);
      if (
        e.shiftKey &&
        (document.activeElement === first || document.activeElement === box)
      ) {
        e.preventDefault();
        last?.focus();
      }
      if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first?.focus();
      }
    }
    document.addEventListener("keydown", handle);
    return () => {
      document.body.style.overflow = old;
      document.removeEventListener("keydown", handle);
      prev?.focus();
    };
  }, []);
  function review(op: string) {
    if (["驳回", "完成", "无效"].includes(op) && !note.trim()) {
      notify("请填写处理说明");
      return;
    }
    void act(async () => {
      await api("decisions/" + d.id, { op, note, run_id: d.run_id });
      close();
      await c.reload();
      notify(
        op === "批准"
          ? "已创建本地执行工单"
          : op === "完成"
            ? "执行结果已记录"
            : "已记录 · " + op,
      );
    });
  }
  const matches = (...xs: string[]) =>
    xs.join(" ").toLowerCase().includes(note.trim().toLowerCase());
  const results = [
    ...pages
      .filter((p) => matches(p))
      .map((p) => ({ key: p, label: p, fn: () => go(p) })),
    ...data.items
      .filter((p) => matches(p.sku, p.name, p.title))
      .map((p) => ({
        key: p.sku,
        label: p.name + " · " + p.sku,
        fn: () => show("product", p),
      })),
    ...data.decisions
      .filter((x) => matches(x.sku, x.title, x.name, x.action))
      .map((x) => ({
        key: "#" + x.id,
        label: "#" + x.id + " " + x.name + " · " + x.title,
        fn: () => show("decision", x),
      })),
  ];
  return (
    <motion.div
      className="shade"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.17 }}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <motion.div
        className="drawer"
        ref={container}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={titles[type]}
        initial={{ x: "100%" }}
        animate={{ x: 0 }}
        exit={{ x: "100%" }}
        transition={{ type: "spring", stiffness: 390, damping: 39 }}
      >
        <div className="sectionHead">
          <h2>{titles[type]}</h2>
          <button className="icon" aria-label="关闭" onClick={close}>
            <X size={20} />
          </button>
        </div>
        <div className="drawerBody">
          {type === "new" && (
            <>
              <p>
                使用截至 {data.end} 的近 30
                天记录。库存需求采用滚动回测选模，连续日报不足 42
                天时使用近两周均值。
              </p>
              <label>
                选择商品
                <select value={sku} onChange={(e) => setSku(e.target.value)}>
                  <option value="">全部商品 · {data.items.length} 款</option>
                  {data.items.map((p) => (
                    <option key={p.sku} value={p.sku}>
                      {p.name} · {p.sku}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                分析范围
                <select
                  value={focus}
                  onChange={(e) => setFocus(e.target.value)}
                >
                  {["综合分析", ...agentNames].map((a) => (
                    <option key={a}>{a}</option>
                  ))}
                </select>
              </label>
              <div className="pipeline">
                {agentNames
                  .filter((n) => focus === "综合分析" || n === focus)
                  .map((n) => (
                    <span className="inline" key={n}>
                      <AgentIcon name={n} small />
                      {n}
                    </span>
                  ))}
                <span>交叉复核</span>
                <span>主管汇总</span>
              </div>
              <label>
                运营目标
                <textarea
                  placeholder="识别风险并按紧急程度排序"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  maxLength={500}
                />
              </label>
              <p className="hint">
                {data.demo
                  ? "离线演示使用规则分析和本地知识，不连接模型或店铺。"
                  : data.model_ready
                    ? modelLabel(data.model_provider, data.model) +
                      " 将结合知识库撰写简报。" +
                      (data.model_provider === "dsapi"
                        ? "服务不可用时保留规则分析。"
                        : "本机模型首次加载可能需要数分钟，不可用时保留规则分析。")
                    : "文本模型配置未完成，将保留规则分析。"}{" "}
                关闭面板不影响后台运行。
              </p>
              <button
                className="btn primary"
                disabled={
                  rd ||
                  !data.items.length ||
                  data.runs.some((r) => r.status === "运行中")
                }
                onClick={() =>
                  act(async () => {
                    await api("runs", {
                      site: data.site,
                      sku,
                      focus,
                      goal: note || "识别风险并按紧急程度排序",
                    });
                    go("智能体协作");
                    await c.reload();
                    notify("分析已启动，可在协作记录查看");
                  })
                }
              >
                开始分析
                <ArrowRight size={16} />
              </button>
            </>
          )}
          {stale && (
            <div className="alert">决策或约束已变更，请关闭后重新核对</div>
          )}
          {type === "decision" && !stale && (
            <>
              <div className="flex">
                <Product p={d} />
                <span className="badge">{d.status}</span>
              </div>
              <div className="summary">
                <small>
                  #{d.id} · {d.agent}智能体 · {time(d.created)}
                </small>
                <h3>{d.title}</h3>
                <b>{d.action}</b>
                <p>{d.impact}</p>
              </div>
              {d.hold && (
                <p className="alert">运营约束 · {d.hold}，执行前请联系主管</p>
              )}
              {d.status === "待执行" && <Assignment c={c} d={d} />}
              <h3>判断依据</h3>
              <p>{d.reason}</p>
              <Facts facts={d.details.facts} />
              <small>
                数据截至 {d.details.end} · 分析任务 #{d.run_id}
              </small>
              {d.details.opinion && (
                <div className="summary">
                  <b>专员复核意见 · AI 生成</b>
                  <p>{d.details.opinion}</p>
                </div>
              )}
              {!!d.details.sources.length && (
                <p className="hint">
                  本次分析参考　{d.details.sources.join("、")}
                </p>
              )}
              {d.result && <p>执行结果　{d.result}</p>}
              {d.note && d.note !== d.result && <p>处理说明　{d.note}</p>}
              {d.feedback && <p>效果评价　{d.feedback}</p>}
              {restriction && !d.feedback && (
                <motion.p
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className="hint"
                >
                  {restriction}
                </motion.p>
              )}
              {!restriction &&
                ["待审批", "待执行", "已完成"].includes(d.status) &&
                !d.feedback &&
                !data.readonly &&
                (d.status === "待执行" || data.user.role !== "operator") && (
                  <>
                    <label>
                      {d.status === "待执行"
                        ? "执行结果与实测数据"
                        : "处理说明"}
                      <textarea
                        maxLength={1000}
                        placeholder={
                          d.status === "待审批"
                            ? "填写审批备注，驳回时必填"
                            : "记录处理情况与复盘依据"
                        }
                        value={note}
                        onChange={(e) => setNote(e.target.value)}
                      />
                    </label>
                    {d.status === "待审批" ? (
                      <>
                        <p className="hint">
                          批准后生成本地执行工单，不会向店铺、广告平台或供应商发送指令。
                        </p>
                        <div className="actions">
                          <button
                            disabled={rd}
                            className="btn"
                            onClick={() => review("驳回")}
                          >
                            驳回
                          </button>
                          <button
                            disabled={
                              rd ||
                              !!d.hold ||
                              (data.production && !d.submitter)
                            }
                            className="btn primary"
                            onClick={() => review("批准")}
                          >
                            <Check size={16} />
                            批准并生成工单
                          </button>
                        </div>
                      </>
                    ) : d.status === "待执行" ? (
                      <button
                        disabled={rd}
                        className="btn primary"
                        onClick={() => review("完成")}
                      >
                        确认已执行
                      </button>
                    ) : (
                      <div className="actions">
                        <button
                          className="btn"
                          disabled={rd}
                          onClick={() => review("无效")}
                        >
                          无效 · 收录为 Badcase
                        </button>
                        <button
                          className="btn primary"
                          disabled={rd}
                          onClick={() => review("有效")}
                        >
                          有效
                        </button>
                      </div>
                    )}
                  </>
                )}
            </>
          )}
          {type === "run" && (
            <>
              <div className="flex">
                <b>
                  #{d.id}　{d.focus}
                </b>
                <span className="badge">{d.status}</span>
              </div>
              <p>
                {d.goal} · {d.sku || "全部商品"}
              </p>
              <small>
                {d.created.replace("T", " ")}　{d.elapsed} ms
              </small>
              {d.status === "运行中" ? (
                <div className="inline">
                  <LoaderCircle className="spin" size={18} />
                  正在分析并检索相关知识…
                </div>
              ) : (
                <div className="summary">
                  <b>{d.engine || "任务信息"}</b>
                  <p>{d.summary}</p>
                </div>
              )}
              {!!d.has_daily && (
                <a
                  className="link"
                  href={"/api/runs/" + d.id + "/daily-report"}
                  download
                >
                  下载巡检经营日报
                </a>
              )}
              {d.attempts != null && <RunFeed c={c} run={d} key={d.id} />}
              {d.trace.map((a: Row) => (
                <div key={a.agent} className="trace">
                  <div className="inline">
                    <AgentIcon name={a.agent} />
                    <b>{a.agent}</b>
                    <small>
                      检查 {a.checked} 款 · {a.count} 项建议 · {a.ms} ms
                    </small>
                  </div>
                  {a.opinion && <p className="hint">专员复核 · {a.opinion}</p>}
                  {a.source && (
                    <small>
                      参考《{a.source}》　历史反馈 {a.cases} 条
                    </small>
                  )}
                  {a.memory?.map((m: Row) => (
                    <p className="hint" key={m.id}>
                      #{m.id} · {m.sku} · {m.feedback}　{m.note || m.action}
                    </p>
                  ))}
                  {a.hits.map((h: Row) => (
                    <div key={h.sku}>
                      <b>
                        {h.sku} · {h.title}
                      </b>
                      <p>{h.reason}</p>
                      <p>{h.action}</p>
                    </div>
                  ))}
                </div>
              ))}
              <button className="btn" onClick={() => go("决策中心")}>
                进入决策中心
                <ChevronRight size={16} />
              </button>
            </>
          )}
          {type === "product" && (
            <Profile c={c} p={data.items.find((p) => p.sku === v.sku) || v} />
          )}
          {type === "memory" && (
            <MemoryReview
              c={c}
              m={data.memories.find((m) => m.uid === v.uid) || v}
            />
          )}
          {type === "search" && (
            <>
              <div className="inputWrap">
                <Search size={18} />
                <input
                  placeholder="搜索页面、商品名称、SKU 或决策"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") results[0]?.fn();
                  }}
                />
              </div>
              {results.map((x) => (
                <button className="listRow" key={x.key} onClick={x.fn}>
                  {x.label}
                  <ChevronRight size={15} />
                </button>
              ))}
              {!results.length && <Empty>没有匹配的结果</Empty>}
            </>
          )}
          {type === "notifications" && (
            <>
              {data.decisions
                .filter((x) => x.status === "待审批")
                .map((x) => (
                  <button
                    className="listRow"
                    key={x.id}
                    onClick={() => show("decision", x)}
                  >
                    <div>
                      <b>
                        {x.name} · {x.title}
                      </b>
                      <p>{x.action}</p>
                    </div>
                    <ChevronRight size={15} />
                  </button>
                ))}
              {data.audit.slice(0, 10).map((a) => (
                <div className="listRow" key={a.id}>
                  <div>
                    {a.event}
                    <p>{a.body}</p>
                  </div>
                  <small>{time(a.created)}</small>
                </div>
              ))}
            </>
          )}
          {type === "help" && (
            <>
              <h3>从异常到复盘</h3>
              <p>
                点击总览指标切换趋势，点击动态查看各智能体的判断依据。站点独立统计，金额均以美元计，周期截止到该站点最近一条日报。
              </p>
              <h3>决策和执行</h3>
              <p>
                审批生成本地工单。在决策中心的「待执行」中录入实际结果，再从「已完成」标记有效或无效。无效记录进入效果评估。
              </p>
              <h3>数据与模型</h3>
              <p>
                {data.production
                  ? "当前未接入 Amazon 平台日报。"
                  : "三个 Amazon 站点使用模拟商品日报。"}
                导入的 CSV 只写入自有数据区。问数使用限定指标生成只读
                SQL。简报、文案与知识检索按部署配置调用模型，模型结果需人工复核。
              </p>
              <button className="btn" onClick={() => go("数据管理")}>
                查看导入模板
              </button>
              {!data.production && (
                <a href="/docs" target="_blank" rel="noreferrer">
                  打开 API 文档
                </a>
              )}
            </>
          )}
          {type === "doc" && data.user.role === "admin" && (
            <>
              <label>
                知识标题
                <input
                  maxLength={80}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                />
              </label>
              <label>
                正文
                <textarea
                  rows={12}
                  maxLength={4000}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
              </label>
              <p>所有站点共享，内容将作为后续分析的参考资料。</p>
              <button
                className="btn primary"
                disabled={rd || !title.trim() || !note.trim()}
                onClick={() =>
                  act(async () => {
                    await api("docs", { title, body: note });
                    close();
                    await c.reload();
                    notify("知识已保存");
                  })
                }
              >
                保存知识
              </button>
            </>
          )}
          {type === "remove" && data.user.role === "admin" && (
            <>
              <p>
                删除「{d.title}
                」后，后续分析将不再引用这篇知识。此操作无法撤销。
              </p>
              <button
                className="btn danger"
                disabled={rd}
                onClick={() =>
                  act(async () => {
                    await api("docs/" + d.id, undefined, "DELETE");
                    close();
                    await c.reload();
                    notify("已删除");
                  })
                }
              >
                确认删除
              </button>
            </>
          )}
        </div>
      </motion.div>
    </motion.div>
  );
}
