# 本地启动与后台任务排查

更新日期：2026-10-01。本文按当前 `start.ps1`、`start.sh` 和 `docker-compose.yml` 的实际行为编写，不把脚本启动成功等同于所有功能就绪。

## 为什么 `start.ps1 -All -Video` 仍缺少资料解析组件

启动脚本显式指定 Compose 服务，`-All` 不是 `docker compose up` 的“启动所有服务”。当前实际启动范围如下：

| PowerShell 参数 | Docker 服务 | 宿主机进程 |
| --- | --- | --- |
| `-Infra` | `postgres`、`redis`、`minio` | 无 |
| `-Backend` | 不主动启动基础设施 | 数据库迁移检查 + FastAPI |
| `-Frontend` | 无 | Vite |
| 无参数 / `-All` | `postgres`、`redis`、`minio` | 数据库迁移检查 + FastAPI + Vite |
| `-Video` | 基础设施 + `render-worker`、`render-sandbox`，以及其迁移依赖 | 启用 queue/MinIO 的 FastAPI；不启动 Vite |
| `-All -Video` | 同 `-Video` | 启用 queue/MinIO 的 FastAPI + Vite |

上述参数均**没有显式启动 `task-worker`、`material-sandbox` 或独立 `maintenance`**。`start.sh` 的 `all` / `all-video` 同样未包含资料后台服务。API 是否运行保留清理循环由 `RUN_MAINTENANCE` 决定，不能因没有 maintenance 容器就认定完全没有清理。

脚本也只检查 FastAPI 是否已安装，不会因为锁定依赖改变就自动升级现有虚拟环境；升级代码时需单独同步锁定依赖、运行迁移并重建后台镜像。API 的热更新不能更新 Docker 中的 worker/沙箱代码。

`render-worker` 处理视频导出任务，不处理 `background_jobs` 中的资料解析/索引任务。API 只把解析请求持久化为 `queued`；没有 `task-worker` 就不会领取，有 worker 而没有资料沙箱则无法完成隔离解析。这是当前脚本覆盖范围落后于功能链路，不是用户漏传 `-All`。

## 两种运行方式，只选一种 API/前端托管方式

### A. 保留宿主机热更新 API/Vite，补齐资料后台服务

在项目根目录执行。先确认 Docker Desktop 已启动，`.env` 中数据库、MinIO 凭证已配置。

1. 当前已用 `start.ps1 -All -Video` 启动时，不必重复运行脚本；其新启动的 API 已使用 MinIO。若只是 `-All`，API 默认可能使用本地文件存储：先停掉原 API，在同一 PowerShell 设置以下变量，再启动后端。宿主机与容器必须使用同一数据库、MinIO bucket 和凭证。

```powershell
$env:ARTIFACT_STORE_BACKEND = "minio"
$env:MINIO_ENDPOINT = "localhost:9000"
$env:MATERIAL_PARSE_TIMEOUT_SECONDS = "600"
# 如需视频，沿用 -Video；8000 已有旧 API 时先在原窗口 Ctrl+C。
.\start.ps1 -Backend
```

应用同时接受 `.env` 的 `MINIO_USER` / `MINIO_PASSWORD` 和 `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY`。宿主机访问 `localhost:9000`；容器访问 `minio:9000`，不能互换。不要把凭据写入命令输出或提交到 Git。

2. 确认后端启动前的数据库升级成功，当前迁移 head 为 `0030_material_extraction`。启动缺少的两个服务：

```powershell
docker compose run --rm --no-deps material-volume-init
docker compose up -d --build --no-deps task-worker material-sandbox
docker compose ps task-worker material-sandbox
docker compose logs --tail 100 task-worker material-sandbox
```

`--no-deps` 在此是有意的：Compose 的 task-worker 依赖容器 `agent-api`，普通 `up task-worker` 会连带启动它，与宿主机 API 的 8000 端口冲突。绕过依赖检查后，需要自己确认 PostgreSQL、Redis、MinIO、迁移和宿主机 API 已就绪；不要在空环境直接复制此命令。

前置的 material-volume-init 仅设置共享卷根目录为 UID/GID 10001、权限 700，不解析文件、不联网、不接收凭据。它修复旧卷的 root 归属；完整 Compose 启动会自动等待它成功。混合模式的 `--no-deps` 会跳过依赖，必须先运行初始化。

3. 在 `.env` 中明确设置 `MATERIAL_PARSE_TIMEOUT_SECONDS=600`。当前 `.env.example` 仍写着 `120`，它会覆盖代码与 Compose 的 600 秒缺省值；修改后重复步骤 2 的 `up` 命令，让 worker 使用新配置。资料沙箱目前未转发此 Compose 变量，使用自身 600 秒缺省值；不要以为修改 worker 的等待时间就修改了沙箱截止时间。

