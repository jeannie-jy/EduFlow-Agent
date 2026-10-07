# 候选解析进入共享适配器：MST离线完整产物检查

基线 `17f9ed6`，本轮没有模型调用或新增费用，授权余额0.6030635元不变。生产候选开关仍关闭，未修改解析器版本、worker、对象存储或知识索引。既有完整回归引用正确率79/93=84.95%，仍未达到95%。

## 新增可复现检查

`scripts/verify_candidate_document_pipeline.py` 在外层启用可信PDF候选钩子，调用原有 `extract_document`，因此经过真实PDF按页拼接及短页本地OCR分支，而不是直接将诊断元素当作可发布产物。适配器内层默认shim仍串行使用同一RLock。解析完成后确认原生成器及列表组合函数已恢复。

完整文档在内存中JSON往返并经 `validate_document` 校验，从同一产物生成预览及完整分片。预览必须等于完整正文按原规则截取的前10万字符；每个分片必须带唯一物理页和char起止偏移，内容及标题必须与该页规范化正文吻合。逐页合并分片覆盖范围，发现缺页内文本或末尾遗漏即失败。空产物、重复页码、错页、正文篡改和预览不一致均不能通过。

只导出schema=`candidate-pipeline-diagnostic-v1`的诊断摘要，**不导出可发布文档或配对receipt**。`adapter_contract_version=unstructured-v2`只说明运行中的共享适配器契约，不能当作新解析版本已经发布。报告有candidate_enabled=true、published_parser_changed=false、semantic_accuracy_measured=false。

可在无凭据、禁网的现有沙箱镜像中，以只读挂载提供源码和原PDF，挂载一个独立输出目录，执行：

```text
python /app/verify_pipeline.py --source /input/mst.pdf --expected-sha256 3e25c3f3e754ba2184c6a3088c6e07fcc269447f9708e098b6764120cf1e71ec --output /output/mst-final.json
```

入口拒绝已存在输出、覆盖原文件或源SHA变化，结果独占创建。未伪造发布receipt、引用ID或付费验收。

## 真实运行证据

最小生成树课件23个物理页均有正文，23个分片，正文11848字符；预览11870字符（另有22个页间换行），无警告。页边界/偏移/全文覆盖及JSON往返检查通过，钩子恢复。最终10.180秒，首次10.085秒；两次正文JSON SHA均为：

`4f90d7714da1c6fbf9838eb31da37232611cda9847644179eca68e8d292ea6ad`

最终诊断器SHA（本机文件字节）：`ae454c9b7027fdbc8a972729d3f082b3f92384a2b0d460d3cce82b03e4a24f04`。

最终私有报告 `tmp/pdfs/goal95-adapter-pipeline-20261007/mst-final.json` SHA：`caf7ee19637e89b98fbe68f3791dd250b9438ce4d51be0f025323a9482f07871`。首次 `mst.json`保留，没有覆盖。诊断JSON含耗时，重跑字节SHA自然不同；源SHA、完整正文SHA和边界检查用于比对稳定内容。

运行环境为现有material-sandbox镜像，禁网、只读根、2CPU/2GB、1GB tmpfs、pids64、去能力权限及no-new-privileges；仅挂载源码/课件/独立结果目录，没有业务数据卷或模型凭据。一次性容器自动清理。

## 未证明的内容

新增7项离线测试覆盖完整页尾、JSON往返不修改输入、错页、错正文、遗漏页尾、重复物理页、空产物及预览不一致（参数化计数7项）。最终全量1619 passed、5 skipped、5 warnings，68.20秒；另有取消协程未等待的退出警告。Ruff通过。5项跳过的测试未计为通过。

这只是一份课件的完整解析到预览/分片检查，不是八份完整端到端验收。MST本次无短页警告，不能由此断言中文OCR真实质量通过。JSON内存往返不是对象存储SHA交接测试，更不是数据库事务或新旧索引原子切换。既有PostgreSQL回退/删除/权限测试本轮尚未运行，不能沿用历史结果宣称本轮已验收。

仍需在可丢弃数据库验证缓存复用、失败回退、权限及旧引用稳定，再制定候选版本的正式发布/重建路径。在线生成回归需要额外费用授权；真实未见资料、去重复事实数量及外部人工审核仍未完成。目标保持active。
