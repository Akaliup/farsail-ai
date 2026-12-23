import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  ChevronRight,
  Download,
  LoaderCircle,
  RotateCcw,
  ChartSpline,
  CalendarDays,
  AlertCircle,
} from "lucide-react";
import { type AppCtx, api, csv, number, pct, usd } from "./lib";
import { Select, Empty } from "./Dashboard";
import "./forecast.css";

type Observation = {
  day: string;
  value: number;
  low?: number | null;
  high?: number | null;
};
type Metrics = { mae: number; wape: number | null; bias: number };
type Model = { key: string; name: string; validation: Metrics; test: Metrics };
type Supply = {
  sku: string;
  name: string;
  stock: number;
  inbound: number;
  cost: number;
  lead: number;
  need: number;
  qty: number;
  shortage: number;
  spend: number;
  days: number | null;
  target: number;
  urgent: number;
  gap: number;
  model: string;
  samples: number;
  target_demand: number;
  forecast_total: number;
};
type Data = {
  site: string;
  sku: string;
  end: string;
  horizon: number;
  delay: number;
  shock: number;
  strategy: string;
  quality: {
    fallback: boolean;
    discarded: number;
    samples: number;
    model: string;
    safety: number;
    target: number;
    lead: number;
  };
  history: Observation[];
  forecast: Observation[];
  models: Model[];
  selected: string;
  windows: number;
  holdout: ({ day: string; actual: number } & Record<string, number>)[];
  folds: {
    cutoff: string;
    start: string;
    end: string;
    metrics: Record<string, Metrics>;
  }[];
  plan: Supply[];
  excluded: string[];
  totals: {
    budget: number;
    spend: number;
    remaining: number;
    need: number;
    qty: number;
    shortage: number;
    method: string;
  };
};

