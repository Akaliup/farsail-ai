import { useState } from "react";
import { ScanSearch } from "lucide-react";
import { type AppCtx, number, pct } from "./lib";
import { Empty } from "./Dashboard";

export function Planning({ c }: { c: AppCtx }) {
  const [profitWeight, setWeight] = useState(50);
  const { items } = c.data;
  if (!items.length) return null;
  const scored = items
    .filter((p) => p.growth != null && p.margin != null)
    .map((p) => {
      const clamp = (n: number) => Math.max(0, Math.min(100, n));
      const score =
        clamp(p.growth + 50) * (1 - profitWeight / 100) +
        (clamp(p.margin * 2) * profitWeight) / 100;
      return {
        ...p,
        score,
        name: p.name,
        sku: p.sku,
        growth: p.growth,
        margin: p.margin,
        cover: p.cover,
        lead: p.lead,
      };
    })
    .sort((a, b) => b.score - a.score);
  return (
    <section className="card pad stack">
      <div className="flex">
        <h2>
          <ScanSearch className="sectionMark" size={19} />
          选品机会评估
        </h2>
        <small>仅比较已有商品 · 按当前周期计算</small>
      </div>
      <label>
        利润权重 {profitWeight}% · 增长权重 {100 - profitWeight}%
        <input
          type="range"
          min="0"
          max="100"
          value={profitWeight}
          onChange={(e) => setWeight(+e.target.value)}
        />
      </label>
      <p>
        销售环比加 50 得到增长分，净利率乘 2 得到利润分。两项均限制在 0–100
        分后加权，用于比较相对机会。缺少完整对照期或销售额为零的商品不参与评分。
      </p>
      {scored.map((p) => (
        <button
          className="barRow score"
          key={p.sku}
          onClick={() =>
            c.show(
              "product",
              items.find((x) => x.sku === p.sku),
            )
          }
        >
          <div>
            <b>{p.name}</b>
            <small>
              增长 {pct(p.growth)} · 净利 {pct(p.margin)}
            </small>
          </div>
          <div>
            <i style={{ width: p.score + "%" }} />
          </div>
          <strong>
            {number(p.score, 1)} 分
            <small>
              {p.cover == null
                ? "库存未知"
                : p.cover < p.lead
                  ? "先核对供货"
                  : "可评估扩量"}
            </small>
          </strong>
        </button>
      ))}
      {!scored.length && (
        <Empty>需要连续两个完整统计周期的销售与利润数据</Empty>
      )}
    </section>
  );
}
