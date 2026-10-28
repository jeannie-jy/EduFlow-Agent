# 修复后的真实开发复验执行包

只用三份已经暴露的Runestone资料，冒泡、BFS、Dijkstra各一题，基线/候选各跑一次，共6个工作流。
不使用新的独立40题或其102个金标事实；suite不含答案。生产默认Planner、frames与输出预算，网络关闭。
这不是独立验收，报告必须保留development_retest=true、independent_acceptance=false、quality_acceptance_passed=false。

代码固定为`be69c899ae41304bb51675baea1aedea9ed291d7`。已有隔离检出：
`G:\github\EduFlow-Agent\tmp\rag-retest-checkout-be69c89`。
从该检出的agent目录运行，使用原工作区venv；通过绝对路径读取本目录suite.json，避免后续资料提交改变运行版本。
本进程设置`RERANKER_MODEL_DIR=G:\github\EduFlow-Agent\agent\.cache\models\bge-reranker-v2-m3`共享已存在的本地模型，不修改.env。目录、config.json和safetensors均已只读确认存在。

## 预算提案（尚未应用）

原50元账本保守占用45.3177255元，剩余4.6822745元。现有development只剩0.139611元，预检明确拒绝运行。

申请将**剩余额度**调整为development 3元、embedding 0.2元、reserve 1.4822745元，baseline/candidate剩余归零；总授权仍50元，原始费用和未知历史预留不变。
实际每模式的本地硬上限1.5元，两模式合计最多3元（含向量），逐请求先持久化预留，无法预留下一个请求即停止。
3元是试跑限额，不是预期支出或完整最坏包络，不能保证六个工作流全部完成。

具体额度、账本SHA及原只读快照见allocation-proposal.json；费用核价和明确排除的整包保证见budget-preflight.json。
2026-10-28核对DeepSeek官方Flash峰时输入$0.30/百万、输出$1.20/百万，按固定保守10元/美元计算；北京text-embedding-v4为0.5元/百万。忽略折扣，价格日期过期需重新核查。

只有用户明确批准后，才使用原工作区venv执行：

```powershell
python -m scripts.prepare_teaching_retest --apply-authorized-proposal <本目录的绝对路径>/allocation-proposal.json --ledger G:/github/EduFlow-Agent/tmp/rag-teaching-20261012/authorization-50cny.sqlite3
```

随后分别执行两个模式，输出必须使用两个新的目录；凭证引用在本地执行时提供，不写入本执行包。

```powershell
python -m scripts.run_teaching_retest --suite <本目录的绝对路径>/suite.json --mode baseline --budget-cny 1.5 --pricing-checked 2026-10-28 --credential-material-id <本地已授权引用> --output-dir <新的基线目录> --execute
python -m scripts.run_teaching_retest --suite <本目录的绝对路径>/suite.json --mode candidate --budget-cny 1.5 --pricing-checked 2026-10-28 --credential-material-id <同一本地引用> --output-dir <新的候选目录> --execute
```

本轮准备步骤没有应用额度提案、解密凭证、创建数据库或调用提供商。阶段调配后仍须重新预检；若账本SHA或快照变化，应用操作拒绝执行。
真实产物随后逐来源审阅需求范围、必要前提、引用及缺证行为，不让模型自评代替审阅，也不自动开启默认开关。
