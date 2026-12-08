# 本地资料独立验收清单（2026-10-27冻结）

`manifest.json`包含冒泡、BFS、Dijkstra各10个正例与10种缺证边界任务，共40题；107条来源标注草稿经6项明确的语义合并/剔除后保留101个canonical fact ID。`preparation-receipt.json`记录去重理由、7份来源/2个集合、索引片段数量及预检结果。

来源文件、完整structured-v3解析和规范文本继续使用 `../teaching_independent_candidates_20261013` 中的固定快照，保留该目录的作者与许可说明。本目录不复制或改写原文。全部摘录范围已逐字校验；PDF仅对选定相关页和被引用范围作来源复核，未取得的RST图依赖和已知损坏的公式/伪代码不作为gold答案。BFS复杂度限定正文起点先置灰的版本；Erickson允许重新入队的DIJKSTRA与非负权版本分别标注，不能混用其适用条件。

基线和候选固定在同一代码提交 `7bad2cb2fdc4e077b48773eaa4c690bb19c2c1e9`，分别使用默认资料链和候选Agentic资料链。模型配置绑定请求名deepseek-v4-flash与text-embedding-v4；官方文档已说明前者现在由V4.1-Flash-1017提供服务，尚无本轮真实响应验证。历史10月13日实测不能代替新基线。

这是输入与来源标注冻结，不是模型质量通过。来源预检passed、101个gold身份、预算确认、完整实际运行、逐输出来源复核、视频及发布是不同条件。当前provider_calls=0、quality_acceptance_passed=false，完整输入费用包络未完成；不得根据本目录宣布召回率、支持率或交付率达标。

离线复核（在agent目录）：

```powershell
.venv/Scripts/python.exe -m scripts.rag_next_stage_preflight --manifest evals/datasets/teaching_independent_20261027/manifest.json --documents evals/datasets/teaching_independent_20261027/documents.json
```

正式运行须使用冻结提交的干净worktree，`--manifest`和`--source-dir`可指向原工作区的已提交文件；新运行器从git-common-dir复用原授权账本与私有设置，不建立新的50元额度。旧记录不覆盖，若需改题、改gold或改代码，应新建冻结版本并明确可比性。
