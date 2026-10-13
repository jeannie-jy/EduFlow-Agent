# 独立验收来源候选，尚未冻结

已取得并校验 7 份候选来源，来自两个资料集合。`inventory.json`记录原始 URL、授权依据、文件长度及 SHA256。Runestone pythonds 的五份 RST 固定在上游提交 `946c02ed651768bc99ea9751961fabd20bb8194d`，按 CC BY-NC-SA 4.0 用于个人非商业评测；保留许可和作者说明。Jeff Erickson 的两章 Algorithms 教材按作者页面的 CC BY 4.0 说明取得，保留作者页面与扉页。原文件未修改。

这些资料未参与开发调参。本目录已完成取得、字节校验及七份来源规范文本提取；尚未完成全部来源质量复核、100 个独立事实标注、40 任务设计、模型配置和版本冻结或正式预检。不得将 `prior_development_use:false`、下载成功或文件哈希当作质量验收完成。

当前 `canonical/`保存五份 RST 和两章 PDF 通过现有 `structured-v3`管线取得的规范文本与完整解析结构。`extraction-receipt.json`绑定原始来源、规范文本摘要、解析器版本与警告，`inventory.json`逐份绑定对应规范文本。RST 中缺失的图依赖尚未补齐，不能据此回答图形专属问题。

主环境缺少的本地 PDF 包已在 `.cache/pdf-parser-venv`单独补齐；使用项目既有 NLTK 数据，以及解包到 `.cache/tesseract-runtime`的 Tesseract 和英/中文、方向数据后，两份 PDF 实际解析均已完成。Shortest Paths 有 35 个非空页面，Graph Algorithms 有 37 个非空页面；对应末尾第 36、38 页的 `ocr_no_text`警告经渲染确认为空白页。这不证明其余页面的语义提取正确：抽查的公式和伪代码有字符差异，见 `source-quality-progress.json`。这些区间尚未接受为 gold，其他相关页面仍需逐页查看。

`bubble-gold-draft.json`保存阅读全文与包含代码后手工写出的 29 条冒泡来源标注草稿及精确区间。它们还没有完成语义去重和跨来源身份复核，不能按 29 个独立验收事实计数。草稿区分固定轮数与提前退出版本，补充 n 的取值前提，避开未取得的图和未明确分布前提的平均交换频率。没有向开发重排实验传入本目录资料。

`bfs-source-quality-draft.json`记录另一项范围复核：文字说起点先标灰，但所示代码省略这一步。在 FIFO、初始全白且允许起点自环的构造测试中，该代码重复处理起点并改写其距离和前驱；普通双向边控制测试正常。不能因此声称它在原文的无自环单词阶梯图上必然出错，也不能把代码泛化成适用于任意图。这是来源质量与边界标注准备，不是 EduFlow 的失败运行或正式验收结论。

`preparation/`保存本次提取、冒泡标注和 BFS 来源复核脚本，均从仓库根目录运行。提取时使用专用 parser Python，设置 `NLTK_DATA=agent/.cache/nltk_data`，并把 `.cache/tesseract-runtime`及本机 Poppler bin 加到**该进程**的 PATH；脚本把原主环境依赖作为低优先级导入路径，未调用模型服务。`runtime-receipt.json`记录官方发布摘要、语言数据固定提交与解包方式。Tesseract 安装器没有执行；7-Zip 用 MSI `/a`源提取模式取得解包工具。此本地准备不等于部署、恢复或完整运行时验证通过。

`erickson-acquisition.json`记录四个文件全部取得的结果。`wiki-acquisition.json`记录第二集合早期候选的网络取得失败；失败候选未纳入 inventory，不应算作资料来源或正例。

来源与许可：[Runestone pythonds](https://github.com/RunestoneInteractive/pythonds/tree/946c02ed651768bc99ea9751961fabd20bb8194d)、[Jeff Erickson Algorithms](https://jeffe.web.engr.illinois.edu/teaching/algorithms/index.html)。
