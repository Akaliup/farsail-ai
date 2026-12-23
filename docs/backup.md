# 备份并还原远帆生产工作区

本流程只处理 PostgreSQL 的 `farsail` 架构。备份保留生产标识、账号、业务表、审计、函数和索引，不复制登录会话、数据库角色、访问授权、外部文件、模型及 Redis 缓存。还原后所有人需要重新登录。

## 创建备份

在安装了 Python 3.11 或更新版本及 PostgreSQL 客户端的受控主机上执行。将 `pg_dump`、`pg_restore`、`psql` 加到 PATH。演练使用 PostgreSQL 18。通过密钥管理器注入 `SAIL_DATABASE_URL`，指定主机、用户名和库名。非回环连接要求 `sslmode=verify-full`，支持设置 `sslrootcert`、`sslcert` 和 `sslkey`。不要把密码放入命令行、版本库和日志。

在项目根目录运行以下命令。将目录换为挂载的加密存储上的新目录，父目录须已存在。若目录已存在，命令会拒绝覆盖。

```sh
python -m backend.backup backup /secure/backups/farsail-20261222-1800
python -m backend.backup verify /secure/backups/farsail-20261222-1800
```

成功后目录内有 `workspace.dump` 和 `sha256`。将输出的摘要另存于受控记录中。失败或中断时请隔离未完成的目录，用另一个新目录重试。校验命令检查文件摘要和归档目录，不能证明备份来自可信来源。只还原已核对来源和独立摘要的文件。

## 在全新数据库中还原

1. 新建独立目标库。让管理员在该库的 `public` 架构中安装 `vector` 扩展。授予还原账号建架构和建表权限，保持应用停机。
2. 通过密钥管理器单独注入目标 `SAIL_RESTORE_URL`。确认主机、库名和账号，避免指向运行中的工作区。
3. 执行还原。命令遇到已有 `farsail` 架构会退出。工具在单个事务内还原，不执行清库操作。

```sh
python -m backend.backup restore /secure/backups/farsail-20261222-1800
```

4. 看到 `restore ok` 后，核对源库与还原库的时间范围、业务行数、抽样报表、审批状态和权限。命令已检查生产标识、有效管理员与空会话表。若事后校验失败，隔离该库，排查后改用全新库重试。
5. 重新配置数据库访问权限与独立缓存。先在隔离环境用还原库启动服务，验证 `/readyz`、登录、只读查询和最新审批记录。经业务确认后再安排切换，保留旧库以便回退。

备份含业务信息及账号密码哈希，须加密、限制读取并异地保管。按业务允许的数据损失和恢复时长设置备份频率、保留周期、告警及定期演练。本工具未提供自动调度、持续日志归档或时间点恢复。

## 在 Windows 复现隔离演练

需要项目已有的 WSL Ubuntu PostgreSQL 18 工具、pgvector 和 Windows Python 虚拟环境。请在项目根目录运行。每轮演练使用新集群，不能复用已写入测试数据的库。如同时执行 `tests/production_smoke.py`，请等所有演练结束后再停止集群。

```powershell
wsl.exe -d Ubuntu -- python3 tests/pg_drill_cluster.py start
if ($LASTEXITCODE -ne 0) { throw "无法创建隔离集群" }
try {
    $env:SAIL_TEST_BACKUP = '1'
    .venv\Scripts\python.exe -m pytest -qs tests/test_backup.py
    if ($LASTEXITCODE -ne 0) { throw "还原测试失败" }
} finally {
    Remove-Item Env:SAIL_TEST_BACKUP -ErrorAction SilentlyContinue
    wsl.exe -d Ubuntu -- python3 tests/pg_drill_cluster.py stop
}
```

脚本只在回环地址启动测试实例。临时连接配置位于已忽略的 `data/pg-drill-ephemeral.json`，请勿转发。演练用 `farsail_source` 建立远帆生产表并写入合成记录，在 `farsail_drill` 还原，核对各表内容、序列、旧会话隔离和覆盖保护。停止脚本会校验临时目录标识并清理该集群。
