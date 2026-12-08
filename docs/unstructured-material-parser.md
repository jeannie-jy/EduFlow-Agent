# 本地 Unstructured 资料解析

## 2026-10-06 v2 候选修复（尚未部署）

候选已有真实课件隔离向量检索与生成回归，但仍未通过引用质量门槛：原文块ID解决逐字抄写问题，不保证前提和事实完整；后续复杂度前提校验还需在线复测。候选脚本与解析收据导出用法及费用见 [候选回归报告](../agent/evals/reports/rag_v2_quote_id_candidate_2026-10-06.md)，禁止将候选产物直接覆盖业务索引。

工作区新解析版本为 `unstructured-v2`，现有服务仍运行 v1。已复现安装版 Unstructured 0.18.32 的 `_combine_list_elements` 在连续合并列表片段时覆盖先前片段，丢失代表元、Union 的 remove/add 操作及无向图条件。适配器仍调用 `partition_pdf`，但在串行、可恢复的窄范围上下文中跳过此合并，保留所有原始元素和页码；不以 pypdf 文本或 LLM 常识补写源内容。该适配依赖锁定的内部 API，启动时验证兼容性；升级依赖必须重新验收。

`validate_document` 可读 v1/v2，历史产物与引用继续可解析；新解析/后台任务用 v2 幂等键，资料库状态查询不再硬编码 v1。部署 v2 后会沿现有每批最多10份的机制触发旧资料重建，因此当前不部署、不改变业务索引。自动索引仍不请求付费 Embedding，明确开启模型处理时须绑定新解析摘要。新版本未完成逐句生成回归前，不应将本地解析保留检查宣称为95%验收。

本地验收：两份真实课件完整解析、中文扫描/混合 PDF 和长 PPTX/DOCX 合成验收通过；可丢弃 PostgreSQL 的长文档、重试、失败回退、跨账号隔离及删除零召回测试通过。扫描 OCR 仍有“队列”误识别为“队询”等错字。详见 [v2 解析质量报告](../agent/evals/reports/rag_v2_parser_retention_2026-10-06.md)。

## 链路

PDF、PPTX、DOCX、Markdown、TXT 上传后，`material_parse` 持久任务将文件交给无网络沙箱。沙箱以 `unstructured.partition.*` 解析，PDF 先用 `fast`，可见字符少于 40 的页再拆为单页用 `ocr_only`（`chi_sim`、`eng`）。结果为按页、幻灯片或章节定位的完整结构化 JSON，使用 SHA-256 校验后保存对象存储；`materials` 仅记录对象键、摘要和 `unstructured-v1`。数据库中的 `parsed_result` 仍是 10 万字符内的预览。

用户明确请求索引后，`material_index` 从该产物读取完整文本，按原有分片规则生成关键词索引，不自动调用 Embedding。旧资料缺少缓存时仍保留临时旧索引入口；自动重建完成后转为缓存读取。代码文件继续按 UTF-8 文本预览，不进入资料库。

## 发布和回退

混合开发脚本已补齐资料 worker/沙箱和卷权限初始化，但不能仅凭 API 或视频服务运行判断解析就绪。旧进程手动补齐与旧 `.env` 120 秒配置的注意事项见 [本地启动排查](local-startup.md)。全栈 Compose 与混合模式不要同时启动两套 API/前端。

资料语义索引使用独立 `POST /api/materials/{id}/embedding`（`consent: true`、`max_chunks: 128`）。会把本资料文本发送给账号启用的 text-embedding-v4，可能收费；授权不等同于生成授权。任务绑定解析校验值和凭据版本，不回退全局密钥，不自动付费重试。片段上限不是金额预算；重复成功请求不会重新计算同一语义版本。真实付费检索质量尚未验收。

1. 先备份数据库和对象存储，再运行 Alembic `0030_material_extraction` 迁移。
2. 构建镜像时检查 Unstructured、Poppler、Tesseract `chi_sim`/`eng` 和 NLTK 数据；沙箱启动时再次检查。沙箱无网络、凭据和数据库连接。
3. `task-worker` 每分钟补充最多 10 个待处理解析任务，每沙箱串行处理 1 个文件。幂等键为 `material_id:unstructured-v1`。失败任务保留错误码，可通过 `POST /api/materials/{id}/parse` 重试。资料库列表返回新版解析任务状态和失败原因。
4. 新解析产物写入并校验后才切换资料行；已发布的旧知识版本保持可查询，直到新索引事务完整提交。解析失败不删除旧预览、旧索引和旧引用。新版索引失败可使用现有 `/index/retry`。
5. 回退应用版本时不要回退 `0030` 迁移，也不要删除旧知识版本；旧应用忽略新增列。重新部署新版应用后可从持久任务状态继续。

## 验收记录

