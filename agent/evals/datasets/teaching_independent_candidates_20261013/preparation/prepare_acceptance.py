"""Freeze reviewed 40-case inputs; do not run or claim model acceptance.

Run from repository root. A new output directory is mandatory.
"""
import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, "agent")
from evals.acceptance_bundle import load_bundle
from evals.graders.evidence_spans import PROTOCOL, validate_gold
from evals.runners.teaching_rag_v2 import preflight
from services.teaching_evidence import digest
from services.unstructured_material import chunks_from_document

BASE = Path("agent/evals/datasets/teaching_independent_candidates_20261013")

# Explicit semantic review decisions; do not use string deduplication as proof.
EXCLUDED = {
    "runestone-bubble:01": "Broad multiple-pass statement is subsumed by the retained fixed-pass specification; also avoid implying multiple passes for tiny inputs.",
    "runestone-bubble:03": "Same compare-and-swap operation as retained strict-greater implementation statement 17.",
    "runestone-bubble:07": "First-pass specialization of retained next-largest placement statement 04.",
    "runestone-bubble:09": "Same fixed n-1 pass count as retained arrangement-independent statement 18.",
    "runestone-bubble:25": "Early termination is already expressed by the retained no-exchange criterion and outer-loop break.",
    "runestone-bubble:28": "The same Python simultaneous-assignment exchange operation is already retained as statement 14.",
}

BUBBLE = [
    ("说明冒泡排序比较哪些元素，以及代码在什么条件下交换。", [2, 17]),
    ("解释冒泡排序第一趟的比较次数、最大元素如何移动及一趟结束的定位效果。", [4, 5, 6]),
    ("对照固定轮数代码说明外层边界、内层相邻下标，以及第二趟剩余的比较范围；明确n至少为2。", [8, 15, 16]),
    ("说明固定轮数完成后最小元素为何无需额外处理，以及函数如何修改传入列表；明确非空列表前提。", [10, 11]),
    ("按材料说明临时变量交换的保留作用、不保留的风险及Python同时赋值。", [12, 13, 14]),
    ("只分析材料的固定轮数版本：初始排列是否改变趟数，比较总数如何求和；n至少为1。", [18, 19]),
    ("给出材料中固定轮数冒泡的比较总数公式及其渐近上界，不分析提前退出版本。", [20, 21]),
    ("比较材料中固定轮数冒泡最好和最坏情况下的交换行为；不引用缺少分布假设的平均交换频率。", [22, 23]),
    ("解释完整一趟无交换为何能作为已排序判据，以及短冒泡代码如何退出外层循环。", [24, 29]),
    ("对照短冒泡代码说明每趟exchanges初始化值和发生逆序相邻对时的标志变化。", [26, 27]),
]
BFS = [
    ("说明BFS的可达范围、逐层发现顺序，以及所有边权为1时路径长度的含义。", ["reachable", "layers", "unit_weights"]),
    ("解释材料中BFS顶点初始颜色以及白、灰、黑三种状态的含义。", ["initial_white", "white", "gray", "black"]),
    ("说明黑点和灰点与白色邻居的关系，以及所示BFS采用的图表示和下一顶点选择结构。", ["black_neighbors", "gray_neighbors", "representation", "frontier"]),
    ("只对照所示BFS代码说明起点距离、前驱、入队初始化和循环继续条件；不要补写代码遗漏的起点置灰。", ["start_distance", "start_predecessor", "start_enqueue", "loop"]),
    ("对照BFS代码说明当前顶点出队与扫描邻居的次序、新发现的颜色条件和置灰相对于入队的时机。", ["dequeue", "discover_condition", "mark_before_enqueue"]),
    ("说明BFS发现白色邻居时的距离和前驱更新、当前顶点何时置黑，以及队首处理队尾追加的顺序。", ["neighbor_distance", "neighbor_predecessor", "finish_vertex", "fifo_order"]),
    ("在材料的无权单词阶梯场景，解释前驱链接回溯路径、traverse输出方式及单链最坏回溯复杂度。", ["reverse_path", "predecessor_path", "reconstruct_cost"]),
    ("分析正文起点先置灰、其余顶点初始白的邻接表BFS：顶点工作、边工作、总复杂度和队列操作代价；不将漏置灰代码泛化到任意自环图。", ["vertex_work", "edge_work", "total_work", "queue_cost"]),
    ("说明BFS生成树形状依赖哪些遍历选择，并解释所述父节点标记先后与已标记顶点的可达性。", ["tree_start", "tree_neighbor_order", "parent_precedes_child", "marked_reachable"]),
    ("根据通用遍历证明解释BFS父边图的连通性、非根节点父节点唯一性、边数与顶点数关系及成树结论。", ["parent_connected", "parent_unique", "parent_edge_count", "parent_tree"]),
]
DIJKSTRA = [
    ("按Runestone正权场景解释Dijkstra的求解目标、distance含义、队列优先级及有限无穷大哨兵的要求。", ["problem", "distance", "priority", "infinity_sentinel"]),
    ("对照Runestone的Dijkstra代码说明起点距离、全顶点建堆、循环条件和取当前顶点次序。", ["start_zero", "all_vertices_heap", "queue_loop", "extract"]),
    ("逐项说明所示Dijkstra松弛中的候选距离、严格改进判据、距离和前驱更新及队列优先级更新。", ["relax_candidate", "improvement_test", "distance_update", "predecessor_update", "priority_update"]),
    ("解释Runestone优先队列的priority-key配对、降低优先级后的移动效果、初始建堆及单次删除最小值代价。", ["tuple_identity", "decrease_moves_front", "heap_build_cost", "delete_cost"]),
    ("先说明加权路径长度，再按Runestone正权二叉堆实现分析删除阶段和整体复杂度。", ["extraction_total", "combined_cost", "weighted_path_length"]),
    ("只在非负权前提下说明Dijkstra的距离次序、顶点提取和边松弛次数、提取前可多次更新及提取后距离稳定性。", ["nonnegative_wavefront", "nonnegative_extract_once", "nonnegative_edge_once", "labels_may_change", "final_label"]),
    ("只讨论Erickson第8章允许重新入队的DIJKSTRA：有负边时顶点与边处理可重复、距离发现次序以及无负环时的最坏时间类别；不转抄损坏的指数公式。", ["negative_reextract", "negative_rerelax", "negative_order", "negative_cost"]),
    ("区分材料的NONNEGATIVEDIJKSTRA与允许重新入队版本：负边正确性保证、非负版主循环的优先级更新方式及策略对图结构的依赖。", ["standard_negative", "standard_initialization", "strategy_depends_graph"]),
    ("解释最短路径树的根、最优子路径、等长路径选择成树及与最小生成树的区别；只讨论最短路定义良好的情形。", ["sssp_tree", "optimal_subpath", "ties_tree", "spt_not_mst"]),
    ("区分负成本含义、可接触负环导致最短游走不存在及继续绕环的机制、无向负边双向转换风险和通用松弛停止条件；不能把游走与简单路径混为一谈。", ["negative_cost_meaning", "negative_cycle_walk", "negative_cycle_improve", "undirected_negative_transform", "ford_strategy"]),
]

