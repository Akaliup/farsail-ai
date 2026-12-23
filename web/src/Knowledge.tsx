import { useEffect, useState, type ReactNode } from "react";
import { AnimatePresence, motion, MotionConfig } from "motion/react";
import {
  BookOpenText,
  ChartNoAxesColumn,
  ChevronDown,
  CloudUpload,
  Database,
  Download,
  FileText,
  ListFilter,
  Plus,
  RefreshCw,
  Search,
  SearchX,
  Trash2,
  X,
} from "lucide-react";
import { api, download, time, type AppCtx, type Row } from "./lib";
import "./knowledge.css";

const fade = {
  initial: { opacity: 0, y: 5 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -4 },
  transition: { duration: 0.2 },
};
function Reveal({ open, children }: { open: boolean; children: ReactNode }) {
  return (
    <AnimatePresence initial={false}>
      {open && (
        <motion.div
          className="kb-reveal"
          initial={{ height: 0, opacity: 0 }}
          animate={{ height: "auto", opacity: 1 }}
          exit={{ height: 0, opacity: 0 }}
          transition={{ duration: 0.23 }}
        >
          {children}
        </motion.div>
      )}
    </AnimatePresence>
  );
}

function Evaluation({ reports }: { reports: Row[] }) {
  const [id, select] = useState(""),
    [failed, filter] = useState(false);
  const r = reports.find((v) => v.id === id) || reports[0];
  if (!r) return null;
  const cases = r.cases.filter((v: Row) => !failed || !v.correct);
  return (
    <motion.section layout="position" className="card kb-eval" {...fade}>
      <div className="sectionHead">
        <h2>
          <ChartNoAxesColumn size={18} />
          检索评测
        </h2>
        <div className="actions">
          <select
            aria-label="评测记录"
            value={r.id}
            onChange={(e) => select(e.target.value)}
          >
            {reports.map((item) => (
              <option key={item.id} value={item.id}>
                {item.created.replace("T", " ")} ·{" "}
                {item.semantic ? "混合" : "词项"}
              </option>
            ))}
          </select>
          <button
            className="icon"
            aria-label="导出评测报告"
            title="导出评测报告"
            onClick={() =>
              download(
                "检索评测-" + r.id.slice(0, 8) + ".json",
                JSON.stringify(r, null, 2),
              )
            }
          >
            <Download size={17} />
          </button>
        </div>
      </div>
      <motion.div key={r.id} {...fade}>
        <p>
          {r.corpus} · {r.documents} 篇制度 · {r.positives} 道业务题 ·{" "}
          {r.negatives} 道无关题 · {r.latency_ms} ms
        </p>
        <small>
          仅评估内置样本，未使用上传文档。总正确率包含首条命中和正确拒答。
        </small>
        {r.requested_semantic && !r.semantic && (
          <p className="kb-warning">向量服务未就绪，本轮按词项检索评测</p>
        )}
        <div className="kb-metrics">
          {r.metrics.map((m: Row) => (
            <div key={m.key}>
              <small>{m.name}</small>
              <div className="flex">
                <strong>{m.accuracy}%</strong>
                <small>
                  {m.correct} / {m.total} 答对
                </small>
              </div>
              <div className="kb-bar">
                <motion.i
                  initial={{ width: 0 }}
                  animate={{ width: m.accuracy + "%" }}
                />
              </div>
              <small>
                首条命中 {m.hit_rate}% · 前三召回 {m.recall_at_3}% · 拒答正确{" "}
                {m.rejection_rate}%
              </small>
            </div>
          ))}
        </div>
        <div className="flex">
          <h3>
            逐题核对 <em>{cases.length}</em>
          </h3>
          <label className="inline">
            <input
              type="checkbox"
              checked={failed}
              onChange={(e) => filter(e.target.checked)}
            />
            仅看新版错误
          </label>
        </div>
        <div className="kb-cases">
          {cases.map((v: Row) => (
            <details key={v.question}>
              <summary>
                {v.question}{" "}
                <em className={v.failure ? "kb-warning" : ""}>
                  {v.failure || "正确"}
                </em>
              </summary>
              <p>
                期望 · {v.expected || "拒答"}
                <br />
                旧版 · {v.baseline || "拒答"}
                <br />
                独立 BM25 · {v.bm25 || "拒答"}
                <br />
                新版 · {v.ranked.hybrid.join(" › ") || "拒答"}
              </p>
            </details>
          ))}
          {!cases.length && <p>这次评测没有错误样本</p>}
        </div>
      </motion.div>
    </motion.section>
  );
}

