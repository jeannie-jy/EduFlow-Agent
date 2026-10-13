# 已揭盲 Agentic V3 开发诊断

OpenDSA公共MIT资料的BFS第三轮运行、一次审校重放和一次任务规划验证。不是新的独立数据集，不是外部教师测评，也没有正式质量通过结论。分析见`../../reports/agentic_v3_bfs_development_2026-10-13.md`。

`archive.json`记录归档与未压缩原文件的SHA256。`.json.gz`用Python标准库gzip解压读取；其余是普通JSON。`bfs-run-3-report.json`绑定执行版本`21dcb5f`，后续两项诊断的代码尚未提交时以文件摘要绑定。不要将不同代码的结果合并为正式一批成绩。

原始输入、响应和费用账本仍在仓库`tmp/`中的相应运行目录；压缩公共产物保留了来源范围、原始事实、检索、审校及失败原因。服务密钥未归档。语义字段false以及独立验收false不能改写成true；审校“supported”仍需逐条来源复核。

`compaction-archive.json`另存请求去重离线回放及两次保存目录事实层验证的摘要，详情见`../../reports/agentic_v3_input_cost_2026-10-13.md`。它们没有实时召回、Frames或视频，不替代三专题完整复测。`candidate-40-output-budget-diagnosis.json`仅证明当前候选最坏费用上界的输出部分已超过阶段余额，不是独立集完整预检或实付预测。
