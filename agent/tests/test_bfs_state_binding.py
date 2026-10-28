import json
from pathlib import Path

from adapters.manim_adapter import _graph_node_color
from schema.algorithm_trace import validate_algorithm_snapshot
from tools.algorithm_simulator import simulate_bfs
from tools.algorithm_trace_compiler import compile_algorithm_trace


def failure():
    return json.loads((Path(__file__).parent / "fixtures/algorithm_replays/bfs_queue_color_development.json").read_text(encoding="utf-8"))


def test_saved_development_failure_uses_one_state_for_queue_graph_and_table():
    raw = failure()
    assert raw["frames"][0]["state_snapshot"]["colors"]["POOL"] == "white"
    assert "bfs queued vertices must be gray" in validate_algorithm_snapshot(raw["frames"][0]["state_snapshot"])
    result = compile_algorithm_trace(raw)
    frame = result["frames"][0]
    state = frame["state_snapshot"]
    visuals = {v["id"]: v for v in frame["visual_objects"]}
    assert [r["vertex"] for r in state["queue"]] == ["POOL", "FOIL", "FOUL", "COOL"]
    assert visuals["queue_panel"]["cells"] == [{"value": r["vertex"]} for r in state["queue"]]
    assert all(state["colors"][r["vertex"]] == "gray" for r in state["queue"])
    assert state["colors"]["FOOL"] == "black"
    assert state["colors"]["SAGE"] == "white"
    for node in visuals["primary_graph"]["nodes"]:
        assert node["style"]["color"] == state["colors"][node["id"]]
    assert dict(visuals["vertex_state"]["rows"])["color"] == "black"
    assert frame["animations"] == []  # stale dequeue would double-apply the step
    assert _graph_node_color(state, "POOL") == "#808080"
    assert _graph_node_color(state, "FOOL") == "#111827"
    assert not validate_algorithm_snapshot(state)
    twice = compile_algorithm_trace(result)
    assert twice["frames"] == result["frames"]


def test_bfs_event_order_keeps_active_vertex_gray_and_prevents_rediscovery():
    graph = {"nodes": [{"id": v} for v in ("s", "a", "b", "isolated")],
             "edges": [{"source": s, "target": t} for s, t in (("s", "a"), ("s", "b"), ("a", "b"), ("b", "s"))]}
    states = simulate_bfs(graph, "s")
    colors = {v: "white" for v in ("s", "a", "b", "isolated")}
    queue = []
    active = None
    enqueued = []
    for state in states:
        for event in state["events"]:
            op, vertex = event["operation"], event.get("target")
            if op == "color":
                colors[vertex] = event["value"]
            elif op == "enqueue":
                assert colors[vertex] == "gray"
                queue.append(vertex)
                enqueued.append(vertex)
            elif op == "dequeue":
                assert colors[vertex] == "gray"
                assert queue.pop(0) == vertex
                active = vertex
            elif op == "visit":
                assert active == vertex and colors[vertex] == "black"
                active = None
        assert colors == state["colors"]
        assert queue == [r["vertex"] for r in state["queue"]]
        assert not validate_algorithm_snapshot(state)
    assert enqueued == ["s", "a", "b"]
    assert states[-1]["colors"]["isolated"] == "white"
    assert states[-1]["dist"] == {"s": 0, "a": 1, "b": 1, "isolated": "∞"}


def test_undirected_edges_can_be_traversed_in_reverse():
    graph = {"nodes": [{"id": "a"}, {"id": "b"}], "directed": False,
             "edges": [{"source": "a", "target": "b"}]}
    assert simulate_bfs(graph, "b")[-1]["visited"] == ["b", "a"]
