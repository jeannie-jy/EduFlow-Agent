# 候选评测入口：显式实验profile与计费前检查

基线 `fedbec5`。新增封装入口不部署解析器、不修改业务资料或索引。用户已另行授权同八份中的MST三题新增最多5元；旧轮0.6030635元不并入。本报告记录计费前代码/预检证据，不是在线语义结果。

`acceptance_candidate_material_rag --candidate-exchange-sha256` 只有在显式提供可信封装SHA时，才接受实验封装和对应diagnostic报告。校验源SHA、运行中的三个解析实现SHA、完整正文SHA、profile、页/片段/字符数，以及报告确实为未发布、未计模型调用的诊断。逻辑文件名绑定本人业务资料记录和冻结PDF SHA，不信任诊断中的别名。原普通产物入口不放宽，仍拒绝封装。

实验profile、外层封装SHA和实现SHA进入隔离索引metadata与最终candidate-summary，与内层unstructured-v2结构契约分开记录；不冒充已发布v2或新独立集。生产worker、正式可读版本集合不变。虚拟候选缓存读取也检查请求键、文档摘要标识和字节上限；实际业务源对象SHA及账号归属仍在任何计费前验证。

执行确认和单轮(0,5]元上限移到run入口，因此直接导入run也不能跳过CLI门槛；NaN/零/超上限或execute=false拒绝。pricing_checked必须为当天UTC日期，在首个Embedding请求之前校验。日期/CLI标志不是人类费用授权证明，也不自动联网核价；操作者必须另有明确授权并实际核对官方价格。逐请求保存预留、失败不释放和独占输出目录沿用既有逻辑。

真实封装a861ad63841451422334c14f84553287def03d23c050935c2389ab5159d82947通过本机入口预检：23页、23分片、profile与实现绑定匹配，零模型调用。最初预检在仓库根目录缺少Python模块搜索路径而失败，改在agent目录运行后通过，不涉及付费重试。

新增16项入口测试；候选入口/封装专项38 passed，最终全量1642 passed、7 skipped、6 warnings，69.94秒，另有取消协程退出警告；Ruff/diff通过。初次Ruff发现导入格式，已修正。未将跳过数据库测试计为通过。

2026-10-07实际核对[DeepSeek官方价格](https://api-docs.deepseek.com/quick_start/pricing/)及[百炼Embedding官方价格](https://help.aliyun.com/zh/model-studio/text-embedding-v4)：Flash峰值输入0.30美元/百万、输出1.20美元/百万，按10元/美元预留；北京text-embedding-v4文本输入0.5元/百万。旧名deepseek-v4-flash已由V4.1-Flash服务并按Flash计费，后续报告应区分请求别名与供应商声明的实际模型，不能保证与历史运行服务版本完全相同。

下一步使用独立新建测试数据库和全新账本，固定本次代码及MST源/产物，最多三题在线回归；到预算上限前停止，没有自动无限重试。仍需逐句审阅输出及源页，不从retrieval_passed/locator_checked推断语义通过。95%目标未完成，保持active。
