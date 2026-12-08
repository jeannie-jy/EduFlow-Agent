# 真实MST候选：源绑定存储交接与隔离索引

基线 `c02e374`。零新增模型费用，0.6030635元余额未动；业务库、用户资料、项目关联和生产解析版本未修改，候选阅读顺序仍未发布。既有完整回归79/93=84.95%不变，不能从存储/索引通过推导95%引用正确率。

## 实验产物与正式产物隔离

新增 `scripts/candidate_document_exchange.py`，只供显式离线评测使用。封装schema=`candidate-document-exchange-v1`、profile=`pdf-reading-order-candidate-v1`、production_eligible=false，绑定源PDF SHA、三个解析模块实现SHA和完整文档SHA。顶层没有业务parser_version，业务 `validate_document` 和 `load_document_artifact` 均会拒绝它。

内层文档仍采用共享适配器的unstructured-v2结构契约，这是结构格式，不代表候选行为已经成为正式v2解析器。候选不能用普通v2receipt冒充新正式产物。离线加载器要求明确的candidate-exchanges命名空间、预期外层SHA、源SHA、实现SHA与字节上限，并重新检查页边界、正文偏移及覆盖；错来源、错实现、错profile、内外摘要变化或产物超限都会失败。

这些摘要用于可信流程内的一致性校验，不是数字签名，不能证明作者、资料许可或语义真实。预期摘要必须由可信控制侧提供，不能从待校验封装自行推导后当作可信预期。

`verify_candidate_document_pipeline --exchange-output` 为独占创建的可选实验封装导出，默认仍仅输出诊断报告。两个输出不得重名或覆盖源文件；解析前后检查源与实现SHA不变。生产入口、worker和可读正式版本集合未扩大。

## 真实源和结果

源为15.最小生成树.pdf，SHA `3e25c3f3e754ba2184c6a3088c6e07fcc269447f9708e098b6764120cf1e71ec`。禁网、无凭据沙箱完整解析23页，23分片，正文11848字符，无警告，10.003秒。文档SHA `4f90d7714da1c6fbf9838eb31da37232611cda9847644179eca68e8d292ea6ad`，与上一轮完全一致。

私有源封装 `tmp/pdfs/goal95-candidate-exchange-20261007/mst-exchange.json` SHA `a861ad63841451422334c14f84553287def03d23c050935c2389ab5159d82947`，报告 `mst-report.json` 记录三个实际模块SHA。没有将课件正文提交Git或发送外部模型。

在独立新建并从0001至0030迁移的 `goal95_candidate_exchange_20261007` 中，真实产物经 `LocalArtifactStore.put_file/get_file` 交接，再通过显式离线加载器入库。本轮使用隔离文件存储，不是MinIO：

1. 存储返回SHA与预期封装SHA一致，完整文档载入；普通业务产物加载器拒绝候选。
2. 建立旧版合成占位索引并提交。封装追加一个字节后加载失败，查询确认旧版仍为current。
3. 恢复有效封装；将extract_document设为调用即失败，仍可从存储加载并索引23页，无再次解析。
4. 相同封装重复索引为no-op，版本ID相同。索引使用builtin合成测试域及candidate_only标记，仅位于可丢弃库，不是用户授权资料域的正式发布。
5. 原文末页的Further reading可以检索，结果页码为page:23；这只是指定词的末页召回，不是Recall@5或对MST定理的逐句蕴含验收。
6. 删除测试来源与存储产物后，该来源不再召回，存储加载报FileNotFoundError。

实际执行 **3 passed、12.84秒**，包括上一轮长资料重建/未关联项目隔离、跨连接版本切换以及新增真实交接测试。没有把候选索引测试当作业务worker验收。退出后DROP成功，独立查询pg_database同名数量0，解析容器自动移除并检查无遗留。

## 复现

新增7项封装单元测试覆盖往返、业务版本拒绝、错源/外层SHA/实现/大小、错profile/内层SHA、存储篡改及删除。与既有pipeline专项共14 passed。最终全量1626 passed、7 skipped、6 warnings，67.73秒，另有取消协程未等待退出警告；Ruff与diff通过。全量中未显式配置的数据库/真实产物测试会跳过，上述3 passed来自另行配置的实际数据库运行，不混计。

新测试 `test_real_candidate_store_handoff_indexes_once_and_rejects_tampering` 需要显式 `EDUFLOW_TEST_CANDIDATE_EXCHANGE` 路径和可信 `EDUFLOW_TEST_CANDIDATE_EXCHANGE_SHA256`；还要求可丢弃测试数据库及确认标志。未提供参数时跳过，不能将跳过计为通过。

新私有执行器 `tmp/pdfs/run_goal95_exchange_db_20261007.py` 给独立空库迁移、测试、finally删除；不要修改上一轮执行器以重写历史复现路径。离线NLTK资源继续复用既有解析镜像导出缓存，没有联网下载或关闭安全检查。后续重跑应更换pytest basetemp/cache路径，以保留失败证据。

仍需把源/profile绑定的封装接入在线候选评测入口，再在新增费用授权后验证MST失败题及完整真实资料逐句回归。正式新解析版本发布、MinIO真实交接、业务worker全链路、充分去重事实及未见资料独立验收均未由本轮证明。目标保持active。
