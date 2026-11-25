"""Rank Java and Go implementation excerpts inside one authorized source."""

import re
from collections import Counter
from pathlib import PurePath

_LOCATOR = re.compile(r"(section:[1-9]\d*);char:(\d+)-(\d+)\Z")
_NON_CODE = re.compile(
    r'//[^\n]*|/\*[\s\S]*?\*/|"""[\s\S]*?"""|\x60[^\x60]*\x60'
    r'|"(?:\\.|[^"\\\n])*"|\x27(?:\\.|[^\x27\\\n])*\x27'
)
_DECLARATION = {
    ".java": re.compile(
        r"(?m)^[ \t]*(?:(?:public|private|protected|static|final|synchronized|default) +)*"
        r"[\w.$]+(?:<[^\n{};=]+>)?(?:\[\])*[ \t]+(?P<name>[A-Za-z_$][\w$]*)"
        r"\([^\n{};]*\)[ \t]*(?:throws [^\n{};]+)?\s*\{"
    ),
    ".go": re.compile(r"(?m)^func[ \t]+(?:\([^\n]*?\)[ \t]+)?(?P<name>[A-Za-z_]\w*)\([^{};]*?\{"),
}
_QUEUE = re.compile(r"\b(?:Queue|Deque|ArrayDeque|LinkedList|PriorityQueue)\s*<[^;\n]+?>\s+(\w+)\s*=")
_INTENT = {name: re.compile(pattern, re.I) for name, pattern in {
    "loop": r"(?:循环.*队列|队列.*条件|判空)",
    "front": r"队首|(?<![给指列写说找得提输标])出队(?!列)|从队列取出|取出当前(?:节点|顶点)|\b(?:poll|peek)(?:First)?\b",
    "neighbors": r"邻接表|邻(?:点|居)集合|邻(?:点|居)来源",
    "visit_start": r"起点.*(?:标记|访问)|(?:标记|访问).*起点",
    "visit_neighbor": r"检查邻[点居]|未访问|邻[点居].*(?:标记|访问)|(?:标记|访问).*邻[点居]",
    "parent": r"前驱.*写入|写入前驱|记录前驱|前驱.*赋值",
    "back": r"入队|排队语句|队尾|\boffer(?:Last)?\b",
}.items()}
_REMOVE_INTENT = re.compile(r"取出|移除|弹出|(?<![给指列写说找得提输标])出队(?!列)|\bpoll(?:First)?\b", re.I)
_PEEK_INTENT = re.compile(r"不(?:移除|出队)|(?:仅|只)查看|\bpeek(?:First)?\b", re.I)
_TEST_INTENT = re.compile(r"单元测试|测试用例|测试断言|断言|\btest_\w+\b")
_GRAPH_SETUP = re.compile(r"外层容器|准备或创建|填充邻接表|初始化.*邻接表|(?:顶点|节点).*邻接表.*(?:创建|初始化)")
_GRAPH_DIRECTION = re.compile(r"有向|无向|添加.*方向|边.*写入.*方向")
_TARGET = re.compile(r"单(?:个)?目标|空目标|目标.*(?:为空|为\s*nil)", re.I)
_CALL_INTENT = re.compile(r"调用|传(?:入|参|给|递)|\b(?:calls?|passes?|delegat\w*)\b", re.I)
_CALLEE_EFFECT = re.compile(r"(?:函数|方法|被调|接收)[^。？！\n]{0,24}(?:写入|写到|赋值|记录|修改|保存|内部|函数体)|"
                            r"\b(?:callee|called function)[^.\n]{0,36}(?:body|writes?|assigns?|updates?|stores?)", re.I)
_LOCAL_CALL = re.compile(r"(?<![\w$.])(?:this\.)?(?P<name>[A-Za-z_$][\w$]*)\s*\(\s*[A-Za-z_$][\w$]*")
_WRITE_TARGET = re.compile(r"\b[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*|\[[^\]\n]+\])+\s*=(?!=)")


def _code_runs(rows):
    """Reassemble overlapping indexed excerpts, preserving locator offsets."""
    positions = {}
    for row in rows:
        match = _LOCATOR.fullmatch(row.get("locator") or "")
        if not match or int(match[3]) - int(match[2]) != len(row["content"]):
            return {}, []
        positions[row["chunk_id"]] = (match[1], int(match[2]), int(match[3]))
    if len({section for section, _, _ in positions.values()}) != 1:
        return {}, []
    runs, origin, code = [], 0, ""
    for row in sorted(rows, key=lambda row: positions[row["chunk_id"]][1:]):
        _, start, end = positions[row["chunk_id"]]
        gap = start - origin - len(code)
        if not code or gap > 16:
            if code:
                runs.append((origin, code))
            origin, code = start, row["content"]
            continue
        overlap = min(max(-gap, 0), end - start)
        offset = start - origin
        if code[offset:offset + overlap] != row["content"][:overlap]:
            return {}, []
        code += ("\n" + " " * (gap - 1) if gap > 0 else "") + row["content"][overlap:]
    if code:
        runs.append((origin, code))
    return positions, runs


