# 修复“PDF数量即独立性”的验收漏洞

目标未达95%；本轮修复验收可信度，不提高或重写原评分，不调用模型、不改变业务代码路径/索引/权限。上一轮上下标候选仍未生产启用。

## 原问题与修复

旧 `at_least_five_unseen_pdfs` 仅检查documents≥5，调参后同八份回归也会得到true。旧报告虽手动指出污染，程序本身没有阻止这种误报。

现在要求显式、绑定完整冻结manifest内容摘要的provenance，记录运行类型、已知开发用源SHA及独立性审核。缺记录为unverified，不视为没有开发使用；regression或源SHA重叠必定不能通过。改名不消除重叠，同一PDF的五份副本仅计一个独立源。manifest变化使旧provenance失效。partial仍不能通过完整门槛，完整集的使用记录另列full_set_freshness，不将全集资格赋给一个题目的子集。

`goal95_full8_regression_provenance_2026-10-07.json` 绑定原manifest规范摘要 `f9ab4f7aae2f6e746a19f58c25394fd6d85df9aefc1e7a713cf50463b1f45378`，明确regression及审核approved=false。列出已观察到的同八份开发使用，不冒充全部历史清单；这足以排除本八份，不能认证未列出的课件从未使用。原2026-10-02的purpose与gold保持不变。

审核字段不是密码学独立性证书。工具只校验绑定、格式与记录的重叠；历史清单完整性、时间顺序和是否真正未参与调参仍需可信审核。一个合成单元测试的正例仅证明接口能表达资格，不代表任何真实独立验收已通过。未来完成审计不能仅凭metadata approved=true。

## 原24题重算：事实评分不变

使用原付费输出的all-artifacts、原六份逐句标注及全部原PDF SHA，重算结果：

- 79P、14W、42B，93事实句，正确率79/93=84.95%。
- 指定事实28/48=58.33%，正例11/16，库外安全7/8，全部质量门槛仍失败。
- 八个不同源，八个已知开发重叠，独立资格=false；六项门槛全部false。

私有新结果 `tmp/pdfs/goal95-full8-freshness-rescore-20261007.json`，不覆盖旧报告或模型产物。首次离线命令误指产物父目录，因找不到文件明确失败且未输出；改为all-artifacts后成功。保留42行pypdf损坏对象指针警告的观察计数，不宣称零警告。没有修改任何审核P/W/B标签。

## 可复现

从agent目录用项目venv运行以下命令（所有资料留在本机，不调用模型）：

```powershell
python -m evals.runners.audit_goal95_holdout --manifest evals/datasets/real_material_independent_goal95_2026-10-02.json --source-dir 'G:/课程资料/2.1/数据结构与算法' --artifacts-dir ../tmp/pdfs/goal95-full8-regression-20261006/all-artifacts --provenance evals/datasets/goal95_full8_regression_provenance_2026-10-07.json --annotations evals/datasets/goal95_full8_sort_review_2026-10-06.json --supplement evals/datasets/goal95_full8_tree_review_2026-10-06.json --supplement evals/datasets/goal95_full8_bst_union_review_2026-10-06.json --supplement evals/datasets/goal95_full8_graph_review_2026-10-06.json --supplement evals/datasets/goal95_full8_mst_greedy_review_2026-10-06.json --supplement evals/datasets/goal95_full8_sssp_review_2026-10-06.json
```

原输出路径只为本地证据，不随仓库公开课件文本。README补充provenance格式、partial边界与独立性限制。

## 测试与剩余工作

新增13项测试覆盖缺记录/自称独立、重叠、重命名、副本、regression、未获批准、声明资格限制、manifest变更、非法SHA、全量评分不变及partial绑定；专项22 passed。Ruff与diff检查通过；全量1580 passed、5 skipped、5 warnings（74.96秒），既有弃用与取消协程警告保留。

新增15元授权预留仍14.3969365元、余额0.6030635元，未核提供方账单，本轮零模型调用。没有启动容器、回填索引或修改业务材料。

仍需完成实际解析布局质量/安全验收与版本化集成、其他失败题修复、足量且不凑数的完整在线回归，以及新冻结、真实未参与调参的资料验收。源使用记录门槛修复不能代替这些交付，不将Goal标记完成。
