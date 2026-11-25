"""Stable queue-operation hints within one already-authorized source."""

import ast
import re
from pathlib import PurePath

_FRONT_QUERY = re.compile(r"队首|(?<![给指列写说找得提输标])出队(?!列)|\b(?:pop[_ -]front|dequeue)\b", re.I)
_BACK_QUERY = re.compile(r"入队|队尾|\b(?:enqueue|push[_ -]back)\b", re.I)
_TEST_QUERY = re.compile(r"单元测试|测试用例|测试断言|断言|\btest_\w+\b")
_LOCATOR = re.compile(r"(page:[1-9]\d*|section:[1-9]\d*);char:(\d+)-(\d+)\Z")
_RUST_TEST_MODULE = re.compile(r"(?m)^#\[cfg\(test\)\][ \t]*\n[ \t]*mod tests\s*\{")
_COMMENTS_OR_STRINGS = re.compile(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\\n])*\'')
_METHODS = {
    ".rs": {"front": re.compile(r"\.\s*pop_front\s*\("), "back": re.compile(r"\.\s*push_back\s*\(")},
    ".js": {"front": re.compile(r"\.\s*dequeue\s*\("), "back": re.compile(r"\.\s*enqueue\s*\(")},
}
_PYTHON_METHODS = {
    ("collections", "deque"): {"popleft": "front", "append": "back"},
    ("queue", "Queue"): {"get": "front", "put": "back"},
}


def _operations(query):
    return {name for name, pattern in (("front", _FRONT_QUERY), ("back", _BACK_QUERY)) if pattern.search(query)}


def _ranges(rows):
    locations = {}
    for row in rows:
        match = _LOCATOR.fullmatch(row.get("locator") or "")
        if not match or int(match[3]) - int(match[2]) != len(row["content"]):
            return {}
        locations[str(row["chunk_id"])] = (match[1], int(match[2]), int(match[3]))
    return locations


def _complete_prefix(rows, locations):
    """Reconstruct exact characters only through contiguous, consistent excerpts."""
    source = ""
    for row in sorted(rows, key=lambda row: locations[str(row["chunk_id"])][1]):
        _, start, end = locations[str(row["chunk_id"])]
        if start > len(source):
            break
        overlap = min(end, len(source)) - start
        if source[start:start + overlap] != row["content"][:overlap]:
            return ""
        source += row["content"][overlap:]
    return source


def _python_calls(source, topic):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return []
    named = [
        node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and re.search(rf"(?<![A-Za-z0-9_]){re.escape(node.name)}(?![A-Za-z0-9_])", topic)
    ]
    if len(named) != 1:
        return []
    constructors = {
        alias.asname or alias.name: _PYTHON_METHODS[node.module, alias.name]
        for node in tree.body if isinstance(node, ast.ImportFrom) and node.level == 0
        for alias in node.names if (node.module, alias.name) in _PYTHON_METHODS
    }
    # An inner routine may shadow a receiver, so leave nested definitions out.
    nodes, pending = [], list(named[0].body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        nodes.append(node)
        pending.extend(ast.iter_child_nodes(node))
    stores = {}
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            stores[node.id] = stores.get(node.id, 0) + 1
    receivers = {}
    for node in nodes:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Call):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            methods = constructors.get(getattr(node.value.func, "id", None))
            for target in targets:
                if methods and isinstance(target, ast.Name) and stores.get(target.id) == 1:
                    receivers[target.id] = methods
    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    def position(line, column):
        return offsets[line - 1] + len(lines[line - 1].encode()[:column].decode())

    calls = []
    for node in nodes:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            method = receivers.get(getattr(node.func.value, "id", None), {}).get(node.func.attr)
            if method:
                calls.append((method, position(node.lineno, node.col_offset),
                              position(node.end_lineno, node.end_col_offset)))
    return calls


def rank_queue_operations(rows, *, topic, goal_query=None):
    """Preserve relevance ties and source bindings; abstain on ambiguous inputs."""
    requested = _operations(topic)
    test = bool(_TEST_QUERY.search(topic))
    if not rows or not (requested or test):
        return rows
    sources = {(row.get("source_key"), row.get("version"), row.get("title")) for row in rows}
    if len(sources) != 1:
        return rows
    source, version, title = next(iter(sources))
    if not source or not version or not isinstance(title, str):
        return rows
    extension = PurePath(title).suffix.lower()
    if extension not in {".py", *_METHODS} or (test and extension != ".rs"):
        return rows
    locations = _ranges(rows)
    if not locations or len({location[0] for location in locations.values()}) != 1:
        return rows
    active = requested if goal_query is None else requested & _operations(goal_query)
    calls = _python_calls(_complete_prefix(rows, locations), topic) if extension == ".py" and active else []
    boundary = None
    if extension == ".rs":
        markers = set()
        for row in rows:
            if marker := _RUST_TEST_MODULE.search(row["content"]):
                markers.add(locations[str(row["chunk_id"])][1] + marker.start())
        if len(markers) == 1:
            boundary = next(iter(markers))
    if test and boundary is None:
        return rows

    def priority(row):
        _, start, end = locations[str(row["chunk_id"])]
        wrong_region = boundary is not None and (start < boundary if test else end > boundary)
        if test or wrong_region:
            return wrong_region, 0
        if extension == ".py":
            matches = {method for method, begin, finish in calls if start <= begin < finish <= end}
        else:
            code = _COMMENTS_OR_STRINGS.sub(" ", row["content"])
            matches = {name for name, pattern in _METHODS[extension].items() if pattern.search(code)}
        return wrong_region, -len(matches & active)

    return sorted(rows, key=priority)
