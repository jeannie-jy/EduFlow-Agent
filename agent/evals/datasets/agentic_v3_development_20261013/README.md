# 已揭盲 Agentic V3 开发诊断

OpenDSA公共MIT资料的BFS第三轮运行、一次审校重放和一次任务规划验证。不是新的独立数据集，不是外部教师测评，也没有正式质量通过结论。分析见`../../reports/agentic_v3_bfs_development_2026-10-13.md`。

`archive.json`记录归档与未压缩原文件的SHA256。`.json.gz`用Python标准库gzip解压读取；其余是普通JSON。`bfs-run-3-report.json`绑定执行版本`21dcb5f`，后续两项诊断的代码尚未提交时以文件摘要绑定。不要将不同代码的结果合并为正式一批成绩。

原始输入、响应和费用账本仍在仓库`tmp/`中的相应运行目录；压缩公共产物保留了来源范围、原始事实、检索、审校及失败原因。服务密钥未归档。语义字段false以及独立验收false不能改写成true；审校“supported”仍需逐条来源复核。

`compaction-archive.json`另存请求去重离线回放及两次保存目录事实层验证的摘要，详情见`../../reports/agentic_v3_input_cost_2026-10-13.md`。它们没有实时召回、Frames或视频，不替代三专题完整复测。`candidate-40-output-budget-diagnosis.json`仅证明当前候选最坏费用上界的输出部分已超过阶段余额，不是独立集完整预检或实付预测。

`compact-knowledge-bfs-2-source-review.json`逐条复核保存的 BFS 事实层：14 条事实出现、10 个去重声明；11 条出现有完整来源支持，去重后为 7 条。八个材料子问题实际回答六个。没有复核最终教案全部声明，也不是独立验收。

`development-ranking-input-1.json.gz`保存第二轮三个真实开发检索轨迹、对应规范来源文本和诊断后标注的 15 条窄范围证据。第一版标注遗漏 Dijkstra 优先队列实现中的等价区间，还将 `minVertex` 调用处当作选择规则证据，因此第一版 Dijkstra 4/5 到 0/5 的变化**不能证明重排退化**。保留原始结果用于复查；后续应使用修正后的第二版。

`development-ranking-input-2.json.gz`补齐初始化、不可达判断和松弛的等价区间，并把 `minVertex` 事实绑定到函数体。`development-ranking-result-2.json`对照每目标同一候选池的 RRF 顺序与本地重排顺序，再按实际 round-robin 协议取全任务前五。冒泡为 0/5 到 5/5，BFS 为 5/5 到 5/5，Dijkstra 为 3/5 到 4/5，总计 8/15 到 14/15。三个任务的扩展上下文都包含这五条证据，但这只是观察诊断，不能证明扩展或修复的因果效果。标注不覆盖任务全部事实、固定比较次数或 BFS 非连通图等要求，不代表完整任务成绩。

`development-ranking-query-input-1/2.json.gz`和对应 result 记录仅改变本地重排查询输入的实验：拼接目标描述与已有完整检索查询，超过 1000 字符时仅保留完整检索查询；使用原候选池与已校验的本地 BGE 模型，共 11 次本地重排、0 次付费 API。第二版标注下命中为冒泡 5/5、BFS 2/5、Dijkstra 3/5，总计 10/15，低于原输入的 14/15。没有采用此实验作为生产改动，也没有重新生成扩展上下文、修复或答案。可用 `evals.runners.development_query_reranking`复查；其帮助命令说明模型目录和新输出参数。

`development-ranking-query-input-3.json.gz`和 result 是通用独立运行器从第二版原始标注重新执行本地模型的验证，命中指标与上述实验相同；它还移除了旧的 sources，保留未执行上下文阶段为 unknown。`development-ranking-validation-2.json`绑定第二版标注和复现检查。历史 1/2 和这次运行分别各有 11 次本地重排，不应合并成一次运行。

运行 `cd agent` 后使用 `python -m evals.runners.development_ranking_ablation --input evals/datasets/agentic_v3_development_20261013/development-ranking-input-2.json.gz --output <新输出文件>`。输出路径必须不存在。`development-ranking-validation-1.json`记录结果重现，以及候选池、内容、RRF 顺序与来源绑定篡改检查。同池已保存排序重放没有新模型调用；没有向量单通道、解析、生成或完整流水线消融结论。
