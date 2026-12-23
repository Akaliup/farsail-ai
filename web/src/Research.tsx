import { MissionEntry, Evidence as MissionEvidence } from "./Mission";
import { useEffect, useState, useRef } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  Upload,
  ChevronRight,
  FileSpreadsheet,
  Play,
  ArrowLeft,
  FlaskConical,
  Search,
  FileDown,
  CheckCircle2,
  ShieldCheck,
} from "lucide-react";
import {
  api,
  number,
  providerName,
  usd,
  time,
  sites,
  type Row,
  type AppCtx,
} from "./lib";
import "./research.css";

const defaults = {
  growth: 30,
  margin: 20,
  sellers: 50,
  lead: 30,
  ontime: 90,
  top: 10,
};
const titles: Record<string, string> = {
  growth: "增长率 > %",
  margin: "利润率 > %",
  sellers: "卖家数 ≤",
  lead: "交期 ≤ 天",
  ontime: "准时率 ≥ %",
  top: "推荐上限",
};
const dims: Record<string, string> = {
  market: "样本需求",
  trend: "增长趋势",
  competition: "竞争环境",
  profit: "利润空间",
  supply: "供货能力",
};
const prompt =
  "近30天销量增长超过30%，预计利润率超过20%，卖家数不超过50，推荐10款";
