"""Shared fact-bound presentation contract for initial and batched generation."""

from services.evidence_positions import bound_position

FACT_PRESENTATION_RULE = (
    "事实包逐帧对齐约束：先选本帧fact_ids，再确定标题、代码高亮、图形和状态；"
    "这些内容必须解释同一个操作时刻。不要用算法结束状态展示首次发现、条件判断或入队顺序。"
    "状态编译器只能保证计算一致，不能替你判断教学步骤。"
    "若事实讲的是操作先后，优先用对应代码行和操作步骤示意；"
    "若使用执行状态，应明确标出该状态位于操作之前、之后或一次邻接扫描之后，"
    "不能让单一结束快照冒充中间变化。"
    "严格按已复核目标组织内容，不因主题是算法就增加完整执行示例、完成总结或额外必教问题。"
    "确需的构造例子必须明确标记，不能冒充资料原例，也不能替代原题所问步骤。"
    "表格、公式、图形和状态也必须受本帧事实与引用支持；不能让旁白保留缺口而公式擅自给出保证。"
    "原文或教师未给出的具体数字与状态须在画面中显式标为教学构造，不混淆原容器长度与递归处理范围。"
    "E/R来源编号及fact_id仅用于指定的内部引用字段，不把这些编号列入教学表格、公式或解释文字；"
    "面向学习者的资料引用由服务端统一生成。"
    "引用规范、缺证提示、文档示例未实际执行等交付说明用普通文字表达，"
    "不把它们转写为数学不等式、等价式或条件蕴含。"
    "每项可见用途、接口功能和因果关系也须由本帧选中的事实支持；"
    "若事实未提供，不因别处源码相关就补写到表格或状态中。"
    "同一帧需要展示多个步骤时，fact_ids须覆盖每个步骤，不能仅选择最后一步的事实却展示完整过程。"
    "若并列展示代码与步骤表，两者须覆盖同一组操作。表中有一步无法在代码块逐字展示时，"
    "只用有引用的步骤表，或把该步单独成帧，不能让不完整的代码块看起来展示了完整过程。"
    "教师只要求解释源码时，优先使用带引用的源码或步骤表；没有证据支持的运行快照留空。"
    "来源文件名、路径与版本属于引用信息，不能作为可编辑参数。只有教师要求交互或计划包含模拟时才创建交互参数。"
    "只有本帧摘录能证实顺序时才使用序号或先后措辞，独立语句的并列摘录本身不能证明顺序。"
    "‘如果依据不足则保留缺口’是条件交付规则，不意味着一定存在缺口；"
    "仅展示事实包已标明的缺失组件，不另设一致性、覆盖完整性等未被请求的问题并声称缺证。"
)


def presentation_evidence(pack, sources):
    """Send only the accepted facts and excerpts needed to build frames."""
    catalog = {(row.get("source_id"), row.get("version"), str(row.get("chunk_id"))): row
               for row in sources}
    facts = []
    for fact in pack.get("facts", []):
        excerpts = []
        for ref in fact["evidence_refs"]:
            excerpt = {key: ref[key] for key in ("title", "locator", "quote")}
            source = catalog.get((ref["source_id"], ref["version"], str(ref["chunk_id"])))
            if position := bound_position(source, ref):
                excerpt["canonical_position"] = position
            excerpts.append(excerpt)
        facts.append({key: fact[key] for key in ("fact_id", "statement", "goal_ids")}
                     | {"component_ids": fact.get("component_ids", []), "excerpts": excerpts})
    return {"facts": facts, "missing_goal_ids": pack.get("missing_goal_ids", []),
            "missing_component_ids": pack.get("missing_component_ids", [])}
