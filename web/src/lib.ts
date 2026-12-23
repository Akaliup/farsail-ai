import {
  Boxes,
  Bot,
  ChartNoAxesCombined,
  ClipboardCheck,
  Database,
  FilePenLine,
  LayoutDashboard,
  LibraryBig,
  MessagesSquare,
  PackageSearch,
  Radar,
  BrainCircuit,
  ListChecks,
  Network,
  Settings2,
  Workflow,
  Megaphone,
  ChartSpline,
  Truck,
  ScanSearch,
  SquarePen,
} from "lucide-react";
export const menu = [
  {
    title: "工作空间",
    items: [
      ["运营总览", LayoutDashboard],
      ["待我处理", ListChecks],
      ["风险雷达", Radar],
      ["运营 Copilot", Bot],
      ["决策中心", ClipboardCheck],
      ["智能体协作", Workflow],
    ],
  },
  {
    title: "业务分析",
    items: [
      ["新品选品", ScanSearch],
      ["商品洞察", PackageSearch],
      ["库存与采购", Boxes],
      ["广告分析", Megaphone],
      ["评论与文案", FilePenLine],
    ],
  },
  {
    title: "数据与管理",
    items: [
      ["运营记忆", BrainCircuit],
      ["知识库", LibraryBig],
      ["数据管理", Database],
      ["效果评估", ChartNoAxesCombined],
      ["架构导览", Network],
    ],
  },
] as const;
export const pages = [
  ...menu.flatMap((g) => g.items.map((e) => e[0])),
  "系统设置",
  "智能问数",
];
export const agentNames = [
  "库存规划",
  "广告优化",
  "竞品分析",
  "评论洞察",
  "Listing 优化",
];
export const agentIcons = [
  Truck,
  ChartSpline,
  ScanSearch,
  MessagesSquare,
  SquarePen,
  Radar,
  Settings2,
];
export const colors = [
  "#2866fa",
  "#9058ed",
  "#f18a27",
  "#10a887",
  "#5577d8",
  "#3e6dfa",
];
export const sites: Record<string, string> = {
  US: "美国站",
  GB: "英国站",
  DE: "德国站",
  MY: "自有数据",
};
export type Row = Record<string, any>;
export type User = {
  username: string;
  sites: string[];
  role: "admin" | "manager" | "operator" | "viewer";
  local: boolean;
};
export const roles = {
  admin: "管理员",
  manager: "运营主管",
  operator: "运营专员",
  viewer: "观察员",
};
export const providerName = (provider: string) =>
  provider === "dsapi"
    ? "dsapi"
    : provider === "ollama"
      ? "本机"
      : "未启用";
export const modelLabel = (provider: string, model: string) =>
  model ? providerName(provider) + " · " + model : providerName(provider);
export interface State {
  user: User;
  storage: { database: string; redis: string };
  site: string;
  days: number;
  start: string;
  end: string;
  items: Row[];
  decisions: Row[];
  memories: Row[];
  proposals: Row[];
  series: Row[];
  previous: Row[];
  runs: Row[];
  docs: Row[];
  audit: Row[];
  drafts: Row[];
  readonly: boolean;
  settings: Row;
  model: string;
  model_provider: string;
  model_ready: boolean;
  embed_provider: string;
  embed_model: string;
  embed_ready: boolean;
  demo: boolean;
  production: boolean;
  selection_demo: boolean;
  selection_model: string;
  selection_model_ready: boolean;
}
export type Panel = { type: string; value?: Row };
export interface AppCtx {
  data: State;
  go: (s: string) => void;
  show: (type: string, value?: Row) => void;
  close: () => void;
  reload: (site?: string, days?: number) => Promise<void>;
  notify: (message: string) => void;
  busy: boolean;
  act: (fn: () => Promise<void>) => Promise<void>;
  sku: string;
  pick: (sku: string) => void;
}
export async function api(path: string, data?: unknown, method?: string) {
  const r = await fetch("/api/" + path, {
    method: method || (data ? "POST" : "GET"),
    headers: { "Content-Type": "application/json" },
    body: data ? JSON.stringify(data) : undefined,
  });
  const json = await r
    .json()
    .catch(() => ({ detail: "服务未响应，请刷新重试" }));
  if (r.status === 401 && path !== "auth/login")
    window.dispatchEvent(new Event("sail:expired"));
  if (!r.ok)
    throw Error(
      typeof json.detail === "string"
        ? json.detail
        : "数据格式有误，请核对输入",
    );
  return json;
}
export const number = (n: number, d = 0) =>
  n == null
    ? "—"
    : n.toLocaleString("en-US", {
        minimumFractionDigits: d,
        maximumFractionDigits: d,
      });
export const usd = (n: number) => (n == null ? "—" : "$" + number(n, 2));
export const pct = (n: number) => (n == null ? "—" : number(n, 1) + "%");
export const time = (s: string) => s?.replace("T", " ").slice(5, 16);
export const sum = (list: Row[], k: string) =>
  list.reduce((n, p) => n + (p[k] || 0), 0);
export const totals = (list: Row[]) =>
  ({
    ...Object.fromEntries(
      ["orders", "profit", "revenue", "ad"].map((k) => [k, sum(list, k)]),
    ),
    conversion: sum(list, "visits")
      ? (100 * sum(list, "orders")) / sum(list, "visits")
      : null,
  }) as Row;
export function download(name: string, body: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob(["\uFEFF" + body], { type: "text/plain;charset=utf-8" }),
  );
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1500);
}
export function csv(name: string, head: string[], rows: unknown[][]) {
  download(
    name + ".csv",
    [head, ...rows]
      .map((r) =>
        r
          .map((x) => {
            let s = String(x ?? "");
            if (typeof x === "string" && /^[\s]*[+=@-]/.test(s)) s = "'" + s;
            return '"' + s.replace(/"/g, '""') + '"';
          })
          .join(","),
      )
      .join("\r\n"),
  );
}

export const researchLink = (site: string, id: string, sku: string) =>
  sessionStorage.setItem("research:" + site, JSON.stringify({ id, sku }));