const percent = (n: number) => (n == null ? "—" : number(n, 2) + "%");
type Props = { c: AppCtx };
function takeLink(site: string) {
  const key = "research:" + site;
  const raw = sessionStorage.getItem(key);
  sessionStorage.removeItem(key);
  return raw ? JSON.parse(raw) : {};
}
async function postFile(url: string, file: File, data: Row) {
  const body = new FormData();
  body.set("file", file);
  Object.entries(data).forEach(([k, v]) => {
    if (v !== undefined)
      body.set(
        k,
        v instanceof File || typeof v === "string" ? v : JSON.stringify(v),
      );
  });
  const res = await fetch("/api/research/" + url, { method: "POST", body });
  if (res.status === 401) window.dispatchEvent(new Event("sail:expired"));
  const r = await res.json();
  if (!res.ok)
    throw Error(
      typeof r.detail === "string" ? r.detail : "请核对文件与筛选参数",
    );
  return r;
}
function ImportStudy({ c, done }: { c: AppCtx; done: (id: string) => void }) {
  const [trends, attach] = useState<File>(),
    [source, choose] = useState("通用"),
    [file, pick] = useState<File>(),
    [meta, fields] = useState<Row>(),
    [mapping, map] = useState<Row>({}),
    [preview, show] = useState<Row>(),
    [reviewModel, enableModel] = useState(false),
    [rules, set] = useState<Row>(defaults),
    [text, type] = useState(""),
    [error, fail] = useState(""),
    [phase, step] = useState("");
  const input = useRef<HTMLInputElement>(null),
    site = c.data.site;
  function task(label: string, fn: () => Promise<void>) {
    void c.act(async () => {
      fail("");
      step(label);
      try {
        await fn();
      } catch (e) {
        fail((e as Error).message);
      } finally {
        step("");
      }
    });
  }
  function reset() {
    attach(undefined);
    pick(undefined);
    fields(undefined);
    map({});
    show(undefined);
    fail("");
  }
  async function load(f: File, s: string) {
    reset();
    if (f.size > 6000000) throw Error("文件不能超过 6 MB");
    const info = await postFile("parse", f, { site, source: s, headers: true });
    pick(f);
    fields(info);
    map(info.mapping);
    if (
      info.required.every((key: string) =>
        Object.values(info.mapping).includes(key),
      )
    )
      show(
        await postFile("parse", f, { site, source: s, mapping: info.mapping }),
      );
  }
  return (
    <div className="stack">
      <section className="card v3box stack">
        <div className="flex">
          <h2>
            <FileSpreadsheet size={18} />
            导入候选商品
          </h2>
          {!c.data.production && (
            <a className="link" href="/api/research/sample" download>
              下载千行样表
              <FileDown size={15} />
            </a>
          )}
        </div>
        <div className="rsUpload">
          <div className="rsSymbol">
            <Upload size={22} />
          </div>
          <div className="grow">
            <b>{file?.name || "选择商品榜单或调研表"}</b>
            <small>
              单工作表 XLSX 或 CSV · 最多 5,000 行 / 6 MB · 仅进入选品库
            </small>
          </div>
          <select
            aria-label="报表来源"
            disabled={c.busy}
            value={source}
            onChange={(e) => {
              reset();
              choose(e.target.value);
            }}
          >
            {[
              "通用",
              "FastMoss",
              "Shopee",
              ...(c.data.production ? [] : ["演示样本"]),
            ].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <input
            hidden
            ref={input}
            type="file"
            accept=".csv,.xlsx"
            aria-label="选品报表"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) task("解析文件", () => load(f, source));
            }}
          />
          <button
            className="btn primary"
            disabled={c.busy}
            onClick={() => input.current?.click()}
          >
            选择文件
          </button>
          {!c.data.production && (
            <button
              className="btn"
              disabled={c.busy}
              onClick={() =>
                task("校验演示文件", async () => {
                  const res = await fetch("/api/research/sample");
                  if (!res.ok) throw Error("无法读取演示数据");
                  choose("演示样本");
                  await load(
                    new File([await res.blob()], "千款新品调研.csv"),
                    "演示样本",
                  );
                })
              }
            >
              <FlaskConical size={15} />
              体验千行样本
            </button>
          )}
        </div>
        <small>
          FastMoss 与 Shopee 支持导出表别名映射。金额按同一行币种填写，汇率为 1
          单位原币兑美元。费率填 12 或
          12%。热度须使用同一地区、同一口径的两期指数。
        </small>
        {meta && (
          <div className="rsPrompt">
            <label>
              合并 Google Trends 周报（可选）
              <input
                aria-label="趋势文件"
                type="file"
                accept=".csv"
                disabled={c.busy}
                onChange={(e) => {
                  const extra = e.target.files?.[0];
                  e.target.value = "";
                  if (!extra) return;
                  show(undefined);
                  attach(extra);
                  task("核对趋势", async () =>
                    show(
                      await postFile("parse", file!, {
                        site,
                        source,
                        mapping,
                        trends: extra,
                      }),
                    ),
                  );
                }}
              />
            </label>
            {trends && (
              <button
                className="link"
                disabled={c.busy}
                onClick={() => {
                  attach(undefined);
                  show(undefined);
                  task("还原原表", async () =>
                    show(
                      await postFile("parse", file!, { site, source, mapping }),
                    ),
                  );
                }}
              >
                移除 {trends.name}
              </button>
            )}
            <small>
              按关键词匹配，覆盖匹配行热度。使用最近 8 个完整周，每 4
              周取均值。请事先去掉未完结周。
            </small>
          </div>
        )}
        {meta && (
          <details className="v3detail" open={!preview}>
            <summary>核对字段映射 · 星号为必填</summary>
            <div className="rsGrid">
              {Object.keys(mapping).map((k) => (
                <label key={k}>
                  {k}
                  <select
                    aria-label={"映射 " + k}
                    disabled={c.busy}
                    value={mapping[k]}
                    onChange={(e) => {
                      map({ ...mapping, [k]: e.target.value });
                      show(undefined);
                    }}
                  >
                    <option value="">忽略此列</option>
                    {Object.keys(meta.labels).map((t) => (
                      <option value={t} key={t}>
                        {meta.required.includes(t) ? "* " : ""}
                        {meta.labels[t]}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            <button
              className="btn"
              disabled={c.busy}
              onClick={() =>
                task("核对数据", async () =>
                  show(
                    await postFile("parse", file!, {
                      site,
                      source,
                      mapping,
                      trends,
                    }),
                  ),
                )
              }
            >
              重新校验
            </button>
          </details>
        )}
        {preview && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="rsPreview"
          >
            <b>
              已校验 {number(preview.count)} 款 · 合并 {preview.duplicates}{" "}
              条重复 · 跳过 {preview.blank} 个空行
            </b>
            {preview.external && (
              <p>
                周热度匹配 {preview.external.matched} 款 ·{" "}
                {preview.external.first} 至 {preview.external.last}
              </p>
            )}
            {preview.sample.map((p: Row) => (
              <div key={p.sku}>
                <small>
                  行 {p.line} · {p.sku}
                </small>{" "}
                {p.name} · {p.price} {p.currency} · 近 30 天 {number(p.sales)}{" "}
                件
              </div>
            ))}
            {Object.keys(preview.missing).length > 0 && (
              <p>
                缺失字段　
                {Object.entries(preview.missing)
                  .map(([k, n]) => preview.labels[k] + " " + n + " 行")
                  .join("、")}
              </p>
            )}
            <small>
              缺少必要成本或供货指标的商品将保留在待补全列表。仅在运行调研后保存。
            </small>
          </motion.div>
        )}
      </section>
      <section className="card v3box stack">
        <div className="flex">
          <h2>
            <Search size={17} />
            选品条件
          </h2>
          <button
            className="link"
            disabled={c.busy}
            onClick={() => {
              type("");
              set(defaults);
            }}
          >
            恢复默认
          </button>
        </div>
        <div className="rsPrompt">
          <input
            aria-label="选品要求"
            disabled={c.busy}
            value={text}
            onChange={(e) => type(e.target.value)}
            placeholder={prompt}
          />
          <button
            className="btn"
            disabled={c.busy}
            onClick={() =>
              task("解析条件", async () => {
                const r = await api("research/interpret", {
                  site,
                  policy: rules,
                  text: text || prompt,
                });
                set(r);
                type("");
                c.notify("已应用下方筛选条件");
              })
            }
          >
            应用条件
          </button>
        </div>
        {!c.data.demo && (
          <label className="inline">
            <input
              type="checkbox"
              checked={reviewModel}
              disabled={c.busy || !c.data.model_ready}
              onChange={(e) => enableModel(e.target.checked)}
            />
            {c.data.model_ready
              ? providerName(c.data.model_provider) +
                "模型复核前十款的风险 · 只传匿名测算指标，不改分"
              : providerName(c.data.model_provider) +
                "模型配置未完成 · 仅使用规则测算"}
          </label>
        )}
        <div className="rsGrid">
          {Object.keys(titles).map((k) => (
            <label key={k}>
              {titles[k]}
              <input
                aria-label={titles[k]}
                disabled={c.busy}
                type="number"
                value={rules[k]}
                onChange={(e) => set({ ...rules, [k]: e.target.value })}
              />
            </label>
          ))}
        </div>
        <div className="flex">
          <small>
            供货还需起订量不高于近 30 天销量，且人工提供的合规状态为通过。
          </small>
          <button
            className="btn primary"
            disabled={!file || !preview || c.busy || !!text.trim()}
            onClick={() =>
              task("五位专员并行分析，主管复核中", async () => {
                const r = await postFile("run", file!, {
                  site,
                  source,
                  mapping,
                  trends,
                  fingerprint: preview!.fingerprint,
                  policy: rules,
                  use_model: reviewModel && c.data.model_ready,
                });
                done(r.id);
                c.notify(r.reused ? "已打开相同条件的历史调研" : "调研已保存");
              })
            }
          >
            <Play size={15} />
            运行选品调研
          </button>
        </div>
        {!!text.trim() && (
          <small>请先应用所填条件，或清空文本后直接使用上方数值。</small>
        )}
      </section>
      {phase && (
        <p role="status" className="rsProgress">
          {phase}…
        </p>
      )}
      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}
    </div>
  );
}

function Evidence({
  c,
  item: r,
  study: d,
  refresh,
}: {
  c: AppCtx;
  item: Row;
  study: Row;
  refresh: () => void;
}) {
  const p = r.product,
    f = r.finance,
    s = r.supply,
    t = r.trend,
    m = d.market[p.category],
    project = r.project,
    actual = project?.actual ? JSON.parse(project.actual) : null,
    trial = actual?.trial,
    register = project?.status === "已立项" && d.mission && !trial;
  const [note, write] = useState(""),
    [units, qty] = useState(""),
    [net, cost] = useState("");
  const reviewerConflict =
    c.data.production &&
    ((project?.status === "待立项" &&
      project.author === c.data.user.username) ||
      (project?.status === "已立项" && trial?.owner === c.data.user.username));
  const review =
    ["admin", "manager"].includes(c.data.user.role) && !reviewerConflict;
  function act(op: string) {
    void c.act(async () => {
      await api("research/" + d.uid + "/decision", {
        site: c.data.site,
        sku: p.sku,
        op,
        note,
        ...(op === "复盘" ? { units, net } : op === "试销" ? { units } : {}),
      });
      write("");
      qty("");
      cost("");
      refresh();
      await c.reload();
      c.notify("新品" + op + "已记录");
    });
  }
  return (
    <motion.div
      className="rsEvidence"
      initial={{ opacity: 0, height: 0 }}
      animate={{ opacity: 1, height: "auto" }}
      exit={{ opacity: 0, height: 0 }}
    >
      <div className="rsPanels">
        <div>
          <h3>市场与竞争</h3>
          <p>
            {p.category} · 样本 {m.count} 款 · {number(m.sales)} 件
          </p>
          <p>
            前三款销量占比 {percent(m.top3)} · 中位价 {usd(m.median)}（
            {m.priced} 款可折算）
          </p>
          <p>
            同类卖家 {p.sellers ?? "—"} 家 · 上期销量 {number(p.prior)}
          </p>
          <p>
            {p.keyword || "搜索热度"}　{p.trend_prev ?? "—"} → {p.trend ?? "—"}
            　变化 {t.delta ?? "—"}
          </p>
          <p>差评摘要 · {p.issue || "未提供"}</p>
        </div>
        <div>
          <h3>单件利润 · USD</h3>
          {f.missing.length ? (
            <p>缺少{f.missing.join("、")}</p>
          ) : (
            <>
              <p>
                售价 {p.price} {p.currency} × {p.fx} = {usd(f.price_usd)}
              </p>
              <p>
                保本售价 {usd(f.break_even)} · 保本广告费率 {percent(f.max_ads)}
              </p>
              <p>
                目标采购成本上限 {usd(f.max_purchase)} · 净利 {usd(f.profit)}
              </p>
              <p>售价 −10% / 原价 / +10% 的利润</p>
              <b>{f.scenarios.map((x: number) => usd(x)).join(" / ")}</b>
              <details>
                <summary>逐项费用</summary>
                {Object.entries(f.costs).map(([k, v]) => (
                  <p key={k}>
                    {k}　{usd(Number(v))}
                  </p>
                ))}
              </details>
            </>
          )}
        </div>
        <div>
          <h3>供货与合规</h3>
          <p>
            起订量 {p.moq ?? "—"} 件 · 交期 {p.lead ?? "—"} 天
          </p>
          <p>
            准时率 {percent(p.ontime)} · 供货评分 {s.supply ?? "—"}
          </p>
          <p>首批采购货值 {usd(s.capital)}</p>
          <p>合规状态 · {p.risk || "未提供"}</p>
          <small>
            源文件第 {p.line} 行 · {d.source}
          </small>
        </div>
      </div>
      {r.advice && <p>模型建议 · {r.advice}</p>}
      {r.reasons.length > 0 && (
        <p className="rsWarn">{r.reasons.join(" · ")}</p>
      )}
      {r.score != null && (
        <div className="rsScores">
          {Object.keys(dims).map((k) => (
            <div key={k}>
              <small>
                {dims[k]} · {d.config.weights[k]}%
              </small>
              <b>{r.dimensions[k]}</b>
              <i>
                <motion.span
                  initial={{ scaleX: 0 }}
                  animate={{ scaleX: 1 }}
                  style={{ width: r.dimensions[k] + "%" }}
                />
              </i>
            </div>
          ))}
        </div>
      )}
      {project && (
        <p>
          提报人 {project.author} · {time(project.created)}　
          {project.reviewer &&
            "审核人 " + project.reviewer + " · " + project.note}
        </p>
      )}
      {trial && (
        <p>
          试销登记 · {trial.units} 件 · {trial.owner} · {time(trial.created)} ·{" "}
          {trial.note}
        </p>
      )}
      {actual?.units != null && (
        <p>
          实际销量 {actual.units} 件 · 实际净利 {usd(actual.net)} ·
          同销量预计净利 {usd(actual.expected)} · 差额{" "}
          {usd(actual.net - actual.expected)}　{actual.note}
        </p>
      )}
      {r.status === "推荐" && !c.data.readonly && (
        <div className="rsActions">
          {!project ? (
            <>
              <small>只创建内部立项申请，不发送采购或上架指令</small>
              <button
                className="btn primary"
                disabled={c.busy}
                onClick={() => act("提报")}
              >
                提报立项
              </button>
            </>
          ) : (
            ["待立项", "已立项"].includes(project.status) &&
            (!review ? (
              <small>
                {reviewerConflict ? "请由另一位主管审核或复盘" : "等待主管处理"}
              </small>
            ) : (
              <>
                {register ? (
                  <>
                    <small>仅记录已在线下开始的试销，不向店铺发起操作</small>
                    <input
                      type="number"
                      min={1}
                      step={1}
                      placeholder="本批试销件数"
                      aria-label="本批试销件数"
                      value={units}
                      onChange={(e) => qty(e.target.value)}
                    />
                  </>
                ) : (
                  project.status === "已立项" && (
                    <>
                      <input
                        type="number"
                        min={0}
                        placeholder="实际销量"
                        aria-label="实际销量"
                        value={units}
                        onChange={(e) => qty(e.target.value)}
                      />
                      <input
                        type="number"
                        placeholder="净利润 USD"
                        aria-label="实际净利润"
                        value={net}
                        onChange={(e) => cost(e.target.value)}
                      />
                    </>
                  )
                )}
                <input
                  aria-label="立项处理说明"
                  placeholder={
                    register ? "试销渠道、周期与说明" : "填写审核依据或复盘结论"
                  }
                  maxLength={500}
                  value={note}
                  onChange={(e) => write(e.target.value)}
                />
                {project.status === "待立项" ? (
                  <>
                    <button
                      className="btn"
                      disabled={!note.trim() || c.busy}
                      onClick={() => act("驳回")}
                    >
                      驳回
                    </button>
                    <button
                      className="btn primary"
                      disabled={!note.trim() || c.busy}
                      onClick={() => act("批准")}
                    >
                      批准立项
                    </button>
                  </>
                ) : register ? (
                  <button
                    className="btn primary"
                    disabled={
                      !note.trim() ||
                      !Number.isInteger(Number(units)) ||
                      Number(units) < 1 ||
                      c.busy
                    }
                    onClick={() => act("试销")}
                  >
                    登记试销
                  </button>
                ) : (
                  <button
                    className="btn primary"
                    disabled={!units || !net || !note.trim() || c.busy}
                    onClick={() => act("复盘")}
                  >
                    保存复盘
                  </button>
                )}
              </>
            ))
          )}
        </div>
      )}
    </motion.div>
  );
}

export function Research({ c }: Props) {
  const site = c.data.site;
  const [jump] = useState<Row>(() => takeLink(site));
  const [id, select] = useState<string>(jump.id || ""),
    [list, history] = useState<Row[]>([]),
    [draft, create] = useState(false),
    [d, set] = useState<Row>(),
    [version, tick] = useState(0),
    [error, fail] = useState(""),
    [loading, wait] = useState(true);
  const [page, turn] = useState(1),
    [status, filter] = useState(""),
    [category, group] = useState(""),
    [query, search] = useState(""),
    [sku, target] = useState(jump.sku || ""),
    [open, expand] = useState(jump.sku || "");
  function reset() {
    filter("");
    search("");
    group("");
    target("");
    expand("");
    turn(1);
  }
  function choose(uid: string) {
    reset();
    wait(true);
    select(uid);
    create(false);
    tick((x) => x + 1);
  }
  useEffect(() => {
    let live = true;
    void api("research?site=" + site)
      .then((rows) => {
        if (live) {
          history(rows);
          if (!id && rows.length) select(rows[0].uid);
          if (!rows.length) wait(false);
        }
      })
      .catch((e) => {
        if (live) {
          fail(e.message);
          wait(false);
        }
      });
    return () => {
      live = false;
    };
  }, [site, version]);
  useEffect(() => {
    if (!id) return;
    let live = true;
    wait(true);
    fail("");
    const timer = setTimeout(
      () => {
        void api(
          "research/" +
            id +
            "?" +
            new URLSearchParams({
              site,
              page: String(page),
              status,
              category,
              q: query,
              sku,
            }),
        )
          .then((x) => {
            if (live) set(x);
          })
          .catch((e) => {
            if (live) {
              set(undefined);
              fail(e.message);
            }
          })
          .finally(() => {
            if (live) wait(false);
          });
      },
      query ? 200 : 0,
    );
    return () => {
      clearTimeout(timer);
      live = false;
    };
  }, [site, id, page, status, query, category, version, sku]);
  const edit = draft || (!id && !loading && !error);
  return (
    <div className="research stack">
      <div className="flex">
        <div>
          <b>新品调研与立项</b>
          <small>{sites[site]} · 文件样本仅代表本次调研范围</small>
        </div>
        <div className="actions">
          {list.length > 0 && (
            <select
              aria-label="历史调研"
              value={id}
              disabled={c.busy}
              onChange={(e) => choose(e.target.value)}
            >
              {list.map((x) => (
                <option key={x.uid} value={x.uid}>
                  {x.title} · {time(x.created)} · {x.uid.slice(0, 5)}
                </option>
              ))}
            </select>
          )}
          {draft && id ? (
            <button
              className="btn"
              disabled={c.busy}
              onClick={() => create(false)}
            >
              <ArrowLeft size={15} />
              返回结果
            </button>
          ) : (
            !edit &&
            !c.data.readonly && (
              <button
                className="btn primary"
                disabled={c.busy}
                onClick={() => create(true)}
              >
                <Upload size={15} />
                新建调研
              </button>
            )
          )}
        </div>
      </div>
      {error && (
        <div role="alert" className="alert">
          {error}
          <button
            onClick={() => {
              fail("");
              tick((x) => x + 1);
            }}
          >
            重试
          </button>
        </div>
      )}
      {!c.data.readonly && !sku && !draft && <MissionEntry c={c} study={id} />}
      {edit ? (
        c.data.readonly ? (
          <section className="card v3box">
            暂无调研记录 · 只读账号可查看已保存的结果
          </section>
        ) : (
          <ImportStudy c={c} done={choose} />
        )
      ) : d && id === d.uid ? (
        <>
          <section className="card v3box stack">
            <div className="flex">
              <h2>
                <CheckCircle2 size={17} />
                {d.title}
              </h2>
              <div className="actions">
                <span className="badge">{d.source}</span>
                <a
                  className="btn"
                  href={"/api/research/" + id + "/report?site=" + site}
                  download
                >
                  <FileDown size={16} />
                  导出立项报告
                </a>
              </div>
            </div>
            {d.mission && (
              <div className="msReceipt stack">
                <b>
                  送审任务 · 首次提报 {d.mission.submitted} 款 · 跳过{" "}
                  {d.mission.skipped.length} 款已有项目
                </b>
                <p>{d.mission.text}</p>
                <MissionEvidence task={d.mission} />
                <div className="actions">
                  <a
                    className="btn"
                    href={"/api/selection/" + id + "/snapshot?site=" + site}
                    download
                  >
                    <FileDown size={15} />
                    下载送审快照
                  </a>
                  <button className="link" onClick={() => c.go("待我处理")}>
                    查看待办
                  </button>
                </div>
              </div>
            )}
            <div className="v3facts">
              {[
                ["", "全部候选", d.count],
                ["推荐", "建议立项", d.counts["推荐"] || 0],
                ["待补全", "资料待补全", d.counts["待补全"] || 0],
                ["立项记录", "立项记录", d.projects],
              ].map(([key, name, n]) => (
                <button
                  key={key}
                  className="v3note"
                  aria-pressed={status === key}
                  onClick={() => {
                    reset();
                    filter(key);
                  }}
                >
                  <small>{name}</small>
                  <b>{number(n)}</b>
                </button>
              ))}
            </div>
            <details className="v3detail">
              <summary>
                {d.engine} · 五位专员与主管复核 · {d.elapsed} ms ·
                评分依据与数据来源
              </summary>
              <p>
                调研人 {d.author} · {d.created} · 规则 {d.config.version}
              </p>
              <p>
                {Object.entries(d.policy)
                  .map(([k, v]) => titles[k] + " " + v)
                  .join("　")}
              </p>
              <p>
                {Object.entries(d.config.weights)
                  .map(([k, w]) => dims[k] + " " + w + "%")
                  .join("　")}{" "}
                · 先校验门槛，再按综合分、销量、编码排序。
              </p>
              {d.config.roles?.map((a: Row) => (
                <p key={a.role}>
                  <b>{a.role}</b>　{a.task} · {a.tool}
                </p>
              ))}
              {d.external && (
                <p>
                  Google Trends · 匹配 {d.external.matched} 款 ·{" "}
                  {d.external.first} 至 {d.external.last} · {d.external.sha256}
                </p>
              )}
              <p>文件 SHA-256 · {d.sha256}</p>
              <p>
                {Object.entries(d.mapping)
                  .filter(([, v]) => v)
                  .map(([k, v]) => k + " → " + d.labels[String(v)])
                  .join("　")}
              </p>
            </details>
          </section>
          <section className="card v3box">
            <div className="flex">
              <h2>
                候选清单 <em>{d.total}</em>
              </h2>
              <small>
                <ShieldCheck size={13} /> 立项须经人工审核
              </small>
            </div>
            <div className="v3filters">
              <input
                aria-label="搜索候选"
                placeholder="商品名称或编码"
                value={query}
                onChange={(e) => {
                  search(e.target.value);
                  target("");
                  turn(1);
                }}
              />
              <select
                aria-label="选品状态"
                value={status}
                onChange={(e) => {
                  filter(e.target.value);
                  target("");
                  turn(1);
                }}
              >
                <option value="">全部状态</option>
                {["推荐", "候补", "待补全", "未通过", "立项记录"].map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
              <select
                aria-label="样本类目"
                value={category}
                onChange={(e) => {
                  group(e.target.value);
                  target("");
                  turn(1);
                }}
              >
                <option value="">全部类目</option>
                {Object.keys(d.market).map((k) => (
                  <option key={k}>{k}</option>
                ))}
              </select>
              <button className="link" onClick={reset}>
                重置筛选
              </button>
            </div>
            {category && d.market[category] && (
              <p className="hint">
                {category} · 样本销量 {number(d.market[category].sales)} 件 ·
                前三款占比 {percent(d.market[category].top3)} · 高频差评{" "}
                {d.market[category].issues
                  .map(([x, n]: [string, number]) => x + " " + n + " 条")
                  .join("、") || "无摘要"}
              </p>
            )}
            <div className="rsRow rsHead">
              {[
                "商品 / 类目",
                "30 天销量",
                "增长率",
                "净利率",
                "单件利润",
                "综合分",
                "状态",
                "",
              ].map((k) => (
                <span key={k}>{k}</span>
              ))}
            </div>
            {loading ? (
              <p role="status">读取候选数据…</p>
            ) : (
              d.rows.map((r: Row) => {
                const p = r.product;
                return (
                  <div key={p.sku} className="rsItem">
                    <button
                      className="rsRow"
                      aria-expanded={open === p.sku}
                      onClick={() => expand(open === p.sku ? "" : p.sku)}
                    >
                      <span>
                        <b>{p.name}</b>
                        <small>
                          {p.sku} · {p.category}
                        </small>
                      </span>
                      <span data-label="销量">{number(p.sales)}</span>
                      <span data-label="增长">{percent(r.trend.growth)}</span>
                      <span data-label="净利率">
                        {percent(r.finance.margin)}
                      </span>
                      <span data-label="单件利润">{usd(r.finance.profit)}</span>
                      <b data-label="综合分">{r.score ?? "—"}</b>
                      <span
                        className={r.status === "推荐" ? "v3blue" : "badge"}
                      >
                        {r.project?.status === "已立项" && r.project.actual
                          ? "试销中"
                          : r.project?.status || r.status}
                      </span>
                      <ChevronRight size={16} />
                    </button>
                    <AnimatePresence>
                      {open === p.sku && (
                        <Evidence
                          c={c}
                          item={r}
                          study={d}
                          refresh={() => tick((x) => x + 1)}
                        />
                      )}
                    </AnimatePresence>
                  </div>
                );
              })
            )}
            {!loading && !d.total && (
              <p className="hint">没有匹配的商品。可查看未通过或待补全原因。</p>
            )}
            <div className="rsActions">
              <small>
                第 {page} / {Math.max(1, Math.ceil(d.total / 20))} 页
              </small>
              <button
                className="btn"
                disabled={loading || page <= 1}
                onClick={() => turn(page - 1)}
              >
                上一页
              </button>
              <button
                className="btn"
                disabled={loading || page * 20 >= d.total}
                onClick={() => turn(page + 1)}
              >
                下一页
              </button>
            </div>
          </section>
        </>
      ) : (
        loading && <p role="status">加载选品工作区…</p>
      )}
    </div>
  );
}