4. 检查已有任务：队列任务会由 worker 领取，不需要重复上传。已经终态失败的任务通过页面“解析”重试；暂时断网或浏览器刷新不会取消后台任务。不要直接修改数据库任务状态。新解析器上线后 worker 会每分钟限速补充旧资料重建任务（最多 10 个待处理解析任务），不批量调用付费 Embedding。

本地 API 的 `RUN_MAINTENANCE=true` 时，不应再启动独立 maintenance 容器运行第二套相同清理循环。容器全栈应采用 API 关闭清理、独立 maintenance 单实例的方式；当前 Compose 的 API 缺省值和 `.env.example` 仍是 true，因此需显式设置 `.env` 的 `RUN_MAINTENANCE=false`，不能假定已经自动避免重复。

### B. 全部使用 Docker Compose

先在原终端停止宿主机 FastAPI/Vite，释放 8000 和 5173。不要运行 `docker compose down -v`，它会删除业务数据卷。

```powershell
# .env 中先配置真实数据库/MinIO 凭证、MATERIAL_PARSE_TIMEOUT_SECONDS=600、RUN_MAINTENANCE=false。
# 不需要视频：
docker compose up -d --build

# 需要视频时使用下面命令替代上一条：
$env:MANIM_EXECUTION_MODE = "queue"
docker compose --profile video up -d --build
Remove-Item Env:MANIM_EXECUTION_MODE
```

全栈 Compose 默认包含资料 worker、资料沙箱和单实例 maintenance；`migrate` 是一次性任务，正常结果是 `Exited (0)`，不是常驻 `Up`。迁移失败时先看 migrate 日志，不跳过迁移强行启动 API。Compose 的 API 健康状态也不能证明后台 worker 和沙箱健康。

## 排队与失败怎么定位

```powershell
docker compose ps -a
docker compose logs --tail 100 migrate
docker compose logs --tail 100 task-worker material-sandbox
docker compose --profile video logs --tail 100 render-worker render-sandbox
```

| 页面/日志现象 | 核查重点 |
| --- | --- |
| 长期“等待后台解析服务领取任务” / `queued` | task-worker 是否运行，是否连接同一个数据库；不能只看 API 或视频服务 |
| `PermissionError`，日志在共享目录 `mkdtemp` 失败 | 先运行 material-volume-init 修正旧卷归属，再重试解析；不要删除数据卷或使用 root 解析 |
| `running` 长时间无结果 | material-sandbox、共享 `material_parse_data` 卷、依赖/OCR 语言包、资源和截止时间 |
| `material_dependency_missing` | 重建最新版镜像，检查 Poppler、Tesseract `chi_sim`/`eng`、NLTK 启动检查 |
| `material_ocr_no_text` | 文件/扫描质量或全篇无文字；不要将其显示为解析成功 |
| `material_parse_timeout` | 文件解析耗时、worker 等待时间和沙箱截止时间；终态失败后可重试 |
| worker 找不到素材 / MinIO 拒绝访问 | API 与 worker 的存储后端、bucket、凭证、endpoint 是否匹配；旧本地素材不能直接由容器读取 |
| 端口 8000/5173 被占用 | 是否混用了宿主机与容器 API/前端；不要盲目再启动一套 |

旧本地存储素材迁入对象存储应按 [部署指南](../DEPLOY.md) 的 `scripts.migrate_legacy_data` 流程先预检，再显式应用；只改环境变量不会自动搬运文件。故障诊断只需服务名、任务状态和错误分类，不应粘贴完整 `.env` 或凭据。

## 当前课件与解析体验

- 文件归账号所有，可跨项目复用；项目页默认只显示当前选入或刚上传的课件，历史文件要通过“从已有课件选择”展开。展示文件不代表模型已获使用授权。
- 进度条是“上传/排队 → 解析中 → 完成”的阶段进度，不是页级百分比；刷新后会继续查询，短暂查询断网不将任务误标为失败。
- 文档解析和资料库索引是不同任务。PDF/PPTX/DOCX/Markdown/TXT 用本地 Unstructured，中英 OCR 按需执行；代码文件只做文本预览。
- 完整解析产物存对象存储，预览最多 10 万字符；显式索引复用完整产物，索引成功后才可选入资料库检索。
- 解析资源与真实课件实测见 [解析验收记录](unstructured-material-parser.md)。这些验收不等同于所有来源的检索质量或生产发布验收。
