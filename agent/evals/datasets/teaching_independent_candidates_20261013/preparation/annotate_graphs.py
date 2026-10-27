"""Explicit source-reviewed spans, not model-generated gold or automatic fact counting.

Run from the repository root. Original snapshots and earlier draft files stay unchanged.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "agent")
from evals.graders.evidence_spans import validate_gold
from services.teaching_evidence import digest

BASE = Path("agent/evals/datasets/teaching_independent_candidates_20261013")
DOCS = {path.name.removesuffix(".document.json"): json.loads(path.read_text(encoding="utf-8"))
        for path in (BASE / "canonical").glob("*.document.json")}
FACTS = []


def span(sid, locator, quote):
    text = DOCS[sid]["sections"][locator]
    if text.count(quote) != 1:
        raise ValueError(f"Nonunique or absent reviewed quote: {sid}:{quote}")
    start = text.index(quote)
    return {"source_id": sid, "locator": locator, "start": start, "end": start + len(quote), "quote": quote}


def add(fid, statement, sid, quote, locator="section:1", also=()):
    evidence = [span(sid, locator, quote), *(span(*item) for item in also)]
    FACTS.append({"gold_fact_id": fid, "statement": statement,
                  "evidence_groups": [[item] for item in evidence]})


B = "ImplementingBreadthFirstSearch"
A = "BreadthFirstSearchAnalysis"
D = "DijkstrasAlgorithm"
T = "AnalysisofDijkstrasAlgorithm"

add("bfs.reachable", "BFS explores the vertices reachable from its starting vertex.", B,
    "Given a starting vertex :math:`s` of a graph :math:`G`, a breadth\nfirst search proceeds by exploring edges in the graph to find all the\nvertices in :math:`G` for which there is a path from :math:`s`.")
add("bfs.layers", "BFS finds all vertices at distance k before any vertex at distance k+1.", B,
    "it finds *all* the\nvertices that are a distance :math:`k` from :math:`s` before it\nfinds *any* vertices that are a distance :math:`k+1`.")
add("bfs.initial_white", "The described Vertex objects are initially white.", B,
    "All the vertices are initialized to white when they are\nconstructed.")
add("bfs.white", "A white vertex is undiscovered.", B, "A white vertex is an undiscovered vertex.")
add("bfs.gray", "A newly discovered vertex is colored gray.", B,
    "When a vertex is\ninitially discovered it is colored gray")
add("bfs.black", "A completely explored vertex is colored black.", B,
    "when BFS has completely\nexplored a vertex it is colored black.")
add("bfs.black_neighbors", "In the described color invariant, a black vertex has no white neighbors.", B,
    "once a vertex is\ncolored black, it has no white vertices adjacent to it.")
add("bfs.gray_neighbors", "A gray vertex may still have white neighbors to explore.", B,
    "A gray node, on\nthe other hand, may have some white vertices adjacent to it, indicating\nthat there are still additional vertices to explore.")
add("bfs.representation", "The presented BFS listing uses an adjacency-list graph representation.", B,
    "The breadth-first search algorithm shown in :ref:`Listing 2 <lst_wordbucket2>` below uses the\nadjacency list graph representation we developed earlier.")
add("bfs.frontier", "The presented BFS uses a Queue to choose the next vertex to explore.", B,
    "In addition it uses a ``Queue``,\na crucial point as we will see, to decide which vertex to explore next.")
add("bfs.start_distance", "The BFS listing initializes the start distance to zero.", B, "        start.distance = 0")
add("bfs.start_predecessor", "The BFS listing initializes the start predecessor to None.", B, "        start.previous = None")
add("bfs.start_enqueue", "The BFS listing creates a queue and enqueues the start before its loop.", B,
    "        vert_queue = Queue()\n        vert_queue.enqueue(start)")
add("bfs.loop", "The BFS listing continues processing while its queue is nonempty.", B,
    "        while vert_queue.size() > 0:")
add("bfs.dequeue", "Each BFS loop iteration dequeues the current vertex before scanning its neighbors.", B,
    "            current = vert_queue.dequeue()\n            for neighbor in current.get_neighbors():")
add("bfs.discover_condition", "The BFS listing discovers only neighbors whose color is white.", B,
    '            for neighbor in current.get_neighbors():\n                if neighbor.color == "white":')
add("bfs.mark_before_enqueue", "A white neighbor is colored gray before it is enqueued in the presented BFS listing.", B,
    '                if neighbor.color == "white":\n                    neighbor.color = "gray"\n                    neighbor.distance = current.distance + 1\n                    neighbor.previous = current\n                    vert_queue.enqueue(neighbor)')
add("bfs.neighbor_distance", "The listing assigns a discovered neighbor the current distance plus one.", B,
    "                    neighbor.distance = current.distance + 1")
add("bfs.neighbor_predecessor", "The listing makes the current vertex the newly discovered neighbor's predecessor.", B,
    "                    neighbor.previous = current")
add("bfs.finish_vertex", "The listing marks the current vertex black after its neighbor loop.", B,
    '                    vert_queue.enqueue(neighbor)\n            current.color = "black"')
add("bfs.fifo_order", "The described queue processes vertices from the front and appends new neighbors at the end.", B,
    "The\nnext step is to begin to systematically explore vertices at the front of\nthe queue.", also=[(B, "section:1",
    "``neighbor`` is added to the end of a queue.")])
add("bfs.reverse_path", "The displayed traverse function prints a vertex and then repeatedly follows previous links.", B,
    "    def traverse(starting_vertex):\n        current = starting_vertex\n        while current:\n            print(current.key)\n            current = current.previous")
add("bfs.predecessor_path", "In the described word-ladder BFS tree, following predecessor arrows leads back to the root along a shortest word ladder.", B,
    "We can start at any vertex in the breadth-first\nsearch tree and follow the predecessor arrows back to the root to find\nthe shortest word ladder from any word back to FOOL.")
add("bfs.reconstruct_cost", "Following predecessor links along a single-chain worst case takes O(V) time.", A,
    "The worst case for this would be if the graph was a\nsingle long chain. In this case traversing through all of the vertices\nwould be :math:`O(|V|)`.")
# These bounds refer to the prose-corrected initialization, not an arbitrary
# self-loop graph run through the listing that omits start.color = gray.
INIT = (B, "section:1", "BFS begins at the starting vertex ``start`` and paints it gray to\nshow that it is currently being explored.")
add("bfs.vertex_work", "With the described gray-start initialization and initial-white vertices, the BFS while loop processes at most V vertices.", A,
    "the ``while`` loop is executed,\nat most, one time for each vertex in the graph (up to :math:`|V|` iterations).", also=[INIT])
add("bfs.edge_work", "Under the described BFS discovery discipline, the adjacency scans account for O(E) work.", A,
    "This gives us :math:`O(|E|)` for the\n``for`` loop.", also=[INIT, (B, "section:1",
    "The breadth-first search algorithm shown in :ref:`Listing 2 <lst_wordbucket2>` below uses the\nadjacency list graph representation we developed earlier.")])
add("bfs.total_work", "With the described initialization and adjacency lists, BFS has O(V+E) running time.", A,
    "Combining the two loops gives us :math:`O(|V| + |E|)`.", also=[INIT, (B, "section:1",
    "The breadth-first search algorithm shown in :ref:`Listing 2 <lst_wordbucket2>` below uses the\nadjacency list graph representation we developed earlier.")])
add("bfs.unit_weights", "When every edge has weight one, a path's length is its number of edges and BFS solves the shortest-path special case.", "08-sssp",
    "In the simplest special case of the shortest path problem, all edges have weight 1,\nand the length of a path is just the number of edges. This special case can be\nsolved by a species of our generic graph-traversal algorithm called breadth-first\nsearch.", "page:6")
add("bfs.queue_cost", "The textbook queue-based traversal uses constant-time insertion and deletion operations.", "05-graphs",
    "Queues support insertions (push) and\ndeletions (pull) in O(1) time each", "page:16")
add("bfs.tree_start", "The exact BFS spanning-tree shape depends on the starting vertex.", "05-graphs",
    "the exact shape of\na breadth-first spanning tree depends on the start vertex and on the order that\nneighbors are visited in the for loop (+)", "page:16")
add("bfs.tree_neighbor_order", "The exact BFS spanning-tree shape can depend on the neighbor visitation order.", "05-graphs",
    "the exact shape of\na breadth-first spanning tree depends on the start vertex and on the order that\nneighbors are visited in the for loop (+)", "page:16")

POSITIVE = (D, "section:1", "It is important to note that Dijkstra’s algorithm works only when the\nweights are all positive.")
add("dijkstra.problem", "For the source's positive-weight setting, Dijkstra computes shortest paths from one start to all vertices.", D,
    "Dijkstra’s algorithm is an iterative\nalgorithm that provides us with the shortest path from one particular\nstarting node to all other nodes in the graph.", also=[POSITIVE])
add("dijkstra.distance", "The distance field stores the current smallest known total path weight from the start.", D,
    "The ``distance`` instance variable will contain the current total weight of\nthe smallest weight path from the start to the vertex in question.")
add("dijkstra.priority", "The presented priority queue orders vertices using their distance values.", D,
    "The value that is used to determine the order of the objects in\nthe priority queue is ``distance``.")
add("dijkstra.infinity_sentinel", "The source permits a distance sentinel larger than every real distance in the particular problem.", D,
    "Theoretically you would set ``distance`` to\ninfinity, but in practice we just set it to a number that is larger than\nany real distance we would have in the problem we are trying to solve.")
add("dijkstra.start_zero", "The shown Dijkstra listing sets the starting distance to zero.", D, "      start.distance = 0")
add("dijkstra.all_vertices_heap", "The shown all-vertices implementation heapifies a distance-vertex pair for every graph vertex.", D,
    "      pq.heapify([(v.distance, v) for v in graph])")
add("dijkstra.queue_loop", "The shown Dijkstra implementation loops while its priority queue is nonempty.", D,
    "      while pq:")
add("dijkstra.extract", "An iteration deletes a queue entry to obtain the current vertex before scanning its neighbors.", D,
    "         distance, current_v = pq.delete()\n         for next_v in current_v.get_neighbors():")
add("dijkstra.relax_candidate", "The tentative neighbor cost equals the current distance plus the connecting edge weight.", D,
    "               new_distance = current_v.distance + current_v.get_neighbor(next_v)")
add("dijkstra.improvement_test", "The listing updates a neighbor only when the candidate distance is strictly smaller.", D,
    "               if new_distance < next_v.distance:")
add("dijkstra.distance_update", "A successful relaxation stores the improved distance at the neighbor.", D,
    "               if new_distance < next_v.distance:\n                  next_v.distance = new_distance")
add("dijkstra.predecessor_update", "A successful relaxation changes the neighbor's predecessor to the current vertex.", D,
    "                  next_v.previous = current_v")
add("dijkstra.priority_update", "After a successful relaxation, the listing changes the neighbor's queue priority to the improved distance.", D,
    "                  pq.change_priority(next_v, new_distance)")
add("dijkstra.tuple_identity", "The presented PriorityQueue stores priority-key pairs and uses a key matching the graph vertex's key.", D,
    "First, the ``PriorityQueue`` class stores\ntuples of (priority, key) pairs. This is an important point,\nbecause Dijkstra's algorithm requires the key in the priority queue to match\nthe key of the vertex in the graph.")
add("dijkstra.decrease_moves_front", "Reducing an already queued vertex's distance moves it toward the queue front.", D,
    "this method is used when the distance to a vertex that\nis already in the queue is reduced,\nand thus the vertex is moved toward the front of the queue.")
add("dijkstra.heap_build_cost", "For the all-vertices implementation described in the source, building the initial priority queue takes O(V) time.", T,
    "building the priority queue takes :math:`O(|V|)` time\nsince we initially add every vertex in the graph to the priority queue.")
add("dijkstra.delete_cost", "In the analyzed heap implementation, deleting one minimum takes O(log V) time.", T,
    "each call to\n``delete`` takes :math:`O(\\log{|V|})` time.")
add("dijkstra.extraction_total", "In the analyzed positive-weight all-vertices implementation, the deletion phase takes O(V log V) time.", T,
    "Taken together, that part of\nthe loop and the calls to ``delete`` take :math:`O(|V| \\times \\log{|V|})`.", also=[POSITIVE])
add("dijkstra.combined_cost", "In the analyzed positive-weight heap implementation, the stated combined running time is O((V+E) log V).", T,
    "So the combined running time is\n:math:`O((|V|+|E|) \\times \\log{|V|}).`", also=[POSITIVE])
add("dijkstra.weighted_path_length", "A weighted path's length is the sum of its edge weights.", "05-graphs",
    "Define the length of a path to be the sum of the weights of its edges.", "page:17")
add("dijkstra.nonnegative_wavefront", "With no negative-weight edges, the textbook's Dijkstra traversal visits vertices in increasing distance order.", "08-sssp",
    "Dijkstra’s algorithm is particularly well-behaved when the input graph has no\nnegative-weight edges. In this setting, the algorithm intuitively expands a\nwavefront outward from the source vertex s, passing over vertices in increasing\norder of their distance from s, similarly to breadth-first search.", "page:14")
NONNEGATIVE = ("08-sssp", "page:15", "If G has no negative-weight edges, each vertex of G is EXTRACTed\nfrom the priority queue at most once.")
add("dijkstra.nonnegative_extract_once", "With no negative-weight edges, each vertex is extracted at most once in the textbook algorithm.", *NONNEGATIVE[:1], NONNEGATIVE[2], NONNEGATIVE[1])
add("dijkstra.nonnegative_edge_once", "With no negative-weight edges, each vertex is scanned at most once and each edge relaxed at most once.", "08-sssp",
    "each vertex is scanned at most once,\nand thus that each edge is relaxed at most once.", "page:15", also=[NONNEGATIVE])
add("dijkstra.labels_may_change", "Before extraction, a Dijkstra distance label can improve multiple times even with nonnegative edges.", "08-sssp",
    "However, unlike in breadth-first\nsearch, each distance label dist(v) can change multiple times.", "page:15", also=[NONNEGATIVE])
add("dijkstra.final_label", "With no negative-weight edges, a vertex's distance label no longer changes after extraction.", "08-sssp",
    "After v is ExTRACTed\nfrom the priority queue, its distance label never changes.", "page:15", also=[NONNEGATIVE])
add("dijkstra.negative_reextract", "For the source's reinserting variant on graphs with negative edges, a vertex can be extracted repeatedly.", "08-sssp",
    "when the input graph has negative edges, the familiar\n“expanding wavefront” intuition is no longer accurate. The same vertex can be\nExTRAcTed multiple times", "page:17")
add("dijkstra.negative_rerelax", "For the source's reinserting variant with negative edges, the same edge can be relaxed repeatedly.", "08-sssp",
    "the same edge can be relaxed multiple times", "page:17", also=[("08-sssp", "page:17",
    "when the input graph has negative edges, the familiar\n“expanding wavefront” intuition is no longer accurate.")])
add("dijkstra.negative_order", "For the source's reinserting variant with negative edges, distances need not be found in increasing order.", "08-sssp",
    "distances might not be discovered in increasing order.", "page:17", also=[("08-sssp", "page:17",
    "when the input graph has negative edges, the familiar\n“expanding wavefront” intuition is no longer accurate.")])
add("dijkstra.negative_cost", "Without negative cycles but allowing negative edges, the source's reinserting DIJKSTRA has exponential worst-case time.", "08-sssp",
    "For graphs without negative cycles, but no other restrictions on edge weights,\nthe worst-case running time of DIJKSTRA is actually exponential.", "page:17")
add("dijkstra.standard_negative", "The source's NONNEGATIVEDIJKSTRA variant does not generally compute correct shortest paths on negative-edge graphs.", "08-sssp",
    "NONNEGATIVEDIJKSTRA does not correctly compute shortest paths\nin graphs with negative edges.", "page:16")
add("dijkstra.standard_initialization", "When negative edges are excluded in advance, the source simplifies Dijkstra by inserting every vertex initially and using only DecreaseKey in the main loop.", "08-sssp",
    "If we know in advance that our input graphs will never have negative edges,\nwe can simplify Dijkstra’s algorithm slightly, by INsERTing every vertex into the\npriority queue in the initialization phase, and then only calling DECREASEKEY in\nthe main loop", "page:16")
add("dijkstra.sssp_tree", "The single-source shortest-path problem asks for paths from one source to every vertex, usually represented by a tree rooted at that source.", "08-sssp",
    "single\nsource shortest path or SSSP problem: Find shortest paths from the source\nvertex s to every other vertex in the graph. This problem is usually solved by\nfinding a shortest path tree rooted at s that contains all the desired shortest\npaths.", "page:2")
add("dijkstra.optimal_subpath", "A subpath of a shortest path is itself a shortest path in the shortest-path setting described by the source.", "08-sssp",
    "any subpath of a shortest path is itself a shortest path.", "page:2")
add("dijkstra.ties_tree", "When several shortest paths exist, one can choose paths whose union forms a shortest-path tree.", "08-sssp",
    "If there are\nmultiple shortest paths to some vertices, we can always choose one shortest\npath to each vertex so that the union of the paths is a tree.", "page:2")
add("dijkstra.spt_not_mst", "The source distinguishes rooted directed shortest-path trees from unrooted undirected minimum spanning trees.", "08-sssp",
    "Shortest-path trees are\nrooted and directed; minimum spanning trees are unrooted and undirected.", "page:2")

add("bfs.parent_precedes_child", "In the described traversal, a vertex's parent is marked before that vertex.", "05-graphs",
    "The parent of v must be\nmarked before v is marked", "page:15")
add("bfs.marked_reachable", "Every vertex marked by the described traversal is reachable from the start.", "05-graphs",
    "every vertex marked by the algorithm is\nreachable from s", "page:15")
add("bfs.parent_connected", "The parent edges of the described traversal form a connected graph.", "05-graphs",
    "the set of all parent edges forms a connected graph.", "page:15")
add("bfs.parent_unique", "Every marked non-root vertex in the described traversal has one parent.", "05-graphs",
    "every marked node except s has a unique parent", "page:15")
add("bfs.parent_edge_count", "The traversal's parent-edge count is one less than the number of marked vertices.", "05-graphs",
    "the number of parent\nedges is exactly one less than the number of marked vertices.", "page:15")
add("bfs.parent_tree", "The described traversal's connected parent graph is a tree because each marked non-root vertex has one parent and there is one fewer edge than vertices.", "05-graphs",
    "the set of all parent edges forms a connected graph.\nBecause every marked node except s has a unique parent, the number of parent\nedges is exactly one less than the number of marked vertices. We conclude that\nthe parent edges form a tree.", "page:15")
add("dijkstra.negative_cost_meaning", "In the cost interpretation, a negative-weight transition can represent earning a profit.", "08-sssp",
    "negative-weight edges represent transitions with negative cost, or equivalently,\ntransitions that earn a profit.", "page:3")
WALKS = ("08-sssp", "page:3", "Technically, we should be discussing shortest walks here, rather than shortest paths")
add("dijkstra.negative_cycle_walk", "If a source-to-target walk can touch a negative cycle, there is no shortest source-to-target walk.", "08-sssp",
    "if\nat least one path from s to t touches a negative cycle, there is no shortest path\nfrom s to t.", "page:3", also=[WALKS])
add("dijkstra.negative_cycle_improve", "Going around a negative cycle one extra time makes a source-to-target walk that touches it shorter.", "08-sssp",
    "For any path from s to t that touches a negative cycle, there is\na shorter path from s to t that goes around the cycle one more time.", "page:3", also=[WALKS])
add("dijkstra.undirected_negative_transform", "Replacing an undirected negative edge with two oppositely directed edges creates a negative cycle.", "08-sssp",
    "We cannot simply replace every\nundirected edge with a pair of directed edges, because this would transform any\nnegative edge into a short negative cycle.", "page:3")
add("dijkstra.ford_strategy", "The generic relaxation strategy underlying the chapter repeatedly relaxes tense edges until none remain.", "08-sssp",
    "Repeatedly relax tense edges, until there are no more tense edges.", "page:5")
add("dijkstra.strategy_depends_graph", "The chapter cautions that a shortest-path relaxation strategy's efficiency and correctness depend on the input graph's structure.", "08-sssp",
    "the efficiency and correctness of each search\nstrategy depends on the structure of the input graph.", "page:6")

validate_gold(FACTS, DOCS)
OUT = BASE / "graph-gold-draft-20261027.json"
OUT.write_text(json.dumps({"status": "source_reviewed_draft_not_frozen", "reviewer_type": "self_source_review",
    "premises_checked": True, "identity_dedup_checked": False, "formal_preflight_passed": False,
    "document_bindings": {sid: digest(doc) for sid, doc in DOCS.items()}, "facts": FACTS,
    "limits": ["Semantic cross-source deduplication and case allocation pending; occurrences are not 100 distinct acceptance facts.",
               "PDF equation/code transcription differences are excluded except unchanged reviewed prose.",
               "BFS complexity is scoped to prose-corrected gray-start initialization; missing figures are excluded.",
               "Erickson reinserting DIJKSTRA and NONNEGATIVEDIJKSTRA are explicitly distinguished."],
    "provider_calls": 0}, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"output": str(OUT), "draft_occurrences": len(FACTS), "formal_acceptance": False}))
