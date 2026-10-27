"""Project search permission defaults; legacy runs never silently opt in."""


def normalize_web_policy(constraints: dict, *, new_project: bool = False) -> dict:
    result = dict(constraints)
    if "allow_web_search" in result and type(result["allow_web_search"]) is not bool:
        raise ValueError("allow_web_search must be a boolean")
    result.setdefault("allow_web_search", new_project)
    if result.get("knowledge_scope") == "selected_materials":
        result["allow_web_search"] = False
    return result
