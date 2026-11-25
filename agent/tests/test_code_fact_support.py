import pytest

from services.code_fact_support import code_fact_issues


def fact(statement, *quotes, title="Example.java"):
    return {"statement": statement, "evidence_refs": [{"title": title, "quote": quote} for quote in quotes]}


def test_call_site_does_not_support_a_callee_write():
    claim = "signal 是此前由 record 记录的值；调用 record(signal)。"
    site = "record(signal);"
    helper = "private void record(int reading) {\n  this.signal = reading;\n}"
    assert code_fact_issues(fact(claim, site)) == ["callee_write_citation_required"]
    assert code_fact_issues(fact(claim, site, helper)) == []
    assert code_fact_issues(fact(claim, site, helper.replace("this.signal", "this.unrelated"))) == [
        "callee_write_citation_required"
    ]


def test_shared_go_callee_references_each_named_caller():
    claim = "Scan 与 ScanTo 共用的函数是 scan，其返回类型为 Slice。"
    helper = "func scan(a, b int) Slice {\n return nil\n}"
    left = "func Scan(a int) Slice {\n return scan(a, 0)\n}"
    right = "func ScanTo(a, b int) Slice {\n return scan(a, b)\n}"
    assert code_fact_issues(fact(claim, helper, left, title="scan.go")) == ["separate_caller_citations_required"]
    assert not code_fact_issues(fact(claim, helper, left, right, title="scan.go"))
    assert code_fact_issues(fact(claim, helper, left, right.replace("return scan", "// scan"), title="scan.go"))


@pytest.mark.parametrize("claim", [
    "无向添加更新两个端点，向 inlet 和 outlet 分别写入。",
    "有向添加只更新 inlet，不更新 outlet 端点的邻接表。",
])
def test_endpoint_count_requires_distinct_indices(claim):
    quotes = ("rows.get(inlet).add(outlet);", "addEdge(rows, inlet, outlet);\naddEdge(rows, outlet, inlet);")
    assert code_fact_issues(fact(claim, *quotes)) == ["distinct_write_indices_require_condition"]
    assert not code_fact_issues(fact(f"当 inlet != outlet 时，{claim}", *quotes))
    assert not code_fact_issues(fact("当 inlet == outlet 时，两次添加均写入同一个列表。", *quotes))
