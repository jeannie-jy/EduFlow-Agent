"""Function scope as a ranking hint for indexed source excerpts."""

import ast
import re
from collections import defaultdict
from itertools import pairwise
from pathlib import PurePath

_DEFINITION = re.compile(r"(?m)^[ \t]*([A-Za-z_.][\w.]*)[ \t]*(?:<-|=)[ \t]*function\s*\([^\n]*?\)\s*\{")
_TOKEN = re.compile(r"""#[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|[{}]""")
_LOCATOR = re.compile(r"(.+);char:(\d+)-(\d+)\Z")


def supports_function_ranking(filename):
    return bool(filename and PurePath(filename).suffix in {".r", ".py", ".js"})


def python_function_ranges(source):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return []
    offsets = [0]
    for line in source.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    return [(node.name, offsets[node.lineno - 1], offsets[node.end_lineno])
            for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _r_definitions(source):
    tokens = list(_TOKEN.finditer(source))
    openers = {token.start(): index for index, token in enumerate(tokens) if token[0] == "{"}
    definitions = []
    for declaration in _DEFINITION.finditer(source):
        index = openers.get(declaration.end() - 1)
        if index is None:
            continue
        depth = 0
        for token in tokens[index:]:
            depth += (token[0] == "{") - (token[0] == "}")
            if depth == 0:
                definitions.append((declaration[1], declaration.start(), token.end()))
                break
    return definitions


def _javascript_definitions(source):
    try:
        import tree_sitter_javascript
        from tree_sitter import Language, Parser
    except ImportError:
        return []
    payload = source.encode("utf-8")
    tree = Parser(Language(tree_sitter_javascript.language())).parse(payload)
    if tree.root_node.has_error:
        return []
    stack, definitions = [tree.root_node], []
    while stack:
        node = stack.pop()
        if node.type in {"function_declaration", "generator_function_declaration", "method_definition"}:
            name = node.child_by_field_name("name")
            if name is not None and name.type in {"identifier", "property_identifier"}:
                start = len(payload[:node.start_byte].decode("utf-8"))
                end = len(payload[:node.end_byte].decode("utf-8"))
                definitions.append((name.text.decode("utf-8"), start, end))
        stack.extend(node.named_children)
    return definitions


def rank_function_scope(rows, *, filename, topic, goal):
    """Prefer real definition ranges, without changing citations or source visibility."""
    if not supports_function_ranking(filename):
        return rows, None
    extension = PurePath(filename).suffix
    parse_definitions = {".r": _r_definitions, ".py": python_function_ranges,
                         ".js": _javascript_definitions}[extension]
    sections = defaultdict(list)
    for row in rows:
        match = _LOCATOR.fullmatch(row.get("locator", ""))
        if match and int(match[3]) - int(match[2]) == len(row["content"]):
            sections[row["source_key"], row["version"], match[1]].append((int(match[2]), int(match[3]), row))

    definitions, ranges = set(), []
    for section in sections.values():
        # Long omissions end the run, so one definition cannot borrow another body.
        runs = []
        for start, end, row in sorted(section, key=lambda entry: entry[:2]):
            if not runs or start - runs[-1][-1][1] > 16:
                runs.append([])
            runs[-1].append((start, end, row))
        for run in runs:
            origin, cursor = run[0][0], run[0][0]
            source = ""
            for start, end, row in run:
                gap = start - cursor
                if gap < 0:
                    overlap = min(-gap, end - start)
                    offset = start - origin
                    if source[offset:offset + overlap] != row["content"][:overlap]:
                        break
                    source += row["content"][overlap:]
                else:
                    source += ("\n" + " " * (gap - 1) if gap else "") + row["content"]
                cursor = max(cursor, end)
            else:
                # Python indentation is semantic. Parse only verified contiguous coverage.
                if extension != ".py" or all(end >= next_start for (_, end, _), (next_start, _, _) in pairwise(run)):
                    parsed = parse_definitions(source)
                    for name, lower, upper in parsed:
                        definitions.add(name.casefold())
                        ranges.append((name.casefold(), origin + lower, origin + upper, run))
    mentioned = {name for name in definitions
                 if re.search(rf"(?<![\w.]){re.escape(name)}(?![\w.])", topic.casefold())}
    if not mentioned:
        goal_text = " ".join([goal["description"], *goal["queries"]]).casefold()
        mentioned = {name for name in definitions if re.search(rf"(?<![\w.]){re.escape(name)}(?![\w.])", goal_text)}
    stem = PurePath(filename).stem
    if not mentioned and stem in definitions:
        mentioned = {stem}
    if len(mentioned) != 1:
        return rows, None
    name = next(iter(mentioned))
    if sum(symbol == name for symbol, *_ in ranges) != 1:
        return rows, None
    scoped = {(row["source_key"], row["version"], row["chunk_id"])
              for symbol, lower, upper, run in ranges if symbol == name
              for start, end, row in run if start < upper and end > lower}
    if not scoped:
        return rows, None
    return sorted(rows, key=lambda row: (row["source_key"], row["version"], row["chunk_id"]) not in scoped), {
        "function": name, "scoped_chunk_count": len(scoped),
    }
