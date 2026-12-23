import { Architecture } from "./Architecture";
import { useEffect, useState } from "react";
import { ArrowRight, BookOpenCheck, Network, Play } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { api, number, sites, time, type AppCtx, type Row } from "./lib";
type Props = { c: AppCtx };
const route = [
  [
    "经营数据",
    "数据管理",
    "services.py · store.py",
    "校验报表并按站点、SKU 和日期合并。只有自有数据区允许导入，数据变化后待审批建议失效。",
  ],
  [
    "经营指标",
    "智能问数",
    "analytics.py · SQLGlot",
    "将问题解析成受限查询计划，按指标目录和查询语法树校验。使用只读连接获取结果，保留口径和查询参数。",
  ],
  [
    "主管与专员",
    "智能体协作",
    "agents.py · jobs.py · LangGraph",
    "主管分配库存、广告、竞品、评论和文案任务。节点写入事件和检查点，重启后核验数据版本再恢复。模型不可用时保留规则结果。",
  ],
  [
    "测算与约束",
    "运营 Copilot",
    "forecast.py · copilot.py",
    "按需求、交期和整箱成本核对采购预算。剔除受限建议，展示冲突和来源，方案提交前再次检查经营数据版本。",
  ],
  [
    "人工决策",
    "待我处理",
    "main.py · security.py",
    "待审批 → 待执行 → 已完成 → 人工复盘。审批、执行登记和复盘按权限分开。登记结果不会向店铺发起交易。",
  ],
  [
    "复盘与记忆",
    "运营记忆",
    "operations.py · knowledge.py",
    "复盘产生候选经验，人工确认后按工作区、站点和 SKU 生效。可撤销或设置有效期，暂停规则限制后续行动。",
  ],
  [
    "效果与质量",
    "效果评估",
    "quality.py · observability.py",
    "从本地调用追踪汇总耗时和降级情况，用日报独立复算经营指标。知识检索质量可在知识库单独评测。",
  ],
];
export function Guide({ c }: Props) {
  const [index, select] = useState(0);
  const [title, page, source, detail] = route[index];
  return (
    <div className="stack">
      <Architecture c={c} />
      <section className="card v3box stack">
        <div className="flex">
          <h2>
            <Network size={18} />
            一条经营建议如何产生
          </h2>
          <small>
            {sites[c.data.site]} · 策略版本 {c.data.settings.revision}
          </small>
        </div>
        <div className="v3path">
          {route.map(([name], i) => (
            <button
              className="btn"
              key={name}
              aria-pressed={i === index}
              onClick={() => select(i)}
            >
              <small>0{i + 1}</small>
              {name}
            </button>
          ))}
        </div>
        <AnimatePresence mode="wait">
          <motion.div
            key={index}
            initial={{ opacity: 0, y: 5 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -5 }}
            transition={{ duration: 0.16 }}
            className="summary stack"
          >
            <h3>{title}</h3>
            <p>{detail}</p>
            <small>{source}</small>
            <button className="link" onClick={() => c.go(page)}>
              进入{page}
              <ArrowRight size={15} />
            </button>
          </motion.div>
        </AnimatePresence>
        <h3>当前站点</h3>
        <div className="v3facts">
          {[
            ["经营商品", c.data.items.length, "商品洞察"],
            [
              "近百次任务中运行中",
              c.data.runs.filter((r) => r.status === "运行中").length,
              "智能体协作",
            ],
            [
              "待审批",
              c.data.decisions.filter((d) => d.status === "待审批").length,
              "决策中心",
            ],
            [
              "生效记忆",
              c.data.memories.filter((m) => m.status === "已确认").length,
              "运营记忆",
            ],
          ].map(([label, n, target]) => (
            <button
              className="v3note"
              key={label}
              onClick={() => c.go(String(target))}
            >
              <small>{label}</small>
              <b>{n}</b>
            </button>
          ))}
        </div>
        <p className="hint">
          运行边界 ·
          单进程任务调度，数据库保存任务与事件。文本模型可选本机 Ollama 或
          dsapi，向量索引和 Redis 缓存按部署配置启用。实际调用结果请查看协作追踪。
        </p>
      </section>
    </div>
  );
}
export function Quality({ c }: Props) {
  const [info, set] = useState<Row>(),
    [results, show] = useState<Row>(),
    [error, fail] = useState(""),
    [refresh, tick] = useState(0),
    [filter, search] = useState("");
  const { site, settings, readonly, user } = c.data;
  useEffect(() => {
    let alive = true;
    fail("");
    void api("quality?site=" + site)
      .then((x) => {
        if (alive) set(x);
      })
      .catch((e) => {
        if (alive) fail(e.message);
      });
    return () => {
      alive = false;
    };
  }, [site, refresh]);
  const can = !readonly && ["manager", "admin"].includes(user.role);
  const metrics =
    info?.metrics.filter((m: Row) =>
      (m.name + m.key + m.meaning)
        .toLowerCase()
        .includes(filter.trim().toLowerCase()),
    ) || [];
  return (
    <section className="card v3box stack">
      <div className="flex">
        <h2>
          <BookOpenCheck size={18} />
          质量中心
        </h2>
        <div className="actions">
          <button className="link" onClick={() => tick(refresh + 1)}>
            刷新统计
          </button>
          {can && (
            <button
              className="btn"
              disabled={c.busy}
              onClick={() =>
                void c.act(async () => {
                  show(undefined);
                  show(await api("quality/evaluate?site=" + site, {}));
                })
              }
            >
              <Play size={15} />
              运行本地检查
            </button>
          )}
        </div>
      </div>
      {error ? (
        <p role="alert">{error}</p>
      ) : !info ? (
        <p role="status">加载追踪统计…</p>
      ) : (
        <>
          <div className="v3facts">
            {[
              ["近期追踪", info.count + " 次"],
              ["降级 / 失败", info.degraded + " / " + info.failed],
              ["P95 耗时", info.p95 == null ? "—" : number(info.p95) + " ms"],
              ["记录的 Token", number(info.tokens)],
            ].map(([label, n]) => (
              <div key={label} className="v3note">
                <small>{label}</small>
                <b>{n}</b>
              </div>
            ))}
          </div>
          <small>
            最近至多 100 次追踪 ·{" "}
            {info.priced
              ? info.priced + " 次已计价，合计 USD " + info.cost.toFixed(6)
              : "暂无已计价调用"}{" "}
            · 未计价记录不计入费用
          </small>
          {!can && <small>运行检查需要主管或管理员写入权限</small>}
          {results && (
            <div aria-live="polite">
              <b>本地检查 · {time(results.created)}</b>
              {results.cases.map((r: Row) => (
                <div className="v3note" key={r.name}>
                  <b className={r.status === "失败" ? "v3red" : "v3blue"}>
                    {r.status}　{r.name}
                  </b>
                  <small>{r.detail}</small>
                </div>
              ))}
            </div>
          )}
          <details className="v3detail">
            <summary>指标口径与站点规则 · {info.metrics.length} 项指标</summary>
            <p>
              ACoS 目标 {settings.acos}% · 安全库存 {settings.safety} 天 ·
              策略版本 {settings.revision}
            </p>
            <div className="v3filters">
              <input
                aria-label="查找指标口径"
                placeholder="名称、计算方式或字段名"
                value={filter}
                onChange={(e) => search(e.target.value)}
              />
            </div>
            {metrics.map((m: Row) => (
              <div className="v3note" key={m.key}>
                <b>
                  {m.name} · {m.unit || "倍"}
                </b>
                <small>
                  {m.key} · {m.scope} · {m.meaning}
                </small>
              </div>
            ))}
            {!metrics.length && <p>未找到匹配的指标</p>}
          </details>
        </>
      )}
    </section>
  );
}
