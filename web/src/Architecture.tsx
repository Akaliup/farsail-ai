import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  Activity,
  ArrowRight,
  ArrowDown,
  Database,
  FileSpreadsheet,
  Workflow,
  Network,
  BookOpen,
  ShieldCheck,
  ScanSearch,
  Bot,
  Layers3,
  ClipboardCheck,
  ChartNoAxesCombined,
  History,
  GitBranch,
  RefreshCw,
} from "lucide-react";
import {
  api,
  modelLabel,
  researchLink,
  sites,
  number,
  time,
  type AppCtx,
  type Row,
} from "./lib";
import "./mission.css";

const layers = [
  {
    name: "业务入口",
    nodes: [
      {
        icon: Bot,
        title: "运营 Copilot",
        tag: "自然语言指令",
        page: "运营 Copilot",
        file: "Copilot.tsx · mission.plan",
        detail:
          "主管将站点、30 天窗口、增长、净利、竞争和推荐上限转换为结构化条件。只有明确要求提交人工审核的完整指令会走批量送审。",
      },
      {
        icon: FileSpreadsheet,
        title: "候选数据",
        tag: "CSV / XLSX",
        page: "新品选品",
        file: "sourcing_io.py",
        detail:
          "校验币种、汇率、列映射、重复编码及原始行。FastMoss、Shopee 使用文件预设，Google Trends 采用连续八周的关键词数据。未连接在线店铺。",
      },
      {
        icon: ScanSearch,
        title: "经营问数",
        tag: "只读查询",
        page: "智能问数",
        file: "analytics.py · SQLGlot",
        detail:
          "对照指标目录检查查询计划、语法树和站点范围。经营日报与新品候选分开，防止把竞品销量算进店铺收入。",
      },
    ],
  },
  {
    name: "智能体编排",
    nodes: [
      {
        icon: GitBranch,
        title: "主管与五位专员",
        tag: "LangGraph",
        page: "智能体协作",
        file: "research.py · selection.py",
        detail:
          "并行分析市场、趋势、竞争、利润和供货。主管合并五维结果，先校验完整性及硬门槛，再按综合分、销量和编码排序。各节点执行确定性计算。",
      },
      {
        icon: BookOpen,
        title: "规范检索",
        tag: "BM25 · 片段精排",
        page: "知识库",
        file: "retrieval.py · mission.knowledge",
        detail:
          "用企业知识库与岗位 SOP 检索选品、供应商和利润规范。保留命中文本与片段指纹供复核。选品任务使用本地关键词召回，文档无权发出操作指令。",
      },
      {
        icon: Bot,
        title: "模型复核",
        tag: "Ollama / dsapi",
        page: "运营 Copilot",
        file: "model_gateway.py",
        detail:
          "默认使用本机 Ollama，也可通过部署环境切换到 OpenAI 兼容的 dsapi。仅把前十款的匿名指标及规范片段交给已配置模型，输出限定为供货、利润、趋势和竞争四类风险。校验失败保留原始评分，页面明确标记降级。",
      },
    ],
  },
  {
    name: "数据与工具",
    nodes: [
      {
        icon: Database,
        title: "业务事实库",
        tag: "事务与快照",
        page: "数据管理",
        file: "store.py · storage.py",
        detail:
          "SQLite 或 PostgreSQL 保存事实、调研结果和提报状态。站点授权由服务端校验。Redis 仅作可选缓存，演示库与工作库独立。",
      },
      {
        icon: Layers3,
        title: "岗位与工具",
        tag: "Skills · MCP",
        page: "新品选品",
        file: "workforce.py · research_mcp.py",
        detail:
          "从岗位、技能与 SOP 校验权限和权重。独立 stdio MCP 服务提供七个只读工具，网页直接复用计算函数。工具不持有店铺交易权限。",
      },
      {
        icon: History,
        title: "运营记忆",
        tag: "确认与撤销",
        page: "运营记忆",
        file: "operations.py",
        detail:
          "运营经验与经营事实分开管理。人工确认后按站点及商品范围生效，可设置有效期。新品的实际销量和净利留在复盘记录中，不自动修改评分权重。",
      },
    ],
  },
  {
    name: "交付与治理",
    nodes: [
      {
        icon: ClipboardCheck,
        title: "报告与人审",
        tag: "Excel · 待办",
        page: "待我处理",
        file: "mission.commit · research.decide",
        detail:
          "送审时冻结六表 Excel，和立项申请在同一事务中保存。管理员或主管填写理由后才能批准。试销由人工线下执行，复盘填入实际结果。",
      },
      {
        icon: Activity,
        title: "调用追踪",
        tag: "耗时与 Token",
        page: "智能体协作",
        file: "observability.py",
        detail:
          "记录任务、节点耗时和可用的模型 Token 数。规则执行与模型降级分开显示。演示不发送外部追踪，未配置单价时不估算费用。",
      },
      {
        icon: ChartNoAxesCombined,
        title: "核算与评估",
        tag: "指标复算",
        page: "效果评估",
        file: "quality.py · research_artifacts.py",
        detail:
          "工作区检查经营指标；独立验收脚本以十进制复算合成样本利润和三档报价。样本一致性无法证明真实市场预测准确率。",
      },
    ],
  },
];
const states = [
  [
    "校验与计算",
    "核对站点、来源与筛选条件，五维结果汇总后检索规范并复核风险。",
    "",
    "条件不完整或范围不符时中止，不创建待办",
  ],
  [
    "待立项",
    "生成六表快照并写入内部待办。主管可批准或驳回。",
    "待立项",
    "模型只能提出复核项，不具备审核权限",
  ],
  [
    "已立项",
    "主管填写本批试销件数、渠道与观察周期。这里只登记已在线下开展的试销。",
    "已立项",
    "不下采购单，不自动上架，不推测实际销售结果",
  ],
  [
    "试销中",
    "记录负责人、试销数量和说明，等待回填本批实际销量与净利润。",
    "试销中",
    "实际销量不能超过本批试销件数，允许零销量与负利润",
  ],
  [
    "已复盘",
    "按实际销量重新计算预计总净利，保留差额与复盘结论。",
    "已复盘",
    "历史快照不变，最新立项报告包含复盘结果",
  ],
  [
    "已驳回",
    "保留驳回说明。补充新依据后另建调研。",
    "已驳回",
    "原任务不会因重复提交重新进入审批",
  ],
];
const guards = [
  [
    "数据口径",
    "利润率显示取整可能误过门槛",
    "按完整精度判断严格大于，合计后才舍入。缺成本、基期为零或合规待核实时不给推荐。",
    "selection.py",
  ],
  [
    "指令边界",
    "条件遗漏或误触审批",
    "解析器校验整句，站点必须匹配，提交仅创建内部申请。角色和站点权限在服务端再次判断。",
    "security.py · mission.py",
  ],
  [
    "重复与失败",
    "双击、重试或生成文件失败",
    "同批次、策略及规范指纹复用已有任务，同来源在途 SKU 跳过。报告与申请同时提交或回滚。",
    "studies · proposals · selection_exports",
  ],
  [
    "模型降级",
    "模型离线或生成未授权动作",
    "限定 JSON 输出，校验全部名次和风险枚举。失败时保留计算结果和人工审核，记录降级状态。",
    "mission.review",
  ],
  [
    "运行边界",
    "不同任务的恢复能力不同",
    "经营诊断可从检查点恢复。一句话选品采用同步请求，断线后可用相同输入重试，未提交的计算需要重跑。",
    "jobs.py · mission.execute",
  ],
  [
    "证据留存",
    "复盘时无法还原送审依据",
    "保留原始行、文件摘要、规范片段、规则版本及送审 Excel，另可下载包含后续复盘的最新报告。",
    "research_report.py",
  ],
];
export function Architecture({ c }: { c: AppCtx }) {
  const [tab, setTab] = useState(0),
    [node, choose] = useState(layers[1].nodes[0]),
    [state, focus] = useState(1);
  const [data, set] = useState<Row>(),
    [error, fail] = useState(""),
    [tick, reload] = useState(0);
  const site = c.data.site,
    last = data?.latest;
  useEffect(() => {
    let live = true;
    fail("");
    set(undefined);
    api("selection/overview?site=" + site)
      .then((r) => {
        if (live) set(r);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [site, tick]);
  return (
    <section className="card arch stack">
      <div className="flex">
        <div>
          <h2>
            <Network size={19} />
            架构概览
          </h2>
          <small>
            {sites[site]} · {c.data.storage.database} · Redis{" "}
            {c.data.storage.redis}
          </small>
        </div>
        <button className="btn primary" onClick={() => c.go("运营 Copilot")}>
          进入工作台 <ArrowRight size={15} />
        </button>
      </div>
      <div className="archTabs">
        {["架构全景", "核心状态机", "工程保障"].map((s, i) => (
          <button key={s} aria-pressed={tab === i} onClick={() => setTab(i)}>
            <small>0{i + 1}</small>
            {s}
            {tab === i && <motion.i layoutId="archTab" />}
          </button>
        ))}
      </div>
      <AnimatePresence mode="wait">
        <motion.div
          key={tab}
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -4 }}
          transition={{ duration: 0.16 }}
        >
          {tab === 0 ? (
            <div className="archGrid">
              <div className="archMap">
                {layers.map((layer, i) => (
                  <div className="archLayer" key={layer.name}>
                    <div className="archLabel">
                      <span>0{i + 1}</span>
                      {layer.name}
                      {i !== 3 && <ArrowDown size={14} />}
                    </div>
                    {layer.nodes.map((n) => (
                      <button
                        key={n.title}
                        aria-pressed={node.title === n.title}
                        onClick={() => choose(n)}
                      >
                        <n.icon size={17} />
                        <b>{n.title}</b>
                        <small>{n.tag}</small>
                      </button>
                    ))}
                  </div>
                ))}
              </div>
              <AnimatePresence mode="wait">
                <motion.div
                  className="archInfo"
                  key={node.title}
                  initial={{ opacity: 0, x: 5 }}
                  animate={{ opacity: 1, x: 0 }}
                  exit={{ opacity: 0, x: -4 }}
                  transition={{ duration: 0.14 }}
                >
                  <small>模块说明</small>
                  <h3 aria-label={node.title + "模块说明"}>
                    <node.icon size={19} />
                    {node.title}
                  </h3>
                  <p>{node.detail}</p>
                  <code>{node.file}</code>
                  {node === layers[1].nodes[0] && data && (
                    <div className="archWeights">
                      {data.config.roles
                        .filter((r: Row) => r.skill !== "lead")
                        .map((r: Row) => (
                          <div key={r.skill}>
                            <span>{r.role}</span>
                            <b>{data.config.weights[r.skill]}%</b>
                          </div>
                        ))}
                    </div>
                  )}
                  <button className="link" onClick={() => c.go(node.page)}>
                    进入{node.page}
                    <ArrowRight size={14} />
                  </button>
                </motion.div>
              </AnimatePresence>
            </div>
          ) : tab === 1 ? (
            <div className="archState">
              <p>新品立项 · 当前站点累计记录</p>
              <div className="archFlow">
                {states.map(([name, , key], i) => (
                  <button
                    key={name}
                    aria-pressed={state === i}
                    onClick={() => focus(i)}
                  >
                    <small>
                      {i === 5 ? "驳回分支" : i === 0 ? "入口" : "0" + i}
                    </small>
                    <b>{name}</b>
                    {key && (
                      <span>
                        {data ? number(data.counts[key] || 0) : "—"} 款
                      </span>
                    )}
                  </button>
                ))}
              </div>
              <h3>{states[state][0]}</h3>
              <p>{states[state][1]}</p>
              <p className="archFoot">
                <ShieldCheck size={16} />
                {states[state][3]}
              </p>
              <button
                className="link"
                onClick={() =>
                  c.go(state >= 1 && state <= 3 ? "待我处理" : "新品选品")
                }
              >
                查看业务记录
                <ArrowRight size={15} />
              </button>
            </div>
          ) : (
            <div className="archGuards">
              {guards.map(([title, risk, method, file]) => (
                <article key={title}>
                  <h3>
                    <ShieldCheck size={16} />
                    {title}
                  </h3>
                  <b>{risk}</b>
                  <p>{method}</p>
                  <code>{file}</code>
                </article>
              ))}
            </div>
          )}
        </motion.div>
      </AnimatePresence>
      <div className="archFoot">
        <Workflow size={18} />
        <div className="grow" role="status">
          <b>
            {error ||
              (!data
                ? "正在获取运行记录"
                : last
                  ? "最近一次选品 · " + last.source + " · " + time(last.created)
                  : "当前站点暂无一句话选品记录")}
          </b>
          {last ? (
            <small>
              {number(last.count)} 款候选 · 推荐 {last.counts.推荐 || 0} 款 ·{" "}
              {last.review.engine}{" "}
              {last.review.status === "ok"
                ? " · " +
                  number(last.review.ms) +
                  " ms · " +
                  (last.review.input_tokens + last.review.output_tokens) +
                  " tokens"
                : ""}{" "}
              · 追踪 {last.trace.slice(0, 12)}
            </small>
          ) : (
            <small>
              {data?.model
                ? modelLabel(c.data.model_provider, data.model) +
                  (c.data.selection_model_ready
                    ? " · 配置完成"
                    : " · 配置未完成") +
                  "，实际运行以任务记录为准"
                : "规则测算 · 选品模型未启用"}
            </small>
          )}
        </div>
        {last && (
          <button
            className="link"
            onClick={() => {
              researchLink(site, last.id, "");
              c.go("新品选品");
            }}
          >
            查看本次证据
            <ArrowRight size={14} />
          </button>
        )}
        <button
          className="icon"
          aria-label="刷新运行记录"
          onClick={() => reload((x) => x + 1)}
        >
          <RefreshCw size={16} />
        </button>
      </div>
    </section>
  );
}
