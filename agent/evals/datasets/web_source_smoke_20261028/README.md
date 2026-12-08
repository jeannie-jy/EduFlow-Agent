# 联网来源链单次尝试记录

用户批准冻结8695e01的单次0.35元方案后，已执行一次，未自动重跑。原业务库缺少materials.extraction_history列；ORM整行读取资料时失败，尚未创建临时数据库、费用账本或供应商客户端。供应商调用0次、占用新增0元；原授权账本前后SHA完全一致。此次不构成真实联网、完整Agentic RAG或独立质量验收通过。

- execution-proposal.json：原冻结方案，保持原样。
- authorization-receipt.json：用户单次授权记录。
- execution-receipt.json：失败阶段、日志SHA与原账本前后SHA。
- local-reference-check.json：后续修复后的本地只读凭据归属和模型配置核对；未调用供应商。

修复只投影Material.owner_id，不依赖资料的其他新增列；事务声明READ ONLY、禁用autoflush，并在退出时rollback，避免凭据last_used_at修改被后续查询意外写回。早期错误只保存异常类型和零调用回执，不保存数据库异常全文。

验证：72项入口、费用、联网和缺证单元测试通过；另1项真实临时PostgreSQL迁移、空资料检索、本地reranker、快照写入及清理集成测试通过。集成测试的HTTP供应商、来源筛选及缺证模型响应均为mock，使用单独测试费用账本；不能证明真实供应商凭据有效或来源语义质量通过。执行后pg_database中web_smoke_%数量为0。原业务库未迁移，生产默认开关未更改。

真实供应商仍需基于修复后的新冻结版本单独授权；旧尝试不会由脚本自动续跑。
