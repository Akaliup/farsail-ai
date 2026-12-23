# 远帆 AI 单实例生产模式与验收手册

适用范围为一个组织、一个受控入口、一个应用进程和一套独立数据库。建议先让小组用历史数据试跑，核对后再决定是否接入真实业务。当前只生成内部建议和工单，采购、付款、投放和店铺改价仍在线下操作。

## 首次部署

1. 在干净的发布目录使用 Python 3.12 安装 `requirements.txt`。在 `web` 下运行 `npm ci` 和 `npm run build`，确认生成 `web/dist/index.html`。带上 `backend` 与经过评审的 `ai-workforce`，排除工作目录中的数据库、日志、私人文档和环境文件。
2. 新建专用 PostgreSQL 数据库，由数据库管理员在 public 安装 vector 扩展。应用角色需能创建和维护 farsail 架构，禁止使用超级用户。使用直连或会话级连接池。应用持有会话锁，不能使用事务级连接池。首次部署要求空的 farsail 架构。已有本地库不应直接转成生产库，请先核对来源，再按受控导入流程迁入。
3. 用部署系统的密钥管理功能注入 `SAIL_DATABASE_URL`。使用 PostgreSQL URI 并明确主机与库名。远程连接必须配置 `sslmode=verify-full` 和可信根证书，见 [PostgreSQL 证书验证](https://www.postgresql.org/docs/current/libpq-ssl.html)。Redis 为可选缓存，试点建议先不配置。启用时使用独立受保护实例，恢复数据库后切换到干净缓存。
4. 注入以下环境配置。不要启用任何 SAIL_DEMO 开关。未准备外部模型时把文本与向量提供方设为 off，并检查运行环境没有预置的 dsapi 密钥或追踪服务地址。未设置 SAIL_ENV 时普通入口会使用本地行为，部署只能使用下方生产专用入口。

| 配置 | 试点值或含义 |
| --- | --- |
| SAIL_ENV | production |
| SAIL_ORIGIN | https://ops.example.org，替换成实际 HTTPS 域名，不带路径、尾斜杠或默认端口 |
| SAIL_REPORT_MAX_AGE_DAYS | 默认 3，允许 0 至 365。生产批准和完成运营工单前按服务器日历检查该 SKU 最新日报。该值须按实际报表周期核定 |
| SAIL_READ_ONLY | 初次验证可设 1。此时不能新增成员或导入数据，登录、会话与内部追踪仍会写库。验证写流程需改为 0 并重启 |
| SAIL_OLLAMA | 明确设置为空字符串可关闭模型请求。未设置时沿用本机默认地址 |
| SAIL_MODEL_PROVIDER / SAIL_EMBED_PROVIDER | 取 ollama、dsapi 或 off。文本与向量可分别选择，未设置时为 ollama |
| SAIL_DSAPI_BASE_URL / SAIL_DSAPI_API_KEY / SAIL_DSAPI_MODEL | OpenAI 兼容 dsapi 地址、密钥与文本模型。密钥通过部署系统注入，远程地址必须使用 HTTPS |
| SAIL_DSAPI_EMBED_MODEL / SAIL_MODEL_TIMEOUT | dsapi 向量模型名与请求超时。pgvector 表要求 1024 维，超时范围 5 至 600 秒 |
| SAIL_SELECTION_REVIEW、SAIL_LANGFUSE | 试点先设 0。外发数据范围经审核后再启用，旧变量 SAIL_SELECTION_QWEN 继续兼容 |

dsapi 的地址、密钥、模型、超时与生产 HTTPS 要求会在启动时校验，缺失或非法配置会拒绝运行。请求不跟随重定向。启用外部模型会把任务问题、规则建议、业务指标、部分 SKU 或历史反馈及知识片段发送到供应商，具体范围与降级行为见[模型提供方配置](model-providers.md)。

在项目根目录执行一次离线初始化。示例中的用户名可替换。使用交互终端输入密码，不传入命令行。重复初始化不会改写已有密码。已有账号且没有可用管理员时需按恢复流程处理。

```sh
python -m backend.provision ops_admin
python -m uvicorn backend.production:create_app --factory --host 127.0.0.1 --port 8765 --workers 1 --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-access-log
```

本例的 TLS 代理与应用位于同一台受控主机。代理须保留外部 Host，覆盖转发头并发送正确的 HTTPS 协议和客户地址。其他拓扑只信任实际代理地址，见 [FastAPI 反向代理说明](https://fastapi.tiangolo.com/advanced/behind-a-proxy/)。限制请求体、并发量和登录频率，禁止直接对公网开放后端端口。写请求必须携带与 SAIL_ORIGIN 一致的 Origin。登录 Cookie 仅通过 HTTPS 发送，生产环境关闭在线首管注册和接口文档。

## 上线前逐项验收

| 验收项 | 合格结果 |
| --- | --- |
| 入口 | 经 HTTPS 访问 /livez 和 /readyz 均为 200。匿名访问 /api/state 和 /api/health 返回 401。未配置生产环境、没有管理员、误连本地库或重复启动时拒绝运行 |
| 数据 | 首次登录四个站点均无模拟商品、自动分析与内置文档。导入日报需先预览，再用同一账号确认。文件、数据版本或进程变化后需重新预览。历史数据可回补，过期日报不可批准或登记执行 |
| 人员 | 为其他主管和操作员创建独立账号并限定站点。管理员默认可访问所有站点。提报人不能审核本人建议，审批人不能担任工单执行人，执行人不能评价自己的结果。按账号名指派。缺原提报人的旧单应驳回重算，缺审批或执行身份的历史工单须按原始凭据核实并离线补录 |
| 模型 | /api/state 显示文本与向量提供方、模型名和配置状态，响应不含密钥或服务地址。dsapi 不可用、超时或响应非法时保留规则结果。启用前在目标网络验证证书、数据分类与供应商条款 |
| 选品 | 只能从主动导入的调研批次生成内部待办。内置样本下载和原始样本上传已禁用。改写的样本和第三方数据真实性仍需另行核对。批量送审通过后须先登记试销，再由其他主管复盘。手工立项沿用可直接复盘的流程 |
| 恢复 | 并发提交相同选品任务返回 409 与 Retry-After。导出失败可重试，硬中断后最多等 600 秒，再手动提交相同任务。重新计算规则，候选和依据摘要一致才复用已保存的成功模型复核。旧令牌不能重复提交。没有自动后台重跑 |
| 运行 | 生产实例失去 PostgreSQL 锁后 /readyz 返回 503，旧实例拒绝新写事务。摘除旧进程并重启。为探针失败、HTTP 5xx、磁盘和备份失败配置告警。按 X-Request-ID 关联故障。未内置自动故障切换 |

升级前停止新写入，等待在途任务结束，执行[备份与隔离还原](backup.md)。先在还原副本上验证新版本、权限和最新业务记录。回退时使用匹配的旧发布目录和独立恢复库，核对备份之后的变更再切换。禁止把新旧版本同时接入同一工作区。

## 本机复验

需要已配置的 WSL Ubuntu PostgreSQL 18 工具、pgvector、Chrome 和 web 目录的 npm 依赖。全量命令另使用项目本地测试库 farsail_check 与 Redis 测试库 1。仅在已有本地测试服务时启用 SAIL_TEST_LOCAL_STACK。临时配置由演练脚本管理，不要转发。

```powershell
wsl.exe -d Ubuntu -- python3 tests/pg_drill_cluster.py start
if ($LASTEXITCODE) { throw "临时集群未启动" }
try {
    $env:SAIL_TEST_LOCAL_STACK = '1'
    $env:SAIL_TEST_BACKUP = '1'
    .venv\Scripts\python.exe -m pytest -q --tb=short
    if ($LASTEXITCODE) { throw "回归失败" }
    .venv\Scripts\python.exe tests/production_smoke.py
    if ($LASTEXITCODE) { throw "生产演练失败" }
} finally {
    Remove-Item Env:SAIL_TEST_LOCAL_STACK, Env:SAIL_TEST_BACKUP -ErrorAction SilentlyContinue
    wsl.exe -d Ubuntu -- python3 tests/pg_drill_cluster.py stop
}
```

生产演练在隔离目录构建前端，启动带临时证书的 Uvicorn，用 Chrome 登录，并通过真实 HTTP 请求核对工单、送审快照、重启及锁连接中断。演练使用合成数据。模型复核恢复测试与 dsapi 契约测试使用模拟端点，真实供应商连通性、模型效果和证书链需在目标环境验收。另用 `python tests/ui.py` 验证本地模式和只读界面。外部平台对账、真实历史回测、企业身份、并发容量、异地恢复和监控值班仍须在目标环境验收。
