# 远帆 AI · FarSail AI

跨境电商运营决策工作台。导入商品调研表或经营日报，查看选品排名、利润测算和补货建议，核对每条建议的依据，再交给团队成员审核。

[在线体验](https://akaliup.github.io/farsail-demo/) · [选品与数据口径](docs/selection.md) · [模型配置](docs/model-providers.md) · [部署与验收](docs/production.md)

在线体验使用合成样本，操作只在当前页面生效。完整工作区需在本地或自有服务器运行。

## 试跑一次选品

在「运营 Copilot」选择美国站，点击「填入一句话选品示例」，核对样本范围后发送。

> 帮我分析美国站最近30天的商品数据，找出销量增长超过30%、预计净利率超过20%、竞争较低的10款商品，分析供应链风险，生成选品报告并提交人工审核。

五个分析节点分别计算市场、趋势、竞争、利润和供货。打开候选明细可检查原始行、评分与三档利润情景。下载 Excel 快照后，可在「待我处理」中逐项核对。模型可标注风险，立项、执行和复盘由人操作。系统不向外部平台下单或修改商品。

## 快速启动

准备 Python 3.12、Node.js 22.12 或更新的受支持版本以及 npm。在仓库根目录打开 PowerShell。

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.venv\Scripts\python.exe demo_v32.py --rules-only
```

打开 [本机选品工作台](http://127.0.0.1:18769/#运营%20Copilot)。纯规则模式无需模型或 API Key。在 macOS 或 Linux 上可用 `python3.12` 创建环境，将命令中的 Python 路径改成 `.venv/bin/python`，使用 `npm` 执行前端命令。

演示库独立于常规工作区。首次启动本机工作区可免登录管理，请仅在可信设备上使用，避免对公网开放本机端口。

## 常规工作区

构建前端后运行 `python launch.py`，打开 [运营总览](http://127.0.0.1:8765/)。首次运行默认使用 SQLite。使用「自有数据」导入经授权的日报。演示脚本禁用外部模型，常规工作区可分别配置 Ollama、OpenAI 兼容的 dsapi 或关闭推理。启用外部服务前请核对数据发送范围。

| 目录 | 内容 |
| --- | --- |
| [backend](backend) | FastAPI 接口、LangGraph 编排、需求预测、检索与权限控制 |
| [web](web) | React、TypeScript 和 Vite 工作台 |
| [ai-workforce](ai-workforce) | 选品角色、工具权限、评分权重与审批流程 |
| [tests](tests) | 接口回归、任务恢复、备份演练及浏览器工作流 |

## 测试和部署

在已安装依赖的 Python 环境中执行 `python -m pytest -q`。默认测试使用临时数据库。PostgreSQL、Redis 和备份恢复测试需要显式启用，见[生产验收手册](docs/production.md)。

生产模式面向单组织、单进程部署，要求 HTTPS、独立 PostgreSQL 数据库与预置管理员。业务接入前需在目标环境验证容量、数据权限和灾备。

[存储与迁移](docs/storage.md) · [备份与还原](docs/backup.md) · [前端资源来源](docs/assets.md)
