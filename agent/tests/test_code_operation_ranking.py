from services.code_operation_ranking import rank_code_operations


def excerpts(title, *pieces):
    rows, start = [], 0
    for i, piece in enumerate(pieces):
        end = start + len(piece)
        rows.append({"source_key": title, "title": title, "version": "1", "chunk_id": str(i),
                     "locator": f"section:1;char:{start}-{end}", "content": piece})
        start = end
    return rows


def test_java_uses_bound_queue_in_named_body_and_distinguishes_peeking():
    prefix, peek, remove, other = excerpts(
        "Search.java",
        "public int walk(int root) {\n    Queue<Integer> pending = new ArrayDeque<>();\n",
        "    audit(pending.peek()); // pending.poll()\n",
        "    return pending.poll();\n}\n",
        "public int other() {\n    return pending.poll();\n}\n",
    )
    rows = [other, prefix, peek, remove]
    read = "walk 怎样只查看队首而不移除？"
    consume = "walk 怎样从队列取出队首？"
    for query, expected in [(read, peek), (consume, remove)]:
        ranked, trace = rank_code_operations(rows, topic=query, goal_description=query, goal_query=query)
        assert ranked[0] is expected
        assert trace == {"functions": ["walk"], "operations": ["front"]}
    mixed = [{**other, "version": "2"}, prefix, peek, remove]
    assert rank_code_operations(mixed, topic=read, goal_description=read, goal_query=read) == (mixed, None)


def test_go_reserves_an_implementation_excerpt_for_each_named_entry_point():
    doc, left, right, helper = excerpts(
        "find.go",
        "// Find and FindTo both call find.\n",
        "func Find(s int) int {\n    return find(s, -1)\n}\n",
        "func FindTo(s, t int) int {\n    return find(s, t)\n}\n",
        "func find(s, t int) int {\n    return t\n}\n",
    )
    rows = [helper, doc, right, left]
    topic = "根据 find.go 比较 Find 与 FindTo 怎样调用公共实现"
    comparison = "比较两个入口如何调用公共实现"
    ranked, trace = rank_code_operations(rows, topic=topic, goal_description=comparison, goal_query=comparison)
    assert ranked == [left, right, helper, doc]
    assert trace == {"functions": ["Find", "FindTo"]}
    goal = "FindTo 如何把目标传给 find"
    ranked, trace = rank_code_operations(rows, topic=topic, goal_description=goal, goal_query=goal)
    assert ranked[0] is right
    assert trace == {"functions": ["FindTo"]}


def test_java_call_and_write_target_are_promoted_together_only_for_chain_question():
    caller, callee, unrelated = excerpts(
        "Readout.java",
        "int inspect(int input) {\n  record(input);\n  remote.reset(input);\n  return input;\n}\n",
        "void record(int value) {\n  this.last = value;\n}\n",
        "void reset(int value) {\n  this.other = value;\n}\n",
    )
    input_rows = [unrelated, caller, callee]
    topic = "inspect 把值传入哪个函数，在函数内写到哪里？"
    goal = "inspect 传参，以及被调用函数内部的写入位置"
    ranked, trace = rank_code_operations(input_rows, topic=topic, goal_description=goal, goal_query=goal)
    assert ranked == [caller, callee, unrelated]
    assert trace == {"functions": ["inspect", "record"], "relation": "direct_call_and_definition"}

    goal = "inspect 在调用后返回什么"
    ranked, trace = rank_code_operations(input_rows, topic=topic, goal_description=goal, goal_query=goal)
    assert ranked == [caller, unrelated, callee]
    assert trace == {"functions": ["inspect"]}


def test_implicit_call_chain_abstains_when_two_local_calls_fit():
    caller, first, second = excerpts(
        "Readout.java",
        "void inspect(int input) {\n  record(input);\n  reset(input);\n}\n",
        "void record(int value) {\n  this.last = value;\n}\n",
        "void reset(int value) {\n  this.other = value;\n}\n",
    )
    goal = "inspect 传入哪个函数，在函数内部写入哪里"
    ranked, trace = rank_code_operations([caller, second, first], topic=goal, goal_description=goal, goal_query=goal)
    assert ranked == [caller, second, first]
    assert trace == {"functions": ["inspect"]}
