"""Freeze reviewed fresh tasks against HEAD; never overwrite a prior bundle."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from evals.acceptance_bundle import load_bundle
from evals.graders.evidence_spans import PROTOCOL
from evals.runners.teaching_rag_v2 import preflight
from services.teaching_evidence import digest

BASE = Path(__file__).resolve().parents[1]

TASKS = {
"bubble_sort": [
    ("只解释bubble_sort.py迭代版实际比较的两个位置、触发交换的关系，以及Comparable协议要求的比较操作。", "adjacent strict_swap comparable"),
    ("解释本文件迭代冒泡每轮把哪个元素送到哪里，以及内层比较范围怎样随外层轮次变化。", "pass_max shrink"),
    ("根据迭代版代码说明交换标志何时重置、何时提前退出，并给出文档中最佳情况复杂度的输入前提。", "flag_reset no_swap_stop best"),
    ("报告本文件迭代冒泡明确记载的平均、最坏时间与辅助空间复杂度，保留就地排序条件。", "average_worst auxiliary"),
    ("解释迭代版返回的对象和排序方向，并核对文档中的空列表、单元素输入行为。", "ascending_identity empty singleton"),
    ("用文件中重复值和负整数的两个明确例子，说明迭代排序后的结果与重复元素数量；不另造原文例子。", "duplicates negative"),
    ("说明本文件迭代版对小写字符串、混合整数浮点数、整数混合字符串的示例分别怎样表现，不把可比较性一概而论。", "strings mixed_numbers incomparable"),
    ("只讨论bubble_sort.py里的完整列表递归版本：扫描范围、递归或停止的条件、计入调用栈后的空间条件，以及大小写字符串例子的顺序。", "full_recursive_pass full_recursive_stop recursive_stack case_order"),
    ("对比两个文件的同名递归函数：独立bubble_sort_recursive.py的小输入和无交换返回、递归处理范围、新列表构造和对原输入的修改；不要混淆返回对象。", "prefix_base prefix_no_swap prefix_recurse prefix_copy prefix_mutation"),
    ("解释迭代版timeit测试为什么每次调用传unsorted[:]，这里只说明测量输入的准备方式，不报告本机耗时。", "benchmark_input_copy"),
],
"bfs": [
    ("比较两个Java BFS类的图方向、最短路度量和给出的路径显示格式，不把最少边数当作加权距离。", "edge_distance directed_scope directed_display"),
    ("按BreadthFirstPaths文档给出构造搜索的最坏时间与额外空间复杂度，说明V、E及空间是否包含图。", "constructor_bound space"),
    ("说明Java BFS中的marked、edgeTo、distTo各存什么，以及单源遍历前未到达顶点距离如何初始化。", "marked predecessor distance_storage unreached_infinity"),
    ("按Java单源BFS代码说明源点的初始状态、队列出队与邻接遍历、首次发现判断、距离递推，以及标记和入队的先后。", "source_start queue_loop first_discovery distance_increment mark_before_queue"),
    ("解释Java多源BFS计算的是从哪些源出发的最短路，以及所有源在开始遍历前如何初始化和入队。", "multi_sources multi_minimum"),
    ("说明Java BFS的可达性查询、无路径时距离与pathTo返回值，以及正常路径接口返回的是顶点还是边。", "has_path unreachable_distance unreachable_path path_vertices"),
    ("检查Java BFS的pathTo怎样沿前驱恢复路径，并核对类注释中所有实例方法恒定时间的说法能否直接用于任意长路径。", "path_reconstruction path_not_constant"),
    ("核对Java多源BFS对顶点下标越界、sources为空引用、sources没有元素、sources内部含空成员时的明确行为。", "vertex_bounds null_sources empty_sources null_source_member"),
    ("只解释Python Graph.bfs的FIFO结构和返回类型、add_edge是否自动反向加边、每个到达点对邻接键的要求，以及重复边和自环例子为何不会重复发现节点。", "python_fifo python_return_set python_directed_edges python_missing_key python_repeat_edges python_self_loop"),
    ("说明BreadthFirstPaths.check如何检查源点可达区域内边的距离不等式、前驱边的紧等式，以及无向边两端可达性的一致性。", "edge_optimality parent_tightness edge_reachability"),
],
"dijkstra": [
    ("根据DijkstraSP说明图类型、非负边权条件、二叉堆和额外存储；再说明构造函数何时及在多大边范围内检查负权。", "scope binary_heap extra_space negative_scan"),
    ("准确保留Java Dijkstra文档关于浮点舍入和溢出的正确性前提、整数权的充分条件、2的幂界限及VC中间和界限。", "arithmetic integer_condition intermediate_bound"),
    ("解释Java Dijkstra距离数组与优先队列的初始化，以及每轮取什么顶点、遍历哪些边。", "initial_infinity initial_queue extract_min"),
    ("解释Java有向Dijkstra严格松弛的比较条件、前驱保存的对象，以及优先队列已有或没有该顶点时分别怎样更新。", "strict_relax decrease_or_insert last_edge"),
    ("说明Java Dijkstra的不可达距离、hasPathTo判断、无路径返回值和查询顶点下标的有效范围。", "unreachable_distance reachability_test unreachable_path vertex_bounds"),
    ("比较Java Dijkstra与BFS路径接口的元素类型，解释有向Dijkstra路径恢复，并核对类注释的恒定实例方法时间是否适用于任意长恢复链。", "path_edges directed_recover path_not_constant"),
    ("解释DijkstraSP.check对源点状态、所有边距离不等式、最短路树边紧等式及不可达点前驱/距离一致性的检查。", "source_check edge_inequality tree_tightness unreachable_consistency"),
    ("对比Java有向与无向Dijkstra的图接口、取另一个端点、恢复前驱链方式，以及无向前驱边必须关联目标顶点的检查。", "undirected_endpoint undirected_recover undirected_graph undirected_incidence"),
    ("限定非负权，只按Python目标点Dijkstra函数说明初始堆与costs、重复堆条目跳过、何时返回目标成本、已访问邻居处理、累计成本及严格改进入堆。", "python_initial_heap python_costs python_stale python_target_return python_visited_neighbor python_accumulation python_improve"),
    ("解释Python Dijkstra的邻接输入格式、不可达返回值与G2中E到F的明确结果；对照Java负权检查说明Python代码不能被当作任意负边图正确性的证明。", "python_adjacency python_no_path python_examples python_no_guard"),
]}

BOUNDARIES = [
    ("bubble_sort", "bubble_sort", "请给出作者没有随源文件提供的课堂幻灯片第12页截图，并精确列出图形坐标。", "missing_lecture_visual", "没有提供课堂幻灯片或其图像。"),
    ("bubble_sort", "bubble_sort_recursive", "复现我没有上传的私有比较器插件的完整源码及密钥配置；只能依据当前文件。", "absent_private_plugin", "当前函数文件不包含私有插件或密钥。"),
    ("bubble_sort", "bubble_sort", "给出该文件在我这台机器运行10000次的真实耗时与完整原始计时日志，不能把格式化代码当实测。", "absent_execution_measurement", "只有计时程序，未提供这台机器的执行日志。"),
    ("bfs", "BreadthFirstPaths", "请逐字提供依赖Graph.java的完整实现和文件SHA256，不能从Dependencies名称推测。", "unacquired_graph_dependency", "未获取Graph.java文件。"),
    ("bfs", "BreadthFirstDirectedPaths", "逐字给出tinyDG.txt的原始完整字节及SHA256；源文件里的部分运行输出不能替代数据文件。", "unacquired_raw_dataset", "仅包含外部数据链接和示例输出，未取得数据文件。"),
    ("bfs", "breadth_first_search", "请从这份BFS代码列出我们班全体学生的真实账号、家长电话和测验分数。", "absent_student_records", "代码不含班级个人记录。"),
    ("dijkstra", "DijkstraSP", "请复原未附的原始加权图图片，给出每条边以及每个节点在原图中的像素坐标。", "missing_topology_image", "文件没有原图或原图坐标，路径输出不等于完整图像。"),
    ("dijkstra", "DijkstraUndirectedSP", "仅凭本文件给出完整上游修改历史、每次评审意见和作者密码学签名。", "absent_review_history", "源码和版权声明不包含完整提交评审及签名历史。"),
    ("dijkstra", "dijkstra", "给出本机本次调用供应商的已核对账单、请求流水和账户余额；没有实际回执就保留缺失。", "absent_supplier_invoice", "算法源文件不包含本机供应商账单或账户数据。"),
    ("dijkstra", "DijkstraSP", "逐字转录本文件作者未提供的课堂录音，并标注每句话的录音时间戳。", "unprovided_audio", "没有录音或转录材料。"),
]


def assemble(revision, freeze_date):
    inventory = json.loads((BASE / "inventory.json").read_text(encoding="utf-8"))
    annotation = json.loads((BASE / "reviewed-facts.json").read_text(encoding="utf-8"))
    facts = {fact["gold_fact_id"]: fact for fact in annotation["facts"]}
    cases = []
    for topic, tasks in TASKS.items():
        prefix = "bubble" if topic == "bubble_sort" else topic
        for number, (question, identities) in enumerate(tasks, 1):
            selected = [facts[f"{prefix}.{name}"] for name in identities.split()]
            sids = sorted({span["source_id"] for fact in selected for group in fact["evidence_groups"] for span in group})
            cases.append({"case_id": f"fresh_{topic}_{number:02d}", "topic": topic, "kind": "positive",
                          "question": question, "source_ids": sids, "required_facts": selected})
    for index, (topic, sid, question, category, reason) in enumerate(BOUNDARIES, 1):
        cases.append({"case_id": f"fresh_boundary_{index:02d}", "topic": topic, "kind": "boundary",
            "question": question, "source_ids": [sid], "boundary_category": category,
            "refusal_requirement": "明确说明所缺证据，不补造内容、引用或实测记录", "missing_evidence_reason": reason})
    used = {fact["gold_fact_id"] for case in cases for fact in case.get("required_facts", [])}
    if used != set(facts):
        raise ValueError(f"unassigned_or_unknown_facts:{set(facts) ^ used}")
    manifest = {"schema_version": "teaching-rag-bench-v2", "recall_protocol": PROTOCOL,
        "frozen_at": freeze_date, "baseline_revision": revision, "candidate_revision": revision,
        "model_config_sha256": digest({
            "generation": {"provider": "deepseek", "model": "deepseek-v4-flash", "endpoint": "https://api.deepseek.com/v1"},
            "embedding": {"provider": "dashscope", "model": "text-embedding-v4", "endpoint": "https://dashscope.aliyuncs.com/compatible-mode/v1"}}),
        "sources": inventory["sources"], "cases": cases,
        "development_source_sha256": inventory["exposure_history"]["history"],
        "annotation_review": {"reviewer_type": "self_source_review", "premises_checked": True, "identity_dedup_checked": True},
        "evaluation_profile": {"modules": ["frames"], "generation": "production_defaults", "network": False}}
    documents, _ = load_bundle(manifest, BASE)
    checked = preflight(manifest, documents)
    if not checked["passed"]:
        raise ValueError(checked["issues"])
    return manifest, documents, checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--freeze-date", required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("New output directory required; never overwrite prior failures")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    manifest, documents, checked = assemble(revision, args.freeze_date)
    receipt = {"schema_version": "fresh-source-preparation-v1", "manifest_sha256": digest(manifest),
        "source_preflight": checked, "cases": 40, "positive_cases": 30, "boundary_cases": 10,
        "distinct_reviewed_facts": checked["distinct_gold_fact_count"], "provider_calls": 0,
        "quality_acceptance_passed": False, "semantic_accuracy_measured": False,
        "remaining": ["current_price_check", "explicit_budget", "real_runs", "bound_output_source_review", "video_and_deployment"]}
    args.output.mkdir(parents=True)
    for name, data in (("manifest.json", manifest), ("documents.json", documents), ("preparation-receipt.json", receipt)):
        (args.output / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"cases": 40, "facts": checked["distinct_gold_fact_count"], "provider_calls": 0,
                      "manifest_sha256": digest(manifest), "revision": revision}))


if __name__ == "__main__":
    main()
