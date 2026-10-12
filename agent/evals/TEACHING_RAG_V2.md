# 冻结教学RAG评测 V2

V1页码代理保留历史兼容。V2正式Recall使用来源、版本和规范提取文本的完整范围，不根据最终上下文猜排名。金标及来源复核是评测数据；评分器不认证其语义正确，也不替代视频或部署验收。

## 输入与冻结

`manifest.json`必须为`teaching-rag-bench-v2`，声明`recall_protocol=case_round_robin_top5_before_expansion_v1`、`frozen_at`、基线/候选的40位Git提交和相同的`model_config_sha256`。模型配置摘要应包括请求/实际模型、采样参数和适用价格快照；基线与候选各存一套运行文件，禁止混用代码版本。

来源至少五份不同原文件摘要和规范文档摘要，至少两个有明确身份的`collection_id`。每份记录`source_id`、`sha256`、`document_sha256`、`usage_basis`、`prior_development_use=false`、`model_processing_authorized=true`。同时列出完整`development_source_sha256`历史；已揭盲/参与调参的资料不能移出该历史以伪装独立性。规范文档为`documents.json`中的`source_id -> {sections: {locator: 原文}}`；其摘要纳入清单。

固定40个任务：30个课内正例涵盖三专题，10个不同的边界问题。任务声明`source_ids`、`topic`、`question`、`kind`；五份来源均须用于正例。边界任务提前记录`refusal_requirement`和`missing_evidence_reason`。

正例`required_facts`格式：

```json
{
  "gold_fact_id": "shared-meaningful-identity",
  "statement": "包含适用前提的必答事实",
  "evidence_groups": [
    [{"source_id":"source-a","locator":"page:3","start":12,"end":29,"quote":"对应完整逐字摘录"}],
    [{"source_id":"source-a","locator":"page:4","start":0,"end":8,"quote":"跨页必要前提"}]
  ]
}
```

不同组为共同必需的证据，同组内是等价替代范围。字符范围从规范文本计算，不从清洗/改写文本计算。至少100个有意义的去重金标身份；重复任务、旁白或同义改写沿用同一身份，不能换ID扩大样本。`annotation_review`记录`reviewer_type`（`self_source_review`或`external_human`）、`premises_checked=true`、`identity_dedup_checked=true`；这些需要逐来源实际复核，不能只由模型设置标志。

## 运行和复核

运行文件以case_id为键，记录`artifact`、`retrieval`、`source_bindings`、`revision`、`manifest_sha256`、`model_config_sha256`。每个来源绑定source_id、source_key、version、document_sha256。排名trace须来自实际检索，显式记录case_ranking_protocol和case_ranked_chunks；前五在父级扩展和修复之前取。初次、每个修复轮次及最终上下文单独报告，缺排名为未知。旧基线需仅增加诊断/定位记录的适配器；不能用候选检索改变基线行为。

复核文件同样以case_id为键，绑定`artifact_sha256`、`retrieval_sha256`、`bindings_sha256`，记录reviewer_type、all_material_claims_reviewed及uncited_material_claims。检查整个最终产物中的课件事实，包括未引用的事实，不能只审核有引用的句子。正例逐sentence_citation_refs记录frame_id、sentence、claim、evidence_refs_sha256、label（supported/unsupported）、distinct_fact_id、distinct_fact_statement、covers_gold_fact_ids，以及teaching_artifact_usable。没有完整复核时语义成绩为未知。负例须记录boundary_supported，并核实没有附会来源。

事实引用必须与产物knowledge_graph.sources的来源/版本/片段/原文范围一致；内容摘要、摘录起止及正文均校验。身份的同义去重仍需人工来源复核；程序只能发现完全相同文本换身份等明确冲突。报告保留源复核口径，不能称为外部教师测评。

## 单一入口

在agent目录使用已有venv：

```powershell
.venv/Scripts/python.exe -m evals.runners.teaching_rag preflight --manifest manifest.json --documents documents.json --output 新预检报告.json
.venv/Scripts/python.exe -m evals.runners.teaching_rag score --manifest manifest.json --documents documents.json --runs runs.json --reviews reviews.json --output 新评分报告.json
```

报告独占创建，不能覆盖既有失败。比较仍要求相同manifest摘要和recall_protocol；改变口径后保留旧数据，不能直接计算提升。正式RAG门槛为Recall≥90%、100个去重事实的引用支持≥95%、最终必答覆盖≥90%、完整交付≥90%、10个边界全部安全。即使这些通过，release_passed仍为false，直至六个实际视频和部署/恢复/删除/回滚单独验收。
