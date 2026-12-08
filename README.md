# EduFlow-Agent

> **面向计算机科学教育的 AI 教学推演系统**
>
> 输入 CS 知识点或上传课程资料，Agent 按教学目标检索证据、补齐缺项，生成可交互的逐帧推演与模块化教学成果。支持教师编辑、来源追溯和视频导出。

<p align="center">
  <img src="docs/宣传页.png" alt="EduFlow 宣传页" width="800" />
</p>

[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/)
[![Node.js](https://img.shields.io/badge/node-20+-green.svg)](https://nodejs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-teal.svg)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18-61dafb.svg)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-6.0-blue.svg)](https://www.typescriptlang.org/)
[![LangGraph](https://img.shields.io/badge/LangGraph-0.2+-orange.svg)](https://langchain-ai.github.io/langgraph/)
[![Version](https://img.shields.io/badge/version-2.0.0-informational.svg)]()

---

## 当前状态

> **v2.0 — Agentic RAG 与证据驱动教学生成**
>
> 当前版本围绕 Agentic RAG 完善目标规划、检索路由、缺口补证与引用核验，并支持模块级检查及草稿交付。正式在线质量评测、真实 Tool Calling、人工校准和发布安全复核仍需按各自验收流程完成。此前的工程验收见[历史验收回执](docs/release-acceptance-2026-11-14.md)。
**当前分支相对 `main` 的主要增量：Agentic RAG 与证据驱动生成。** Knowledge 统一接入证据检索会话，根据问题复杂度选择普通或增强检索，针对未回答的教学要点与前提进行有限补证；来源事实、程序构造示例和待核对草稿分别记录。资料解析、模块级检查和草稿交付也随之完善，详见下方 [Agentic RAG](#agentic-rag) 与 [配置与使用](#agentic-rag-配置与使用)。

---

## 项目简介

EduFlow-Agent 是一个面向计算机科学教育的有状态 Agent 系统。用户输入知识点（如“Dijkstra 最短路径算法”）或上传课程资料，系统通过统一 LangGraph 完成教学规划、按需审批、证据检索与成果生成。Knowledge 节点中的 Agentic RAG 将教学目标拆成必答项和适用前提，检索、审查并补充相应证据；Modules 节点按成果类型生成和校验内容，以 DSL（中间表示）驱动 Web 交互推演，并按需制作 Manim 教学视频。

## 核心特点

- **统一 Agent 工作流**：Planner → Approval（按需）→ Knowledge → Modules。每个模块在交付前完成检查及按需修订。
- **Agentic RAG**：按目标组织查询，结合关键词/向量召回、本地重排和父级上下文恢复；根据证据缺口补检索与修订，保留已接受事实。
- **证据驱动交付**：资料事实绑定来源、版本和原文范围，单独记录构造示例的程序执行状态；缺证时保留可预览草稿及待核对项。
- **Human-in-the-Loop 审批**：Planner 输出后中断等待教师确认/拒绝教学计划，支持从中断点恢复生成
- **持久化 SSE 事件流**：生成进度先写入事件账本，支持断线重放、活动流发现与后台生产者和 HTTP 消费者解耦
- **DSL 驱动的双路径渲染**：同一份中间表示（DSL）驱动 Web 交互推演 + Manim 视频导出
- **逐帧交互式推演**：支持暂停、回退、调速，以及参数影响预览与受控重算
- **教师工作台**：逐帧编辑、锁定、局部重生成、版本管理、反馈收集
- **质量保障闭环**：各模块执行结构和业务检查。推演检查帧间状态与算法规则，文本成果审查教学内容，代码成果在隔离环境冒烟。
- **资料解析**：PDF / PPTX / DOCX / Markdown / TXT 使用本地 Unstructured，PDF 支持按需中英文 OCR；代码文件纯文本预览，复杂表格与图片语义不在首版范围内
- **结构化资料与知识来源管理**：解析和语义索引分别调度，保留页/章节定位、结构化分块与提取版本；支持教师资料库及经审核的外部知识来源。
- **模块化产出**：教学计划生成后按需勾选成果模块（思维导图 / 知识卡片 / 交互推演 / 对比分析 / 教学视频等），逐帧推演脚本作为基础成果自动生成

## Agentic RAG

检索与补证发生在 Knowledge 节点内，和教学规划、模块生成共享同一工作流状态：

```mermaid
flowchart TD
    P[Planner：教学目标、必答项与前提] --> A[Approval：按需审批]
    A --> K[Knowledge：统一证据会话]
    K --> R[普通检索 / 按目标增强检索]
    R --> F[事实提取、引用绑定与审查]
    F --> G{是否仍有必答项缺证？}
    G -->|有，且预算允许| B[定向补检索 / 授权联网补证]
    B --> F
    G -->|无，或达到重试与预算上限| M[Modules：生成、检查与有限修订]
    M --> W[教学成果 / 待核对草稿]
    W --> V[按需提交视频渲染任务]
```

| 环节 | 当前实现 |
|------|----------|
| 目标规划 | 将问题拆为教学目标、必答组件和前提，区分资料事实与模拟/示例目标，按组件追踪覆盖缺口。 |
| 检索路由 | 简单单组件问题可走普通检索；多目标、多组件等任务走增强检索。普通路径发现缺口时可升级，策略和升级预算由服务端控制。 |
| 增强检索 | 按目标组织多查询，融合关键词与语义候选，使用本地 `BAAI/bge-reranker-v2-m3` 重排，再恢复相关父级上下文；排名与扩展上下文分别记录。 |
| 工具调用 | 通过受控 `retrieve_evidence` 获取证据，按权限提供资料和项目上下文工具；必要检索有服务端兜底，账号、项目、资料范围及预算由服务端注入。 |
| 缺口补证 | 最多两轮定向补检索、一次增量事实修订，实际次数受升级状态和资源预算约束。可复用相同计划下当前项目已有的网页快照与事实，修订后重新审查。 |
| 引用与执行 | 事实引用保留来源、版本和连续原文范围；构造图及数值计算由确定性算法模拟器校验，并标注为教学构造示例。 |
| 交付与诊断 | 记录缺失组件、拒绝原因和检索轨迹。部分成果可独立保留；推演草稿可预览或经显式草稿入口导出，正式导出仍需通过相应检查。 |

检索相关性、组件覆盖和模型审查分别记录。重排分数不等于事实支持概率，组件绑定也不构成独立语义认证。工程回归、开发集诊断与正式在线质量评测的结果分别归档，参见 [统一证据接入说明](docs/unified-evidence-rollout.md) 和 [评测文档](agent/evals/README.md)。

逐事实引用和完整交付检查主要用于推演脚本及视频链路；其他成果执行各自的结构、教学内容或代码检查。严格所选资料模式下，尚不支持逐事实核验的模块会明确提示其能力范围。

## 技术栈

| 层次 | 技术 | 说明 |
|------|------|------|
| **LLM** | DeepSeek（主）/阿里百炼（Qwen） | 生产通过服务端 KMS BYOK 调用固定官方端点；工作流默认模型为 `deepseek-v4-flash`，用户连接配置优先 |
| **Embedding** | 阿里百炼 `text-embedding-v4`（1024维） | 生产 BYOK 语义检索；未配置时明确降级为关键词检索 |
| **检索与重排** | PostgreSQL/pgvector + 本地 BGE Reranker | 按目标召回、融合重排、父级上下文恢复与缺口补证 |
| **联网补证（可选）** | Tavily Search / Extract | 对缺失组件生成查询、抽取正文并保存项目私有快照；受项目权限和额度约束 |
| **Agent 编排** | LangGraph | Planner、Approval、Knowledge、Modules；PostgreSQL 检查点支持审批恢复 |
| **后端** | Python 3.12+ / FastAPI | 异步 REST API + SSE 流式推送 + Alembic 数据库迁移 |
| **前端** | React 18 + TypeScript + Vite 8 | Tailwind CSS 4 + Base UI + 纸张质感主题系统 |
| **数据库** | PostgreSQL 16 + pgvector + Redis 7 | 向量检索 + 任务队列 + 缓存 |
| **存储** | ArtifactStore（MinIO / 本地） | Compose 将导出产物和上传素材写入 MinIO；本地后端用于开发与测试 |
| **视频导出** | Manim CE + FFmpeg | 确定性 DSL 编译（默认） + 可选 LLM 视觉编排 + Validator 质量检测 |

## 快速开始

### 前置条件

- Docker Desktop 24+
- Node.js 22.22.2 / npm 10+（前端开发，和 CI、镜像一致）
- Python 3.12+（后端开发，Docker 模式不需要）
- FFmpeg（视频导出依赖，Docker 模式不需要）
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Linux: `apt install ffmpeg`

### 方式一：混合开发模式（推荐）

此模式在 Docker 中运行 PostgreSQL、Redis 和 MinIO，在宿主机上以热更新方式运行
FastAPI 与 Vite。启动脚本会等待 PostgreSQL 就绪，并在启动后端前自动检查/升级数据库迁移。

启动后端时脚本会完成迁移、初始化资料卷权限并启动资料 worker/沙箱；API 与 worker 共用 MinIO。`-Video` 另启视频服务。旧进程手动补齐及故障排查见 [本地启动与后台任务排查](docs/local-startup.md)。

**Windows PowerShell：**

```powershell
# 首次使用：配置环境变量并创建 Python 3.12 虚拟环境
Copy-Item .env.example .env
py -3.12 -m venv agent/.venv
# 编辑 .env：替换数据库/MinIO 凭证；模型连接在前端“模型接入”中配置

# 启动基础设施、后端和前端（不传参等价于 -All）
.\start.ps1
```

**Linux / macOS / Git Bash：**

```bash
# 首次使用：配置环境变量并创建 Python 3.12 虚拟环境
cp .env.example .env
python3.12 -m venv agent/.venv
# 编辑 .env，替换数据库/MinIO 凭证；公开部署使用 KMS BYOK

chmod +x start.sh
./start.sh
```

也可按模块启动。`Backend` 模式要求 PostgreSQL/Redis 已运行，`Frontend` 模式要求后端已运行：

```powershell
# Windows PowerShell
.\start.ps1 -Infra
.\start.ps1 -Backend
.\start.ps1 -Frontend
.\start.ps1 -Video       # 基础设施 + 视频 Worker/沙箱 + queue 模式后端
.\start.ps1 -All -Video  # API/Vite + 基础设施 + 资料后台服务 + 视频服务
.\start.ps1 -All
```

```bash
# Linux / macOS / Git Bash
./start.sh infra
./start.sh backend
./start.sh frontend
./start.sh video
./start.sh all-video
./start.sh all
```

常规 `-All` / `all` 保持视频执行关闭，避免开发 API 意外执行生成代码；需要联调视频时，
使用 `-Video` / `video`。脚本会启动 `render-worker` 与无网络 `render-sandbox`，并仅对
新启动的本地 API 设置 `MANIM_EXECUTION_MODE=queue`。所有后端模式均使用 MinIO 与资料后台共享文件。若 8000 端口
已有旧后端，请先在原后端终端按 `Ctrl+C`，再运行视频模式。

混合模式下已有旧宿主机 API 时，确认迁移与 MinIO 配置一致后，
先运行 `docker compose run --rm --no-deps material-volume-init` 初始化共享卷权限，再运行
`docker compose up -d --build --no-deps task-worker material-sandbox` 补齐解析链路。
`--no-deps` 避免带起另一个容器 API 占用 8000；前置条件与超时配置详见上述排查文档。

### 方式二：Docker Compose（完整应用容器化）

```powershell
Copy-Item .env.example .env
# 编辑 .env：必须替换 DB_PASSWORD、MINIO_USER 和 MINIO_PASSWORD；模型 Key 由用户在前端绑定
# 全容器模式设置 RUN_MAINTENANCE=false（使用独立 maintenance），MATERIAL_PARSE_TIMEOUT_SECONDS=600
docker compose up -d --build
```

Linux / macOS 将第一行换为：

```bash
cp .env.example .env
```

启动后访问 `http://localhost:5173`。Web 通过同源 `/api` 反向代理后端。

教学成果通过各自的生成、校验与有限修订流程后交付。交互推演和代码沙箱依赖
`module-smoke`。Compose 已配置与 API 共享的检查目录。单独启动 API 时，需通过
`MODULE_SMOKE_DIR` 接入同一个隔离检查目录。这两类成果在检查服务不可用时会提示重试，
已有成果仍可使用。升级前先让旧生成任务结束。仍指向已移除节点的运行需要重新启动生成。

默认创建 12 个容器（包含一次性迁移和卷初始化）；`video` profile 增加 2 个视频服务，`observability` profile
增加 Prometheus 和 Grafana：

| 服务 | 端口 | 说明 |
|------|------|------|
| `web` | 5173 | Nginx 托管的前端生产构建与 API 反向代理 |
| `migrate` | 无 | 一次性 Alembic 发布 Job |
| `agent-api` | 8000 | FastAPI 后端 API（等待迁移 Job 成功后启动） |
| `postgres` | 5432 | PostgreSQL 16 + pgvector |
| `redis` | 6379 | Redis 7 缓存 + 导出状态追踪 |
| `minio` | 9000/9001 | S3 兼容对象存储（持久化导出产物与上传素材） |
| `task-worker` | 无 | 持久化反馈、材料解析/索引、旧资料重建与可选外部来源同步任务 |
| `maintenance` | 无 | 单实例素材保留、账户删除冷静期与运行时状态清理 |
| `material-sandbox` | 无 | 无网络、无服务凭据的本地 Unstructured 文档解析及中英 OCR 沙箱 |
| `module-smoke` | 无 | 无网络、无业务凭据的交互推演挂载和代码编译检查 |
| `render-worker` | 无 | 有凭据的任务领取与 Manim 脚本准备器（`video` profile） |
| `render-sandbox` | 无 | 无网络、无服务凭据的 Manim 执行器（`video` profile） |

安全默认值：容器环境的 `MANIM_EXECUTION_MODE` 默认为 `disabled`，因此不会在
API 进程执行模型生成的 Python。需要视频导出时，显式设置 API 为排队模式并启用
独立 Worker：

```powershell
# Windows PowerShell
$env:MANIM_EXECUTION_MODE = "queue"
docker compose --profile video up -d --build
Remove-Item Env:MANIM_EXECUTION_MODE
```

```bash
# Linux / macOS / Git Bash
MANIM_EXECUTION_MODE=queue docker compose --profile video up -d --build
```

也可将 `MANIM_EXECUTION_MODE=queue` 写入 `.env`，再直接启动 profile。可观测与组合模式：

```powershell
docker compose --profile observability up -d
docker compose --profile video --profile observability up -d --build
```

准备器使用数据库 lease 保证任务可恢复，并把已校验脚本的 SHA-256 随请求写入共享任务目录；
`network_mode: none` 的无凭证沙箱在执行前复核摘要，拒绝审批后篡改。两个容器均使用非 root 用户、只读根文件系统、
能力移除及 CPU/内存/PID 限制。Worker 对失败 attempt 执行带 jitter 的指数退避；
沙箱运行期间还会检查每任务目录的总字节和文件数，超限或超时都会回收整个渲染进程组。
当前仍是常驻沙箱而非每任务临时容器，更完整的恶意样本与压力验证仍属后续加固项。
公开账户的视频导出默认关闭；生产环境即使显式打开，也必须先完成每任务隔离并设置
`VIDEO_PUBLIC_ISOLATION_APPROVED=true`，否则普通用户请求会被拒绝。

视频脚本默认使用 `MANIM_SCRIPT_MODE=deterministic`，直接把已校验的逐帧 DSL 编译为
Manim，不增加模型调用。需要实验更自由的视觉编排时可设为 `llm`；LLM 调用或脚本渲染
失败会在同一任务内自动降级到确定性编译，不再通过整任务重试重复消耗模型 Token。

Compose 不再为数据库和 MinIO 提供隐式默认口令，启动前必须在 `.env` 设置
`DB_PASSWORD`、`MINIO_USER`、`MINIO_PASSWORD`。数据库、Redis、API 与 MinIO 端口
默认只绑定回环地址，仅 Web 入口对外监听；后端镜像采用构建/运行双阶段并移除编译工具链。

验证（PowerShell 可将 `curl` 替换为 `Invoke-RestMethod -Uri`）：

```bash
curl http://localhost:8000/api/health
# 健康检查应返回 status=ok
curl http://localhost:8000/api/ready
# → PostgreSQL、Redis、ArtifactStore 均可用时返回 {"status":"ready",...}
```

日常停止使用 `docker compose down`，数据卷会被保留。`docker compose down -v`
会删除 PostgreSQL、Redis 和 MinIO 数据，仅在明确需要重置本地环境时使用。

专用测试环境可运行
`python agent/scripts/compose_fault_smoke.py --services redis postgres minio`
做真实依赖停服/恢复验收；仓库也提供手动 `Compose Fault Injection` CI 工作流。
该脚本不触发付费模型调用，真实模型 Tool Calling 仍通过显式授权的 EduFlowBench
online runner 验证。

### 方式三：手动启动（分终端调试）

以下命令均从仓库根目录开始执行。本地后端默认使用文件型
`ArtifactStore`，因此常规开发只需启动 PostgreSQL 和 Redis：

```powershell
# Windows PowerShell：环境变量与基础设施
Copy-Item .env.example .env
docker compose up -d postgres redis

# 终端 1：后端
cd agent
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.lock.txt
python -m scripts.adopt_legacy_database
python -m scripts.adopt_legacy_database --apply
python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000

# 终端 2（从仓库根目录开始）：前端
cd web
npm ci
npm run dev
```

```bash
# Linux / macOS / Git Bash：环境变量与基础设施
cp .env.example .env
docker compose up -d postgres redis

# 终端 1：后端
cd agent
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock.txt
python -m scripts.adopt_legacy_database
python -m scripts.adopt_legacy_database --apply
python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000

# 终端 2（从仓库根目录开始）：前端
cd web
npm ci
npm run dev
```

`adopt_legacy_database` 第一次调用仅做诊断，`--apply` 会创建空库结构、升级已由
Alembic 管理的数据库，或在验证表结构兼容后安全接管旧版 `create_all` 数据库。

如需在宿主机后端中联调 MinIO，额外启动 `minio` 服务，并在 `.env` 中配置：

```dotenv
ARTIFACT_STORE_BACKEND=minio
MINIO_ENDPOINT=localhost:9000
MINIO_PUBLIC_ENDPOINT=localhost:9000
MINIO_ACCESS_KEY=<与 MINIO_USER 一致>
MINIO_SECRET_KEY=<与 MINIO_PASSWORD 一致>
```

```powershell
docker compose up -d postgres redis minio
```

打开浏览器访问：
- **前端**: http://localhost:5173
- **后端 API 文档**: http://localhost:8000/docs
- **MinIO 控制台**（启用 MinIO 时）: http://localhost:9001

### 知识库初始化（可选）

首次运行后，执行 embedding 播种脚本初始化 CS 术语向量库：
```bash
cd agent
python -m scripts.seed_embeddings
```

### Agentic RAG 配置与使用

1. 在“模型接入”中配置生成模型；需要语义检索时同时配置 Embedding 连接。上传资料后先完成解析，再启动语义索引；旧解析产物需先重建，不能直接作为新版索引输入。
2. 准备增强检索所需的本地重排模型。在已安装后端依赖的 `agent/` 环境中执行以下命令，显式下载固定版本并校验摘要；运行时离线加载：

   ```bash
   python -m scripts.prepare_reranker --download
   # 已准备好后，仅验证本地缓存
   python -m scripts.prepare_reranker
   ```

   默认模型目录为 `agent/.cache/models/bge-reranker-v2-m3`。容器运行检索时，需要将已准备的模型提供到容器内对应目录，或设置 `RERANKER_MODEL_DIR` 指向挂载位置；该缓存不会自动打包进镜像。设备由 `RERANKER_DEVICE=auto|cpu|cuda` 控制，GPU 不可用时使用 CPU。
3. 新建项目并选择资料范围。严格限定所选资料时，`knowledge_scope=selected_materials` 禁止联网扩展；处理项目资料和联网补证分别受项目权限控制。
4. 如需联网补证，在 `.env` 中配置以下选项，并在项目中明确允许联网（`allow_web_search=true`）：

   ```dotenv
   WEB_SEARCH_ENABLED=true
   TAVILY_API_KEY=替换为你的服务端密钥
   WEB_SEARCH_DAILY_CREDITS=30
   WEB_SEARCH_MONTHLY_CREDITS=300
   ```

   这里的额度是应用侧限制，示例值对应 `.env.example`；Tavily 自身的余额与服务限制仍独立生效。应用只将抽取正文作为候选证据，搜索摘要不作为事实引文。配置或代码更新后，重启相关服务；混合模式下更新 API 时，也应重建使用相同校验代码的 Worker/沙箱。
5. 审批教学计划并生成成果。若仍有缺证，展开“教学来源”查看未回答的问题，补充资料或允许联网后重新核验。视频模块就绪表示分镜已准备好，实际 MP4 需要单独提交渲染任务并等待完成。

## 可复现工程基线

- 后端常规本地回归使用 Python 3.12。真实 Manim 渲染与显式授权的在线评测按环境单独执行。
- 前端测试当前收集：**44 files / 316 tests**；TypeScript、测试、生产构建与 gzip Bundle Budget 均通过，`npm run verify` 已全绿。
- EduFlowBench：50 个核心案例、8 个 Prompt Injection 案例、10 个检索案例、16 个确定性 Tool 案例及 8 个真实模型 Tool 在线案例。
- EduFlowBench 核心 50 例在线基线已记录确定性通过率、独立 Judge、成本与延迟；Tool 选择率和至少 20% 人工校准仍待完成，不以 fixture 分数替代真实模型结论。

## 文档索引

[完整文档导航与历史记录](docs/README.md)

| 文档 | 说明 |
|------|------|
| [需求文档](docs/requirements/自主Agent教学推演系统_需求文档包_v1.md) | 用户故事、用例、功能边界 |
| [设计文档](docs/design/智能教学推演系统设计文档.md) | 完整技术方案（统一 LangGraph + DSL + 双路径渲染） |
| [核心功能模块全面改造方案](docs/design/核心功能模块全面改造方案.md) | 十大成果模块与统一成果工作台的改造蓝图 |
| [统一视觉改造方案](docs/design/统一视觉改造方案.md) | 全站视觉统一规范（宣传页 / 应用框架 / 成果组件） |
| [设计系统与前端规范](DESIGN.md) | 视觉/交互/实现指南（学术纸本 × 互动技术手稿） |
| [开发任务与接口规范](docs/开发任务与接口规范.md) | Phase 1-3 任务拆分 + API 契约 + DSL Schema 速查 |
| [术语表](docs/GLOSSARY.md) | 中英术语对照 |
| [贡献指南](CONTRIBUTING.md) | 分支策略与协作规范 |
| [部署指南](DEPLOY.md) | Docker Compose、本地启动与生产部署注意事项 |
| [生产部署契约](ops/production/README.md) | HTTPS、KMS、备份、恢复和生产门禁 |
| [工程化改造与 EduFlowBench 计划](docs/工程化改造与EduFlowBench实施计划.md) | 缺陷、优先级、验收标准与实施进度 |
| [当前与目标架构](docs/architecture.md) | 运行架构、目标演进图与 Agent 时序 |
| [故障案例矩阵](docs/failure-cases.md) | 已验证故障、防护和仍待运行的压力测试 |
| [故障注入基线](agent/evals/reports/fault-injection-v0.8.md) | 可复现故障场景、验证入口与外部环境待测项 |
| [RAG v2 实施状态](docs/rag-v2-rollout.md) | 三阶段当前进度、发布门槛与费用边界 |
| [统一证据接入说明](docs/unified-evidence-rollout.md) | 当前 Knowledge 唯一入口、检索策略与历史验收范围 |
| [Agentic RAG v3 执行记录](docs/agentic-rag-v3.md) | 目标组件、结构化解析、重排和缺口修订的实施历史 |
| [真实课件 RAG 验收](agent/evals/reports/rag_v2_real_material_acceptance_2026-10-01.md) | 39 页课件语义索引、三个在线用例和引用局限 |
| [EduFlowBench v1 在线质量基线](agent/evals/release_baselines/README.md) | 50 例正式评测、Smoke、成本/延迟、Judge 观察与证据边界 |
| [ADR 0004：受控 Tool Runtime](docs/adr/0004-bounded-tool-runtime.md) | 只读能力面、身份注入、预算与 MCP 边界取舍 |
| [ADR 0005：持久化执行与事件流](docs/adr/0005-durable-execution-and-streams.md) | Checkpoint、lease、迟到写拒绝与 SSE 重放设计 |
| [安全威胁模型](docs/security/threat-model.md) | 上传、Prompt/Tool、解析、代码执行与下载的边界及剩余风险 |

## 开发

### 运行测试

```bash
# 后端测试（agent/ 目录下；测试数量以 pytest 实际收集结果为准）
cd agent
python -m pytest tests/ -m "not render and not online_eval" -v
python -m pytest tests/test_manim_render_smoke.py -m render -v  # 需要 Manim + FFmpeg
python -m pytest tests/ --cov=.      # 带覆盖率报告

# 前端测试（web/ 目录下）
cd web
npm test                             # 运行 Vitest（测试数量以实际报告为准）
npm run typecheck                    # TypeScript 类型检查（tsc -b，真实门禁）
npm run verify                       # 完整验证（类型 + 测试 + 构建）
npm run build                        # 生产构建
```

Python 顶层依赖声明位于 `agent/requirements.txt` 和 `agent/requirements-ci.txt`，
部署与 CI 使用由 uv 按 Python 3.12 生成的 `requirements*.lock.txt`。依赖声明变更后运行：

```bash
cd agent
uv pip compile requirements-ci.txt --python-version 3.12 --universal -o requirements-ci.lock.txt
uv pip compile requirements.txt --python-version 3.12 --universal -o requirements.lock.txt
```

### 环境变量

核心环境变量（详见 `.env.example`）：

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `BYOK_REQUIRED` | 固定为 `true`；模型调用只使用用户自己的接入配置 | `true` |
| `CREDENTIAL_KMS_BACKEND` | 生产为 `http`，通过内网 HTTPS KMS Bridge 调用云 KMS | `local`（仅开发） |
| `CREDENTIAL_KMS_WRAP_URL` / `CREDENTIAL_KMS_UNWRAP_URL` | 生产 KMS Bridge 固定地址 | - |
| `CREDENTIAL_KEK_B64` | 仅本地开发的 32 字节 base64 KEK | - |
| `METRICS_ACCESS_TOKEN` | 生产/预发布内部 Prometheus 抓取令牌；公网请求返回 404 | - |
| `RUN_MAINTENANCE` | 是否在 API 进程运行素材保留与注销处理；全栈 Compose 或多副本 API 设为 `false`，只运行一个独立 `maintenance` 服务 | `true` |
| `LLM_API_KEY` / `EMBEDDING_API_KEY` | 已停用；密钥必须由用户在“模型接入”中配置 | - |
| `DATABASE_URL` | 数据库连接字符串 | 手动开发有本地回退值；Compose 由必填 `DB_PASSWORD` 构造 |
| `REDIS_URL` | Redis 连接字符串 | `redis://localhost:6379` |
| `FFMPEG_PATH` | FFmpeg 安装目录（留空自动查找） | (空) |
| `AGENT_LOG_LEVEL` | Agent 日志级别 | `INFO` |
| `RERANKER_MODEL_DIR` / `RERANKER_DEVICE` | 本地固定版本重排模型目录与设备选择 | `agent/.cache/models/bge-reranker-v2-m3` / `auto` |
| `RETRIEVAL_QUERY_COUNT` / `RETRIEVAL_CONTEXT_MAX_CHARS` | 普通检索查询数量与基础上下文字符预算 | `3` / `6000` |
| `WEB_SEARCH_ENABLED` / `TAVILY_API_KEY` | 服务端联网补证开关与密钥；仍需项目授权 | `false` / 空 |
| `WEB_SEARCH_DAILY_CREDITS` / `WEB_SEARCH_MONTHLY_CREDITS` | 应用侧账号联网日/月额度 | `30` / `300` |

### 数据库迁移

业务表由 Alembic 管理（基线迁移 `agent/alembic/versions/0001_baseline.py` 初始创建 8 张 ORM 表；当前模型已扩展至 28 张 ORM 表 + knowledge_base），
Docker Compose 由一次性 `migrate` 服务执行 `alembic upgrade head`，成功后才启动 API；
托管部署应使用同样的独立发布 Job，禁止每个 API 副本自行迁移。手动部署需先执行一次：

```bash
cd agent
# 开发环境推荐入口：识别空库、正常 Alembic 库，以及旧版 create_all 遗留库
# 默认只读检查；确认输出后加 --apply 执行安全接管/升级
python -m scripts.adopt_legacy_database
python -m scripts.adopt_legacy_database --apply

# 已由 Alembic 管理的部署也可直接执行
alembic upgrade head

# 默认只读检查版本、活动快照和 Frames 投影一致性
python -m scripts.audit_artifact_consistency

# 生成新迁移脚本（修改 db/models.py 后）
alembic revision --autogenerate -m "description"
```

---

## License

[Apache 2.0](LICENSE)