def _routines(runs, extension):
    found = []
    for origin, content in runs:
        code = _NON_CODE.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), content)
        stack, closing = [], {}
        for token in re.finditer(r"[{}]", code):
            if token[0] == "{":
                stack.append(token.start())
            elif stack:
                closing[stack.pop()] = token.end()
        for declaration in _DECLARATION[extension].finditer(code):
            opening = declaration.end() - 1
            if opening in closing:
                end = closing[opening]
                found.append((declaration["name"], origin + declaration.start(),
                              origin + opening, origin + end, code[opening:end]))
    counts = Counter(name for name, *_ in found)
    return {name: (lower, body, upper, text) for name, lower, body, upper, text in found if counts[name] == 1}


def _mentions(text, names, *, flags=0):
    matches = []
    for name in names:
        if match := re.search(rf"(?<![A-Za-z0-9_$]){re.escape(name)}(?![A-Za-z0-9_$])", text, flags):
            matches.append((match.start(), name))
    return [name for _, name in sorted(matches)]


def _call_chain(routines, caller, topic, goal):
    """Find one requested direct call with an unambiguous in-source definition."""
    if not (_CALL_INTENT.search(topic) and _CALLEE_EFFECT.search(topic) and _CALLEE_EFFECT.search(goal)):
        return None
    _, offset, _, body = routines[caller]
    calls = {}
    for match in _LOCAL_CALL.finditer(body):
        name = match["name"]
        if name != caller and name in routines:
            calls.setdefault(name, []).append((offset + match.start(), offset + match.end()))
    named = _mentions(goal, calls) or _mentions(topic, calls)
    if not named and len(calls) == 1:
        named = list(calls)
    if len(named) != 1:
        return None
    callee = named[0]
    return callee, calls[callee]


def _java_operations(body, goal, topic):
    receivers = "|".join(re.escape(name) for name in sorted(set(_QUEUE.findall(body))))
    if not receivers:
        return {}
    queue = rf"\b(?:{receivers})\s*\.\s*"
    insert = queue + r"(?:offer(?:Last)?|add(?:Last)?|put)\s*\("
    first = re.search(insert + r"\s*(\w+)\s*\)", body)
    start = re.escape(first[1]) if first else r"(?!x)x"
    visited = r"\b(?:visited|seen|marked)\s*\[\s*"
    front_methods = r"poll(?:First)?|remove(?:First)?|pop|take|peek(?:First)?|getFirst"
    if _PEEK_INTENT.search(goal):
        front_methods = r"peek(?:First)?|getFirst|element"
    elif _REMOVE_INTENT.search(goal):
        front_methods = r"poll(?:First)?|remove(?:First)?|pop|take"
    patterns = {
        "loop": r"\bwhile\s*\([^;{}\n]*" + queue + r"(?:isEmpty|size)\s*\(",
        "front": queue + rf"(?:{front_methods})\s*\(",
        "neighbors": r"\bfor\s*\([^;{}\n]*:[^;{}\n]*(?:\.\s*get\s*\(|\[|\b(?:neighbors|adjacent)\s*\()",
        "visit_start": visited + start + r"\s*\]\s*=\s*true\b",
        "visit_neighbor": visited + rf"(?!{start}\s*\])[^\]\n]+\]",
        "parent": r"\b(?:prev|parent|parents|predecessor)\s*\[[^\]\n]+\]\s*=(?!=)",
        "back": insert + rf"(?!\s*{start}\s*\))[^);\n]+\)" if re.search(r"邻[点居]|新发现", goal) else insert,
    }
    # The teacher must ask about the operation, except where a goal decomposes
    # the explicitly requested traversal loop into its queue and neighbor steps.
    traversal = bool(re.search(r"循环|遍历", topic)) and bool(re.search(r"队列|邻接表|邻[点居]", topic))
    return {name: pattern for name, pattern in patterns.items()
            if _INTENT[name].search(goal) and (traversal or _INTENT[name].search(topic))}


