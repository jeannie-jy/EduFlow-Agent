# 修复后单次联网验收：环境预检失败

用户批准2ed8dc9的单次0.35元验收。执行前重新核实Tavily、DeepSeek和向量供应商官方价格；新旧提案仅pricing_checked_at从UTC 2026-10-28更新为2026-10-29，其余字段完全相同，原方案保留。

执行一次后在本地凭据查询阶段遇ConnectionRefusedError，未创建临时数据库，未发出生成、向量或Tavily请求。供应商调用0、费用0；账本SHA仍与提案一致。Docker compose诊断确认Docker Desktop Linux engine命名管道不存在。没有自动重跑验收，不能宣告真实来源链或完整Agentic RAG通过。

execution-receipt.json保存脱敏错误、账本余额和日志SHA；不提交原始日志或凭据。后续先恢复Docker/PostgreSQL并核验就绪，再准备真实验收执行；不把本次环境失败算作质量通过或供应商凭据无效。
