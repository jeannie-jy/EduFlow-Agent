# 本地 Unstructured 资料解析

## 链路

PDF、PPTX、DOCX、Markdown、TXT 上传后，`material_parse` 持久任务将文件交给无网络沙箱。沙箱以 `unstructured.partition.*` 解析，PDF 先用 `fast`，可见字符少于 40 的页再拆为单页用 `ocr_only`（`chi_sim`、`eng`）。结果为按页、幻灯片或章节定位的完整结构化 JSON，使用 SHA-256 校验后保存对象存储；`materials` 仅记录对象键、摘要和 `unstructured-v1`。数据库中的 `parsed_result` 仍是 10 万字符内的预览。

用户明确请求索引后，`material_index` 从该产物读取完整文本，按原有分片规则生成关键词索引，不自动调用 Embedding。旧资料缺少缓存时仍保留临时旧索引入口；自动重建完成后转为缓存读取。代码文件继续按 UTF-8 文本预览，不进入资料库。

## 发布和回退

1. 先备份数据库和对象存储，再运行 Alembic `0030_material_extraction_artifact` 迁移。
2. 构建镜像时检查 Unstructured、Poppler、Tesseract `chi_sim`/`eng` 和 NLTK 数据；沙箱启动时再次检查。沙箱无网络、凭据和数据库连接。
3. `task-worker` 每分钟补充最多 10 个待处理解析任务，每沙箱串行处理 1 个文件。幂等键为 `material_id:unstructured-v1`。失败任务保留错误码，可通过 `POST /api/materials/{id}/parse` 重试。资料库列表返回新版解析任务状态和失败原因。
4. 新解析产物写入并校验后才切换资料行；已发布的旧知识版本保持可查询，直到新索引事务完整提交。解析失败不删除旧预览、旧索引和旧引用。新版索引失败可使用现有 `/index/retry`。
5. 回退应用版本时不要回退 `0030` 迁移，也不要删除旧知识版本；旧应用忽略新增列。重新部署新版应用后可从持久任务状态继续。

## 验收记录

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
