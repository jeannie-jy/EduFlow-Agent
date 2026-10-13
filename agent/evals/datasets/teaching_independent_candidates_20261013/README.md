# 独立验收来源候选，尚未冻结

已取得并校验 7 份候选来源，来自两个资料集合。`inventory.json`记录原始 URL、授权依据、文件长度及 SHA256。Runestone pythonds 的五份 RST 固定在上游提交 `946c02ed651768bc99ea9751961fabd20bb8194d`，按 CC BY-NC-SA 4.0 用于个人非商业评测；保留许可和作者说明。Jeff Erickson 的两章 Algorithms 教材按作者页面的 CC BY 4.0 说明取得，保留作者页面与扉页。原文件未修改。

这些资料未参与开发调参。本目录已完成取得、字节校验及五份 RST 规范文本提取；尚未完成两份 PDF 规范文本、全部来源质量复核、100 个独立事实标注、40 任务设计、模型配置和版本冻结或正式预检。不得将 `prior_development_use:false`、下载成功或文件哈希当作质量验收完成。

当前 `canonical/`保存五份 RST 通过现有 `structured-v3`管线取得的规范文本和完整解析结构。`extraction-receipt.json`绑定原始来源、规范文本摘要、解析器版本与警告。RST 中缺失的图依赖尚未补齐，不能据此回答图形专属问题。两份 PDF 的真实解析仍失败：主环境先缺少 pi-heif 和 unstructured-inference；在专用 `.cache/pdf-parser-venv`装好锁定的本地 PDF 依赖并使用项目已有 NLTK 数据后，失败已定位为 `TesseractNotFoundError`。本地 PDF fast/回退 OCR 运行时尚不完整，未生成可用于冻结的 PDF 规范文本。

`bubble-gold-draft.json`保存阅读全文与包含代码后手工写出的 29 条冒泡来源标注草稿及精确区间。它们还没有完成语义去重和跨来源身份复核，不能按 29 个独立验收事实计数。草稿区分固定轮数与提前退出版本，补充 n 的取值前提，避开未取得的图和未明确分布前提的平均交换频率。没有向开发重排实验传入本目录资料。

`erickson-acquisition.json`记录四个文件全部取得的结果。`wiki-acquisition.json`记录第二集合早期候选的网络取得失败；失败候选未纳入 inventory，不应算作资料来源或正例。

来源与许可：[Runestone pythonds](https://github.com/RunestoneInteractive/pythonds/tree/946c02ed651768bc99ea9751961fabd20bb8194d)、[Jeff Erickson Algorithms](https://jeffe.web.engr.illinois.edu/teaching/algorithms/index.html)。
