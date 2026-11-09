"""Self source review inventory; not external human or model accuracy evidence.

Keys identify propositions within an implementation. Documentation assertions
and code statements have different truth conditions (the BFS print/return
discrepancy is intentional). Actual delivered claims must still be deduplicated
independently; multiple gold matches do not imply multiple delivered facts.
"""

KEYS = {
    "bfs_julia": (
        "docs.graph_kind", "signature.graph_type", "signature.source_default",
        "init.visited", "init.result", "init.queue", "source.enqueue", "source.mark_after_enqueue",
        "loop.nonempty", "loop.dequeue", "loop.append_result", "neighbor.index_range",
        "neighbor.expression", "neighbor.unvisited_guard", "neighbor.enqueue", "neighbor.mark",
        "neighbor.enqueue_before_mark", "example.adjacency_1", "example.adjacency_4", "example.adjacency_6",
        "example.call", "example.output_type", "example.output_sequence", "example.adjacency_2",
        "example.adjacency_3", "example.adjacency_5", "docs.algorithm_name", "docs.level_description",
        "docs.print_claim", "return.result",
    ),
    "BubbleSort_kotlin": (
        "signature.comparable_bound", "signature.array_type", "init.length", "docs.ascending",
        "loop.outer_range", "init.swapped", "loop.inner_range", "exit.no_swap",
        "swap.guard", "swap.mark", "swap.call_arguments", "swap.helper_assignment",
    ),
    "bubble_sort_typescript": (
        "signature.export", "signature.input_type", "signature.return_type", "return.array",
        "loop.outer_init", "loop.outer_guard", "loop.outer_update", "loop.inner_control",
        "swap.guard", "swap.temp", "swap.left_write", "swap.right_write",
        "docs.best_complexity", "docs.worst_complexity", "docs.average_complexity", "docs.example",
    ),
    "bubble_sort_julia": (
        "signature.vector_and_generic", "loop.outer_range", "init.flag", "loop.inner_range",
        "swap.guard", "swap.parallel_assignment", "swap.mark", "exit.guard", "exit.return_nothing",
    ),
    "dijkstra_julia": (
        "docs.graph_kind", "docs.prev_meaning", "docs.source_convention", "docs.unreachable_convention",
        "init.distance", "init.prev", "init.visited", "init.heap", "source.distance", "source.prev",
        "source.push", "loop.nonempty", "loop.pop", "loop.visited_skip", "loop.mark", "loop.neighbor_tuple",
        "relax.guard", "relax.distance", "relax.prev", "relax.push", "finish.sentinel_replace", "return.pair",
        "path.init", "path.unreachable_guard", "path.loop_guard", "path.append", "path.parent", "path.reverse",
    ),
    "dijkstra_typescript": (
        "import.priority_queue", "signature.graph_type", "signature.start_type", "signature.return_type",
        "queue.key_callback", "queue.capacity", "queue.comparator", "source.insert", "init.distance",
        "source.distance", "loop.nonempty", "loop.extract_node", "neighbor.tuple", "relax.candidate",
        "relax.guard", "relax.actual_queue_arguments", "relax.distance_write", "return.distances",
    ),
}


def bind_semantic_inventory(cases):
    statements = {sid: {} for sid in KEYS}
    for case in cases:
        for fact in case.get("required_facts", []):
            sid = fact["evidence_groups"][0][0]["source_id"]
            statements[sid].setdefault(fact["statement"], fact["gold_fact_id"])
    mapping = {}
    for sid, rows in statements.items():
        keys = KEYS[sid]
        assert len(rows) == len(keys) and len(set(keys)) == len(keys)
        for (statement, fid), key in zip(rows.items(), keys, strict=True):
            mapping[fid] = {"source_id": sid, "proposition": key, "statement": statement}
    return mapping
