# 模型提供方配置

远帆默认调用本机 Ollama，也可以切换到 OpenAI 兼容的 `dsapi` 服务。提供方由服务端环境变量决定，API Key 不进入浏览器、数据库、日志或发布包。模型负责建议、结构化规划与风险复核，规则计算、审批和数据库写入仍由确定性代码处理。

## 文本模型

| 环境变量 | 含义 |
| --- | --- |
| `SAIL_MODEL_PROVIDER` | `ollama`、`dsapi` 或 `off`，默认 `ollama` |
| `SAIL_DSAPI_BASE_URL` | 接口根地址，例如 `https://your-provider.example/v1`，也可填写完整 `/chat/completions` 或 `/embeddings` 地址 |
| `SAIL_DSAPI_API_KEY` | 部署系统注入的密钥，不要写入仓库或网页 |
| `SAIL_DSAPI_MODEL` | 文本模型名，默认 `deepseek-chat` |
| `SAIL_MODEL_TIMEOUT` | 通用文本读取超时秒数，范围 5 至 600，默认 240 |

`SAIL_DSAPI_BASE_URL`、`SAIL_DSAPI_API_KEY` 和 `SAIL_DSAPI_MODEL` 也兼容不带 `SAIL_` 前缀的 `DSAPI_*` 名称。项目优先读取带前缀的名称。

在 PowerShell 中启动本机工作区前，先注入密钥，替换示例域名和模型名。

```powershell
$env:SAIL_MODEL_PROVIDER = "dsapi"
$env:SAIL_DSAPI_BASE_URL = "https://your-provider.example/v1"
# 预先通过密钥管理工具注入 SAIL_DSAPI_API_KEY
$env:SAIL_DSAPI_MODEL = "deepseek-chat"

# 文本改用 dsapi，向量继续使用本机 Ollama
$env:SAIL_EMBED_PROVIDER = "ollama"

# 允许一句话选品任务调用当前文本模型复核
$env:SAIL_SELECTION_REVIEW = "1"

.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

配置状态只表示参数齐全，实际调用结果请查看任务追踪。一句话选品请求的读取超时固定为 240 秒，向量请求为 45 秒。

网页中的「启用模型规划」「模型复核」开关只表示本次请求是否允许调用模型。服务端未配置可用模型时，页面会显示未就绪，后端继续使用规则结果。

## 向量模型

| 环境变量 | 含义 |
| --- | --- |
| `SAIL_EMBED_PROVIDER` | `ollama`、`dsapi` 或 `off`，默认 `ollama` |
| `SAIL_DSAPI_EMBED_MODEL` | dsapi 向量模型名，兼容 `SAIL_EMBED` |
| `SAIL_EMBED` | Ollama 向量模型名，默认 `qwen3-embedding:0.6b` |

当 `SAIL_EMBED_PROVIDER=dsapi` 时，项目调用 `{base}/embeddings`。PostgreSQL 的 pgvector 表固定为 1024 维，使用 dsapi 向量前需要确认所选模型输出 1024 维，否则该次检索降级为 BM25。SQLite 模式不强制 1024 维。

若 dsapi 服务只提供文本接口，可保持 `SAIL_EMBED_PROVIDER=ollama`，或设为 `off` 后使用 BM25 与特征精排。

## 选品复核

`SAIL_SELECTION_REVIEW=1` 控制一句话选品任务调用文本模型复核前十款候选，旧变量 `SAIL_SELECTION_QWEN=1` 继续兼容。新品选品页面的复选框按请求显式启用模型复核。模型只返回固定的四类风险枚举，无法修改评分、生成审批结果或写入业务事实。

## 数据范围与失败处理

启用外部模型后，相关请求会把任务问题、规则建议、业务指标、部分 SKU 或历史反馈，以及命中的知识片段发送到 `SAIL_DSAPI_BASE_URL`。上传前的数据分类和供应商协议需要由部署方审核。

生产模式要求 dsapi 使用 HTTPS，回环地址可使用 HTTP。启动时校验地址、密钥、模型名和超时，缺失或非法配置会拒绝启动。请求不跟随重定向。网络失败、超时、非 2xx、空响应、非法 JSON 或维度不符时会保留规则结果，并在追踪或任务记录中显示降级。

演示脚本固定关闭外部模型，或在 `demo_v32.py` 中仅允许 `127.0.0.1:11457` 的本机 Ollama，不会继承终端中的 dsapi 配置。