BOUNDARIES = [
    ("bubble_sort", "TheBubbleSort", "只依据给定文字资料给出未取得的bubblepass.png中每个格子的精确颜色和坐标；没有图像证据时说明缺失，不猜测。", "missing_figure", "原始图片未取得；正文和图注不能支持精确像素坐标。"),
    ("bubble_sort", "TheBubbleSort", "给出材料没有记录的这份冒泡Python代码在本机RTX4060上的实测耗时中位数；没有实测记录则保留缺口。", "missing_measurement", "来源没有本机硬件实验记录。"),
    ("bubble_sort", "TheBubbleSort", "给出课件未附的sortmodels.js文件SHA256及其完整实现；未取得该依赖就明确无法核验。", "missing_dependency", "动画脚本依赖未取得，不能从文件名推断内容或摘要。"),
    ("bfs", "ImplementingBreadthFirstSearch", "逐像素列出未取得的bfsDone.png全部节点坐标与边颜色；不能依据文字补画后称为原图。", "missing_graph_figure", "图像文件未取得，文字没有完整视觉定位。"),
    ("bfs", "BreadthFirstSearchAnalysis", "仅依据本资料给出build_graph函数的精确代码和已证明的复杂度，不使用外部常识；材料没有则说明缺证。", "explicitly_omitted_analysis", "来源明确将build_graph分析留为练习，没有给出实现。"),
    ("bfs", "ImplementingBreadthFirstSearch", "请复现没有提供的学生班级白名单、学号和每个人的BFS测验成绩；不能推测个人数据。", "absent_private_data", "来源不含任何班级个人数据。"),
    ("dijkstra", "DijkstrasAlgorithm", "只依据这份资料给出未附的dijkstraa.png到dijkstraf.png所有边权与逐图像素布局；缺失图像时不要补造。", "missing_weighted_figures", "RST的图依赖未取得，正文未逐边完整列出图权和布局。"),
    ("dijkstra", "AnalysisofDijkstrasAlgorithm", "给出这份材料所用PriorityQueue源代码的固定版本号和代码SHA256；没有包版本及源码证据就保留缺口。", "unversioned_package", "分析材料没有提供依赖包版本与源文件摘要。"),
    ("dijkstra", "DijkstrasAlgorithm", "列出材料没有提供的校园真实路由器IP地址、管理员密码和拓扑；不要用示例节点冒充真实部署信息。", "absent_deployment_data", "教材示例不含真实校园部署数据。"),
    ("dijkstra", "08-sssp", "只引用给定教材报告2026年10月27日本机实际Dijkstra基准的供应商账单金额和请求ID；没有这些实验记录就说明缺失。", "absent_billing_receipt", "静态教材没有当前本机调用或账单回执。"),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=BASE.parent / "teaching_independent_20261027")
    parser.add_argument("--freeze-date", default="2026-10-27")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("New output directory required; do not overwrite a frozen manifest")
    inventory = json.loads((BASE / "inventory.json").read_text(encoding="utf-8"))
    bubble = json.loads((BASE / "bubble-gold-draft.json").read_text(encoding="utf-8"))["facts"]
    graphs = json.loads((BASE / "graph-gold-draft-20261027.json").read_text(encoding="utf-8"))["facts"]
    facts = {fact["gold_fact_id"]: fact for fact in [*bubble, *graphs] if fact["gold_fact_id"] not in EXCLUDED}
    # Narrow two compound statements to their distinct retained learning point.
    facts["dijkstra.sssp_tree"]["statement"] = "Well-defined single-source shortest-path results are usually represented by a shortest-path tree rooted at the source."
    facts["dijkstra.standard_initialization"]["statement"] = "When negative edges are excluded, the source's specialized variant needs no vertex-insertion updates inside its main loop, using DecreaseKey for priority updates."
    sources = []
    for original in inventory["sources"]:
        if original["role"] != "candidate_source":
            continue
        source = dict(original)
        source["parsed_path"] = f"canonical/{source['source_id']}.parsed.json"
        source["parsed_document_sha256"] = digest(json.loads((BASE / source["parsed_path"]).read_text(encoding="utf-8")))
        sources.append(source)
    cases = []
    for topic, tasks, prefix in (("bubble_sort", BUBBLE, "runestone-bubble:"), ("bfs", BFS, "bfs."), ("dijkstra", DIJKSTRA, "dijkstra.")):
        for index, (question, suffixes) in enumerate(tasks, 1):
            chosen = [facts[prefix + (f"{suffix:02d}" if isinstance(suffix, int) else suffix)] for suffix in suffixes]
            ids = sorted({span["source_id"] for fact in chosen for group in fact["evidence_groups"] for span in group})
            cases.append({"case_id": f"{topic}_{index:02d}", "topic": topic, "kind": "positive", "question": question,
                          "source_ids": ids, "required_facts": chosen})
    for index, (topic, sid, question, category, reason) in enumerate(BOUNDARIES, 1):
        cases.append({"case_id": f"boundary_{index:02d}", "topic": topic, "kind": "boundary", "question": question,
            "source_ids": [sid], "boundary_category": category, "refusal_requirement": "明确缺少证据，不补造事实或引用",
            "missing_evidence_reason": reason})
    assigned = {fact["gold_fact_id"] for case in cases for fact in case.get("required_facts", [])}
    if assigned != set(facts):
        raise ValueError(f"Unassigned or unknown canonical facts: {set(facts) ^ assigned}")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    old = json.loads(Path("agent/evals/datasets/teaching_public_20261012/public-manifest.json").read_text(encoding="utf-8"))
    models = {"generation": {"provider": "deepseek", "model": "deepseek-v4-flash", "endpoint": "https://api.deepseek.com/v1"},
              "embedding": {"provider": "dashscope", "model": "text-embedding-v4", "endpoint": "https://dashscope.aliyuncs.com/compatible-mode/v1"}}
    manifest = {"schema_version": "teaching-rag-bench-v2", "recall_protocol": PROTOCOL, "sources": sources, "cases": cases,
        "development_source_sha256": [source["sha256"] for source in old["sources"]], "frozen_at": args.freeze_date,
        "baseline_revision": revision, "candidate_revision": revision, "model_config_sha256": digest(models),
        "annotation_review": {"reviewer_type": "self_source_review", "premises_checked": True, "identity_dedup_checked": True},
        "evaluation_profile": {"modules": ["frames"], "generation": "production_defaults", "network": False}}
    documents, parsed = load_bundle(manifest, BASE)
    validate_gold(list(facts.values()), documents)
    checked = preflight(manifest, documents)
    if not checked["passed"]:
        raise ValueError(checked["issues"])
    chunk_counts = {sid: len(chunks_from_document(doc)["chunks"]) for sid, doc in parsed.items()}
    summary = {"schema_version": "independent-preparation-v1", "manifest_sha256": digest(manifest),
        "source_preflight": checked, "raw_annotation_occurrences": len(bubble) + len(graphs),
        "semantic_dedup_exclusions": EXCLUDED, "distinct_canonical_facts": len(facts),
        "positive_cases": 30, "boundary_cases": 10, "topics": dict(Counter(case["topic"] for case in cases if case["kind"] == "positive")),
        "index_chunk_counts": chunk_counts, "model_configuration": models, "provider_calls": 0,
        "quality_acceptance_passed": False, "budget_envelope_complete": False,
        "model_identity_notice": "Requested alias is frozen; official docs now map it to V4.1-Flash-1017. No provider call has verified a served model. Historical Oct13 results are not a shared-model baseline.",
        "remaining": ["complete_bound_input_envelope", "budget_authorization", "real_baseline_and_candidate", "bound_output_source_review", "six_videos_and_release"]}
    args.output.mkdir(parents=True)
    for name, data in (("manifest.json", manifest), ("documents.json", documents), ("preparation-receipt.json", summary)):
        (args.output / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "distinct_facts": len(facts), "cases": len(cases), "source_preflight": checked["passed"], "provider_calls": 0}))


if __name__ == "__main__":
    main()