项目页已加入三阶段进度条（上传/排队、解析中、完成）和逐文件错误提示。它不是页级百分比；刷新后继续查询任务，网络查询失败不改变任务终态。账号课件可复用，但默认只展示本推演选入/刚上传的资料，历史文件需显式展开选择。

上线前在可丢弃 PostgreSQL 和实际课件上记录：文本型、扫描型、混合型 PDF 的页数与定位、可提取页比例；长 PPTX/DOCX 的末页或末章检索；跨账号隔离、删除后零召回、重复任务幂等；约 8–10 MB 课件耗时和沙箱峰值内存。若任一典型文件超过 600 秒或 2 GB，不应直接提高生产并发，先检查文件与解析策略。复杂表格与图片语义不在首版范围内。

在 `agent/` 下运行 `python -m scripts.benchmark_material_parser <课件路径>`，输出 JSON 中的 `page_count`、`extractable_page_ratio`、`elapsed_seconds` 和 `peak_rss_bytes` 可直接保存为验收记录。

镜像构建后用实际运行限制做启动烟测：

```bash
docker compose build material-sandbox
docker run --rm --network none --read-only --tmpfs /tmp:size=1g --memory 2g --cpus 2 \
  eduflow-agent-material-sandbox python -c \
  "from services.material_sandbox import verify_parser_runtime; verify_parser_runtime()"
```

本地 Windows 开发环境若未安装完整 PDF 依赖、Tesseract 和 NLTK 数据，只能运行适配器合同测试；真实 OCR 验收必须在构建后的沙箱镜像中进行。

### 2026-10-01 实测记录

以下测试使用 2 CPU、2 GB 内存、1 GB `/tmp`、无网络、只读根文件系统的 Linux 容器。峰值 RSS 包含解析进程及其 OCR 子进程，并非容器全部内存。耗时和覆盖率仅适用于本次样本，不代表所有上传文件的保证。

| 样本 | 覆盖与完整性 | 解析耗时 | 峰值 RSS |
| --- | --- | --- | --- |
| 实际上传《13.图及其遍历.pdf》，9,065,322 字节（约 8.65 MiB） | 39/39 页有文本，39 个按页分片，无警告 | 首测 14.751 秒，最终镜像复测 9.233 秒 | 639 MiB |
| 合成中英文扫描 PDF | 1/1 页有文本 | 3.449 秒 | 1,149 MiB |
| 合成混合 PDF（文本、扫描、空白各 1 页） | 2/3 页有文本，空白页明确警告；无跨页分片 | 3.269 秒 | 1,143 MiB |
| 合成长 DOCX | 155,607 字符、211 片；预览截断而末章仍进入分片 | 1.628 秒 | 647 MiB |
| 合成 80 页 PPTX | 154,250 字符、240 片；末页定位 `slide:80` | 0.924 秒 | 648 MiB |

中文扫描测试确认了中文未被丢弃，但仍有个别 OCR 错字，不能将可提取页比例等同于事实正确率。当前 Unstructured 的空格词语分组会丢失连续中文，因此用静态白名单注册的本地 `PageTextOCRAgent` 保留 Tesseract 整页文本；仍由 Unstructured 的 `partition_pdf(ocr_only)` 生成元素，不启用版面模型、云端 OCR 或表格重建。

原生验收脚本 `python -m scripts.acceptance_unstructured` 覆盖五种格式、文本/扫描/混合 PDF、空白页、长文档末尾、真实子进程签名交接与 SHA-256 校验。沙箱按文件创建可终止的子进程，截止时间到达时停止整个 Linux 进程组，避免 OCR 后代进程继续阻塞队列。

可丢弃 PostgreSQL 已从空库迁移到 `0030_material_extraction`，完成旧知识来源索引、限速自动排队、重复排队幂等、解析失败保留旧预览/当前版本、失败任务新建重试、完整解析缓存复用、末章检索、跨账号隔离及删除后零召回演练；未调用 Embedding。对应测试为 `tests/test_material_index_postgres.py`，必须显式设置 `EDUFLOW_TEST_DATABASE_URL` 和 `EDUFLOW_TEST_DB_DISPOSABLE=1`。

验收未切换业务数据库或自动发布到生产。部署前仍需按上文步骤运行迁移并启动新版 worker/sandbox；现有用户资料只在已授权的自动重建任务中更新。

最终镜像 `eduflow-agent-material-sandbox` 已成功构建，并在 `--pids-limit 64 --cap-drop ALL --security-opt no-new-privileges` 限制下通过原生验收（未挂载宿主代码）。后台回归为 1,369 项通过、4 项跳过；另在可丢弃 PostgreSQL 上显式运行集成测试并通过。回归未包含 Manim 渲染专项，既有依赖弃用和异步连接清理警告仍存在。