function DemandPlot({ data }: { data: Data }) {
  const reduced = useReducedMotion();
  const [cursor, setCursor] = useState<number | null>(null);
  const chart = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) =>
      setWidth(Math.max(220, Math.floor(entry.contentRect.width))),
    );
    observer.observe(chart.current!);
    return () => observer.disconnect();
  }, []);
  const prior = data.history.slice(-Math.min(28, data.horizon * 2));
  const sequence = [...prior, ...data.forecast];
  const pivot = prior.length - 1,
    last = sequence.length - 1;
  const step = Math.max(
    1,
    Math.ceil(Math.max(...sequence.map((d) => d.high ?? d.value)) / 4),
  );
  const left = step > 999 ? 68 : 40,
    space = width - left - 11;
  const x = (i: number) => left + (space * i) / last;
  const y = (v: number) => 175 - (160 * v) / (step * 4);
  const toPath = (
    points: Observation[],
    offset: number,
    field: "high" | "low" | "value" = "value",
  ) =>
    points
      .map((d, i) => [x(i + offset), y(d[field] ?? d.value)].join(","))
      .join(" ");
  const ids = Array.from({ length: width > 570 ? 7 : 4 }, (_, i) =>
    Math.round((last * i) / (width > 570 ? 6 : 3)),
  );
  const upper = toPath(data.forecast, pivot + 1, "high");
  const lower = toPath(data.forecast, pivot + 1, "low")
    .split(" ")
    .reverse()
    .join(" ");
  const at = cursor === null ? null : Math.min(last, Math.max(0, cursor));
  const point = at === null ? null : sequence[at];
  const summary =
    point && at !== null
      ? `${point.day} ${at <= pivot ? "实际" : "预测"} ${number(point.value, 1)} 单`
      : "";
  return (
    <div>
      <div className="fc-legend">
        <span>
          <i />
          历史订单
        </span>
        <span>
          <i />
          预测订单
        </span>
        {!data.quality.fallback && (
          <span>
            <i />
            历史误差带
          </span>
        )}
        <small>单位　单</small>
      </div>
      <div
        ref={chart}
        className="fc-plot"
        tabIndex={0}
        role="slider"
        aria-label="逐日订单，左右方向键切换日期"
        aria-valuemin={1}
        aria-valuemax={last + 1}
        aria-valuenow={(at ?? pivot) + 1}
        aria-valuetext={
          summary || data.end + " 实际 " + prior[pivot].value + " 单"
        }
        onFocus={() => setCursor(pivot)}
        onPointerMove={(e) =>
          setCursor(
            Math.round(
              ((e.clientX -
                e.currentTarget.getBoundingClientRect().left -
                left) *
                last) /
                space,
            ),
          )
        }
        onPointerLeave={() => setCursor(null)}
        onBlur={() => setCursor(null)}
        onKeyDown={(e) => {
          if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
            e.preventDefault();
            setCursor(
              e.key === "Home"
                ? 0
                : e.key === "End"
                  ? last
                  : Math.max(
                      0,
                      Math.min(
                        last,
                        (at ?? pivot) + (e.key === "ArrowRight" ? 1 : -1),
                      ),
                    ),
            );
          }
        }}
      >
        <svg
          width="100%"
          height="206"
          viewBox={`0 0 ${width} 206`}
          aria-hidden="true"
        >
          <rect
            x={x(pivot)}
            y={10}
            width={x(last) - x(pivot)}
            height={165}
            fill="#f0fbf8"
          />
          {[0, 1, 2, 3, 4].map((i) => (
            <g key={i}>
              <text textAnchor="end" x={left - 9} y={y(i * step) + 4}>
                {number(step * i)}
              </text>
              <line
                x1={left}
                x2={x(last)}
                y1={y(i * step)}
                y2={y(i * step)}
                stroke="#e4eaf3"
                strokeDasharray="4 4"
              />
            </g>
          ))}
          {ids.map((i) => (
            <text
              key={i}
              x={x(i)}
              y={197}
              textAnchor={i === last ? "end" : i === 0 ? "start" : "middle"}
            >
              {sequence[i].day.substring(5).replace("-", "/")}
            </text>
          ))}
          {!data.quality.fallback && (
            <polygon
              points={upper + " " + lower}
              fill="#9cddcf"
              opacity=".46"
            />
          )}
          <line
            x1={x(pivot)}
            x2={x(pivot)}
            y1={10}
            y2={175}
            stroke="#8fb5af"
            strokeDasharray="3 4"
          />
          <motion.polyline
            points={toPath(prior, 0)}
            stroke="#326bff"
            strokeWidth={2.3}
            fill="none"
            strokeLinejoin="round"
            initial={{ pathLength: reduced ? 1 : 0 }}
            animate={{ pathLength: 1 }}
            transition={{ duration: 0.46 }}
          />
          <polyline
            points={toPath(sequence.slice(pivot), pivot)}
            stroke="#008275"
            strokeWidth={2.5}
            fill="none"
            strokeDasharray="5 4"
            strokeLinejoin="round"
          />
          <circle
            cx={x(pivot)}
            cy={y(prior[pivot].value)}
            r={4}
            fill="#326bff"
            stroke="white"
            strokeWidth="1.5"
          />
          {at != null && point && (
            <g>
              <line x1={x(at)} x2={x(at)} y1={10} y2={175} stroke="#7590b8" />
              <circle
                cx={x(at)}
                cy={y(point.value)}
                r={4.5}
                fill={at <= pivot ? "#326bff" : "#008275"}
                stroke="white"
                strokeWidth="2"
              />
            </g>
          )}
        </svg>
        {point && at != null && (
          <div
            className="fc-tip"
            style={{
              left: Math.max(
                0,
                Math.min(width - 160, x(at) + (x(at) > width / 2 ? -158 : 10)),
              ),
            }}
          >
            <small>{point.day}</small>
            <b>
              {at <= pivot ? "实际" : "预测"}　
              {number(point.value, at <= pivot ? 0 : 1)} 单
            </b>
            {point.low != null && point.high != null && (
              <small>
                参考 {number(point.low, 1)} – {number(point.high, 1)} 单
              </small>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

const ratio = (value: number | null) => (value == null ? "—" : pct(value));
function Validation({ data }: { data: Data }) {
  if (data.quality.fallback)
    return (
      <Empty>
        至少需要连续 42 天日报才能回测 · 当前有 {data.quality.samples} 天
      </Empty>
    );
  const model = data.models.find((m) => m.key === data.selected)!;
  return (
    <>
      <p>
        用 {data.windows} 轮滚动验证选择平均绝对误差最低的模型，最后 7
        天单独检验。留出期从 {data.holdout[0].day} 到 {data.end}，没有参与选模。
      </p>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>候选模型</th>
              <th>验证 MAE</th>
              <th>验证 WAPE</th>
              <th>留出 MAE</th>
              <th>留出 WAPE</th>
              <th>留出日均偏差</th>
            </tr>
          </thead>
          <tbody>
            {data.models.map((m) => (
              <tr
                key={m.key}
                className={m.key === data.selected ? "fc-picked" : ""}
              >
                <td>
                  {m.name}
                  {m.key === data.selected && <em>选用</em>}
                </td>
                <td>{number(m.validation.mae, 2)}</td>
                <td>{ratio(m.validation.wape)}</td>
                <td>{number(m.test.mae, 2)}</td>
                <td>{ratio(m.test.wape)}</td>
                <td>{number(m.test.bias, 2)} 单</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <small>
        MAE 是日均绝对误差，单位为单。WAPE
        为绝对误差总和除以实际订单总量。两项越低越好，实际总量为零时不显示比例。偏差为正表示预测偏高。
      </small>
      <details>
        <summary>查看 {model.name} 的每轮验证与留出期逐日误差</summary>
        <div className="fc-evidence">
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>训练截止</th>
                  <th>验证截止</th>
                  <th>MAE</th>
                  <th>WAPE</th>
                </tr>
              </thead>
              <tbody>
                {data.folds.map((f) => (
                  <tr key={f.cutoff}>
                    <td>{f.cutoff}</td>
                    <td>{f.end}</td>
                    <td>{number(f.metrics[model.key].mae, 2)}</td>
                    <td>{ratio(f.metrics[model.key].wape)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>留出日期</th>
                  <th>实际</th>
                  <th>预测</th>
                  <th>误差</th>
                </tr>
              </thead>
              <tbody>
                {data.holdout.map((day) => (
                  <tr key={day.day}>
                    <td>{day.day}</td>
                    <td>{day.actual}</td>
                    <td>{number(day[model.key], 1)}</td>
                    <td>{number(day[model.key] - day.actual, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </details>
    </>
  );
}

const tabs = ["需求预测", "回测明细", "采购预算模拟"];
export function Forecast({ c }: { c: AppCtx }) {
  const { items, site, end, settings } = c.data;
  const [sku, setSku] = useState(""),
    [tab, setTab] = useState(0),
    [horizon, setHorizon] = useState("28");
  const [budget, setBudget] = useState("15000"),
    [shock, setShock] = useState(0),
    [delay, setDelay] = useState(0),
    [strategy, setStrategy] = useState("risk");
  const [data, setData] = useState<Data>(),
    [busy, setBusy] = useState(true),
    [err, setErr] = useState(""),
    [retry, setRetry] = useState(0);
  const panel = useRef<HTMLElement>(null);
  const options = new URLSearchParams({
    site,
    sku,
    horizon,
    budget: budget || "0",
    shock: String(shock),
    delay: String(delay),
    strategy,
  }).toString();
  const disabled = !items.length;
  useEffect(() => {
    function reveal() {
      setTab(0);
      panel.current?.scrollIntoView({
        block: "start",
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "instant"
          : "smooth",
      });
    }
    window.addEventListener("sail:forecast", reveal);
    return () => window.removeEventListener("sail:forecast", reveal);
  }, []);
  useEffect(() => {
    if (disabled) return;
    let active = true;
    setBusy(true);
    setErr("");
    const timer = window.setTimeout(() => {
      api("forecast?" + options)
        .then((r: Data) => {
          if (active) setData(r);
        })
        .catch((e) => {
          if (active) setErr(e.message || "预测加载失败");
        })
        .finally(() => {
          if (active) setBusy(false);
        });
    }, 140);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [options, retry, disabled, end, settings.revision]);
  if (disabled) return null;
  const result = data?.site === site ? data : undefined;
  const row = result?.plan.find((r) => r.sku === result.sku);
  const products = Object.fromEntries(
    items.map((p) => [p.sku, p.name + " · " + p.sku]),
  );
  const chosen = result?.models.find((m) => m.key === result.selected);
  function exportReport() {
    if (!result || !row || busy || err) return;
    if (tab === 0) {
      csv(
        row.sku + "-逐日预测",
        [
          "站点",
          "SKU",
          "日期",
          "预测订单",
          "误差带下界",
          "误差带上界",
          "模型",
          "需求变化%",
        ],
        result.forecast.map((d) => [
          site,
          row.sku,
          d.day,
          d.value,
          d.low,
          d.high,
          row.model,
          result.shock,
        ]),
      );
    } else if (tab === 1) {
      csv(
        row.sku + "-回测",
        [
          "站点",
          "SKU",
          "模型",
          "选用",
          "验证轮数",
          "验证MAE",
          "验证WAPE%",
          "留出截止",
          "留出MAE",
          "留出WAPE%",
          "日均偏差",
        ],
        result.models.map((m) => [
          site,
          row.sku,
          m.name,
          result.selected === m.key ? "是" : "否",
          result.windows,
          m.validation.mae,
          m.validation.wape,
          result.end,
          m.test.mae,
          m.test.wape,
          m.test.bias,
        ]),
      );
    } else {
      csv(
        "采购预算模拟-" + result.end,
        [
          "站点",
          "截止日期",
          "预算USD",
          "策略",
          "需求变化%",
          "延误天数",
          "商品",
          "SKU",
          "库存",
          "在途",
          "预测模型",
          "覆盖目标天数",
          "交期前缺口",
          "整箱需求",
          "采购件数",
          "未覆盖",
          "成本USD",
        ],
        result.plan.map((p) => [
          site,
          result.end,
          result.totals.budget,
          result.strategy === "risk" ? "缺口优先" : "利润优先",
          result.shock,
          result.delay,
          p.name,
          p.sku,
          p.stock,
          p.inbound,
          p.model,
          p.target,
          p.urgent,
          p.need,
          p.qty,
          p.shortage,
          p.spend,
        ]),
      );
    }
  }
  function reset() {
    setBudget("15000");
    setShock(0);
    setDelay(0);
    setStrategy("risk");
  }
  return (
    <section
      ref={panel}
      className="card fc"
      id="forecast-panel"
      aria-busy={busy}
    >
      <div className="sectionHead">
        <h2>
          <ChartSpline className="sectionMark" size={20} />
          需求与采购推演
        </h2>
        <button
          className="btn"
          disabled={busy || !!err || !data || (tab === 1 && !chosen)}
          onClick={exportReport}
        >
          <Download size={15} />
          {tab === 2 ? "导出方案" : "导出"}
        </button>
      </div>
      <div className="fc-nav">
        <div className="tabs">
          {tabs.map((label, i) => (
            <button
              key={label}
              aria-pressed={i === tab}
              className={i === tab ? "chosen" : ""}
              onClick={() => setTab(i)}
            >
              {label}
            </button>
          ))}
        </div>
        {tab !== 2 ? (
          <div className="actions">
            <Select
              label="预测商品"
              value={sku || result?.sku || ""}
              items={{ "": "自动选择重点商品", ...products }}
              change={setSku}
            />
            {tab === 0 && (
              <Select
                label="预测周期"
                icon={<CalendarDays size={15} />}
                value={horizon}
                change={setHorizon}
                items={{
                  7: "未来 7 天",
                  14: "未来 14 天",
                  28: "未来 28 天",
                  56: "未来 56 天",
                }}
              />
            )}
          </div>
        ) : (
          <button className="link" onClick={reset}>
            <RotateCcw size={14} />
            恢复默认情景
          </button>
        )}
      </div>
      <AnimatePresence initial={false} mode="wait">
        <motion.div
          key={tab}
          initial={{ opacity: 0, y: 4 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -3 }}
          transition={{ duration: 0.14 }}
          className="fc-body"
        >
          {tab === 2 && (
            <div className="fc-options">
              <label>
                全店预算（USD）
                <input
                  type="number"
                  min="0"
                  max="1000000000"
                  step=".01"
                  value={budget}
                  onChange={(e) =>
                    setBudget(
                      e.target.value === ""
                        ? ""
                        : String(Math.min(1e9, Math.max(0, +e.target.value))),
                    )
                  }
                />
              </label>
              <label>
                采购目标
                <select
                  value={strategy}
                  onChange={(e) => setStrategy(e.target.value)}
                >
                  <option value="risk">缺口优先</option>
                  <option value="profit">利润优先</option>
                </select>
              </label>
              <label>
                需求变化 {shock > 0 ? "+" : ""}
                {shock}%
                <input
                  type="range"
                  min="-50"
                  max="100"
                  step="5"
                  value={shock}
                  onChange={(e) => setShock(+e.target.value)}
                />
              </label>
              <label>
                交期延误 {delay} 天
                <input
                  type="range"
                  min="0"
                  max="30"
                  value={delay}
                  onChange={(e) => setDelay(+e.target.value)}
                />
              </label>
            </div>
          )}
          {err ? (
            <div className="fc-warning" role="alert">
              <AlertCircle size={16} />
              {err}
              <button
                className="link"
                onClick={() => {
                  setSku("");
                  setRetry((n) => n + 1);
                }}
              >
                重新加载
              </button>
            </div>
          ) : !result || !row ? (
            <div className="empty">
              <LoaderCircle className="spin" />
              正在核对历史数据
            </div>
          ) : (
            <div className={"fc-result" + (busy ? " fc-updating" : "")}>
              {result.excluded.length > 0 && (
                <small>
                  共 {result.excluded.length} 款缺少 {result.end}{" "}
                  的日报，已从预测及预算中排除。
                </small>
              )}
              {tab === 0 ? (
                <>
                  <div className="fc-metrics">
                    <div>
                      <small>未来 {result.horizon} 天订单</small>
                      <b>{number(row.forecast_total, 1)} 单</b>
                    </div>
                    <div>
                      <small>模型建议补货</small>
                      <b>{number(row.need)} 件</b>
                    </div>
                    <div>
                      <small>交期前缺口</small>
                      <b className={row.urgent ? "fc-risk" : ""}>
                        {number(row.urgent)} 件
                      </b>
                    </div>
                    <div>
                      <small>当前模型</small>
                      <b>{row.model}</b>
                    </div>
                  </div>
                  {result.quality.fallback && (
                    <div className="fc-warning">
                      <AlertCircle size={16} />
                      连续日报不足 42 天，按最近最多 14
                      个连续记录日的均值外推，暂不计算误差带。
                    </div>
                  )}
                  <DemandPlot key={row.sku + result.horizon} data={result} />
                  <div className="fc-note">
                    <span>
                      截至 {result.end} · 连续 {row.samples} 天记录
                      {result.quality.discarded > 0
                        ? " · 已忽略断档前的 " +
                          result.quality.discarded +
                          " 条记录"
                        : ""}
                    </span>
                    <button className="link" onClick={() => setTab(1)}>
                      {chosen
                        ? "留出 WAPE " + ratio(chosen.test.wape)
                        : "查看回测条件"}
                      <ChevronRight size={14} />
                    </button>
                  </div>
                  <p>
                    {row.target} 天目标期含 {row.lead} 天交期、{result.delay}{" "}
                    天延误和 {result.quality.safety} 天安全期。按需求变化{" "}
                    {result.shock}% 预计 {number(row.target_demand, 1)}{" "}
                    单，扣除库存 {row.stock} 件和在途 {row.inbound}{" "}
                    件，按每单一件、每箱十件测算。与上方固定日均规则的结果可能不同。
                  </p>
                  {!result.quality.fallback && (
                    <small>
                      阴影范围为预测值加减历史七日滚动验证绝对误差的第 80
                      百分位，仅作波动参考。切换图表天数不改变采购目标期。
                    </small>
                  )}
                </>
              ) : tab === 1 ? (
                <Validation data={result} />
              ) : (
                <>
                  <div className="fc-metrics" aria-live="polite">
                    <div>
                      <small>预算占用</small>
                      <b>{usd(result.totals.spend)}</b>
                    </div>
                    <div>
                      <small>可用余额</small>
                      <b>{usd(result.totals.remaining)}</b>
                    </div>
                    <div>
                      <small>建议采购</small>
                      <b>{number(result.totals.qty)} 件</b>
                    </div>
                    <div>
                      <small>整箱需求未覆盖</small>
                      <b className={result.totals.shortage ? "fc-risk" : ""}>
                        {number(result.totals.shortage)} 件
                      </b>
                    </div>
                  </div>
                  <div className="scroll">
                    <table>
                      <thead>
                        <tr>
                          {[
                            "商品",
                            "模型",
                            "交期前缺口",
                            "整箱需求",
                            "可采购",
                            "未覆盖",
                            "支出",
                          ].map((h) => (
                            <th key={h}>{h}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {result.plan
                          .filter((p) => p.need)
                          .map((p) => (
                            <tr key={p.sku}>
                              <td>
                                <button
                                  className="link"
                                  onClick={() => {
                                    setSku(p.sku);
                                    setTab(0);
                                  }}
                                >
                                  {p.name}
                                  <ChevronRight size={14} />
                                </button>
                                <small>{p.sku}</small>
                              </td>
                              <td>{p.model}</td>
                              <td className={p.urgent ? "fc-risk" : ""}>
                                {p.urgent}
                              </td>
                              <td>{p.need}</td>
                              <td>
                                <b>{p.qty}</b>
                              </td>
                              <td>{p.shortage}</td>
                              <td>{usd(p.spend)}</td>
                            </tr>
                          ))}
                      </tbody>
                    </table>
                  </div>
                  {!result.totals.need && <Empty>当前情景下没有补货缺口</Empty>}
                  <p>
                    {result.totals.method === "exact"
                      ? "按整箱动态规划求解。"
                      : "数据量较大，已切换为按单位成本收益排序的近似方案。"}
                    {result.strategy === "risk"
                      ? "按缺口覆盖件数分配预算，交期前缺口按双倍权重计算。"
                      : "按最近最多 30 个连续记录日的正单均净利润估算可保护利润，亏损商品暂不分配。"}
                    每箱 10
                    件，未录入有效单价的商品需先核价。交期前缺口需要另行核对加急运输，成本未含额外运费。仅作模拟，不会创建采购单。
                  </p>
                </>
              )}
            </div>
          )}
        </motion.div>
      </AnimatePresence>
    </section>
  );
}
