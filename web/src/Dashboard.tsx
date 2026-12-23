import { useState, useRef, useEffect, type ReactNode } from "react";
import {
  ChevronDown,
  ArrowRight,
  ChevronRight,
  CircleDollarSign,
  ShoppingBag,
  Wallet,
  MousePointerClick,
  CircleHelp,
  Package,
  ArrowUpRight,
  ArrowDownRight,
  Inbox,
  SlidersHorizontal,
  Download,
  CircleDot,
} from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import {
  agentIcons,
  agentNames,
  colors,
  csv,
  number,
  pct,
  usd,
  totals,
  type Row,
  type AppCtx,
} from "./lib";

export function Empty({
  children,
  action,
}: {
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <Inbox size={31} strokeWidth={1.4} />
      <span>{children}</span>
      {action}
    </div>
  );
}
export function AgentIcon({
  name,
  small = false,
}: {
  name: string;
  small?: boolean;
}) {
  const i = agentNames.indexOf(name),
    Icon = agentIcons[i] || CircleDot,
    color = colors[i] || colors[0];
  return (
    <span
      className={"agentIcon " + (small ? "small" : "")}
      style={{ background: color + "12", color }}
    >
      <Icon size={small ? 16 : 20} />
    </span>
  );
}
export function Product({ p }: { p: Row }) {
  return (
    <div className="product">
      {p.image ? (
        <img src={"/" + p.image + ".jpg"} alt="" />
      ) : (
        <span className="agentIcon">
          <Package size={19} />
        </span>
      )}
      <div>
        <strong>{p.name}</strong>
        <small>{p.sku}</small>
      </div>
    </div>
  );
}
export function Select({
  label,
  value,
  items,
  change,
  disabled,
  icon,
}: {
  label: string;
  value: string;
  items: Record<string, string>;
  change: (s: string) => void;
  disabled?: boolean;
  icon?: ReactNode;
}) {
  return (
    <label className="select">
      {icon}
      <span>{items[value] || value}</span>
      <ChevronDown size={14} />
      <select
        disabled={disabled}
        aria-label={label}
        value={value}
        onChange={(e) => change(e.target.value)}
      >
        {Object.entries(items).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );
}
const kpis = [
  {
    key: "revenue",
    label: "销售额",
    Icon: CircleDollarSign,
    color: "#326bff",
    format: usd,
    hint: "所选周期内的商品销售收入，以美元计",
  },
  {
    key: "orders",
    label: "订单量",
    Icon: ShoppingBag,
    color: "#8c60f6",
    format: (x: number) => number(x),
    hint: "所选周期内的订单合计",
  },
  {
    key: "profit",
    label: "净利润",
    Icon: Wallet,
    color: "#09ae91",
    format: usd,
    hint: "使用日报净利润字段，演示数据已扣除商品成本、费用和广告支出",
  },
  {
    key: "conversion",
    label: "转化率",
    Icon: MousePointerClick,
    color: "#ff902a",
    format: (x: number) => (x == null ? "—" : number(x, 2) + "%"),
    hint: "订单量 ÷ 访问量，按周期汇总计算",
  },
];
type Point = [number, number];
function curve(ps: Point[]) {
  let d = "";
  ps.forEach(([x, y], i) => {
    if (!i) {
      d = "M" + x + "," + y;
      return;
    }
    const [a, b] = ps[i - 1],
      before = ps[i - 2] || ps[i - 1],
      after = ps[i + 1] || ps[i];
    d +=
      " C" +
      [
        a + (x - before[0]) * 0.16,
        b + (y - before[1]) * 0.16,
        x - (after[0] - a) * 0.16,
        y - (after[1] - b) * 0.16,
        x,
        y,
      ].join(" ");
  });
  return d;
}
function Spark({
  values,
  color,
  id,
}: {
  values: number[];
  color: string;
  id: string;
}) {
  const reduced = useReducedMotion();
  if (values.length < 2) return null;
  const data = values.slice(-18),
    min = Math.min(...data),
    max = Math.max(...data);
  const path = curve(
    data.map((v, i) => [
      2 + (i * 100) / Math.max(1, data.length - 1),
      33 - ((v - min) / (max - min || 1)) * 28,
    ]),
  );
  return (
    <svg className="spark" viewBox="0 0 104 42" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop stopColor={color} stopOpacity=".2" />
          <stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={path + " L102 42 L2 42Z"} fill={"url(#" + id + ")"} />
      <motion.path
        initial={{ pathLength: reduced ? 1 : 0 }}
        animate={{ pathLength: 1 }}
        transition={{ duration: 0.6 }}
        d={path}
        stroke={color}
        strokeWidth="2"
        strokeLinecap="round"
        fill="none"
      />
    </svg>
  );
}
export function Trend({
  c,
  metric,
  setMetric,
}: {
  c: AppCtx;
  metric: string;
  setMetric: (k: string) => void;
}) {
  const reduced = useReducedMotion();
  const { series, previous, days } = c.data;
  const [hover, setHover] = useState<number | null>(null),
    [compare, setCompare] = useState(true);
  const box = useRef<HTMLDivElement>(null),
    [w, setW] = useState(620);
  useEffect(() => {
    const ro = new ResizeObserver(([t]) =>
      setW(Math.floor(t.contentRect.width)),
    );
    ro.observe(box.current!);
    return () => ro.disconnect();
  }, []);
  const k = kpis.find((x) => x.key === metric)!,
    money = ["profit", "revenue"].includes(metric),
    percent = metric === "conversion";
  const complete = previous.length === days && series.length === days,
    draw = compare && complete;
  const all = [...series, ...(draw ? previous : [])].map((d) => d[metric] ?? 0);
  const lo = Math.min(...all, 0),
    hi = Math.max(1, ...all),
    scale = Math.pow(10, Math.floor(Math.log10((hi - lo) / 4)));
  const step =
    ([1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find(
      (x) => x * scale >= (hi - lo) / 4,
    ) ?? 10) * scale;
  const low = Math.floor(lo / step) * step,
    high = Math.ceil(hi / step) * step;
  const start = money ? 54 : 42,
    end = w - 14,
    h = 193;
  const x = (i: number) =>
    start + ((end - start) * i) / Math.max(1, series.length - 1);
  const y = (v: number) => 9 + (h * (high - v)) / (high - low);
  const path = (a: Row[]) => curve(a.map((v, i) => [x(i), y(v[metric] ?? 0)]));
  const ticks = Array.from(
    { length: Math.round((high - low) / step) + 1 },
    (_, i) => low + i * step,
  );
  const last = series.length - 1,
    idx = hover != null && series[hover] ? hover : null;
  const tickCount = Math.min(w < 460 ? 4 : 7, series.length);
  return (
    <section className="card trend">
      <div className="sectionHead">
        <h2>经营趋势</h2>
        <Select
          label="趋势指标"
          value={metric}
          change={setMetric}
          items={Object.fromEntries(kpis.map((k) => [k.key, k.label]))}
        />
      </div>
      <div className="legend">
        <span>
          <i />
          本期
        </span>
        <button
          className={complete && !draw ? "off" : ""}
          disabled={!complete}
          onClick={() => setCompare(!compare)}
        >
          <i />
          {complete ? "上期" : "上期数据不完整"}
        </button>
        <span className="unit">
          {money ? "单位 USD" : percent ? "单位 %" : "单位 单"}
        </span>
      </div>
      <div
        className="chart"
        ref={box}
        tabIndex={0}
        role="img"
        aria-label={k.label + "趋势，使用左右方向键查看每日数值"}
        onKeyDown={(e) => {
          if (["ArrowRight", "ArrowLeft"].includes(e.key)) {
            e.preventDefault();
            setHover(
              Math.min(
                last,
                Math.max(0, (idx ?? 0) + (e.key === "ArrowRight" ? 1 : -1)),
              ),
            );
          }
        }}
        onBlur={() => setHover(null)}
        onPointerLeave={() => setHover(null)}
        onPointerMove={(e) =>
          setHover(
            Math.max(
              0,
              Math.min(
                last,
                Math.round(
                  (last *
                    (e.clientX -
                      e.currentTarget.getBoundingClientRect().left -
                      start)) /
                    (end - start),
                ),
              ),
            ),
          )
        }
      >
        <svg
          width="100%"
          height="100%"
          viewBox={"0 0 " + w + " 238"}
          preserveAspectRatio="none"
        >
          <defs>
            <linearGradient id="fillChart" x1="0" y1="0" x2="0" y2="1">
              <stop stopColor="#4285ff" stopOpacity=".22" />
              <stop offset="1" stopColor="#4285ff" stopOpacity=".012" />
            </linearGradient>
          </defs>
          {ticks.map((t) => (
            <g key={t}>
              <line
                x1={start}
                x2={end}
                y1={y(t)}
                y2={y(t)}
                stroke="#e4e9f1"
                strokeDasharray="4 4"
              />
              <text x={start - 12} y={y(t) + 4} textAnchor="end">
                {number(t, t % 1 ? 1 : 0)}
                {percent ? "%" : ""}
              </text>
            </g>
          ))}
          {Array.from({ length: tickCount }, (_, i) =>
            Math.round((i * last) / Math.max(1, tickCount - 1)),
          ).map((i) => (
            <text
              key={i}
              x={x(i)}
              y={229}
              textAnchor={i === last ? "end" : i === 0 ? "start" : "middle"}
            >
              {series[i].day.slice(5).replace("-", "/")}
            </text>
          ))}
          <path
            d={path(series) + " L" + x(last) + " 202 L" + start + " 202Z"}
            fill="url(#fillChart)"
          />
          {draw && (
            <path
              d={path(previous)}
              stroke="#9bbaff"
              strokeWidth="2"
              strokeDasharray="5 5"
              strokeLinecap="round"
              fill="none"
            />
          )}
          <motion.path
            key={metric + days}
            d={path(series)}
            fill="none"
            stroke="#326bff"
            strokeWidth="2.8"
            strokeLinecap="round"
            initial={{ pathLength: reduced ? 1 : 0 }}
            animate={{ pathLength: 1 }}
            transition={{ duration: 0.7 }}
          />
          {idx != null && (
            <line
              x1={x(idx)}
              x2={x(idx)}
              y1="8"
              y2="202"
              stroke="#aec3ed"
              strokeDasharray="3 4"
            />
          )}
          {last >= 0 && (
            <circle
              cx={x(idx ?? last)}
              cy={y(series[idx ?? last][metric])}
              r={4.5}
              fill="#326bff"
              stroke="white"
              strokeWidth={2}
            />
          )}
        </svg>
        {idx != null && (
          <div
            className="tooltip"
            style={{
              left: Math.max(0, Math.min(w - 168, x(idx) + 8)),
              top: 18,
            }}
          >
            <small>{series[idx].day}</small>
            <b>本期　{k.format(series[idx][metric])}</b>
            {draw && <span>上期　{k.format(previous[idx][metric])}</span>}
          </div>
        )}
      </div>
    </section>
  );
}
function Activity({ c }: { c: AppCtx }) {
  const list = c.data.runs
    .flatMap((r) => r.trace.map((a: Row) => ({ ...a, r })))
    .slice(0, 5);
  return (
    <section className="card activity">
      <div className="sectionHead">
        <h2>智能体动态</h2>
        <button className="link" onClick={() => c.go("智能体协作")}>
          查看全部
          <ChevronRight size={15} />
        </button>
      </div>
      <div className="activities">
        {list.map(({ agent, r, hits, checked }, i) => {
          const hit = hits[0];
          const product = c.data.items.find((x) => x.sku === hit?.sku);
          const text = hit
            ? [
                hit.sku + " 库存预警",
                hit.sku +
                  (hit.title === "广告归因复核"
                    ? " 广告归因待查"
                    : " 广告 ACoS 超出目标"),
                hit.sku + " 发现竞品价格差异",
                "识别 " + hit.facts["低星数"] + " 条低星评论",
                hit.sku + " 标题信息待完善",
              ][agentNames.indexOf(agent)]
            : "已检查 " + checked + " 款商品，未发现异常";
          return (
            <button
              key={i}
              className="activityRow"
              onClick={() => c.show("run", r)}
            >
              <AgentIcon name={agent} />
              <div>
                <div className="flex">
                  <b>{agent}智能体</b>
                  <small>{r.created.slice(11, 16)}</small>
                </div>
                <p>
                  {agent === agentNames[0] && hit
                    ? (product?.name || hit.sku) + " 触发补货预警"
                    : text}
                </p>
              </div>
            </button>
          );
        })}
        {!list.length && <Empty>暂无协作记录</Empty>}
      </div>
    </section>
  );
}
export function Decisions({ c, mini = false }: { c: AppCtx; mini?: boolean }) {
  const [status, setStatus] = useState("待审批"),
    [agent, setAgent] = useState("全部智能体"),
    [priority, setPriority] = useState("全部优先级");
  const pending = c.data.decisions.filter((d) => d.status === "待审批");
  const list = c.data.decisions.filter(
    (d) =>
      (status === "全部" || d.status === status) &&
      (agent === "全部智能体" || d.agent === agent) &&
      (priority === "全部优先级" ||
        ["", "低", "中", "高"][d.priority] === priority),
  );
  return (
    <section className="card decisions">
      <div className="sectionHead">
        {mini ? (
          <>
            <h2>
              待审批决策 <em>{pending.length}</em>
            </h2>
            <button className="link" onClick={() => c.go("决策中心")}>
              查看全部
              <ChevronRight size={15} />
            </button>
          </>
        ) : (
          <div className="tabs">
            {["待审批", "待执行", "已完成", "已驳回", "全部"].map((t) => (
              <button
                key={t}
                className={status === t ? "chosen" : ""}
                onClick={() => setStatus(t)}
              >
                {t}
                {t === "待审批" && <em>{pending.length}</em>}
              </button>
            ))}
          </div>
        )}
      </div>
      {!mini && (
        <div className="filters">
          <Select
            label="智能体"
            icon={<SlidersHorizontal size={15} />}
            items={Object.fromEntries(
              ["全部智能体", ...agentNames].map((x) => [x, x]),
            )}
            value={agent}
            change={setAgent}
          />
          <Select
            label="优先级"
            items={{ 全部优先级: "全部优先级", 高: "高", 中: "中", 低: "低" }}
            value={priority}
            change={setPriority}
          />
          <button
            disabled={!list.length}
            className="btn right"
            onClick={() =>
              csv(
                "决策记录",
                [
                  "编号",
                  "商品",
                  "SKU",
                  "建议",
                  "影响",
                  "状态",
                  "执行结果",
                  "评价",
                ],
                list.map((d) => [
                  d.id,
                  d.name,
                  d.sku,
                  d.action,
                  d.impact,
                  d.status,
                  d.result,
                  d.feedback,
                ]),
              )
            }
          >
            <Download size={15} />
            导出
          </button>
        </div>
      )}
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>关联商品</th>
              <th>决策建议</th>
              <th>来源智能体</th>
              <th>优先级</th>
              <th>{mini ? "预估影响" : "处理状态"}</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {(mini ? list.slice(0, 5) : list).map((d) => (
              <tr key={d.id} onClick={() => c.show("decision", d)}>
                <td>
                  <Product p={d} />
                </td>
                <td>
                  <b>{d.title}</b>
                  <small>{d.action}</small>
                </td>
                <td>
                  <span className="inline">
                    <AgentIcon name={d.agent} small />
                    {d.agent}
                  </span>
                </td>
                <td>
                  <span className={"priority p" + d.priority}>
                    <i />
                    {["", "低", "中", "高"][d.priority]}
                  </span>
                </td>
                <td>{mini ? d.impact : d.status}</td>
                <td>
                  <button className="link">
                    {d.status === "待审批" &&
                    !c.data.readonly &&
                    c.data.user.role !== "operator"
                      ? "去审批"
                      : "查看"}
                    <ArrowRight size={14} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!list.length && (
        <Empty
          action={
            <button className="link" onClick={() => c.show("new")}>
              发起分析
            </button>
          }
        >
          当前没有匹配的决策
        </Empty>
      )}
    </section>
  );
}
import { Workstrip } from "./Operations";
export function Dashboard({ c }: { c: AppCtx }) {
  const { series, previous, days } = c.data,
    [metric, setMetric] = useState("revenue");
  const cur = totals(series),
    prev = totals(previous);
  if (!series.length)
    return (
      <section className="card">
        <Empty
          action={
            <button className="btn primary" onClick={() => c.go("数据管理")}>
              导入数据
            </button>
          }
        >
          自有数据区尚无记录，导入商品日报后即可分析
        </Empty>
      </section>
    );
  return (
    <>
      <Workstrip c={c} />
      <div className="kpis">
        {kpis.map(({ key, label, Icon, color, format, hint }) => {
          const diff =
            prev[key] &&
            cur[key] != null &&
            previous.length === days &&
            series.length === days
              ? ((cur[key] - prev[key]) * 100) / Math.abs(prev[key])
              : null;
          return (
            <button
              className="card kpi"
              key={key}
              onClick={() => setMetric(key)}
              title={hint}
            >
              <div className="inline">
                <span
                  className="metricIcon"
                  style={{ background: color + "12", color }}
                >
                  <Icon size={18} />
                </span>
                {label}
                <CircleHelp size={13} color="#a5adbb" />
              </div>
              <strong>{format(cur[key])}</strong>
              <div className="change">
                {diff == null ? (
                  "暂无完整对照期"
                ) : (
                  <>
                    <span className={diff >= 0 ? "up" : "down"}>
                      {diff >= 0 ? (
                        <ArrowUpRight size={14} />
                      ) : (
                        <ArrowDownRight size={14} />
                      )}
                      {pct(Math.abs(diff))}
                    </span>
                    较上期
                  </>
                )}
              </div>
              <Spark
                values={series.map((d) => d[key] ?? 0)}
                id={key}
                color={color}
              />
            </button>
          );
        })}
      </div>
      <div className="overview">
        <Trend c={c} metric={metric} setMetric={setMetric} />
        <Activity c={c} />
      </div>
      <Decisions c={c} mini />
    </>
  );
}
