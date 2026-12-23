import { useState, useEffect, type FormEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  ShieldCheck,
  LogOut,
  UserRoundPlus,
  Activity,
  Fingerprint,
  ChevronDown,
  Users,
  RefreshCw,
  Radio,
  BookOpenCheck,
  ArrowRight,
} from "lucide-react";
import {
  api,
  roles,
  sites,
  time,
  number,
  type Row,
  type AppCtx,
  type User,
} from "./lib";
import "./access.css";

const enter = {
  initial: { opacity: 0, y: 6 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -4 },
  transition: { duration: 0.18 },
};
const permissions = {
  admin: "可管理成员与共享知识，访问全部站点",
  manager: "可审批、评价决策并调整站点策略",
  operator: "可分析、起草建议和回填工单，无法审批",
  viewer: "仅可浏览、问数与检索知识",
};
function Credentials({
  mode,
  done,
}: {
  mode: "bootstrap" | "login";
  done?: () => void;
}) {
  const first = mode === "bootstrap";
  const [error, setError] = useState(""),
    [pending, setPending] = useState(false);
  async function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const v = Object.fromEntries(new FormData(e.currentTarget));
    if (first && v.password !== v.confirm) {
      setError("两次密码不一致");
      return;
    }
    setPending(true);
    try {
      await api("auth/" + mode, { username: v.username, password: v.password });
      location.reload();
    } catch (e) {
      setError((e as Error).message);
      setPending(false);
    }
  }
  return (
    <motion.form {...enter} className="stack" onSubmit={send}>
      {first && (
        <p>
          创建首位管理员后，所有成员都需要登录。请妥善保存密码，工作区没有邮件找回服务。
        </p>
      )}
      <label>
        用户名
        <input
          name="username"
          autoComplete="username"
          required
          minLength={2}
          maxLength={40}
          placeholder="2 至 40 个字符"
        />
      </label>
      <label>
        密码
        <input
          name="password"
          type="password"
          autoComplete={first ? "new-password" : "current-password"}
          required
          minLength={10}
          maxLength={128}
          placeholder="至少 10 位"
        />
      </label>
      {first && (
        <label>
          确认密码
          <input
            name="confirm"
            type="password"
            autoComplete="new-password"
            required
            minLength={10}
            maxLength={128}
          />
        </label>
      )}
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        <button disabled={pending} className="btn primary">
          <Fingerprint size={16} />
          {first ? "创建管理员并启用登录" : "登录工作区"}
        </button>
        {done && (
          <button type="button" className="btn" onClick={done}>
            取消
          </button>
        )}
      </div>
    </motion.form>
  );
}
export function Login() {
  return (
    <div className="boot signIn">
      <motion.section {...enter} className="card pad stack">
        <div className="inline">
          <img src="/sail.svg" width="38" alt="" />
          <h1>远帆 AI</h1>
        </div>
        <p>登录跨境运营工作区</p>
        <Credentials mode="login" />
      </motion.section>
    </div>
  );
}

