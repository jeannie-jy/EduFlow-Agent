import hashlib
import json
import sys
from collections import deque
from pathlib import Path

sys.path.insert(0, "agent")
from services.teaching_evidence import digest

base = Path("agent/evals/datasets/teaching_independent_candidates_20261013")
sid = "ImplementingBreadthFirstSearch"
doc = json.loads((base / "canonical" / (sid + ".document.json")).read_text(encoding="utf-8"))
text = doc["sections"]["section:1"]

def span(quote):
    assert text.count(quote) == 1
    start = text.index(quote)
    return {"source_id": sid, "locator": "section:1", "start": start,
            "end": start + len(quote), "quote": quote}

start = text.index("    def bfs(start):")
end = text.index('            current.color = "black"', start) + len('            current.color = "black"')
quoted_code = text[start:end]
code = "\n".join(line[4:] for line in quoted_code.splitlines())
dequeued = []

class Queue:
    def __init__(self):
        self.rows = deque()

    def enqueue(self, vertex):
        self.rows.append(vertex)

    def dequeue(self):
        row = self.rows.popleft()
        dequeued.append(row.key)
        return row

    def size(self):
        return len(self.rows)

class Vertex:
    def __init__(self, key):
        self.key = key
        self.color = "white"
        self.distance = None
        self.previous = None
        self.neighbors = []

    def get_neighbors(self):
        return self.neighbors

# Execute only the source-reviewed BFS function above, with explicit FIFO
# and initial-white stubs. No external package or generated model code runs.
namespace = {"Queue": Queue}
exec(compile(code, "source_reviewed_bfs_listing", "exec"), namespace)
a, b = Vertex("s"), Vertex("v")
a.neighbors, b.neighbors = [b], [a]
namespace["bfs"](a)
assert dequeued == ["s", "v"] and a.distance == 0 and a.previous is None
control = {"edges": [["s", "v"], ["v", "s"]], "dequeue_sequence": list(dequeued),
           "source_final_distance": a.distance, "source_final_previous": None}
dequeued.clear()
a = Vertex("s")
a.neighbors = [a]
namespace["bfs"](a)
assert dequeued == ["s", "s"] and a.distance == 1 and a.previous is a
receipt = {
    "status": "partial_source_quality_review_not_frozen_acceptance",
    "source_id": sid, "document_sha256": digest(doc), "reviewer_type": "self_source_review",
    "code_sha256": hashlib.sha256(code.encode()).hexdigest(),
    "issue": "Listing 2 omits marking start gray before enqueue, although the prose says it does. Generalizing this listing to a graph with a self-loop at the source fails; this is not a demonstrated defect for the intended loop-free word-ladder graph.",
    "evidence": [span("All the vertices are initialized to white when they are\nconstructed."),
                 span("BFS begins at the starting vertex ``start`` and paints it gray to\nshow that it is currently being explored."), span(quoted_code)],
    "control": control,
    "counterexample": {"conditional_runtime": "FIFO Queue; all vertices initially white; self-loop allowed; fields and getters as listed",
                       "edges": [["s", "s"]], "dequeue_sequence": dequeued,
                       "source_final_distance": a.distance, "source_final_previous": a.previous.key,
                       "previous_pointer_cycle": True, "example_provenance": "constructed source-review witness, not from the chapter"},
    "annotation_action": "Do not generalize the unmodified listing to self-loop graphs while claiming source distance zero, unique start processing or acyclic predecessors. Distinguish word-ladder scope, prose-level algorithm and listing-level claims; source discrepancy can support a boundary case.",
    "complete_source_quality_review": False, "formal_acceptance_passed": False, "provider_calls": 0,
}
(base / "bfs-source-quality-draft.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(receipt["counterexample"], indent=2))
