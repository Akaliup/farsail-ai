import { researchLink } from "./lib";
import { useState, useEffect } from "react";
import {
  ArrowUpRight,
  ChevronRight,
  Clock3,
  Radar,
  ClipboardList,
  BrainCircuit,
  CircleAlert,
  Sparkles,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import {
  api,
  type AppCtx,
  type Row,
  number,
  usd,
  pct,
  time,
  sites,
} from "./lib";
import { Product, Empty } from "./Dashboard";

type Props = { c: AppCtx };
const canReview = (c: AppCtx) =>
  !c.data.readonly && ["admin", "manager"].includes(c.data.user.role);
export const active = (d: Row) =>
  d.status === "待执行" ||
  d.status === "待审批" ||
  (d.status === "已完成" && !d.feedback);
function signals(c: AppCtx) {
  return c.data.items
    .flatMap((p) => p.signals.map((s: Row) => ({ ...s, p })))
    .sort((a, b) => b.priority - a.priority);
}
export function Workstrip({ c }: Props) {
  const { decisions, runs, memories } = c.data;
  const risks = signals(c),
    todo = decisions.filter(active),
    failed = runs.filter((r) => r.status === "失败"),
    notes = memories.filter((m) => m.status === "待审核");
  return (
    <section className="v3band card" aria-label="运营待办">
      {[
        {
          label: "待处理决策",
          count: todo.length + c.data.proposals.length,
          detail:
            todo.filter((d) => d.status === "待执行").length + " 项待执行",
          page: "待我处理",
          icon: ClipboardList,
        },
        {
          label: "高优先风险",
          count: risks.filter((s) => s.priority === 3).length,
          detail: new Set(risks.map((s) => s.p.sku)).size + " 款商品需关注",
          page: "风险雷达",
          icon: Radar,
        },
        {
          label: "异常任务",
          count: failed.length,
          detail: failed.length
            ? "查看原因与重试"
            : "最近 " + runs.length + " 次分析",
          page: "智能体协作",
          icon: CircleAlert,
        },
        {
          label: "候选记忆",
          count: notes.length,
          detail: "确认后用于分析",
          page: "运营记忆",
          icon: BrainCircuit,
        },
      ].map(({ icon: Icon, ...v }) => (
        <button key={v.page} onClick={() => c.go(v.page)}>
          <Icon size={18} />
          <span>
            {v.label}
            <small>{v.detail}</small>
          </span>
          <strong>{v.count}</strong>
          <ChevronRight size={15} />
        </button>
      ))}
    </section>
  );
}

export function RadarPage({ c }: Props) {
  const [q, query] = useState(""),
    [type, choose] = useState("全部"),
    [high, toggle] = useState(false);
  const all = signals(c);
  const list = all.filter(
    (s) =>
      (type === "全部" || type === s.label) &&
      (!high || s.priority === 3) &&
      (s.p.sku + s.p.name).toLowerCase().includes(q.trim().toLowerCase()),
  );
  return (
    <section className="card v3box">
      <div className="flex">
        <h2>
          异常信号 <em>{list.length}</em>
        </h2>
        <small>
          近 {c.data.days} 天 · 数据截至 {c.data.end}
        </small>
      </div>
      <div className="v3filters">
        <input
          placeholder="查找商品或 SKU"
          aria-label="查找风险商品"
          value={q}
          onChange={(e) => query(e.target.value)}
        />
        <select
          aria-label="风险类型"
          value={type}
          onChange={(e) => choose(e.target.value)}
        >
          {[
            "全部",
            ...new Set(all.map((s) => s.label)),
            ...(type !== "全部" && !all.some((s) => s.label === type)
              ? [type]
              : []),
          ].map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <button
          className="btn"
          aria-pressed={high}
          onClick={() => toggle(!high)}
        >
          仅高优先
        </button>
      </div>
      <div className="v3queue">
        <AnimatePresence initial={false}>
          {list.map(({ p, label, priority, detail, agent }) => {
            const decision = c.data.decisions.find(
              (d) =>
                d.sku === p.sku &&
                d.agent === agent &&
                ["待执行", "待审批"].includes(d.status),
            );
            return (
              <motion.div
                layout="position"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="v3row"
                key={p.sku + label}
              >
                <button
                  className="v3product"
                  onClick={() => c.show("product", p)}
                >
                  <Product p={p} />
                </button>
                <div>
                  <b className={priority === 3 ? "v3red" : "v3amber"}>
                    {label}
                  </b>
                  <small>{detail}</small>
                </div>
                <div>
                  <b>{decision?.status || "需核实"}</b>
                  <small>{decision?.action || agent}</small>
                </div>
                <div className="actions">
                  <button
                    className="link"
                    onClick={() =>
                      agent === "数据管理"
                        ? c.go(agent)
                        : decision
                          ? c.show("decision", decision)
                          : c.show("product", p)
                    }
                  >
                    {agent === "数据管理"
                      ? "补齐日报"
                      : decision
                        ? "查看决策"
                        : "查看档案"}
                    <ChevronRight size={14} />
                  </button>
                </div>
              </motion.div>
            );
          })}
        </AnimatePresence>
      </div>
      {!list.length && (
        <Empty
          action={
            <button
              className="link"
              onClick={() => {
                query("");
                choose("全部");
                toggle(false);
                if (!c.data.items.length) c.go("数据管理");
              }}
            >
              {c.data.items.length ? "重置筛选" : "导入日报"}
            </button>
          }
        >
          {!c.data.items.length ? "暂无经营数据" : "当前范围内没有匹配的风险"}
        </Empty>
      )}
      <p className="hint">
        风险按当前统计周期计算，关联建议保留原分析周期与证据。库存短缺以最新连续日报的预测为准。
      </p>
    </section>
  );
}

export function Inbox({ c }: Props) {
  const [filter, set] = useState("全部"),
    [q, search] = useState("");
  const { decisions, memories, runs } = c.data;
  const tasks: Row[] = [
    ...c.data.proposals.map((p) => ({
      key: p.uid,
      type: "新品立项",
      title: p.name,
      name: p.source + " · " + p.sku,
      body:
        p.status === "待立项"
          ? "核对选品证据并审核"
          : p.batch && p.status === "已立项"
            ? "登记线下试销"
            : "回填实际销量和利润",
      hint: p.status,
      owner: p.author,
      deadline: time(p.created),
      action: () => {
        researchLink(c.data.site, p.study, p.sku);
        c.go("新品选品");
      },
    })),
    ...decisions.filter(active).map((d) => ({
      key: "d" + d.id,
      type: d.status === "已完成" ? "待复盘" : d.status,
      title: d.title,
      name: d.name + " · " + d.sku,
      body: d.action,
      hint: d.hold || d.impact,
      owner: d.owner || "未指派",
      deadline: d.deadline || time(d.created),
      urgent: d.overdue || d.priority === 3,
      action: () => c.show("decision", d),
    })),
    ...runs
      .filter((r) => r.status === "失败")
      .map((r) => ({
        key: "r" + r.id,
        type: "异常任务",
        title: r.focus,
        name: "任务 #" + r.id,
        body: r.summary,
        hint: "可从有效检查点重试",
        owner: "系统",
        deadline: time(r.created),
        urgent: true,
        action: () => c.show("run", r),
      })),
    ...memories
      .filter((m) => m.status === "待审核")
      .map((m) => ({
        key: m.uid,
        type: "记忆审核",
        title: m.rule,
        name: m.sku || sites[m.site] || "工作区",
        body: m.body,
        hint: m.source,
        owner: m.author,
        deadline: time(m.created),
        action: () => c.show("memory", m),
      })),
  ];
  const list = tasks
    .filter(
      (t) =>
        (filter === "全部" || filter === t.type) &&
        (t.title + t.name + t.owner + t.body)
          .toLowerCase()
          .includes(q.trim().toLowerCase()),
    )
    .sort((a, b) => Number(!!b.urgent) - Number(!!a.urgent));
  return (
    <section className="card v3box">
      <div className="flex">
        <h2>
          站点待办 <em>{tasks.length}</em>
        </h2>
        <small>按紧急程度排序 · 查看证据后人工处理</small>
      </div>
      <div className="v3filters">
        <div className="v3tabs">
          {[
            "全部",
            "待审批",
            "待执行",
            "待复盘",
            "记忆审核",
            "新品立项",
            "异常任务",
          ].map((t) => (
            <button key={t} aria-pressed={filter === t} onClick={() => set(t)}>
              {t}{" "}
              <em>
                {t === "全部"
                  ? tasks.length
                  : tasks.filter((r) => r.type === t).length}
              </em>
            </button>
          ))}
        </div>
        <input
          aria-label="搜索待办"
          placeholder="商品、任务或负责人"
          value={q}
          onChange={(e) => search(e.target.value)}
        />
      </div>
      {list.map((t) => (
        <button key={t.key} className="v3row" onClick={t.action}>
          <div>
            <b>{t.title}</b>
            <small>{t.name}</small>
          </div>
          <div>
            <b>{t.body}</b>
            <small>{t.hint}</small>
          </div>
          <div>
            <b>{t.owner}</b>
            <small>
              <Clock3 size={12} /> {t.deadline}
            </small>
          </div>
          <span className={t.urgent ? "v3red" : "v3blue"}>
            {t.type} <ChevronRight size={14} />
          </span>
        </button>
      ))}
      {!list.length && (
        <Empty
          action={
            <button className="link" onClick={() => c.go("决策中心")}>
              查看全部记录
            </button>
          }
        >
          没有匹配的待办
        </Empty>
      )}
    </section>
  );
}

export function MemoryReview({ c, m }: Props & { m: Row }) {
  const ok =
    canReview(c) &&
    (m.site !== "*" ||
      (c.data.user.role === "admin" && c.data.user.sites.length === 4));
  const handle = (op: string) =>
    c.act(async () => {
      await api("memories/" + m.uid, { op });
      c.close();
      await c.reload();
      c.notify("已" + op + "该条记忆");
    });
  return (
    <div className="v3note">
      <div className="flex">
        <b>
          {m.sku || sites[m.site] || "整个工作区"} · {m.rule}
        </b>
        <span className="v3blue">{m.status}</span>
      </div>
      <p>{m.body}</p>
      <small>
        {m.source} · {m.author} · {time(m.created)}{" "}
        {m.expires ? " · 有效至 " + m.expires : ""}
        {m.reviewer ? " · 审核人 " + m.reviewer : ""}
      </small>
      {ok && m.status === "待审核" && (
        <div className="actions">
          <button
            disabled={c.busy}
            className="btn primary"
            onClick={() => handle("确认")}
          >
            确认生效
          </button>
          <button
            disabled={c.busy}
            className="btn"
            onClick={() => handle("忽略")}
          >
            忽略
          </button>
        </div>
      )}
      {ok && m.status === "已确认" && (
        <button
          disabled={c.busy}
          className="link"
          onClick={() => handle("撤销")}
        >
          撤销规则或经验
        </button>
      )}
      {!ok && m.status === "待审核" && (
        <small>需由有权限的主管或管理员审核</small>
      )}
    </div>
  );
}
export function MemoryPage({ c }: Props) {
  const { site, user, items, memories } = c.data;
  const [group, change] = useState("全部"),
    [scope, setScope] = useState(c.sku || ""),
    [body, edit] = useState(""),
    [rule, choose] = useState("经验"),
    [expires, until] = useState("");
  const global = user.role === "admin" && user.sites.length === 4;
  const list = memories.filter((m) => group === "全部" || m.status === group);
  return (
    <>
      <section className="card v3box">
        <h2>运营经验与约束</h2>
        <p className="hint">
          复盘结果自动进入候选区。确认后，经验会附在分析证据中，暂停规则会阻止对应建议生成和审批。已有工单仍需人工核查。
        </p>
        {!c.data.readonly && (
          <form
            className="v3form"
            onSubmit={(e) => {
              e.preventDefault();
              void c.act(async () => {
                await api("memories", {
                  site: scope === "*" ? scope : site,
                  sku: scope === "*" ? "" : scope,
                  body,
                  rule,
                  expires: expires || null,
                });
                edit("");
                change("待审核");
                await c.reload();
                c.notify("已提交记忆，等待审核");
              });
            }}
          >
            <div className="v3filters">
              <select
                aria-label="记忆范围"
                value={scope}
                onChange={(e) => setScope(e.target.value)}
              >
                <option value="">{sites[site]} · 全站</option>
                {global && <option value="*">整个工作区</option>}
                {items.map((p) => (
                  <option key={p.sku} value={p.sku}>
                    {p.sku} · {p.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="记忆类型"
                value={rule}
                onChange={(e) => choose(e.target.value)}
              >
                {["经验", "暂停补货", "暂停调价", "暂停投放调整"].map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
              <label>
                有效至{" "}
                <input
                  aria-label="记忆有效期"
                  type="date"
                  value={expires}
                  onChange={(e) => until(e.target.value)}
                />
              </label>
            </div>
            <textarea
              placeholder="记录依据、适用条件或复盘结论"
              aria-label="记忆内容"
              value={body}
              onChange={(e) => edit(e.target.value)}
              required
              minLength={2}
              maxLength={500}
            />
            <button
              className="btn primary"
              disabled={c.busy || body.trim().length < 2}
            >
              提交审核
            </button>
          </form>
        )}
      </section>
      <section className="card v3box">
        <div className="v3tabs">
          {["全部", "待审核", "已确认", "已过期", "已撤销", "已忽略"].map(
            (x) => (
              <button
                key={x}
                aria-pressed={x === group}
                onClick={() => change(x)}
              >
                {x}
              </button>
            ),
          )}
        </div>
        {list.map((m) => (
          <MemoryReview key={m.uid} c={c} m={m} />
        ))}
        {!list.length && (
          <Empty>此范围暂无记忆。完成工单复盘后，经验会出现在这里。</Empty>
        )}
      </section>
    </>
  );
}

export function Assignment({ c, d }: Props & { d: Row }) {
  const [owner, set] = useState(d.owner || ""),
    [deadline, until] = useState(d.deadline || "");
  return (
    <>
      <small>
        执行负责人 · {d.owner || "未指派"}　截止日期 · {d.deadline || "未设置"}
      </small>
      {canReview(c) && (
        <details className="v3detail">
          <summary>指派工单</summary>
          <div className="v3filters">
            <input
              maxLength={40}
              aria-label="负责人"
              placeholder="负责人"
              value={owner}
              onChange={(e) => set(e.target.value)}
            />
            <input
              type="date"
              aria-label="截止日期"
              value={deadline}
              onChange={(e) => until(e.target.value)}
            />
            <button
              className="btn"
              disabled={c.busy || !owner.trim() || !deadline}
              onClick={() =>
                c.act(async () => {
                  await api("assign/" + d.id, {
                    owner,
                    deadline,
                    run_id: d.run_id,
                    version: d.assignment_version || 0,
                  });
                  c.close();
                  await c.reload();
                  c.notify("已指派工单");
                })
              }
            >
              保存指派
            </button>
          </div>
        </details>
      )}
    </>
  );
}

export function Profile({ c, p }: Props & { p: Row }) {
  const [profileVersion, version] = useState(p.profile.version || 0),
    [tab, set] = useState("经营概况"),
    [asin, change] = useState(p.profile.asin || ""),
    [supplier, edit] = useState(p.profile.supplier || "");
  const history = c.data.decisions
    .filter((d) => d.sku === p.sku)
    .sort((a, b) =>
      String(b.updated || b.created).localeCompare(a.updated || a.created),
    );
  const memories = c.data.memories.filter((m) => !m.sku || m.sku === p.sku);
  const reviews = p.reviews as Row[];
  const facts = [
    ["销售额", usd(p.revenue)],
    ["净利润", usd(p.profit)],
    ["净利率", pct(p.margin)],
    ["订单量", number(p.orders)],
    ["售价", usd(p.price)],
    ["竞品价", p.rival ? usd(p.rival) : "—"],
    ["单件成本", usd(p.cost)],
    ["库存 / 在途", p.stock + " / " + p.inbound],
    ["交期", p.lead + " 天"],
    ["可售天数", p.cover ?? "—"],
    ["预测整箱需求", p.forecast?.need ?? "缺最新日报"],
    ["日均订单", p.velocity ?? "—"],
    ["广告费", usd(p.ad)],
    ["ACoS", pct(p.acos)],
    ["ROAS", p.roas == null ? "—" : p.roas + " 倍"],
    ["转化率", pct(p.conversion)],
    ["样本", p.samples + " 天"],
  ];
  return (
    <>
      <Product p={p} />
      <small>{p.title}</small>
      <div className="v3tabs">
        {["经营概况", "趋势", "评论", "决策时间线", "记忆"].map((x) => (
          <button key={x} aria-pressed={tab === x} onClick={() => set(x)}>
            {x}
          </button>
        ))}
      </div>
      <AnimatePresence mode="wait">
        <motion.div
          className="v3profile"
          key={tab}
          initial={{ opacity: 0, y: 4 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -3 }}
        >
          {tab === "经营概况" && (
            <>
              <div className="flex">
                <h3>SKU 经营档案</h3>
                <small>
                  近 {c.data.days} 天 · {c.data.end}
                </small>
              </div>
              {p.signals.map((s: Row) => (
                <div className="v3signal" key={s.label}>
                  <b>{s.label}</b> {s.detail}
                </div>
              ))}
              <div className="facts">
                {facts.map(([k, v]) => (
                  <div key={k}>
                    <small>{k}</small>
                    <b>{v}</b>
                  </div>
                ))}
              </div>
              <details className="v3detail">
                <summary>
                  供应商与 ASIN · {p.profile.supplier || "未登记"}
                </summary>
                <div className="v3form">
                  <input
                    aria-label="ASIN"
                    value={asin}
                    maxLength={10}
                    disabled={!canReview(c)}
                    placeholder="ASIN · 10 位字母数字"
                    onChange={(e) => change(e.target.value.toUpperCase())}
                  />
                  <input
                    aria-label="供应商"
                    value={supplier}
                    maxLength={120}
                    disabled={!canReview(c)}
                    placeholder="供应商"
                    onChange={(e) => edit(e.target.value)}
                  />
                  {profileVersion !== (p.profile.version || 0) && (
                    <small role="alert">档案版本已变化，请重新打开核对</small>
                  )}
                  {canReview(c) && (
                    <button
                      className="btn"
                      disabled={
                        c.busy ||
                        profileVersion !== (p.profile.version || 0) ||
                        (!!asin && !/^[A-Z0-9]{10}$/.test(asin))
                      }
                      onClick={() =>
                        c.act(async () => {
                          await api("product-info", {
                            asin,
                            supplier,
                            site: c.data.site,
                            sku: p.sku,
                            version: profileVersion,
                          });
                          version(profileVersion + 1);
                          await c.reload();
                          c.notify("档案已保存");
                        })
                      }
                    >
                      保存档案
                    </button>
                  )}
                </div>
              </details>
              {history.filter(active).map((d) => (
                <button
                  key={d.id}
                  className="v3history"
                  onClick={() => c.show("decision", d)}
                >
                  <b>{d.title}</b>
                  <span>
                    {d.status} <ChevronRight size={14} />
                  </span>
                </button>
              ))}
            </>
          )}
          {tab === "趋势" && <ProductTrend c={c} sku={p.sku} />}
          {tab === "评论" && (
            <>
              <h3>
                {reviews.length} 条评论 ·{" "}
                {reviews.filter((r) => r.rating <= 3).length} 条低星
              </h3>
              {reviews.map((r, i) => (
                <div className="v3note" key={i}>
                  <small>
                    {r.rating} 星 · {r.day}
                  </small>
                  <p>{r.body}</p>
                </div>
              ))}
              <button
                className="btn"
                onClick={() => {
                  c.pick(p.sku);
                  c.go("评论与文案");
                }}
              >
                查看评论与文案
              </button>
            </>
          )}
          {tab === "决策时间线" && (
            <>
              {history.map((d) => (
                <button
                  className="v3timeline"
                  key={d.id}
                  onClick={() => c.show("decision", d)}
                >
                  <small>
                    {time(d.updated || d.created)} · #{d.id} · {d.status}{" "}
                    {d.feedback}
                  </small>
                  <b>{d.title}</b>
                  <span>{d.action}</span>
                  <small>{d.result || d.note || d.impact}</small>
                </button>
              ))}
              {!history.length && <Empty>暂无关联决策</Empty>}
            </>
          )}
          {tab === "记忆" && (
            <>
              {memories.map((m) => (
                <MemoryReview key={m.uid} c={c} m={m} />
              ))}
              <button
                className="btn"
                onClick={() => {
                  c.pick(p.sku);
                  c.go("运营记忆");
                }}
              >
                提报运营记忆
              </button>
            </>
          )}
        </motion.div>
      </AnimatePresence>
      <div className="actions v3sticky">
        <button
          className="btn"
          onClick={() => {
            c.pick(p.sku);
            c.go("运营 Copilot");
          }}
        >
          <Sparkles size={15} />
          带入工作台
        </button>
        <button
          className="btn primary"
          disabled={c.data.readonly || c.busy}
          onClick={() => c.show("new", p)}
        >
          分析此商品
          <ArrowUpRight size={14} />
        </button>
      </div>
    </>
  );
}

function ProductTrend({ c, sku }: Props & { sku: string }) {
  const [data, set] = useState<Row[]>(),
    [error, fail] = useState(""),
    [metric, change] = useState("revenue");
  const { site, days, settings } = c.data;
  useEffect(() => {
    let active = true;
    fail("");
    set(undefined);
    void api(
      "product-series?" +
        new URLSearchParams({ site, sku, days: String(days) }),
    )
      .then((x) => {
        if (active) set(x);
      })
      .catch((e) => {
        if (active) fail(e.message);
      });
    return () => {
      active = false;
    };
  }, [site, sku, days, settings.revision]);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">读取商品日报…</p>;
  if (!data.length) return <Empty>统计周期内暂无日报</Empty>;
  const labels: Record<string, string> = {
    revenue: "销售额",
    profit: "净利润",
    ad: "广告费",
    orders: "订单量",
  };
  const values = data.map((r) => Number(r[metric])),
    high = Math.max(0, ...values),
    low = Math.min(0, ...values);
  const y = (n: number) => 110 - ((n - low) / (high - low || 1)) * 100;
  const display = (n: number) => (metric === "orders" ? number(n) : usd(n));
  return (
    <>
      <div className="v3tabs">
        {Object.entries(labels).map(([k, name]) => (
          <button key={k} aria-pressed={k === metric} onClick={() => change(k)}>
            {name}
          </button>
        ))}
      </div>
      <h3>
        {labels[metric]}趋势 · {data.length} 天有记录
      </h3>
      <small>
        最低 {display(Math.min(...values))}　最高 {display(Math.max(...values))}
      </small>
      <svg
        role="img"
        aria-label={labels[metric] + "按日柱状图，明细如下"}
        viewBox="0 0 320 120"
      >
        <path d={"M0 " + y(0) + " H320"} stroke="#b4c5da" />
        {data.map((r) => {
          const n = Number(r[metric]),
            offset =
              days -
              1 -
              Math.round(
                (Date.parse(c.data.end) - Date.parse(r.day)) / 86400000,
              );
          return (
            <motion.rect
              key={metric + r.day}
              x={((offset + 0.12) * 320) / days}
              width={(0.76 * 320) / days}
              y={Math.min(y(n), y(0))}
              height={Math.max(0.5, Math.abs(y(n) - y(0)))}
              fill={n < 0 ? "#ca4250" : "#2866fa"}
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
            >
              <title>{r.day + " " + display(n)}</title>
            </motion.rect>
          );
        })}
      </svg>
      <div className="flex">
        <small>{c.data.start}</small>
        <small>{c.data.end}</small>
      </div>
      {data.length < days && (
        <small>缺少 {days - data.length} 天日报，图中留空</small>
      )}
      {[...data].reverse().map((r) => (
        <div className="flex" key={r.day}>
          <small>{r.day}</small>
          <b>{display(r[metric])}</b>
        </div>
      ))}
    </>
  );
}
