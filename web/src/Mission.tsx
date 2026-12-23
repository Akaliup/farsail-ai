import { useState, useEffect } from "react";
import { motion, AnimatePresence } from "motion/react";
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  FileDown,
  Workflow,
  ScanSearch,
  LoaderCircle,
} from "lucide-react";
import {
  api,
  sites,
  number,
  researchLink,
  time,
  modelLabel,
  providerName,
  type Row,
  type AppCtx,
} from "./lib";
import "./mission.css";

export const example =
  "帮我分析美国站最近30天的商品数据，找出销量增长超过30%、预计净利率超过20%、竞争较低的10款商品，分析供应链风险，生成选品报告并提交人工审核。";
export const isMission = (input: string) =>
  /选品报告|提交.{0,4}人工审核/.test(input);
export function Evidence({ task }: { task: Row }) {
  const v = task.review;
  return (
    <div className="msProof">
      <p>
        <b>风险复核</b>　{v.engine}
        {v.status === "ok" &&
          " · 前 " +
            v.reviewed +
            " 款 · " +
            number(v.ms) +
            " ms · " +
            (v.input_tokens + v.output_tokens) +
            " tokens"}
      </p>
      {v.priority && <p>优先{v.priority}。逐款建议见候选明细</p>}
      <details>
        <summary>
          <BookOpen size={15} /> 规范依据 · {task.knowledge.sources.length}{" "}
          条引用
        </summary>
        <small>
          {task.knowledge.mode} · 追踪 {task.trace.slice(0, 12)}
        </small>
        {task.knowledge.sources.map((ref: Row) => (
          <blockquote key={ref.chunk_id}>
            <b>{ref.title}</b>
            <p>{ref.snippet.replace(/^# +/, "")}</p>
            <small>
              片段 {ref.chunk_id.slice(0, 18)} · 匹配分 {ref.score}
            </small>
          </blockquote>
        ))}
        {!task.knowledge.sources.length && <p>没有匹配规范，请人工核对依据</p>}
      </details>
      {!!task.events?.length && (
        <details>
          <summary>
            <Workflow size={15} />
            查看本次计算与复核耗时
          </summary>
          <small>并行节点耗时不可直接相加</small>
          <div className="msEvents">
            {task.events.map((e: Row, i: number) => (
              <div key={i}>
                <span>{e.name}</span>
                <small>
                  {e.status} · {number(e.ms, 1)} ms
                </small>
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

export function MissionResult({ c, r }: { c: AppCtx; r: Row }) {
  const p = r.policy,
    t = r.mission;
  return (
    <motion.section
      initial={{ opacity: 0, y: 5 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -4 }}
      className="msReceipt stack"
      aria-label="选品任务回执"
    >
      <h3>
        <CheckCircle2 size={18} />
        {r.reused ? "已打开原任务 · 未重复送审" : "选品报告已生成"}　{r.pending}{" "}
        款待人工审核
      </h3>
      <div className="msSteps">
        {[
          "主管解析",
          "五维测算",
          "检索规范",
          t.review.status === "ok" ? "模型复核" : "规则复核",
          "Excel 快照",
          r.pending ? "待人工审核" : "无待审项",
        ].map((s, i) => (
          <span key={s}>
            {i + 1}　{s}
          </span>
        ))}
      </div>
      <p>
        {r.source} · {number(r.count)} 款 · 销量增长 &gt; {p.growth}% · 净利率
        &gt; {p.margin}% · 同类卖家 ≤ {p.sellers} 家
      </p>
      <p>
        推荐 {r.counts.推荐 || 0} / {p.top} 款 · 资料待补全{" "}
        {r.counts.待补全 || 0} 款 · 创建时跳过 {t.skipped.length} 款已有项目
      </p>
      {!r.counts.推荐 && (
        <p>无商品满足所有门槛，未发起审核。请查看明细中的未通过原因</p>
      )}
      <Evidence task={t} />
      <div className="actions">
        <a
          className="btn primary"
          href={"/api/selection/" + r.id + "/snapshot?site=" + c.data.site}
          download
        >
          <FileDown size={16} />
          下载送审快照
        </a>
        <button
          className="btn"
          onClick={() => {
            researchLink(c.data.site, r.id, "");
            c.go("新品选品");
          }}
        >
          查看全部依据
        </button>
        <button className="link" onClick={() => c.go("待我处理")}>
          查看待办 <ArrowRight size={15} />
        </button>
      </div>
    </motion.section>
  );
}

export function useMission(c: AppCtx) {
  const [result, save] = useState<Row>(),
    [error, fail] = useState(""),
    [busy, wait] = useState(false);
  const [list, set] = useState<Row[]>([]),
    [study, pick] = useState(
      () => sessionStorage.getItem("batch:" + c.data.site) || "",
    );
  const site = c.data.site;
  const sample = c.data.demo && site === "US" && c.data.selection_demo;
  useEffect(() => {
    let live = true;
    if (!c.data.readonly)
      api("research?site=" + site)
        .then((rows) => {
          if (live) set(rows);
        })
        .catch((e) => {
          if (live) fail(e.message);
        });
    return () => {
      live = false;
    };
  }, [site, c.data.readonly, result?.id]);
  function run(input: string) {
    if (c.busy || busy || c.data.readonly) return;
    fail("");
    save(undefined);
    if (study && !list.some((row) => row.uid === study)) {
      fail("请重新选择有效的调研批次");
      return;
    }
    if (!study && !sample) {
      fail("请先选择本期调研，或到新品选品导入数据");
      return;
    }
    void c.act(async () => {
      wait(true);
      try {
        const r = await api("selection/run", { site, study, text: input });
        save(r);
        await c.reload();
      } catch (e) {
        fail((e as Error).message);
      } finally {
        wait(false);
      }
    });
  }
  const reviewLabel = c.data.selection_model
    ? modelLabel(c.data.model_provider, c.data.selection_model)
    : "";
  const busyNote = c.data.selection_model_ready
    ? c.data.model_provider === "dsapi"
      ? "正在调用 dsapi 模型"
      : "本机模型首次加载可能需要几分钟"
    : "正在执行规则复核";
  const source = (
    <div className="msSource">
      <label>
        候选范围
        <select
          aria-label="选品数据批次"
          value={study}
          disabled={c.busy}
          onChange={(e) => {
            pick(e.target.value);
            save(undefined);
            fail("");
          }}
        >
          <option value="">
            {sample ? "美国站 · 千款演示样本" : "选择已导入的调研"}
          </option>
          {list.map((x) => (
            <option key={x.uid} value={x.uid}>
              {x.title} · {time(x.created)} · {x.uid.slice(0, 5)}
            </option>
          ))}
        </select>
      </label>
      <small>
        以文件近 30 天与前 30 天两列为准 · 竞争较低默认同类卖家 ≤ 50 家
      </small>
      <small>
        {reviewLabel && c.data.selection_model_ready
          ? reviewLabel + " 复核前 10 款，失败保留规则结果"
          : reviewLabel
            ? providerName(c.data.model_provider) + " 配置未完成 · 保留规则结果"
            : "规则复核 · 模型未启用"}{" "}
        · 只创建内部待审记录
      </small>
    </div>
  );
  const feedback = (
    <AnimatePresence mode="wait">
      {busy ? (
        <motion.div
          key="busy"
          className="msPending"
          role="status"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
        >
          <LoaderCircle size={16} className="spin" /> 正在处理选品任务 ·
          {" "}
          {busyNote}
        </motion.div>
      ) : error ? (
        <motion.p
          role="alert"
          key="err"
          className="alert"
          exit={{ opacity: 0 }}
        >
          {error}
        </motion.p>
      ) : result ? (
        <MissionResult key={result.id} c={c} r={result} />
      ) : null}
    </AnimatePresence>
  );
  return {
    source,
    feedback,
    run,
    busy,
    result,
    clear: () => {
      save(undefined);
      fail("");
    },
  };
}

export function MissionEntry({ c, study }: { c: AppCtx; study: string }) {
  const [q, edit] = useState(example.replace("美国站", sites[c.data.site]));
  return (
    <section className="card v3box msStart stack">
      <div className="flex">
        <h2>
          <Workflow size={18} />
          一句话选品
        </h2>
        <button className="link" onClick={() => c.go("架构导览")}>
          架构概览 <ArrowRight size={15} />
        </button>
      </div>
      <textarea
        rows={3}
        aria-label="选品任务指令"
        maxLength={300}
        value={q}
        onChange={(e) => edit(e.target.value)}
      />
      <div className="flex">
        <small>主管拆解 · 五维测算 · 规范检索 · 风险复核 · 报告送审</small>
        <button
          className="btn primary"
          disabled={!q.trim() || c.busy}
          onClick={() => {
            sessionStorage.setItem("mission:" + c.data.site, q);
            sessionStorage.setItem("batch:" + c.data.site, study);
            c.pick("");
            c.go("运营 Copilot");
          }}
        >
          <ScanSearch size={16} />
          带入工作台
        </button>
      </div>
    </section>
  );
}
