"""Explicit source-reviewed annotations. No model calls or retrieval experiments."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from evals.graders.evidence_spans import validate_gold

BASE = Path(__file__).resolve().parents[1]
inventory = json.loads((BASE / "inventory.json").read_text(encoding="utf-8"))
documents = {row["source_id"]: json.loads((BASE / row["canonical_path"]).read_text(encoding="utf-8"))
             for row in inventory["sources"]}
facts = []


def span(sid, first, last=None, *, after=None):
    text = documents[sid]["sections"]["section:1"]
    offset = text.index(after) if after else 0
    start = text.index(first, offset)
    end = text.index(last, start) + len(last) if last else start + len(first)
    return {"source_id": sid, "locator": "section:1", "start": start, "end": end, "quote": text[start:end]}


def add(identity, statement, *evidence):
    facts.append({"gold_fact_id": identity, "statement": statement,
                  "evidence_groups": [[part] for part in evidence]})


# Same meaning across implementations has ONE identity. Variant-specific
# statements retain their function/file scope; no universal promise is inferred.
B = "bubble_sort"
R = "bubble_sort_recursive"
add("bubble.adjacent", "The iterative bubble sort compares adjacent elements, not arbitrary distant pairs.",
    span(B, "comparing each pair of adjacent elements and swapping them"))
add("bubble.pass_max", "A full pass moves the next-largest unsorted element to its position at the end.",
    span(B, '"bubbling" the next-largest unsorted element into its correct', "position at the end of the collection"))
add("bubble.ascending_identity", "The iterative function returns the same mutable collection sorted in ascending order.",
    span(B, ":param collection: some mutable ordered collection", ":return: the same collection ordered in ascending order"))
add("bubble.comparable", "The comparison protocol used by this file requires a less-than operation.",
    span(B, "class Comparable(Protocol):", "def __lt__(self, other: Any, /) -> bool: ..."))
add("bubble.strict_swap", "The iterative implementation swaps the neighboring pair only when the right element is strictly less than the left.",
    span(B, "if collection[j + 1] < collection[j]:", "collection[j], collection[j + 1] = collection[j + 1], collection[j]"))
add("bubble.shrink", "Its iterative inner range shrinks as the reversed outer index decreases.",
    span(B, "for i in reversed(range(length)):", "for j in range(i):"))
add("bubble.flag_reset", "The iterative swap flag is reset to false at the start of each pass.",
    span(B, "for i in reversed(range(length)):", "swapped = False"))
add("bubble.no_swap_stop", "The iterative function breaks out when the current pass performed no swap.",
    span(B, "if not swapped:\n            break  # Stop iteration if the collection is sorted."))
add("bubble.best", "The documented linear best case is an already sorted input with the early-exit optimization.",
    span(B, "Time complexity: O(n) best case (already sorted, thanks to the", "early-exit optimization), O(n^2) average and worst case."))
add("bubble.average_worst", "The iterative implementation documents O(n^2) average and worst-case time.",
    span(B, "early-exit optimization), O(n^2) average and worst case."))
add("bubble.auxiliary", "The iterative sort documents constant auxiliary space because it sorts in place.",
    span(B, "Space complexity: O(1) auxiliary (sorts in place)."))
add("bubble.empty", "The iterative function's documented empty-list result is an empty list.",
    span(B, ">>> bubble_sort_iterative([])\n    []"))
add("bubble.singleton", "The iterative function leaves a one-element list unchanged.",
    span(B, ">>> bubble_sort_iterative([56])\n    [56]"))
add("bubble.duplicates", "The iterative duplicate-valued example preserves the multiplicity of repeated values while sorting.",
    span(B, ">>> bubble_sort_iterative([0, 5, 2, 3, 2])\n    [0, 2, 2, 3, 5]"))
add("bubble.negative", "The iterative negative-integer example is sorted in numerical ascending order.",
    span(B, ">>> bubble_sort_iterative([-2, -45, -5])\n    [-45, -5, -2]"))
add("bubble.strings", "The iterative example sorts the supplied lowercase strings into alphabetical order.",
    span(B, ">>> bubble_sort_iterative(['z', 'a', 'y', 'b', 'x', 'c'])", "['a', 'b', 'c', 'x', 'y', 'z']"))
add("bubble.mixed_numbers", "The documented iterable accepts comparable mixed integer and floating-point values.",
    span(B, ">>> bubble_sort_iterative([1, 3.3, 5, 7.7, 2, 4.4, 6])", "[1, 2, 3.3, 4.4, 5, 6, 7.7]"))
add("bubble.incomparable", "An integer and a string in the iterative example cause TypeError rather than a valid sorted result.",
    span(B, '>>> bubble_sort_iterative([1, "a"])', "TypeError: '<' not supported between instances of 'str' and 'int'"))
add("bubble.full_recursive_pass", "The recursive function in bubble_sort.py scans the full collection on each recursive call.",
    span(B, "for i in range(length - 1):", "if collection[i + 1] < collection[i]:"))
add("bubble.full_recursive_stop", "That full-list recursive variant recurses on the same collection only if its pass made a swap.",
    span(B, "return collection if not swapped else bubble_sort_recursive(collection)"))
add("bubble.recursive_stack", "For the full-list recursive variant, the documented constant sorting workspace excludes worst-case linear call-stack space.",
    span(B, "Space complexity: O(1) auxiliary for the sort itself (sorts in place),", "though the recursion adds O(n) call-stack frames in the worst case."))
add("bubble.case_order", "The full-list recursive string example places uppercase letters before the supplied lowercase letters.",
    span(B, ">>> bubble_sort_recursive(['a', 'Z', 'B', 'C', 'A', 'c'])", "['A', 'B', 'C', 'Z', 'a', 'c']"))
add("bubble.prefix_base", "The separate bubble_sort_recursive.py variant returns its input immediately when the list has at most one element.",
    span(R, "n = len(arr)\n    if n <= 1:\n        return arr"))
add("bubble.prefix_no_swap", "The separate prefix-recursive variant also returns its current list immediately after a swap-free pass.",
    span(R, "if not swapped:\n        return arr"))
add("bubble.prefix_recurse", "After a swapping pass, the separate recursive file sorts a sliced prefix and appends the last element, unlike the full-list recursive call.",
    span(R, "return [*bubble_sort_recursive(arr[:-1]), arr[-1]]"),
    span(B, "return collection if not swapped else bubble_sort_recursive(collection)"))
add("bubble.prefix_copy", "The separate recursive file constructs a new result list on its recursive-return branch, so its interface cannot be described as always returning the original list object.",
    span(R, "return [*bubble_sort_recursive(arr[:-1]), arr[-1]]"))
add("bubble.prefix_mutation", "Before constructing the recursive result, that separate variant can mutate adjacent positions of the supplied list.",
    span(R, "if arr[i + 1] < arr[i]:", "swapped = True"))
add("bubble.prefix_example", "The separate recursive example explicitly sorts the supplied fruit-name strings.",
    span(R, '>>> bubble_sort_recursive(["banana", "apple", "cherry"])', "['apple', 'banana', 'cherry']"))
add("bubble.prefix_empty", "In the separate recursive variant the small-input guard precedes the scanning loop.",
    span(R, "if n <= 1:", "for i in range(n - 1):"))
add("bubble.benchmark_not_result", "The file contains timeit benchmark instructions and formats measured times, rather than a fixed recorded measurement for this machine.",
    span(B, "timer_iterative = timeit(", 'print(f"Processing time (iterative): {timer_iterative:.5f}s for {num_runs:,} runs")'))

F, D, P = "BreadthFirstPaths", "BreadthFirstDirectedPaths", "breadth_first_search"
add("bfs.edge_distance", "BreadthFirstPaths finds minimum edge-count paths from one source or a source set in an undirected graph.",
    span(F, "shortest paths (number of edges)", "to every other vertex in an undirected graph."))
add("bfs.directed_scope", "BreadthFirstDirectedPaths handles paths in a digraph; this is distinct from the undirected Graph interface.",
    span(D, "finding shortest paths (number of edges)", "to every other vertex in the digraph."),
    span(F, "to every other vertex in an undirected graph."))
add("bfs.constructor_bound", "The Java BFS implementation documents worst-case constructor time Theta(V+E), with V vertices and E edges.",
    span(F, "The constructor takes &Theta;", "is the number of edges."))
add("bfs.space", "The Java BFS implementation documents Theta(V) extra storage excluding the graph itself.",
    span(F, "It uses &Theta;(<em>V</em>) extra space (not including the graph)."))
add("bfs.marked", "The marked array records whether a source-to-vertex path has been found.",
    span(F, "private boolean[] marked;  // marked[v] = is there an s-v path"))
add("bfs.predecessor", "The edgeTo array records the preceding vertex on a shortest source-to-vertex path.",
    span(F, "private int[] edgeTo;      // edgeTo[v] = previous edge on shortest s-v path"))
add("bfs.distance_storage", "The distTo array stores the number of edges in a shortest path, rather than edge-weight sums.",
    span(F, "private int[] distTo;      // distTo[v] = number of edges shortest s-v path"))
add("bfs.unreached_infinity", "Before single-source BFS, all distance entries are set to Integer.MAX_VALUE.",
    span(F, "private static final int INFINITY = Integer.MAX_VALUE;"),
    span(F, "for (int v = 0; v < graph.V(); v++)\n            distTo[v] = INFINITY;", after="private void bfs(Graph graph, int s)"))
add("bfs.source_start", "The source is assigned distance zero, marked and enqueued before the single-source BFS loop.",
    span(F, "distTo[s] = 0;", "queue.enqueue(s);", after="private void bfs(Graph graph, int s)"))
add("bfs.queue_loop", "Java BFS removes the next queued vertex and examines its adjacency iterable until the queue is empty.",
    span(F, "while (!queue.isEmpty()) {", "for (int w : graph.adj(v)) {"))
add("bfs.first_discovery", "A neighbor is processed by this Java discovery branch only if it is not already marked.",
    span(F, "if (!marked[w]) {", "queue.enqueue(w);"))
add("bfs.distance_increment", "On discovery, a neighbor's distance is its predecessor's distance plus one.",
    span(F, "distTo[w] = distTo[v] + 1;"))
add("bfs.mark_before_queue", "Java BFS sets a discovered neighbor's marker before enqueueing it.",
    span(F, "marked[w] = true;\n                    queue.enqueue(w);"))
add("bfs.multi_sources", "The multi-source overload initializes every supplied source as marked with distance zero and enqueues all of them before traversal.",
    span(F, "for (int s : sources) {", "queue.enqueue(s);", after="private void bfs(Graph graph, Iterable<Integer> sources)"))
add("bfs.multi_minimum", "The multi-source constructor computes shortest paths from any one of the supplied source vertices.",
    span(F, "Computes the shortest path between any one of the source vertices", "and every other vertex in {@code graph}."))
add("bfs.has_path", "hasPathTo first validates the queried vertex and then returns its marked state.",
    span(F, "public boolean hasPathTo(int v) {", "return marked[v];"))
add("bfs.unreachable_distance", "distTo returns Integer.MAX_VALUE when the vertex has no source path.",
    span(F, "(or {@code Integer.MAX_VALUE} if there is no such path)"))
add("bfs.unreachable_path", "pathTo returns null for an unreachable vertex instead of fabricating a path.",
    span(F, "if (!hasPathTo(v)) return null;", after="public Iterable<Integer> pathTo(int v)"))
add("bfs.path_vertices", "The Java BFS path API returns an iterable sequence of vertices.",
    span(F, "@return the sequence of vertices on a shortest path, as an Iterable"))
add("bfs.path_reconstruction", "BFS path recovery follows edgeTo backwards until reaching a zero-distance source and pushes that source too.",
    span(F, "for (x = v; distTo[x] != 0; x = edgeTo[x])", "path.push(x);\n        return path;"))
add("bfs.path_not_constant", "The pathTo implementation performs predecessor-chain traversal; the class-level constant-time instance-method wording must not be applied literally to arbitrary-length path recovery.",
    span(F, "Each instance method takes &Theta;(1) time."),
    span(F, "for (x = v; distTo[x] != 0; x = edgeTo[x])", "path.push(x);\n        return path;"))
add("bfs.vertex_bounds", "Java BFS rejects vertex indices below zero or at least V with IllegalArgumentException.",
    span(F, "if (v < 0 || v >= V)", 'throw new IllegalArgumentException("vertex " + v + " is not between 0 and " + (V-1));'))
add("bfs.null_sources", "The source iterable is rejected when it is null.",
    span(D, "if (vertices == null) {", 'throw new IllegalArgumentException("argument is null");'))
add("bfs.empty_sources", "The Java multi-source input is rejected if it contains no vertices.",
    span(D, "if (vertexCount == 0) {", 'throw new IllegalArgumentException("zero vertices");'))
add("bfs.null_source_member", "A null member inside the Java sources iterable is rejected separately from a null iterable.",
    span(D, "if (v == null) {", 'throw new IllegalArgumentException("vertex is null");'))
add("bfs.directed_display", "The directed example displays paths with arrows rather than the undirected example's hyphens.",
    span(D, "3 to 1 (3):  3->2->0->1"), span(F, "0 to 3 (2):  0-2-3"))
add("bfs.python_fifo", "The Python Graph.bfs uses queue.Queue as a FIFO queue.",
    span(P, "# create a first in first out queue", "queue: Queue = Queue()"))
add("bfs.python_return_set", "The Python bfs method returns the visited vertex set, not an ordered shortest-path sequence.",
    span(P, "def bfs(self, start_vertex: int) -> set[int]:"), span(P, "return visited"))
add("bfs.python_directed_edges", "The Python add_edge appends only from_vertex to to_vertex; it does not automatically insert a reverse adjacency entry.",
    span(P, "if from_vertex in self.vertices:", "self.vertices[from_vertex] = [to_vertex]"))
add("bfs.python_missing_key", "The Python BFS directly indexes self.vertices[vertex], so a reached vertex needs its own adjacency entry for this implementation.",
    span(P, "for adjacent_vertex in self.vertices[vertex]:", "if adjacent_vertex not in visited:"))
add("bfs.python_start_visit", "The Python source is added to visited before it enters the queue.",
    span(P, "visited.add(start_vertex)\n        queue.put(start_vertex)"))
add("bfs.python_repeat_edges", "The Python example contains duplicate inserted edges, while membership in visited prevents repeated discovery of the same neighbor.",
    span(P, ">>> g.add_edge(0, 1)\n        >>> g.add_edge(0, 1)"),
    span(P, "if adjacent_vertex not in visited:", "visited.add(adjacent_vertex)"))
add("bfs.python_self_loop", "The Python example includes a self-loop, and an already visited adjacent vertex is not enqueued by the discovery branch.",
    span(P, ">>> g.add_edge(3, 3)"), span(P, "if adjacent_vertex not in visited:", "visited.add(adjacent_vertex)"))
add("bfs.edge_optimality", "The undirected BFS checker tests the edge inequality distTo[w] <= distTo[v]+1 for reachable endpoints.",
    span(F, "// check that for each edge v-w dist[w] <= dist[v] + 1", "// provided v is reachable from s"))
add("bfs.parent_tightness", "The BFS checker requires each reachable non-source predecessor edge to satisfy equality with a distance increment of one.",
    span(F, "// check that v = edgeTo[w] satisfies distTo[w] = distTo[v] + 1", "if (distTo[w] != distTo[v] + 1) {"))

J, U, Q = "DijkstraSP", "DijkstraUndirectedSP", "dijkstra"
add("dijkstra.scope", "DijkstraSP solves single-source shortest paths in an edge-weighted digraph with nonnegative weights.",
    span(J, "single-source shortest paths problem in edge-weighted digraphs", "where the edge weights are non-negative."))
add("dijkstra.binary_heap", "The Java DijkstraSP documentation specifies a binary-heap implementation.",
    span(J, "This implementation uses <em>Dijkstra's algorithm</em> with a", "<em>binary heap</em>."))
add("dijkstra.extra_space", "Java DijkstraSP documents Theta(V) extra space excluding the supplied graph.",
    span(J, "It uses &Theta;(<em>V</em>) extra space (not including the", "edge-weighted digraph)."))
add("dijkstra.arithmetic", "The Java correctness statement assumes no floating-point rounding error or arithmetic overflow.",
    span(J, "This correctly computes shortest paths if all arithmetic performed is", "without floating-point rounding error or arithmetic overflow."))
add("dijkstra.integer_condition", "The stated sufficient arithmetic condition is integer edge weights and no intermediate result exceeding 2^52.",
    span(J, "This is the case if all edge weights are integers", "intermediate results exceeds 2<sup>52</sup>."))
add("dijkstra.intermediate_bound", "The Java documentation bounds intermediate sums by V times the maximum edge weight C.",
    span(J, "results are sums of edge weights, they are bounded by <em>V C</em>,", "weight of any edge."))
add("dijkstra.negative_scan", "The Java constructor scans every graph edge for a negative weight before running the shortest-path loop.",
    span(J, "for (DirectedEdge e : digraph.edges()) {", 'throw new IllegalArgumentException("edge " + e + " has negative weight");'))
add("dijkstra.initial_infinity", "Java Dijkstra initializes all vertex distances to positive infinity before setting the source distance.",
    span(J, "for (int v = 0; v < digraph.V(); v++)", "distTo[s] = 0.0;"))
add("dijkstra.initial_queue", "The initial indexed priority queue contains the source with its zero distance.",
    span(J, "pq = new IndexMinPQ<Double>(digraph.V());", "pq.insert(s, distTo[s]);"))
add("dijkstra.extract_min", "The Java main loop removes the minimum-priority vertex and relaxes its outgoing edges.",
    span(J, "while (!pq.isEmpty()) {", "relax(e);"))
add("dijkstra.strict_relax", "A directed edge changes distance and predecessor only when the candidate sum is strictly smaller.",
    span(J, "if (distTo[w] > distTo[v] + e.weight()) {", "edgeTo[w] = e;"))
add("dijkstra.decrease_or_insert", "After an improvement, the indexed queue decreases an existing key or inserts a vertex absent from the queue.",
    span(J, "if (pq.contains(w)) pq.decreaseKey(w, distTo[w]);", "else                pq.insert(w, distTo[w]);"))
add("dijkstra.last_edge", "The directed Java predecessor array stores the last DirectedEdge, not just an integer parent vertex.",
    span(J, "private DirectedEdge[] edgeTo;    // edgeTo[v] = last edge on shortest s->v path"))
add("dijkstra.unreachable_distance", "The Java distance API returns positive infinity for an unreachable destination.",
    span(J, "{@code Double.POSITIVE_INFINITY} if no such path"))
add("dijkstra.reachability_test", "Java hasPathTo defines reachability by distance being less than positive infinity.",
    span(J, "public boolean hasPathTo(int v) {", "return distTo[v] < Double.POSITIVE_INFINITY;"))
add("dijkstra.path_edges", "The Java path API returns an iterable of edges, in contrast with BFS's iterable of vertices.",
    span(J, "as an iterable of edges, and {@code null} if no such path"),
    span(F, "@return the sequence of vertices on a shortest path, as an Iterable"))
add("dijkstra.unreachable_path", "The Java path method returns null immediately when hasPathTo is false.",
    span(J, "if (!hasPathTo(v)) return null;", after="public Iterable<DirectedEdge> pathTo(int v)"))
add("dijkstra.directed_recover", "Directed path recovery repeatedly follows the from-vertex of the stored edge while pushing edges on a stack.",
    span(J, "for (DirectedEdge e = edgeTo[v]; e != null; e = edgeTo[e.from()]) {", "path.push(e);"))
add("dijkstra.vertex_bounds", "The Java Dijkstra API validates that a queried vertex lies between zero inclusive and V exclusive.",
    span(J, "if (v < 0 || v >= V)", 'throw new IllegalArgumentException("vertex " + v + " is not between 0 and " + (V-1));'))
add("dijkstra.source_check", "The Java optimality checker requires source distance zero and a null source predecessor edge.",
    span(J, "if (distTo[s] != 0.0 || edgeTo[s] != null) {", 'System.err.println("distTo[s] and edgeTo[s] inconsistent");'))
add("dijkstra.edge_inequality", "The checker requires every directed edge to satisfy distTo[w] <= distTo[v]+weight.",
    span(J, "// check that all edges e = v->w satisfy distTo[w] <= distTo[v] + e.weight()", "if (distTo[v] + e.weight() < distTo[w]) {"))
add("dijkstra.tree_tightness", "A selected shortest-path-tree edge must be tight: predecessor distance plus edge weight equals destination distance.",
    span(J, "// check that all edges e = v->w on SPT satisfy distTo[w] == distTo[v] + e.weight()", "if (distTo[v] + e.weight() != distTo[w]) {"))
add("dijkstra.undirected_endpoint", "The undirected variant obtains the other endpoint using e.other(v), rather than using directed from/to endpoints.",
    span(U, "private void relax(Edge e, int v) {", "int w = e.other(v);"),
    span(J, "private void relax(DirectedEdge e) {", "int v = e.from(), w = e.to();"))
add("dijkstra.undirected_recover", "The undirected recovery loop updates its current vertex to the opposite endpoint of each predecessor edge.",
    span(U, "for (Edge e = edgeTo[v]; e != null; e = edgeTo[x]) {", "x = e.other(x);"))
add("dijkstra.undirected_graph", "DijkstraUndirectedSP accepts an EdgeWeightedGraph, while DijkstraSP accepts an EdgeWeightedDigraph.",
    span(U, "public DijkstraUndirectedSP(EdgeWeightedGraph G, int s) {"),
    span(J, "public DijkstraSP(EdgeWeightedDigraph digraph, int s) {"))
add("dijkstra.python_initial_heap", "The Python target-cost function begins with one heap entry (0, start) and an empty visited set.",
    span(Q, 'heap: list[tuple[int, str]] = [(0, start)]', "visited: set[str] = set()"))
add("dijkstra.python_costs", "The Python function initializes a best-known-cost dictionary with only the source mapped to zero.",
    span(Q, "costs: dict[str, int] = {start: 0}"))
add("dijkstra.python_stale", "The Python function skips a popped heap entry when that vertex has already been visited.",
    span(Q, "cost, u = heapq.heappop(heap)", "visited.add(u)"))
add("dijkstra.python_target_return", "The Python function returns the target cost when that target is popped and marked, instead of computing every vertex's path API.",
    span(Q, "visited.add(u)\n        if u == end:\n            return cost"))
add("dijkstra.python_visited_neighbor", "The Python neighbor loop skips already visited neighbor vertices.",
    span(Q, "for v, c in graph[u]:", "if v in visited:\n                continue"))
add("dijkstra.python_accumulation", "The Python candidate cost adds the edge cost to the accumulated source-to-current cost.",
    span(Q, "next_cost = cost + c"))
add("dijkstra.python_improve", "Only a strictly cheaper candidate updates costs[v] and pushes a new heap tuple in the Python implementation.",
    span(Q, 'if next_cost < costs.get(v, float("inf")):', "heapq.heappush(heap, (next_cost, v))"))
add("dijkstra.python_no_path", "The Python function returns -1 when the heap empties without reaching the requested target.",
    span(Q, "// At the end, if destination d is not reachable, return -1"),
    span(Q, "    return -1"))
add("dijkstra.queue_variant", "The Python implementation pushes cost/vertex tuples after improvements, whereas the Java indexed queue uses decreaseKey for an existing vertex.",
    span(Q, "costs[v] = next_cost\n                heapq.heappush(heap, (next_cost, v))"),
    span(J, "if (pq.contains(w)) pq.decreaseKey(w, distTo[w]);"))
add("dijkstra.python_examples", "In the Python G2 example the documented E-to-F result is 3, consistent with its explicit E-to-F edge of weight 3.",
    span(Q, '>>> dijkstra(G2, "E", "F")\n    3'), span(Q, '"E": [("B", 1), ("F", 3)]'))
add("dijkstra.python_adjacency", "The Python implementation expects an adjacency mapping from each processed vertex to (neighbor, cost) pairs.",
    span(Q, "def dijkstra(graph: dict[str, list[tuple[str, int]]], start: str, end: str) -> int:"),
    span(Q, "for v, c in graph[u]:"))
add("dijkstra.python_no_guard", "The Python function body contains no Java-style all-edge negative-weight validation; its heap loop must not be treated as an unrestricted negative-edge correctness guarantee.",
    span(Q, "heap: list[tuple[int, str]]", "    return -1"),
    span(J, "for (DirectedEdge e : digraph.edges()) {", 'throw new IllegalArgumentException("edge " + e + " has negative weight");'))
add("dijkstra.path_not_constant", "DijkstraSP.pathTo traverses a predecessor chain, so the class comment's constant-time method wording does not describe arbitrary-length path reconstruction.",
    span(J, "Each instance method takes &Theta;(1) time."),
    span(J, "for (DirectedEdge e = edgeTo[v]; e != null; e = edgeTo[e.from()]) {", "path.push(e);"))

add("bubble.benchmark_input_copy", "Each iterative timeit trial receives unsorted[:] so the measured calls do not keep sorting the same already-mutated list object.",
    span(B, '"bubble_sort_iterative(unsorted[:])", globals=globals(), number=num_runs'))
add("bfs.edge_reachability", "The undirected BFS checker requires adjacent vertices to agree on whether they are reachable from the source.",
    span(F, "if (hasPathTo(v) != hasPathTo(w)) {", 'StdOut.println("edge " + v + "-" + w);'))
add("dijkstra.unreachable_consistency", "For a non-source vertex, the Java checker rejects a null predecessor edge combined with a finite distance.",
    span(J, "if (v == s) continue;", 'System.err.println("distTo[] and edgeTo[] inconsistent");'))
add("dijkstra.undirected_incidence", "The undirected checker rejects a predecessor edge that is not incident to the vertex it is supposed to lead into.",
    span(U, "if (w != e.either() && w != e.other(e.either())) return false;"))

# Source-aware semantic review, not string deduplication. Retain the rejected
# draft identities so a later reader can audit why they were not counted.
EXCLUDED = {
    "bubble.prefix_empty": "Subsumed by prefix_base: same at-most-one guard, not an independent fact.",
    "bubble.prefix_example": "String comparability already retained; a second fruit-name example does not add a concept.",
    "bfs.python_start_visit": "Source visited-before-enqueue ordering is already covered by source_start; no new independent condition.",
    "dijkstra.queue_variant": "Comparison repeats decrease_or_insert and python_improve without a new independent claim.",
    "bubble.benchmark_not_result": "Absence of this machine's recorded timing belongs to boundary evaluation, not positive fact count.",
}


def main():
    reviewed = [fact for fact in facts if fact["gold_fact_id"] not in EXCLUDED]
    validate_gold(reviewed, documents)
    assert len({fact["gold_fact_id"] for fact in facts}) == len(facts)
    assert len({fact["statement"] for fact in facts}) == len(facts)
    output = BASE / "reviewed-facts.json"
    with output.open("x", encoding="utf-8") as stream:
        json.dump({"reviewer_type": "self_source_review", "premises_checked": True,
            "identity_dedup_checked": True, "facts": reviewed, "provider_calls": 0,
            "semantic_dedup_exclusions": EXCLUDED,
            "semantic_review_note": "Variant-specific facts are scoped; generic operations are not duplicated by source.",
            "excluded_claims": ["All instance methods take constant time: pathTo loops contradict blanket wording",
                "Unrestricted negative-edge correctness for Python dijkstra.py",
                "O(1) total space for recursive implementations including recursion/slicing",
                "Unqualified constructor Theta(E log V) when E=0 and vertex initialization still occurs",
                "Python Graph.bfs works for dangling adjacency keys without an exception"]}, stream, ensure_ascii=False, indent=2)
    print(json.dumps({"facts": len(reviewed), "topics": {prefix:sum(f['gold_fact_id'].startswith(prefix+'.') for f in reviewed)
        for prefix in ('bubble','bfs','dijkstra')}, "provider_calls": 0}))


if __name__ == "__main__":
    main()
