# 运营数据存储与迁移

启动器仅在 `data/stack.enabled` 存在且未显式设置 `SAIL_DB` 或 `SAIL_DATABASE_URL` 时选择本地 PostgreSQL。无标记的新工作区默认使用 SQLite。手动启动 Uvicorn 时需自行提供连接变量。发布包不包含数据库、访问凭据、启用标记或数据库二进制文件。

## 本机部署

本机使用 Windows、WSL 2 和名为 Ubuntu 的 Ubuntu 26.04 x86-64 发行版。启动器按 `backend/ubuntu-packages.json` 中的 SHA-256 校验发行版软件包，解压至 WSL 普通用户的 `~/.local/share/farsail-<项目路径摘要>/`。清单来自 Ubuntu resolute 的 main、universe amd64 索引，生成时已核验 InRelease 签名与索引摘要。数据库无需系统级安装，不创建系统服务。首次部署需要联网获取软件包，已缓存的软件包放在 `data/ubuntu`。该清单限定了本机验证过的版本，部署到其他环境前应核对版本与安全更新。

| 服务 | 本机地址 | 说明 |
| --- | --- | --- |
| PostgreSQL 18.3 | 127.0.0.1:55438 | 业务库 farsail，独立检查库 farsail_check，表位于 farsail 架构 |
| pgvector 0.8.1 | 同一 PostgreSQL 实例 | 1024 维余弦距离，HNSW 索引，文档删除时级联清除 |
| Redis 8.0.5 | 127.0.0.1:56380 | 业务缓存使用 DB 0，验证使用 DB 1，内存上限 64 MB，无磁盘持久化 |

PostgreSQL 的 Unix socket 使用本机用户认证，TCP 使用 SCRAM。启动器随机生成连接凭据并保存在被 Git 忽略的 `data/stack.json`。保管好这个文件及 WSL 用户目录，避免同步或对外分享。项目路径变更会改变数据目录定位。启用标记存在时，如运行目录或配置丢失，启动器会中止并提示恢复。启动记录在 `data/stack.log`，数据库日志位于对应 WSL 目录的 postgres.log、redis.log。

## 从旧工作区迁移

先停掉旧工作区的写入并完成在途任务，使用 SQLite 在线备份接口保存快照。以下命令在项目根目录执行。正式迁移和验证迁移分别仅限空目标库，不要重复迁移同一目标。

```powershell
.venv\Scripts\python.exe -m backend.local_stack
.venv\Scripts\python.exe -m backend.migrate_storage --check
$env:SAIL_TEST_LOCAL_STACK = "1"
.venv\Scripts\python.exe -m pytest tests/test_storage.py -q
.venv\Scripts\python.exe -m backend.migrate_storage --local --enable
.venv\Scripts\python.exe launch.py
```

默认读取 `data/operations.db`，可使用 `--source` 指定 SQLite 副本。迁移全程只读源库。先检查数据库完整性、外键和运行状态，再通过 PostgreSQL COPY 导入并校准主键序列。校验每张表的记录数、按行计算的 SHA-256 多重集校验和及各站点经营快照。登录会话不会迁移，成员需重新登录。目标已有表、未知源表、字段不一致、校验失败均会中止，业务数据导入在同一个事务中完成。仅正式迁移成功后写入启用标记。

切换后旧 SQLite 文件保留为迁移时点的副本，后续写入只进入 PostgreSQL。恢复时应先停止应用、保留当前数据库备份，优先用 PostgreSQL 自带的 pg_dump 和 pg_restore 在独立实例验证恢复。直接指定旧 SQLite 文件会遗漏切换以后的更新。

## 其他环境

提供安装了 vector 扩展的 PostgreSQL 实例及能创建应用架构的角色，设置 `SAIL_DATABASE_URL`，按需设置 `SAIL_REDIS_URL`。将连接信息交由部署环境的密钥管理工具注入。迁移已有工作区时运行 `python -m backend.migrate_storage --source <副本路径>`。全新工作区直接启动应用会初始化演示数据。

查询使用只读可重复读事务，写操作通过事务级咨询锁串行化。经营快照与预测缓存按数据库、站点、版本和请求参数隔离，默认保留 90 秒。导入或调整策略会递增版本。运行中 Redis 暂时失联时从数据库重新计算。审批状态、会话、权限都直接查数据库。该部署面向本机单进程使用，未提供数据库高可用和自动跨机容灾。
