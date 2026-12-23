import { useEffect, useState } from "react";
import { Activity, RotateCcw, Square } from "lucide-react";
import { api, type AppCtx, type Row } from "./lib";

export async function streamQuestion(
  body: Row,
  progress: (step: string) => void,
) {
  const response = await fetch("/api/copilot/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (response.status === 401) window.dispatchEvent(new Event("sail:expired"));
  if (!response.ok || !response.body) {
    const detail = (await response.json().catch(() => ({}))).detail;
    throw Error(
      typeof detail === "string" ? detail : "无法发起分析，请核对输入",
    );
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "",
    result: Row | undefined;
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    const lines = (pending + value).split("\n");
    pending = lines.pop() || "";
    for (const line of lines) {
      if (!line.trim()) continue;
      const packet = JSON.parse(line);
      if (packet.error) throw Error(packet.error);
      if (packet.step) progress(packet.step);
      if (packet.result) result = packet.result;
    }
  }
  if (!result) throw Error("连接中断，请从历史提问确认分析结果");
  return result;
}

export function RunFeed({ c, run: r }: { c: AppCtx; run: Row }) {
  const [events, set] = useState<Row[]>([]),
    [error, fail] = useState(""),
    [expanded, toggle] = useState(false);
  const running = r.status === "运行中",
    base = "runs/" + r.id + "/";
  useEffect(() => {
    let current = true;
    set([]);
    fail("");
    if (!running) {
      void api(base + "events")
        .then((v) => {
          if (current) set(v.events);
        })
        .catch((e) => {
          if (current) fail(e.message);
        });
      return () => {
        current = false;
      };
    }
    const source = new EventSource("/api/" + base + "events?live=true");
    source.onmessage = (e) => {
      const row = JSON.parse(e.data);
      set((old) => (old.some((x) => x.id === row.id) ? old : [...old, row]));
    };
    source.onopen = () => fail("");
    source.onerror = () => fail("正在恢复事件连接，可在协作记录查看状态");
    source.addEventListener("end", () => {
      source.close();
      fail("");
    });
    return () => {
      current = false;
      source.close();
    };
  }, [base, running]);
  const action = running ? "cancel" : "retry";
  return (
    <section className="v3feed" aria-label="执行进度">
      <div className="flex">
        <b className="inline">
          <Activity size={15} />
          任务 #{r.id} · {r.status}
        </b>
        <small>已尝试 {r.attempts} 次</small>
      </div>
      <ol aria-live="polite">
        {(expanded ? events : events.slice(-4)).map((e) => (
          <li key={e.id}>
            <small>{e.created.slice(11, 19)}</small>
            <span>
              <b>{e.stage}</b>　{e.message}
            </span>
          </li>
        ))}
      </ol>
      {error && <p role="status">{error}</p>}
      {!events.length && !error && (
        <small>{running ? "等待执行事件" : "暂无事件记录"}</small>
      )}
      <div className="actions">
        {events.length > 4 && (
          <button className="link" onClick={() => toggle(!expanded)}>
            {expanded ? "收起过程" : "全部 " + events.length + " 条事件"}
          </button>
        )}
        {!c.data.readonly &&
          c.data.user.role !== "viewer" &&
          (running || ["已取消", "失败"].includes(r.status)) && (
            <button
              className="btn"
              disabled={c.busy}
              onClick={() =>
                void c.act(async () => {
                  await api(base + action, {});
                  await c.reload();
                })
              }
            >
              {running ? <Square size={14} /> : <RotateCcw size={14} />}
              {running ? "取消任务" : "重新分析"}
            </button>
          )}
      </div>
    </section>
  );
}