function Member({
  c,
  member,
  close,
}: {
  c: AppCtx;
  member: Row;
  close: (save: boolean) => void;
}) {
  const editing = !!member.username;
  const [role, setRole] = useState<User["role"]>(member.role || "viewer");
  const [scope, setScope] = useState<string[]>(member.sites || [c.data.site]);
  function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = Object.fromEntries(new FormData(e.currentTarget));
    void c.act(async () => {
      const common = {
        role,
        sites: role === "admin" ? Object.keys(sites) : scope,
        password: form.password || undefined,
      };
      if (editing)
        await api(
          "auth/users/" + encodeURIComponent(member.username),
          { ...common, enabled: !!form.enabled },
          "PUT",
        );
      else await api("auth/users", { ...common, username: form.username });
      close(true);
      c.notify(editing ? "授权已更新，成员需重新登录" : "成员已创建");
    });
  }
  return (
    <motion.form {...enter} onSubmit={save} className="stack accessForm">
      <h3>{editing ? "编辑成员 · " + member.username : "添加成员"}</h3>
      <div className="accessFields">
        {!editing && (
          <label>
            用户名
            <input
              autoComplete="off"
              name="username"
              minLength={2}
              maxLength={40}
              required
            />
          </label>
        )}
        <label>
          {editing ? "重设密码（留空不变）" : "登录密码"}
          <input
            name="password"
            type="password"
            minLength={10}
            maxLength={128}
            autoComplete="new-password"
            placeholder="至少 10 位"
            required={!editing}
          />
        </label>
        <label>
          成员角色
          <select
            value={role}
            onChange={(e) => setRole(e.target.value as User["role"])}
          >
            {Object.entries(roles).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p>{permissions[role]}</p>
      <div className="actions">
        {Object.entries(sites).map(([k, v]) => (
          <label className="inline" key={k}>
            <input
              type="checkbox"
              disabled={role === "admin"}
              checked={role === "admin" || scope.includes(k)}
              onChange={(e) =>
                setScope(
                  e.target.checked
                    ? [...scope, k]
                    : scope.filter((s) => s !== k),
                )
              }
            />
            {v}
          </label>
        ))}
      </div>
      {editing && (
        <label className="inline">
          <input
            type="checkbox"
            defaultChecked={!!member.enabled}
            name="enabled"
          />
          允许登录
        </label>
      )}
      <div className="actions">
        <button
          disabled={c.busy || (!scope.length && role !== "admin")}
          className="btn primary"
        >
          保存成员
        </button>
        <button type="button" className="btn" onClick={() => close(false)}>
          取消
        </button>
      </div>
    </motion.form>
  );
}
export function Access({ c }: { c: AppCtx }) {
  const { user, readonly } = c.data;
  const [edit, setEdit] = useState<Row>(),
    [users, setUsers] = useState<Row[]>([]),
    [refresh, tick] = useState(0);
  const admin = user.role === "admin";
  useEffect(() => {
    if (!admin || user.local) return;
    let active = true;
    api("auth/users")
      .then((res) => {
        if (active) setUsers(res.users);
      })
      .catch((e) => c.notify(e.message));
    return () => {
      active = false;
    };
  }, [refresh, user.username]);
  return (
    <section className="card stack pad">
      <div className="flex">
        <h2>
          <ShieldCheck size={20} color="var(--blue)" />
          账号与权限
        </h2>
        {!user.local && (
          <button
            className="btn"
            onClick={() =>
              c.act(async () => {
                await api("auth/logout", {});
                location.reload();
              })
            }
          >
            <LogOut size={15} />
            退出登录
          </button>
        )}
      </div>
      <div className="accessIdentity">
        <div className="avatar">{user.username[0]}</div>
        <div className="grow">
          <b>
            {user.username}　<em>{roles[user.role]}</em>
          </b>
          <p>
            {user.local
              ? "本机免登录模式 · 仅适用于个人设备，其他本机用户也可管理工作区"
              : permissions[user.role]}
          </p>
        </div>
        {admin && !readonly && !edit && (
          <button className="btn" onClick={() => setEdit({})}>
            <UserRoundPlus size={15} />
            {user.local ? "启用账号登录" : "添加成员"}
          </button>
        )}
      </div>
      <AnimatePresence mode="wait">
        {edit &&
          (user.local ? (
            <Credentials mode="bootstrap" done={() => setEdit(undefined)} />
          ) : (
            <Member
              member={edit}
              key={edit.username || "new"}
              c={c}
              close={(saved) => {
                setEdit(undefined);
                if (saved) tick((x) => x + 1);
              }}
            />
          ))}
      </AnimatePresence>
      {admin && !user.local && (
        <>
          <h3 className="inline">
            <Users size={17} />
            成员与站点 <em>{users.length}</em>
          </h3>
          {users.map((x) => (
            <div className="flex memberRow" key={x.username}>
              <div>
                <b>{x.username}</b> · {roles[x.role as User["role"]]}{" "}
                {!x.enabled && " · 已停用"}
                <small>
                  {x.sites.map((s: string) => sites[s]).join(" / ")}
                </small>
              </div>
              {user.username !== x.username && !readonly && (
                <button className="link" onClick={() => setEdit(x)}>
                  编辑授权
                </button>
              )}
            </div>
          ))}
        </>
      )}
    </section>
  );
}

