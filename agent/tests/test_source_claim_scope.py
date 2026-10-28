import pytest

from services.source_claim_scope import example_scope_issues


@pytest.mark.parametrize("claim,quote", [
    ("若邻居为灰色，则已经在队列中等待扩展", "In the next step COOL is gray and on the queue, as shown in Figure 4."),
    ("存在负权边就永远不退出", "For the example in Figure 2, negative edges prevent termination."),
])
def test_observed_example_generalizations_are_blocked(claim, quote):
    assert example_scope_issues(claim, quote) == ["example_scope_generalized"]
    assert example_scope_issues("本例中" + claim, quote) == []


def test_operation_with_direct_code_is_not_rejected_for_mentioning_queue():
    assert example_scope_issues("邻居为白色时先改灰色再入队", "if color == white: color = gray; queue.enqueue(v)") == []