def rank_code_operations(rows, *, topic, goal_description, goal_query):
    """Use definition and executable-operation spans as stable ranking hints."""
    sources = {(row.get("source_key"), row.get("version"), row.get("title")) for row in rows}
    if len(sources) != 1 or _TEST_INTENT.search(topic):
        return rows, None
    source, version, title = next(iter(sources))
    extension = PurePath(title).suffix.lower() if isinstance(title, str) else ""
    if not source or not version or extension not in _DECLARATION:
        return rows, None
    positions, runs = _code_runs(rows)
    routines = _routines(runs, extension)
    filename = re.compile(re.escape(PurePath(title).name), re.I)
    # Java BFS is often written in prose as BFS. Go exported and private
    # functions that differ only in case must stay distinct. A filename
    # containing the private function's name does not request that function.
    topic_symbols = filename.sub("", topic)
    named = _mentions(topic_symbols, routines)
    if not named and extension == ".java":
        matches = _mentions(topic_symbols, routines, flags=re.I)
        named = matches if len(matches) == 1 else []
    selected = _mentions(filename.sub("", goal_description), named) or _mentions(filename.sub("", goal_query), named)
    if extension == ".go" and len(named) > 1 and _TARGET.search(goal_query) and _TARGET.search(topic):
        target = [name for name in named if name.endswith("To")]
        if not selected and len(target) == 1:
            selected = target
    if extension == ".java" and not named and re.search(r"建图|邻接表", topic):
        if _GRAPH_SETUP.search(goal_query):
            selected.extend(name for name in routines if re.fullmatch(r"(?:create|init|new)\w*Graph", name))
        if _GRAPH_DIRECTION.search(goal_query) and _GRAPH_DIRECTION.search(topic):
            selected.extend(name for name in routines if re.fullmatch(r"add(?:Directed|Undirected)Edge", name))
    selected = selected or named
    if not selected:
        return rows, None

    def overlaps(row, lower, upper):
        _, start, end = positions[row["chunk_id"]]
        return start < upper and end > lower

    if len(selected) == 1 and (chain := _call_chain(routines, selected[0], topic_symbols, filename.sub("", goal_query))):
        callee, calls = chain
        _, body_start, body_end, body = routines[callee]
        call_site = next((row for row in rows if any(
            positions[row["chunk_id"]][1] <= start < end <= positions[row["chunk_id"]][2]
            for start, end in calls)), None)
        body_rows = [row for row in rows if overlaps(row, body_start + 1, body_end - 1)]
        named_writes = [(body_start + match.start(), body_start + match.end()) for match in _WRITE_TARGET.finditer(body)]
        definition = next((row for row in body_rows if any(overlaps(row, start, end) for start, end in named_writes)),
                          body_rows[0] if body_rows else None)
        if call_site is not None and definition is not None:
            heads = dict.fromkeys((call_site["chunk_id"], definition["chunk_id"]))
            rank = {chunk_id: i for i, chunk_id in enumerate(heads)}
            return sorted(rows, key=lambda row: rank.get(row["chunk_id"], len(rank))), {
                "functions": [selected[0], callee], "relation": "direct_call_and_definition",
            }

    if extension == ".java" and len(selected) == 1:
        _, body_start, _, body = routines[selected[0]]
        patterns = _java_operations(body, goal_query, topic)
        operations = [(name, body_start + match.start(), body_start + match.end())
                      for name, pattern in patterns.items() for match in re.finditer(pattern, body)]
        if operations:
            def priority(row):
                _, start, end = positions[row["chunk_id"]]
                matched = {name for name, lower, upper in operations if start <= lower < upper <= end}
                return -(len(matched) + ("visit_start" in matched))

            return sorted(rows, key=priority), {"functions": selected, "operations": list(patterns)}

    # Reserve one body excerpt per requested routine before other excerpts
    # from those routines. Keep reranker order among equally useful excerpts.
    heads, scoped = {}, set()
    for name in selected:
        lower, body_start, upper, _ = routines[name]
        candidates = [row for row in rows if overlaps(row, body_start + 1, upper)]
        for row in candidates:
            scoped.add(row["chunk_id"])
        if candidates:
            head = next((row for row in candidates if overlaps(row, lower, body_start)), candidates[0])
            heads.setdefault(head["chunk_id"], head)
    ordered = [*heads.values(), *(row for row in rows if row["chunk_id"] in scoped and row["chunk_id"] not in heads),
               *(row for row in rows if row["chunk_id"] not in scoped)]
    return ordered, {"functions": selected} if heads else None