export function Traces({ c }: { c: AppCtx }) {
  const [res, set] = useState<Row>(),
    [open, select] = useState(""),
    [refresh, tick] = useState(0),
    [more, expand] = useState(false);
  useEffect(() => {
    let active = true;
    api("traces?site=" + c.data.site)
      .then((r) => {
        if (active) set(r);
      })
      .catch((e) => c.notify(e.message));
    return () => {
      active = false;
    };
  }, [c.data.site, c.data.runs[0]?.id, c.data.runs[0]?.status, refresh]);
  const list: Row[] = res?.items || [];
  return (
    <section className="card stack pad" id="trace-panel">
      <div className="flex">
        <h2>
          <Activity size={19} color="var(--blue)" />
          调用追踪
        </h2>
        <button className="btn" onClick={() => tick((i) => i + 1)}>
          <RefreshCw size={14} />
          刷新链路
        </button>
      </div>
      <small>
        本站最近 {list.length} 次调用 ·{" "}
        {res?.langfuse ? "已配置 Langfuse" : "仅本地记录"} · 费用按配置的每百万
        Token 单价估算，未配置时不计价
      </small>
      {!list.length && <p>发起一次分析、问数或检索，即可查看耗时与模型用量</p>}
      {list.slice(0, more ? 40 : 5).map((t) => (
        <div className="traceBlock" key={t.id}>
          <button
            className="traceOpen"
            aria-expanded={open === t.id}
            onClick={() => select(open === t.id ? "" : t.id)}
          >
            <Radio
              size={17}
              color={t.status === "完成" ? "#0c977c" : "#c46b26"}
            />
            <div className="grow">
              <b>
                {t.name}
                {t.run_id ? " #" + t.run_id : ""} · {t.status}
              </b>
              <small>
                {time(t.created)} · {t.events.length} 个步骤
              </small>
            </div>
            <div>
              <b>{number(t.elapsed)} ms</b>
              <small>{number(t.input_tokens + t.output_tokens)} tokens</small>
            </div>
            <ChevronDown size={16} />
          </button>
          <AnimatePresence>
            {open === t.id && (
              <motion.div {...enter} className="traceDetails">
                <small>
                  输入 {number(t.input_tokens)} · 输出 {number(t.output_tokens)}{" "}
                  · {t.cost == null ? "未计价" : "$" + t.cost.toFixed(6)} ·{" "}
                  {t.id}
                </small>
                {t.events.map((e: Row) => (
                  <div key={e.id} className="traceLine">
                    <span style={{ paddingLeft: e.parent ? 12 : 0 }}>
                      {e.name}
                      {e.status !== "完成" && " · " + e.status}
                      {e.model && (
                        <small>
                          {e.model} · {e.input_tokens + e.output_tokens} tokens
                        </small>
                      )}
                    </span>
                    <div>
                      <motion.i
                        initial={{ scaleX: 0 }}
                        animate={{ scaleX: 1 }}
                        style={{
                          left:
                            Math.min(
                              99,
                              (e.offset * 100) / Math.max(1, t.elapsed),
                            ) + "%",
                          width:
                            Math.max(1, (e.ms * 100) / Math.max(1, t.elapsed)) +
                            "%",
                        }}
                      />
                    </div>
                    <small>{number(e.ms, 1)} ms</small>
                  </div>
                ))}
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      ))}
      {list.length > 5 && (
        <button className="link" onClick={() => expand(!more)}>
          {more ? "收起" : "显示全部调用"}
        </button>
      )}
    </section>
  );
}

export function Lessons({ c }: { c: AppCtx }) {
  const [q, set] = useState("");
  const records = c.data.decisions.filter(
    (d) =>
      d.feedback &&
      [d.agent, d.sku, d.note, d.result, d.feedback, d.action]
        .join(" ")
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  );
  return (
    <section className="card stack pad">
      <div className="flex">
        <h2>
          <BookOpenCheck size={19} color="var(--blue)" />
          站点经验库 <em>{records.length}</em>
        </h2>
        <input
          placeholder="查找 SKU、专员或经验"
          aria-label="查找经验"
          value={q}
          onChange={(e) => set(e.target.value)}
        />
      </div>
      <p>
        每次分析按站点、商品和专员检索已评价的执行记录，优先参考与本次目标相关的近期案例。历史结论仅供复核。
      </p>
      {records.map((r) => (
        <button
          className="traceOpen"
          key={r.id}
          onClick={() => c.show("decision", r)}
        >
          <div className="grow">
            <b>
              {r.sku} · {r.agent} · {r.feedback}
            </b>
            <p>{r.note || r.result || r.action}</p>
          </div>
          <ArrowRight size={16} />
        </button>
      ))}
      {!records.length && (
        <small>{q ? "没有匹配案例" : "当前站点暂无已评价工单"}</small>
      )}
    </section>
  );
}
