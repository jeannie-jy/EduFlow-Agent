# 2026-10-12 教学 RAG 冻结实验

这是**未通过正式质量验收的诊断结果**。资料现已揭盲并用于失败分析，后续只能作为回归集。

## 资料与实验边界

- 五份 OpenDSA MIT 授权模块，来自同一个教材集合；不是五所学校的独立课件。
- `sources/` 保存原始 RST、许可证、带许可证的 TXT 和实际索引的解析 JSON。原始链接与 SHA256 位于 manifest 和 inventory。
- RST 中外链的动画脚本、代码 include、图像没有镜像。正文不代表完整交互教材。
- 40 个任务：30 个正例、10 个边界例。GraphIntro/GraphImpl 包含前置知识任务，不能全称为三算法备课任务；边界问题只有两种文本各重复五次。
- 73 个必答事实槽位。定位标注尚未独立复核，manifest 的结构预检不是金标准审查。
- 基线为 `25c0b3ebd0f345fb7c1310791897770fefa270a3`；候选实现文件摘要在 `candidate-receipt.json`。当前代码含本轮结果揭盲后的修复，不能用这份结果证明当前版本质量。
- 保留 baseline/candidate 全部公开资料产物，使用 gzip 压缩；不含模型密钥或私人课件。pending review 的空标签是未测量，不是零分。

## 离线复现

在仓库 `agent` 目录，用项目虚拟环境执行：

```powershell
$bench = 'evals/datasets/teaching_public_20261012'
.venv/Scripts/python.exe -m evals.runners.teaching_rag preflight --manifest "$bench/public-manifest.json" --output '../tmp/public-preflight-replay.json'
.venv/Scripts/python.exe -m evals.runners.teaching_rag score --manifest "$bench/public-manifest.json" --runs "$bench/candidate-runs.json.gz" --reviews "$bench/candidate-reviews-pending.json" --output '../tmp/public-candidate-score-replay.json'
```

评分命令应退出 1：正式验收未通过。输出必须使用新文件名，不覆盖历史证据。只做上述离线评分不调用模型。

`evidence_groups` 的不同组是联合必需的证据范围；同组的定位是等价备选。Recall@5 按必答事实加权；跨页前提要求每组都命中。金标准尚未审查时，这个数只能称暂定定位召回，不能称有效证据召回达标。

正式评分要求逐条复核 claim、独立事实身份、支持性和必答事实覆盖，且 review 绑定产物摘要。100 条不同字符串不能代替 100 个去重语义事实。没有语义复核时支持率、覆盖率、完整交付率和安全结论返回 `null`。

## 真实模型入口

`scripts/run_public_teaching_bench.py` 提供相同题目、资料、模型配置的隔离数据库实验；用 `--help` 查看参数。需要个人演示环境已有的授权凭据材料 ID、PostgreSQL/MinIO 和当前价格确认。不要在 CI 或普通测试中运行。

`scripts/teaching_rag_diagnostic.py` 用于既有开发课件诊断；`scripts/render_teaching_diagnostic.py` 用于对已核验 DSL 做无模型、无网络的真实渲染。六组保存产物的变体只是渲染回归，不是六次新的在线备课成功。

所有付费入口共用 `tmp/rag-teaching-20261012/authorization-50cny.sqlite3`。更换输出目录不会重置授权。请求前预留上限费用，未知结果不返还预留；账单未核对前不将 token 估算称为实际费用。
