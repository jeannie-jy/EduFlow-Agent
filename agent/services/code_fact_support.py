"""Narrow citation checks for explicitly named source-code relationships."""

import re

CODE_FACT_RULE = (
    "区分调用点、被调用函数体和写入结果：若问查看队首后如何记录，明示局部赋值、随后传给谁以及实际写入的字段；"
    "断言被调用方写入字段时须引用调用点和含赋值的函数体，仅看到调用不能证明写入。"
    "断言两个入口共用一个实现时，引用两个入口内各自的调用点；共用实现的定义只支持其签名和实现。"
    "两个索引可能相等，两个引用可能指向同一对象。解释单次添加时按实际索引、值和调用顺序说明；"
    "没有已经确立的不同端点或对象前提时，不声称更新了两个不同的列表或另一个端点一定未更新。"
    "描述空分支时也覆盖循环从未进入的路径，不把只在循环体内检查的表达式当成退出条件。"
)

_ID = r"[A-Za-z_][A-Za-z_0-9]*"
_SHARED = re.compile(rf"(?P<left>{_ID})\s*(?:与|和|及|、)\s*(?P<right>{_ID})\s*(?:共用|共享)(?:的)?(?:函数|实现)(?:是|为)\s*(?P<callee>{_ID})")
_RECORDED = re.compile(rf"(?P<field>{_ID})\s*(?:是|由)\s*(?:此前)?\s*(?:由)?\s*(?P<callee>{_ID})\s*(?:记录|写入|设置)")
_NON_CODE = re.compile(r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\x60[^\x60]*\x60""")
_DIRECT_WRITE = re.compile(rf"\.\s*get\(\s*(?P<index>{_ID})\s*\)\s*\.add\(\s*(?P<value>{_ID})\s*\)")
_INDEX_BINDING = re.compile(
    rf"\b(?P<list>{_ID})\s*=\s*{_ID}\.get\(\s*(?P<index>{_ID})\s*\)\s*;"
    rf"\s*(?P=list)\.add\(\s*(?P<value>{_ID})\s*\)"
)
_REVERSED_CALL = re.compile(rf"\b(?P<method>{_ID})\(\s*(?P<graph>{_ID})\s*,\s*(?P<a>{_ID})\s*,\s*(?P<b>{_ID})\s*\)\s*;")


def _bodies(code, name):
    declaration = re.compile(
        rf"(?m)^[ \t]*(?:func[ \t]+|(?:(?:public|private|protected|static|final|synchronized)[ \t]+)*"
        rf"{_ID}(?:\.[A-Za-z_0-9]+)*(?:<[^{{}};\n]+>)?(?:\[\])*[ \t]+)"
        rf"{re.escape(name)}\s*\([^{{}}\n]*\)[^{{}};\n]*\{{"
    )
    for match in declaration.finditer(code):
        depth = 1
        for token in re.finditer(r"[{}]", code[match.end():]):
            depth += (token[0] == "{") - (token[0] == "}")
            if not depth:
                yield code[match.end():match.end() + token.start()]
                break


def code_fact_issues(fact):
    """Veto specific unsupported assertions without inferring new facts."""
    statement = fact["statement"].replace("\x60", "")
    refs = fact["evidence_refs"]
    code = [_NON_CODE.sub(" ", ref["quote"]) for ref in refs]
    issues = []
    if all(ref["title"].lower().endswith((".java", ".go")) for ref in refs):
        if match := _SHARED.search(statement):
            call = re.compile(rf"\b{match['callee']}\s*\(")
            if not all(any(call.search(body) for item in code for body in _bodies(item, caller))
                       for caller in (match["left"], match["right"])):
                issues.append("separate_caller_citations_required")
        if match := _RECORDED.search(statement):
            assignment = re.compile(rf"\b{match['field']}\s*=(?!=)")
            call = re.compile(rf"\b{match['callee']}\s*\([^;\n]*\)\s*;")
            has_call = any(call.search(item) for item in code)
            has_write = any(assignment.search(body) for item in code for body in _bodies(item, match["callee"]))
            if not (has_call and has_write):
                issues.append("callee_write_citation_required")
    if all(ref["title"].lower().endswith(".java") for ref in refs) and _conflates_indices(statement, code):
        issues.append("distinct_write_indices_require_condition")
    return issues


def _conflates_indices(statement, code):
    pieces = "\n".join(code)
    calls = {(m["method"], m["graph"], m["a"], m["b"]) for m in _REVERSED_CALL.finditer(pieces)}
    pairs = {(a, b) for method, graph, a, b in calls if a != b and (method, graph, b, a) in calls}
    if re.search(r"更新(?:恰好)?(?:两个|2\s*个)(?:不同的?)?(?:端点|邻接表)", statement):
        for a, b in pairs:
            if a in statement and b in statement and not _distinct(statement, a, b):
                return True
    writes = {(m["index"], m["value"]) for item in code for pattern in (_DIRECT_WRITE, _INDEX_BINDING)
              for m in pattern.finditer(item)}
    for index, value in writes:
        for other in re.findall(rf"不更新\s*({_ID})\s*(?:端点|的邻接表)", statement):
            if value == other and index != other and not _distinct(statement, index, other):
                return True
    return False


def _distinct(statement, a, b):
    return any(re.search(rf"\b{x}\s*(?:!=|≠|不等于)\s*{y}\b", statement) for x, y in ((a, b), (b, a)))