export function Knowledge({ c }: { c: AppCtx }) {
  const [q, setQ] = useState(""),
    [result, setResult] = useState<Row>(),
    [stats, setStats] = useState<Row>(),
    [file, setFile] = useState<File>(),
    [replace, setReplace] = useState(false),
    [upload, setUpload] = useState(false),
    [reports, setReports] = useState<Row[]>([]),
    [evaluating, showEval] = useState(false),
    [expanded, expand] = useState<number>(),
    [operation, setOperation] = useState(""),
    [semantic, setSemantic] = useState(true);
  const { site } = c.data;
  const [docs, setDocs] = useState<Row[]>([]);
  const admin = !c.data.readonly && c.data.user.role === "admin";
  const revision = JSON.stringify(
    c.data.docs.map((d) => [d.id, d.created, d.size]),
  );
  useEffect(() => {
    let active = true;
    setResult(undefined);
    expand(undefined);
    Promise.all([
      api("knowledge/status"),
      api("knowledge/evaluations"),
      api("docs"),
    ])
      .then(([status, history, documents]) => {
        if (active) {
          setDocs(documents);
          setStats(status);
          setReports(history.reports);
        }
      })
      .catch((e) => {
        if (active) c.notify(e.message);
      });
    return () => {
      active = false;
    };
  }, [revision, site]);
  const run = (key: string, fn: () => Promise<void>) =>
    void c.act(async () => {
      setOperation(key);
      try {
        await fn();
      } finally {
        setOperation("");
      }
    });
  const search = (text: string) => {
    if (!text.trim()) {
      setResult(undefined);
      return;
    }
    setQ(text);
    run("search", async () => {
      const res = await api("search", { site, text, semantic });
      setResult({ ...res, query: text });
      expand(undefined);
      setStats(await api("knowledge/status"));
    });
  };
  const submit = () =>
    run("upload", async () => {
      if (!file) return;
      const form = new FormData();
      form.append("file", file);
      form.append("replace", String(replace));
      const response = await fetch("/api/knowledge/upload", {
        method: "POST",
        body: form,
      });
      const res = await response.json();
      if (!response.ok)
        throw Error(
          typeof res.detail === "string" ? res.detail : "导入失败，请检查文件",
        );
      setFile(undefined);
      setReplace(false);
      setUpload(false);
      setQ("");
      setResult(undefined);
      await c.reload();
      c.notify(
        (res.unchanged
          ? "内容未变化"
          : res.updated
            ? "已更新文档"
            : "已导入文档") +
          " · " +
          res.chunks +
          " 个片段",
      );
    });
  const index = () =>
    run("index", async () => {
      const res = await api("knowledge/index", { site, semantic: true });
      setStats(res);
      c.notify(res.warning || "索引已更新 · " + res.vectors + " 个向量");
    });
  const evaluate = () =>
    run("eval", async () => {
      const report = await api("knowledge/evaluate", {
        site,
        semantic: semantic && !!stats?.semantic_enabled,
      });
      setReports((prev) => [report, ...prev].slice(0, 10));
      showEval(true);
    });
  const shown: Row[] = result ? result.docs : docs;
  return (
    <MotionConfig reducedMotion="user">
      <div className="kb">
        <motion.section className="card kb-search" layout="position" {...fade}>
          <div className="sectionHead">
            <h2>
              运营知识 <em>{docs.length}</em>
            </h2>
            {admin && (
              <div className="actions">
                <button
                  className="btn"
                  disabled={c.busy}
                  aria-expanded={upload}
                  onClick={() => {
                    setFile(undefined);
                    setReplace(false);
                    setUpload(!upload);
                  }}
                >
                  <CloudUpload size={16} />
                  导入文件
                </button>
                <button
                  className="btn primary"
                  disabled={c.busy}
                  onClick={() => {
                    setQ("");
                    setResult(undefined);
                    c.show("doc");
                  }}
                >
                  <Plus size={16} />
                  新增知识
                </button>
              </div>
            )}
          </div>
          <Reveal open={admin && upload}>
            <div className="kb-import">
              <p>
                支持 PDF、DOCX、MD 和 TXT，单个文件最多 8 MB，提取正文最多 8
                万字。文件名作为标题，所有站点共享。
              </p>
              <input
                aria-label="选择知识文件"
                type="file"
                accept=".pdf,.docx,.md,.txt"
                disabled={c.busy}
                onChange={(e) => {
                  setFile(e.target.files?.[0]);
                  setReplace(false);
                }}
              />
              <div className="flex">
                <label className="inline">
                  <input
                    type="checkbox"
                    checked={replace}
                    disabled={c.busy}
                    onChange={(e) => setReplace(e.target.checked)}
                  />
                  允许覆盖同名文档
                </label>
                <button
                  className="btn primary"
                  disabled={c.busy || !file}
                  onClick={submit}
                >
                  {operation === "upload" ? "解析中" : "确认导入"}
                </button>
              </div>
            </div>
          </Reveal>
          <form
            className="filters"
            onSubmit={(e) => {
              e.preventDefault();
              search(q);
            }}
          >
            <div className="inputWrap grow">
              <Search size={16} />
              <input
                aria-label="检索知识"
                placeholder="输入问题检索制度和操作指南"
                maxLength={300}
                value={q}
                disabled={c.busy}
                onChange={(e) => {
                  setQ(e.target.value);
                  if (!e.target.value) setResult(undefined);
                }}
              />
              {q && (
                <button
                  type="button"
                  aria-label="清空检索"
                  disabled={c.busy}
                  onClick={() => {
                    setQ("");
                    setResult(undefined);
                  }}
                >
                  <X size={15} />
                </button>
              )}
            </div>
            <button className="btn primary" disabled={c.busy || !q.trim()}>
              {operation === "search" ? "检索中" : "检索"}
            </button>
          </form>
          <div className="kb-queries">
            {[
              "补货怎么扣除在途",
              "ACoS 超过目标怎么办",
              "员工年假可以休几天",
            ].map((x) => (
              <button key={x} disabled={c.busy} onClick={() => search(x)}>
                {x}
              </button>
            ))}
          </div>
        </motion.section>
        <motion.section className="card kb-index" {...fade}>
          <h3>
            <Database size={17} /> 共享索引
          </h3>
          <div className="flex">
            <span>向量覆盖</span>
            <b>
              {stats
                ? stats.vectors + " / " + stats.chunks + " 个片段"
                : "加载中"}
            </b>
          </div>
          <div className="kb-bar">
            <motion.i
              initial={{ width: 0 }}
              animate={{
                width:
                  (stats?.chunks ? (100 * stats.vectors) / stats.chunks : 0) +
                  "%",
              }}
            />
          </div>
          <small>
            {stats?.semantic_enabled
              ? stats.model
              : "向量模型未启用，使用 BM25 和特征精排"}
          </small>
          <small>
            最多 {stats?.chunk_size || 460} 字符一段 · 重叠{" "}
            {stats?.overlap || 56} 字符
          </small>
          <label className="inline">
            <input
              type="checkbox"
              disabled={c.busy || !stats?.semantic_enabled}
              checked={!!stats?.semantic_enabled && semantic}
              onChange={(e) => setSemantic(e.target.checked)}
            />
            检索与评测启用向量召回
          </label>
          {admin && (
            <div className="actions">
              <button
                className="btn"
                disabled={c.busy || !stats?.semantic_enabled}
                onClick={index}
              >
                <RefreshCw size={15} />
                {operation === "index" ? "更新中" : "补全向量"}
              </button>
              <button className="btn" disabled={c.busy} onClick={evaluate}>
                <ChartNoAxesColumn size={15} />
                {operation === "eval" ? "评测中" : "运行评测"}
              </button>
            </div>
          )}
          {reports.length > 0 && (
            <button
              className="kb-link"
              aria-expanded={evaluating}
              onClick={() => showEval(!evaluating)}
            >
              {evaluating ? "收起" : "查看"}评测记录 <ChevronDown size={14} />
            </button>
          )}
        </motion.section>
        <AnimatePresence>
          {evaluating && reports.length > 0 && (
            <Evaluation reports={reports} key={reports[0].id} />
          )}
        </AnimatePresence>
        <motion.section layout="position" className="card kb-library">
          <div className="sectionHead">
            <h3>
              {result ? "检索结果" : "全部文档"} <em>{shown.length}</em>
            </h3>
            {result ? (
              <small aria-live="polite">
                {result.engine} · {result.latency_ms} ms
              </small>
            ) : (
              <small>跨站点共享 · 最多 {stats?.capacity || 40} 篇</small>
            )}
          </div>
          <AnimatePresence mode="wait">
            <motion.div key={result?.query || "all"} {...fade}>
              {shown.map((d) => {
                const original = docs.find((doc) => doc.id === d.id) || {
                    ...d,
                    body: d.body || d.snippet || "",
                  },
                  open = expanded === d.id;
                return (
                  <motion.article
                    layout="position"
                    key={d.id}
                    className="listRow"
                  >
                    <div className="kb-symbol">
                      {result ? (
                        <BookOpenText size={19} />
                      ) : (
                        <FileText size={19} />
                      )}
                    </div>
                    <div className="grow">
                      <b>{d.title}</b>
                      <p className="pre">
                        {result
                          ? d.snippet
                          : d.body.length > 230
                            ? d.body.slice(0, 230) + "…"
                            : d.body}
                      </p>
                      {result && (
                        <details>
                          <summary>
                            <ListFilter size={14} /> 片段 {d.chunk} · 综合分{" "}
                            {d.score.toFixed(3)} · 排序依据
                          </summary>
                          <p>
                            BM25 {d.bm25} · 余弦相似度 {d.cosine ?? "未启用"} ·
                            RRF {d.rrf}
                            <br />
                            匹配词 · {d.matched.join("、") || "仅语义命中"}
                          </p>
                        </details>
                      )}
                      <div className="actions">
                        <small>
                          {time(original.created)} · {original.body.length} 字符
                        </small>
                        {(result || original.body.length > 230) && (
                          <button
                            className="kb-link"
                            aria-expanded={open}
                            onClick={() => expand(open ? undefined : d.id)}
                          >
                            {open ? "收起原文" : "查看原文"}
                            <ChevronDown size={14} />
                          </button>
                        )}
                      </div>
                      <Reveal open={open}>
                        <p className="pre kb-source">{original.body}</p>
                      </Reveal>
                    </div>
                    {admin && (
                      <button
                        className="icon"
                        aria-label="删除知识"
                        disabled={c.busy}
                        onClick={() => c.show("remove", original)}
                      >
                        <Trash2 size={16} />
                      </button>
                    )}
                  </motion.article>
                );
              })}
              {!shown.length && (
                <div className="kb-empty" role="status">
                  <SearchX size={24} />
                  <b>{result ? "没有找到足够相关的依据" : "暂无运营知识"}</b>
                  <p>
                    {result
                      ? "本次不引用文档，可换用业务关键词或完整 SKU"
                      : "添加操作制度后即可检索"}
                  </p>
                </div>
              )}
            </motion.div>
          </AnimatePresence>
        </motion.section>
      </div>
    </MotionConfig>
  );
}
