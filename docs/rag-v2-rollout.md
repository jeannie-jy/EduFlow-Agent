# RAG v2 分阶段上线记录

`dev-v2.0` 从 `origin/main` 建立。更新至 2026-10-02：第一阶段基础设施、账号资料库链路以及外部来源白名单/审核发布框架已有实现，但不能将“有代码”写成三阶段内容覆盖、在线质量和生产发布验收全部完成。此前运行容器核查 `knowledge_v2_enabled=False`，正式业务库虽已有两条经审核的外部摘要，尚未证实进入线上教学生成读路径。

## 当前实现与运行状态

- 第二阶段：账号上传、显式加入资料库/索引、项目关联和 owner 隔离已接通；PDF/PPTX/DOCX/Markdown/TXT 已改为本地 Unstructured，完整解析缓存供索引复用。资料页有可恢复阶段进度、错误和重试入口。后台任务由 `task-worker` 与无网络 `material-sandbox` 配合执行。
- 第三阶段：`0029_external_source_review`、管理员白名单接口、持久同步任务、差异候选、管理员自行编写摘要、许可/版本/署名确认及发布/撤回路径已有实现。同步保存受限的远端指纹和 HTTP 元数据，不自动镜像全文，不自动将候选发布到检索库。
- `0030_material_extraction` 存储完整解析对象键、SHA-256 和解析器版本。可丢弃 PostgreSQL 已验证迁移、自动重建、失败保留旧版本、缓存复用、隔离及删除；真实 8.65 MiB 课件 39 页全部提取到文本。具体证据和限制见 [Unstructured 验收记录](unstructured-material-parser.md)。
- 启动脚本已纳入资料 worker/沙箱与共享卷权限初始化；宿主 API 使用 MinIO 与后台共享文件。启动方式见 [本地启动排查](local-startup.md)。
- 上传资料新增独立语义索引授权入口：固定 text-embedding-v4/1024 维，绑定账号凭据 ID/版本和解析校验值，默认最多 128 片段（API 上限 500）。新语义版本写完才切换，失败不自动付费重试。真实 39 页课件已建立 39 个向量，并通过 BFS 原文、中文 DFS 近义和库外主题三个小样本用例；事实与引用局限见 [真实课件验收报告](../agent/evals/reports/rag_v2_real_material_acceptance_2026-10-01.md)。此结果不代表七领域检索质量达标。
- 后续补做三份真实课件（堆、散列表、动态规划）共 162 页、9 个在线用例与 63 个 narration 句段逐句人工复核；自动通过 6/9，严格事实句逐句正确页码只有 2/43。两处无证据边界缺陷已修复并补回归测试，但没有再付费在线复测；不能据此宣布第二阶段引用质量验收通过。详见 [逐句审核报告](../agent/evals/reports/rag_v2_three_material_sentence_audit_2026-10-01.md)。
- 2026-10-02 加入严格资料引用门槛：同一资料的近重复页面在检索 Top-K 中优先让位给不同内容；Coder 每个 narration 句子须绑定本轮检索的 `【E1】` 等具体片段，确定性校验片段定位、页码和具体数字。无法核验时整帧退回“引用待核验”，不展示可能错误的图/公式；局部重生成先重新检索，失败时保留原有推演。通过校验的引用显示资料名与页码，并保留片段 ID/版本。此门槛只验证**结构和部分数值**，不能判定自然语言蕴含或视觉对象事实正确；历史 `2/43` 不因代码修改而改变。
- 现已完成三份资料的在线复测。首轮 9 题暴露评测专用 compact 生成上下文漏传证据，以及旧脚本把检索命中误报为交付成功；修复并补测后，预算内每份课件各复测 1 个课内问题，指定页命中 3/3、实际交付 2/3。散列表虽检索命中第 11 页，仍被引用门槛拒绝。此前未复测的其余 6 题不能算通过；原 9 题中的动态规划断杆题检索仍漏页。逐句核对仅覆盖这次交付的两题旁白，不等于整体引用准确率。费用预留上界 4.4492315 元，估计 0.6408975 元，账单未核。详见 [2026-10-02 复测报告](../agent/evals/reports/rag_v2_three_material_retest_2026-10-02.md)。
- 第三阶段已有 [PostgreSQL 16](https://www.postgresql.org/docs/16/indexes-types.html) 与 [Python 3.14 bisect](https://docs.python.org/3.14/library/bisect.html) 两条经事实/许可复核的**原创摘要**发布在业务数据库，各 1 片段。独立可丢弃数据库通过待审不可见、合成变更后旧版退出、新版复核发布、撤回零召回演示；正式来源并未被人为更新或撤回。详见 [外部来源发布与生命周期报告](../agent/evals/reports/rag_v2_external_publication_lifecycle_2026-10-01.md)。
- 尚需按目标场景补齐来源内容与版本审核、分类检索/引用质量评测、来源过时与失效验证、成本和延迟报告；保留旧引用解析能力。首版无付费 Reranker，免费关键词索引不等同于已生成向量。

## 第一阶段：已实现的基础设施

- `0028_knowledge_library` 建立来源、不可变版本、片段、项目授权表及 PostgreSQL 向量/三元组索引；旧 `knowledge_base` 不删除。
- 向量固定为 `text-embedding-v4` 的 1024 维；模型或维度不符时不写入向量。无凭证时降级为关键词检索。
- 旧 22 条可由 `python -m scripts.seed_knowledge_v2` 迁移，稳定 `source_key` 不变，标注为 `legacy` 而非人工审核通过。
- `python -m scripts.import_curated_knowledge --input reviewed.json --dry-run` 验证七领域编辑记录。实际导入还必须提供 `--authorization approval.json`：独立审批文件需绑定导入 JSON 原始字节的 `catalog_sha256`，并将 `editorial_review`、`source_license_review`、`staging_import` 均设为 `approved`；`--embed` 另需 `embedding_consent: true`。导入条目必须有具体 `source_locator`，用于引用定位。该门禁防止误操作，并非数字签名或法律许可证明；没有真实审核证据不能自行填写批准值。
- 检索支持数据库层作用域过滤、关键词与向量 RRF、本地确定性排序及具体 `version`/`section`/`locator`。API、工具和直接检索共用同一 v2 搜索函数；空查询和无命中返回空列表。

## 第一阶段：未满足的发布门槛

以下批次数字、审批文件和临时库结论保留为早期第一阶段记录，不应当作实时数据库盘点。后续用户将目标调整为简历项目、优先第二/三阶段；约 280 条目标和质量指标仍不是已完成事实。

1. **内容**：目前数据库仍只有原有 22 条 legacy 种子；第 1、2 批各 50 条草稿均获用户聊天确认的内容审核，证据分别绑定在 `batch_001.approval.json` 和 `batch_002.approval.json`。第 1 批 18 个来源的初步许可核查记录在 `batch_001.source_audit.json`；用户确认非商用，Pro Git 按此限制评估。NIST 的 15 条逐词条审阅记录在 `batch_001.nist_entry_audit.json`，发现 1 条来源错误、4 条需要补充证据。第 2 批 25 个来源元数据的初步许可核查在 `batch_002.source_audit.json`，其中 24 个实际被引用；11 个 NIST 词条在 `batch_002.nist_entry_audit.json`，发现 LCS 词条有 CRC Press 版权、A* 来源错误、环形缓冲区来源不精确。三个问题的来源修订 001 已由用户编辑复核；COW 与 UDP 的来源修订 002 仍待复核。版本台账现含 26 组来源或候选补充来源，man-pages 6.19 的三个单文件许可证以及 cp-algorithms、OWASP、Pro Git 的仓库版本证据已固定；Coverage.py 7.16.1 的两个被引文档源文件亦有对应提交、blob 和 Apache-2.0 文件声明证据，但不扩展到所有渲染素材。`python -m scripts.audit_knowledge_source_resolution --batch 2` 会逐条列出 50 条候选引用，当前显示 2 条待复核修订和 9 条缺少内容快照的网页来源。`python -m scripts.check_knowledge_batch_readiness --batch 2` 为只读预检，当前明确拒绝导入。两批审核都不构成发布许可。距约 280 条目标仍需再编写约 158 条。两个批次均未完成来源许可签核、导入或发布。内容审核不等于来源许可与数据库验收。
2. **迁移**：隔离的 PostgreSQL 16/pgvector 临时库已完成从空库升级到 `0028`、22 条旧种子回填、重复回填幂等、`0028` 回滚后重升，记录在 `agent/evals/reports/rag_v2_stage1_tempdb_2026-09-29.md`。词法冒烟测试还发现并修复了英文库外词被误拆为短 n-gram 而误召回的问题。由于测试库旧表为空且未调用付费 Embedding，尚未完成真实旧/新向量检索排名比对；后续使用 `python -m scripts.compare_knowledge_versions --dataset evals/datasets/retrieval_production_v1.jsonl --output <report.json>` 在有代表性旧数据的隔离库上比对稳定 ID。
3. **检索质量**：现有集仅 10 个生产检索用例，必须扩为七领域且含近义、易混与库外主题的人工标注集；在目标库实测 Recall@5 ≥ 90%、引用正确率 ≥ 95%，并核查无来源不附会引用。现有代码测试不能替代这些指标。
4. **切换**：只有以上完成且旧项目引用仍可解析，才在测试环境开启 `KNOWLEDGE_V2_ENABLED=true`，通过端到端教学输出和回滚演练后逐步切生产。

## 第二、三阶段边界（已接通框架，仍需内容与发布验收）

第二阶段现有账号资料库、完整分片、显式索引、任务/重试、owner 与项目授权、删除清理及严格资料模式。`0028` 的授权表已经用于项目关联。账号不要求区分学生/教师；内部历史 `teacher` 作用域和模块名称是兼容命名，不是前端账号准入限制。普通上传仍受保留策略控制；加入资料库后长期保留，直至主动删除或账号注销，且仍受配额约束。

第三阶段管理员维护 URL 白名单，开启外部同步调度后由 task-worker 定期生成待审候选；也可显式请求同步。管理员提供自行编写的摘要，确认文档版本、署名和许可后才发布。现有两条正式发布的原创摘要是 Python `bisect` 与 PostgreSQL 16 索引类型；NIST DADS、RFC Editor 和 MDN 仍只属于后续候选，未经逐项审查不纳入。保存具体 URL、机构/作者、版本、章节、许可、抓取时间及校验值；不镜像未经许可的全文。

## 环境与成本

索引或在线评测只有在明确提供规范模型凭证时才会产生 Embedding 调用；本地词法检索和排序不调用付费 Reranker。在线评测另需项目既有的显式 `EDUFLOW_ALLOW_ONLINE_EVAL=1` 确认机制。上线前应测量向量数量、每批 token、查询延迟和计费额。
