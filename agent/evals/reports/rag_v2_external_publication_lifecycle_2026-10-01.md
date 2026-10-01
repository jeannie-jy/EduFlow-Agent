# 两条权威来源发布与更新/撤回演示（2026-10-01）

## 正式库发布

经逐页事实核对、许可页核查、原创中文摘要审阅后，管理员将以下**两条摘要**发布到现有业务数据库。审核元数据与文字保存在 [`external_source_review_2026-10-01.json`](../../data/external_source_review_2026-10-01.json)，没有收录网页全文或代码。用户明确授权将现有账号提升为管理员；该变更使旧登录会话失效，需重新登录。

| 来源 | 章节与适用版本 | 来源 ID / 当前版本 ID | 状态 |
| --- | --- | --- | --- |
| [PostgreSQL 16 Index Types](https://www.postgresql.org/docs/16/indexes-types.html) | 11.2，PostgreSQL 16 文档，2026-10-01 复核 | `aa0bf166-b44a-4861-a2d8-8e7334806138` / `0f031348-8165-4628-abbb-ec77b5480e27` | `published`，1 个片段 |
| [Python 3.14 bisect](https://docs.python.org/3.14/library/bisect.html) | `bisect` 模块，Python 3.14.8 文档，2026-10-01 复核 | `f2e58be0-8219-42c6-a7b4-49a7e52508d8` / `d0aa6db1-46e8-490b-b766-0ed35773316c` | `published`，1 个片段 |

许可审核分别参照 [PostgreSQL 文档法律声明](https://www.postgresql.org/docs/16/legalnotice.html) 和 [Python 文档许可](https://docs.python.org/3.14/license.html)。知识库中使用自写摘要、保留原 URL/机构/章节/版本/许可，不复制原文。发布流程检查四个明确确认位。正式库中的两条摘要**没有**生成向量，也没有触发付费 Embedding；可由新版关键词检索定位。目前运行配置 `knowledge_v2_enabled=False`，因此“数据库已发布”不等于已加入线上教学生成读取路径。须在整体 RAG 质量门槛通过后再决定灰度切换。

## 更新与撤回演示

在独立的可丢弃 PostgreSQL `eduflow_rag_stage3_20261001` 上从空库迁移到 `0030_material_extraction`，运行 [`run_external_lifecycle_disposable.py`](../../scripts/run_external_lifecycle_disposable.py)。使用**合成 URL/合成页面校验值/原创测试摘要**，没有声称官方网站实际发生变化，也没有修改正式库的来源指纹。

1. 第一版 `pending` 和已填审核字段但未发布时均零召回；发布后准确召回 `16.0-demo`。
2. 注入第二版合成指纹后产生待审核版本，旧版即退出检索；审阅并发布 `16.1-demo` 后仅新版召回。
3. 管理员撤回来源后零召回。

三项均由脚本断言通过，`paid_calls=0`。演示库已在记录结果后删除。另有 93 项相关单元/回归测试通过。此结果验证的是**状态机与数据库检索可见性**，不是正式来源发生更新，也不是自然语言逐句引用准确率。

## 发布边界

第二阶段真实资料的逐句引用结果见 [`rag_v2_three_material_sentence_audit_2026-10-01.md`](rag_v2_three_material_sentence_audit_2026-10-01.md)。其严格逐句正确定位仅 `2/43`，且有错误归因和库外事实生成；本轮只修复其中两个明确边界问题，尚未付费在线复测。因此不能把两条外部来源发布解释为“RAG 成熟闭环”或开启全局新版检索的依据。仍需逐句引用校验、去重/多样性排序、端到端复测及灰度开关验收。
