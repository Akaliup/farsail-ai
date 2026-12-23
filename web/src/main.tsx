import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { AnimatePresence, motion, MotionConfig } from "motion/react";
import {
  ArrowUpRight,
  Bell,
  CalendarDays,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  LoaderCircle,
  Menu,
  PanelLeft,
  Network,
  Plus,
  RefreshCw,
  Search,
  Settings,
  Sparkles,
  Store,
  X,
} from "lucide-react";
import {
  menu,
  pages,
  api,
  sites,
  type State,
  type Row,
  type Panel,
  type AppCtx,
} from "./lib";
import { Dashboard, Decisions, Select } from "./Dashboard";
import { Login } from "./Access";
import { Workspace } from "./Workspace";
import { Drawer } from "./Drawer";
import "@fontsource-variable/inter";
import "./style.css";
import "./sections.css";
import "./v3.css";

function Waves() {
  return (
    <svg
      viewBox="0 0 200 90"
      preserveAspectRatio="none"
      aria-hidden="true"
      className="waves"
    >
      <defs>
        <linearGradient id="wave" x1="0" y1="0" x2="1" y2="0">
          <stop stopColor="#b1d8ff" />
          <stop offset=".48" stopColor="#4f95ff" />
          <stop offset="1" stopColor="#2156ff" />
        </linearGradient>
      </defs>
      {Array.from({ length: 24 }, (_, i) => (
        <path
          key={i}
          d={
            "M-10 " +
            (35 + i * 2) +
            " C60 " +
            (110 - i * 2.6) +
            " 85 " +
            (-5 + i * 5) +
            " 135 " +
            (40 + i * 1.8) +
            " S220 " +
            (-40 + i * 3) +
            " 235 " +
            (27 + i * 2)
          }
          fill="none"
          stroke="url(#wave)"
          strokeOpacity={0.85 - i / 50}
          strokeWidth=".85"
        />
      ))}
    </svg>
  );
}
function Flag({ site }: { site: string }) {
  if (site === "MY") return <Store size={16} />;
  return (
    <svg
      width="20"
      height="14"
      viewBox="0 0 20 14"
      style={{ borderRadius: 2 }}
      aria-hidden="true"
    >
      {site === "US" ? (
        <>
          <rect width="20" height="14" fill="#fff" />
          {Array.from({ length: 7 }, (_, i) => (
            <rect
              key={i}
              y={i * 2.13}
              width="20"
              height="1.12"
              fill="#dd4657"
            />
          ))}
          <rect width="9" height="7.6" fill="#284689" />
          {Array.from({ length: 20 }, (_, i) => (
            <circle
              key={i}
              cx={1 + (i % 5) * 1.68}
              cy={1 + Math.floor(i / 5) * 1.8}
              r=".37"
              fill="white"
            />
          ))}
        </>
      ) : site === "GB" ? (
        <>
          <rect width="20" height="14" fill="#15418b" />
          <path d="M0 0L20 14M0 14L20 0" stroke="white" strokeWidth="3" />
          <path d="M0 7H20M10 0V14" stroke="white" strokeWidth="5" />
          <path d="M0 7H20M10 0V14" stroke="#df2f48" strokeWidth="3" />
        </>
      ) : (
        <>
          <rect width="20" height="14" />
          <rect y="4.6" width="20" height="9.4" fill="#d00" />
          <rect y="9.3" width="20" height="4.7" fill="#fc0" />
        </>
      )}
    </svg>
  );
}
function currentPage() {
  let key = "";
  try {
    key = decodeURIComponent(location.hash.slice(1));
  } catch {
    return pages[0];
  }
  if (key === "架构概览") return "架构导览";
  return pages.includes(key) ? key : pages[0];
}
function App() {
  const [expired, setExpired] = useState(false);
  const [page, setPage] = useState(currentPage),
    [data, setData] = useState<State>(),
    [panel, setPanel] = useState<Panel>(),
    [err, setErr] = useState(""),
    [notice, setNotice] = useState(""),
    [loading, setLoading] = useState(false),
    [busy, setBusy] = useState(false);
  const [fold, setFold] = useState(false),
    [mobile, setMobile] = useState(false),
    [sku, pick] = useState(""),
    [updated, setUpdated] = useState("");
  const latest = useRef(0),
    timer = useRef<number>(0);
  function notify(msg: string) {
    setNotice(msg);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setNotice(""), 4200);
  }
  function close() {
    setPanel(undefined);
  }
  function show(type: string, value?: Row) {
    setMobile(false);
    setPanel({ type, value });
  }
  function go(p: string) {
    close();
    setMobile(false);
    location.hash = p;
    setPage(p);
    window.scrollTo(0, 0);
  }
  async function reload(
    site = data?.site || localStorage.getItem("site") || "US",
    days = data?.days || 30,
    quiet = false,
  ) {
    const seq = ++latest.current;
    if (!quiet) setLoading(true);
    try {
      const next = await api(
        "state?compact=true&site=" + site + "&days=" + days,
      );
      if (seq !== latest.current) return;
      if (site !== data?.site) {
        pick("");
        close();
      }
      if (data && next.user.username !== data.user.username) {
        location.reload();
        return;
      }
      setData(next);
      localStorage.setItem("site", site);
      setErr("");
      setUpdated(new Date().toLocaleTimeString("zh-CN", { hour12: false }));
    } catch (e) {
      if (seq === latest.current) setErr((e as Error).message);
    } finally {
      if (seq === latest.current) setLoading(false);
    }
  }
  async function act(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try {
      await action();
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    async function enter() {
      try {
        const { user } = await api("auth/me");
        if (!user) {
          setExpired(true);
          return;
        }
        const site = localStorage.getItem("site") || "US";
        await reload(user.sites.includes(site) ? site : user.sites[0]);
      } catch (e) {
        setErr((e as Error).message);
      }
    }
    function logout() {
      ++latest.current;
      setData(undefined);
      close();
      setExpired(true);
    }
    window.addEventListener("sail:expired", logout);
    void enter();
    function key(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        show("search");
      }
      if (e.key === "Escape") {
        close();
        setMobile(false);
      }
    }
    function hash() {
      setNotice("");
      setPage(currentPage());
      close();
      setMobile(false);
    }
    window.addEventListener("keydown", key);
    window.addEventListener("hashchange", hash);
    return () => {
      window.removeEventListener("sail:expired", logout);
      window.removeEventListener("keydown", key);
      window.removeEventListener("hashchange", hash);
    };
  }, []);
  const running = data?.runs.some((r) => r.status === "运行中");
  useEffect(() => {
    if (!data || loading) return;
    const refresh = () => {
      if (!document.hidden) void reload(data.site, data.days, true);
    };
    const t = setInterval(refresh, running ? 1600 : 60000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearInterval(t);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [data, loading, running]);
  if (expired) return <Login />;
  if (!data)
    return (
      <div className="boot">
        <img width="56" src="/sail.svg" alt="远帆" />
        {err ? (
          <>
            <p>{err}</p>
            <button className="btn" onClick={() => location.reload()}>
              重新连接
            </button>
          </>
        ) : (
          <>
            <LoaderCircle className="spin" />
            正在载入运营工作区
          </>
        )}
      </div>
    );
  const c: AppCtx = {
    data,
    go,
    show,
    close,
    reload,
    notify,
    busy,
    act,
    sku,
    pick,
  };
  const count = data.decisions.filter((d) => d.status === "待审批").length;
  const section = menu.find((g) => g.items.some(([n]) => n === page));
  const group = section?.title || "工作空间";
  const PageIcon =
    section?.items.find(([name]) => name === page)?.[1] ??
    (page === "智能问数" ? Sparkles : Settings);
  return (
    <MotionConfig reducedMotion="user">
      <div
        data-page={page}
        className={
          "shell " + (fold ? "fold " : "") + (mobile ? "mobileOpen" : "")
        }
      >
        {mobile && (
          <button
            className="mobileCover"
            aria-label="关闭菜单"
            onClick={() => setMobile(false)}
          />
        )}
        <aside>
          <button className="brand" onClick={() => go(pages[0])}>
            <img src="/sail.svg" alt="" />
            <b>
              远帆<span>AI</span>
            </b>
          </button>
          <nav>
            {menu.map((g) => (
              <div className="navSection" key={g.title}>
                <small>{g.title}</small>
                {g.items.map(([label, Icon]) => (
                  <button
                    key={label}
                    className={"navItem " + (page === label ? "active" : "")}
                    aria-current={page === label ? "page" : undefined}
                    title={label}
                    onClick={() => go(label)}
                  >
                    {page === label && (
                      <motion.i
                        layoutId="nav"
                        transition={{
                          type: "spring",
                          stiffness: 430,
                          damping: 40,
                        }}
                      />
                    )}
                    <Icon size={18} />
                    <span>{label}</span>
                    {label === "待我处理" && data.proposals.length > 0 && (
                      <em title="待处理新品">{data.proposals.length}</em>
                    )}
                    {label === "决策中心" && count > 0 && <em>{count}</em>}
                    {label === "运营记忆" &&
                      data.memories.some((m) => m.status === "待审核") && (
                        <em>
                          {
                            data.memories.filter((m) => m.status === "待审核")
                              .length
                          }
                        </em>
                      )}
                    {label === "风险雷达" &&
                      data.items.some((p) => p.signals.length) && (
                        <em>
                          {data.items.filter((p) => p.signals.length).length}
                        </em>
                      )}
                  </button>
                ))}
              </div>
            ))}
          </nav>
          <div className="sideBottom">
            <button
              className="ask"
              title="智能问数"
              onClick={() => go("智能问数")}
            >
              <Waves />
              <div className="inline">
                <Sparkles size={18} fill="#e5eeff" />
                <b>智能问数</b>
                <ArrowUpRight size={16} />
              </div>
              <small>用自然语言探索经营数据</small>
            </button>
            <button
              title="系统设置"
              className={"navItem " + (page === "系统设置" ? "active" : "")}
              onClick={() => go("系统设置")}
            >
              <Settings size={18} />
              <span>系统设置</span>
            </button>
          </div>
        </aside>
        <div className="body">
          <header>
            <div className="inline crumb">
              <button
                className="icon desktop"
                aria-label="折叠侧栏"
                onClick={() => setFold(!fold)}
              >
                <PanelLeft size={18} />
              </button>
              <button
                className="icon mobile"
                aria-label="展开菜单"
                onClick={() => setMobile(true)}
              >
                <Menu size={20} />
              </button>
              <i />
              <span>{group}</span>
              <ChevronRight size={14} />
              <b>{page}</b>
            </div>
            <div className="inline tools">
              <button
                className="archShortcut"
                aria-label="打开架构概览"
                title="架构概览"
                onClick={() => go("架构导览")}
              >
                <Network size={16} />
                <span>架构概览</span>
              </button>
              <button
                className="search"
                aria-label="全局搜索"
                onClick={() => show("search")}
              >
                <Search size={16} />
                <span>搜索商品、决策</span>
                <kbd>Ctrl K</kbd>
              </button>
              <button
                className="icon help"
                aria-label="帮助"
                onClick={() => show("help")}
              >
                <CircleHelp size={19} />
              </button>
              <button
                className="icon"
                aria-label="通知"
                onClick={() => show("notifications")}
              >
                <Bell size={19} />
                {!!count && <i />}
              </button>
              <i />
              <button className="user" onClick={() => go("系统设置")}>
                <span className="avatar">{data.user.username.slice(0, 1)}</span>
                <b>{data.user.username}</b>
                <ChevronDown size={14} />
              </button>
            </div>
          </header>
          <main>
            <div className="pageHead">
              <div className="pageName">
                <h1 className="pageTitle">
                  <AnimatePresence mode="wait" initial={false}>
                    <motion.span
                      key={page}
                      aria-hidden="true"
                      className="pageGlyph"
                      initial={{ scale: 0.8, opacity: 0, rotate: -8 }}
                      animate={{ scale: 1, opacity: 1, rotate: 0 }}
                      exit={{ scale: 0.86, opacity: 0 }}
                      transition={{ duration: 0.13 }}
                    >
                      <PageIcon size={23} />
                    </motion.span>
                  </AnimatePresence>
                  {page}
                </h1>
                {page === "运营总览" && (
                  <button className="updated" onClick={() => reload()}>
                    <RefreshCw size={13} className={loading ? "spin" : ""} />
                    {data.production && !data.items.length
                      ? "暂无经营日报"
                      : !data.production && data.site !== "MY"
                        ? "演示数据 · " + updated
                        : "数据截至 " + data.end}
                  </button>
                )}
              </div>
              <div className="actions">
                <Select
                  label="切换站点"
                  disabled={busy || loading}
                  icon={<Flag site={data.site} />}
                  value={data.site}
                  items={Object.fromEntries(
                    Object.entries(sites)
                      .filter(([k]) => data.user.sites.includes(k))
                      .map(([k, v]) => [k, k === "MY" ? v : "Amazon " + v]),
                  )}
                  change={(s) => reload(s)}
                />
                {[
                  "运营总览",
                  "风险雷达",
                  "商品洞察",
                  "库存与采购",
                  "广告分析",
                  "评论与文案",
                  "智能问数",
                  "运营 Copilot",
                ].includes(page) && (
                  <Select
                    label="统计周期"
                    disabled={busy || loading}
                    icon={<CalendarDays size={16} />}
                    value={String(data.days)}
                    items={{
                      7: "近 7 天",
                      14: "近 14 天",
                      30: "近 30 天",
                      90: "近 90 天",
                    }}
                    change={(s) => reload(data.site, +s)}
                  />
                )}
                {[
                  "运营总览",
                  "决策中心",
                  "智能体协作",
                  "商品洞察",
                  "库存与采购",
                  "广告分析",
                ].includes(page) && (
                  <button
                    className="btn primary"
                    disabled={data.readonly}
                    onClick={() =>
                      running
                        ? go("智能体协作")
                        : show("new", {
                            focus:
                              page === "库存与采购"
                                ? "库存规划"
                                : page === "广告分析"
                                  ? "广告优化"
                                  : "综合分析",
                          })
                    }
                  >
                    {running ? (
                      <LoaderCircle size={16} className="spin" />
                    ) : (
                      <Plus size={17} />
                    )}
                    {running ? "分析中" : "发起分析"}
                  </button>
                )}
              </div>
            </div>
            {err && (
              <div className="alert">
                {err}
                <button onClick={() => reload()}>重试</button>
              </div>
            )}
            {data.readonly && (
              <div className="alert">当前为只读工作区，写入和审批已关闭</div>
            )}
            <AnimatePresence mode="wait">
              <motion.div
                className="content"
                key={page + data.site + data.days}
                initial={{ opacity: 0, y: 5 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16 }}
              >
                {page === "运营总览" ? (
                  <Dashboard c={c} />
                ) : page === "决策中心" ? (
                  <Decisions c={c} />
                ) : (
                  <Workspace page={page} c={c} />
                )}
              </motion.div>
            </AnimatePresence>
          </main>
          {!panel && !mobile && (
            <div className="v3dock">
              {menu[0].items.slice(0, 4).map(([name, Icon], i) => (
                <button
                  key={name}
                  aria-current={page === name ? "page" : undefined}
                  onClick={() => go(name)}
                >
                  <Icon size={18} />
                  {["总览", "待办", "风险", "助手"][i]}
                </button>
              ))}
              <button onClick={() => setMobile(true)}>
                <Menu size={18} />
                更多
              </button>
            </div>
          )}
        </div>
        <AnimatePresence mode="wait">
          {panel && (
            <Drawer
              key={
                panel.type +
                (panel.value?.id || panel.value?.sku || panel.value?.uid || "")
              }
              panel={panel}
              c={c}
            />
          )}
        </AnimatePresence>
        <AnimatePresence>
          {notice && (
            <motion.div
              className="toast"
              role="status"
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 10 }}
            >
              {notice}
              <button aria-label="关闭提示" onClick={() => setNotice("")}>
                <X size={15} />
              </button>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </MotionConfig>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
