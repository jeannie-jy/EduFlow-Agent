# Unstructured 阅读顺序候选：禁网集成验证

95%目标仍未完成，本轮零模型调用、零费用新增预留。剩余授权0.6030635元不变；完整24题旧结果79/93=84.95%不变。字符检查不能代替逐句语义来源审核。

## 改动与安全边界

`preserve_pdf_elements(..., experimental_reading_order=True)` 新增显式候选开关。**默认False，所有现有预览、索引、启动检查仍使用默认，PARSER_VERSION保持unstructured-v2**。没有环境变量自动启用，没有自动重建或生产版本切换。

候选包裹锁定Unstructured私有页生成器，在其可信PDFMiner解释器之后、元素分类之前重排页内字符；输出仍经真实 `partition_pdf(strategy="fast")`。保留源页id/尺寸/旋转值与实际片段bbox，禁止缺少rendermode、无效坐标或可见旋转文字，排除不绘制的render mode 3/7字符。未知上游API拒绝；异常和正常退出均恢复原生成器与列表合并器。整个上下文复用现有锁，单沙箱单文件。

非空白字符库存检查发生在分类前，Unstructured后续可能移除列表标记。新候选不凭学科知识、gold、题目或模型补写条件。render mode并非全部可见性信息：透明度、白色字、裁剪区域、叠层与表格阅读顺序尚未认证，不能宣称所有隐形注入都已处理。

## 真实沙箱验证

Windows虚拟环境缺pi_heif，未在那里假称完成真实解析。使用现有镜像 `eduflow-agent-material-sandbox:latest`（f769415f3b0c），只挂载两个候选模块、诊断脚本、原PDF只读及独立输出目录；network=none、只读根、2CPU/2GB、1GB临时空间、pids64、cap_drop=ALL、no-new-privileges。无账号/数据库/模型凭据或业务卷挂载，不启动worker。

首次进程因脚本目录未包含/app而在导入时退出1，零输出；确认终止后添加静态PYTHONPATH=/app重新运行成功，原容器自动移除。没有以观察超时判断进程已停止。

源为同八份授权中的MST课件，SHA `3e25c3f3e754ba2184c6a3088c6e07fcc269447f9708e098b6764120cf1e71ec`。通过PDF技能重新渲染完整第6/7页，定理、证明、伪代码及推论与原页对照：候选恢复定理 `Assume A is included ...` 与割尊重A、跨割轻边的顺序。第7页推论的下标A仍分离；图示标签会被下游排序移到正文后，未认证图示语义。

23页都产生可靠页码；20页新旧非空白字符库存完全相同。第11页候选多1个‣，第12页少1个‣，第14页少1个•；差异计数中没有其他字符。不是23页完全相同，也不是语义正确率。首次解析基线10.474秒、候选5.286秒（单次顺序运行受缓存影响，不证明速度提升或资源验收通过）。Unstructured输出“No features in text”警告保留。

私有原始结果 `tmp/pdfs/goal95-unstructured-order-20261007/unstructured-order.json`。仓库通用CLI再次运行并另存 `unstructured-order-cli.json`，比对两次页码、正文、bbox及差异计数一致，耗时除外。CLI限制50MB、1–128页、预期SHA和2MB结果，输出排他创建，非解析收据，不可当作已审核知识版本。

## 可复现

在上述镜像内只读挂载候选模块与 `agent/scripts/compare_unstructured_pdf_order.py` 到脚本路径，挂载授权PDF至/input/source.pdf、独立输出目录至/output，然后运行（仍需禁网及上述资源限制）：

```text
python /diagnostic/run.py --source /input/source.pdf --expected-sha256 3e25c3f3e754ba2184c6a3088c6e07fcc269447f9708e098b6764120cf1e71ec --output /output/new-comparison.json
```

必须使用新输出名，不覆盖旧模型产物、解析缓存或费用账本。诊断不走Embedding、数据库或业务对象存储。

## 测试与未完成事项

新增8项测试：两种不绘制模式、缺可见性信息、可见旋转、源页与bbox、异常恢复、默认行为不变及缺失上游生成器拒绝。首次专项25通过/1失败暴露LTAnno没有x1的构造错误，修正为LTContainer添加后26 passed；Ruff与diff检查通过。全量1563 passed、5 skipped、6 warnings（69.18秒），既有弃用及取消协程警告未隐藏。CLI本次以真实隔离运行验收，不将其依赖导入视为质量证明。

仍需：上下标/多栏/内部链接与隐藏字形实际PDF夹具验证、同八份完整沙箱解析对照及失败回退、版本化发布与引用追溯演练；再修复其他失败题，完成足量整组真实生成回归和真正未见资料独立验收。候选可运行不等于RAG达到95%，不把本轮源文字重排计作新模型正确事实。
