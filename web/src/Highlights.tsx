import {
  ArrowUpRight,
  ChartColumn,
  ChevronRight,
  CircleCheck,
  Crown,
  Package,
  PackagePlus,
  Percent,
  ShoppingBag,
  Target,
  Truck,
  Warehouse,
} from "lucide-react";
import { type AppCtx, type Row, number, pct, sum, usd } from "./lib";

export function replenishment(p: Row, safety: number) {
  if (p.forecast !== undefined) return p.forecast?.need ?? null;
  if (!p.velocity) return null;
  const shortfall = p.velocity * (p.lead + safety) - p.stock - p.inbound;
  return Math.max(0, Math.ceil(shortfall / 10) * 10);
}

export function Leaders({ c }: { c: AppCtx }) {
  const metrics = [
    { key: "revenue", label: "销售额最高", Icon: Crown, format: usd },
    {
      key: "orders",
      label: "订单量最高",
      Icon: ShoppingBag,
      format: (v: number) => number(v) + " 单",
    },
    { key: "margin", label: "净利率最高", Icon: Percent, format: pct },
  ];
  return (
    <section aria-label="单品榜首" className="leaders">
      {metrics.map(({ key, label, Icon, format }) => {
        const leader = c.data.items.reduce<Row | undefined>(
          (best, item) =>
            item.samples &&
            item[key] != null &&
            (!best || item[key] > best[key])
              ? item
              : best,
          undefined,
        );
        return (
          <button
            key={key}
            className="leader card"
            disabled={!leader}
            onClick={() => c.show("product", leader)}
          >
            {leader?.image ? (
              <img src={"/" + leader.image + ".jpg"} alt="" />
            ) : (
              <span className="noPhoto">
                <Package size={26} />
              </span>
            )}
            <span className="leaderText">
              <span className="leaderLabel">
                <Icon size={15} />
                {label}
              </span>
              <strong>{leader?.name || "暂无数据"}</strong>
              <span className="leaderValue">
                {leader ? format(leader[key]) : "—"}
              </span>
            </span>
            {leader && <ArrowUpRight className="openLeader" size={16} />}
          </button>
        );
      })}
    </section>
  );
}

// Three stacked cartons distinguish a stock snapshot from product photography.
function Cartons() {
  return (
    <svg
      viewBox="0 0 148 106"
      className="cartons"
      aria-hidden="true"
      fill="none"
    >
      <path d="M6 76 73 41l69 35-68 29z" fill="#d2f0eb" />
      <path
        d="M2 60 73 23l73 37M2 68l71-37 73 37"
        stroke="#a3dad0"
        strokeDasharray="2 4"
      />
      {[
        [19, 39],
        [74, 39],
        [46.5, 2],
      ].map(([x, y], i) => (
        <g key={i} transform={`translate(${x} ${y})`}>
          <path
            d="M0 15 26.5 1 53 15 26.5 29Z"
            fill={i === 2 ? "#92e2d4" : "#bdeee4"}
          />
          <path
            d="M0 15 26.5 29V58L0 44Z"
            fill={i === 2 ? "#39bca8" : "#67cebd"}
          />
          <path
            d="M53 15 26.5 29V58L53 44Z"
            fill={i === 2 ? "#098673" : "#18a38e"}
          />
          <path
            d="M10 9.7 16.5 6.3 43 20.3V31l-6.5 3.4V23.7Z"
            fill="#e8fffa"
            opacity=".9"
          />
          <path
            d="M5 36 16 42M5 40l7 3.8"
            stroke="white"
            strokeWidth="1.7"
            strokeLinecap="round"
            opacity=".9"
          />
        </g>
      ))}
    </svg>
  );
}
type SummaryProps = {
  c: AppCtx;
  count: number;
  filtered: boolean;
  toggle: () => void;
};
export function Inventory({ c, count, filtered, toggle }: SummaryProps) {
  const { items, settings } = c.data;
  const needed = items.map((p) => replenishment(p, settings.safety));
  const total = needed.reduce<number>((n, q) => n + (q ?? 0), 0);
  return (
    <section className="card stockSummary" aria-label="库存概况">
      <Cartons />
      <div className="stockMetric">
        <span>
          <Warehouse size={17} />
          可售库存
        </span>
        <strong>
          {number(sum(items, "stock"))}
          <small>件</small>
        </strong>
      </div>
      <div className="stockMetric">
        <span>
          <Truck size={17} />
          运输在途
        </span>
        <strong>
          {number(sum(items, "inbound"))}
          <small>件</small>
        </strong>
      </div>
      <div className="stockMetric">
        <span>
          <PackagePlus size={17} />
          建议补货总量
        </span>
        <strong>
          {needed.some((q) => q != null) ? number(total) : "—"}
          <small>件</small>
        </strong>
      </div>
      <button
        className="stockFilter"
        aria-pressed={filtered}
        disabled={!count}
        onClick={toggle}
      >
        <span>
          <b>{count}</b> 款需补货
        </span>
        <span>
          {filtered ? "显示全部商品" : count ? "查看补货清单" : "暂无补货建议"}
          {count > 0 && <ChevronRight size={14} />}
        </span>
      </button>
    </section>
  );
}

export function Spend({ c, count, filtered, toggle }: SummaryProps) {
  const { items, series, settings, end } = c.data;
  const peak = Math.max(...series.map((d) => d.ad), 1);
  const ads = items.filter((p) => p.ad > 0);
  const unattributed = ads.filter((p) => p.acos == null).length;
  return (
    <section className="card spendSummary" aria-label="投放概况">
      <div className="stockMetric">
        <span>
          <ChartColumn size={17} />
          广告总花费
        </span>
        <strong>{usd(sum(series, "ad"))}</strong>
        <small>
          日均 {series.length ? usd(sum(series, "ad") / series.length) : "—"}
        </small>
      </div>
      <div className="spendChart" role="img" aria-label="每日广告花费，美元">
        <div>
          {series.map((d, i) => (
            <i
              key={d.day}
              title={d.day + " · " + usd(d.ad)}
              style={{
                height: (d.ad / peak) * 100 + "%",
                animationDelay: Math.min(i * 9, 340) + "ms",
              }}
            />
          ))}
        </div>
        <small>
          {series.length > 1 && series[0].day.slice(5).replace("-", "/")}
          <span>
            {series.length < c.data.days
              ? `已记录 ${series.length} 天`
              : "每日花费"}
          </span>
          {end.slice(5).replace("-", "/")}
        </small>
      </div>
      <div className="stockMetric">
        <span>
          <Target size={17} />
          目标 ACoS
        </span>
        <strong>{settings.acos}%</strong>
        <small>
          {ads.length - count} 款达标 · {unattributed} 款归因待查
        </small>
      </div>
      <button
        className="spendFilter"
        disabled={!count}
        aria-pressed={filtered}
        onClick={toggle}
      >
        {!count && <CircleCheck size={16} />}
        {filtered
          ? "显示全部商品"
          : count
            ? count + " 款需复核"
            : "暂无待复核商品"}
        {count > 0 && <ChevronRight size={15} />}
      </button>
    </section>
  );
}
