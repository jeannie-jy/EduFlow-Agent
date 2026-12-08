"""Stable comparison identifiers with conservative legacy-name migration."""
from copy import deepcopy


def normalize_comparison(output: dict) -> dict:
    result = deepcopy(output)
    objects = result.get("algorithms", [])
    for index, obj in enumerate(objects):
        if isinstance(obj, dict):
            obj.setdefault("id", f"object_{index + 1}")
    for row in result.get("comparison_table", []):
        if not isinstance(row, dict):
            continue
        values = dict(row.get("values") or {})
        for obj in objects:
            if not isinstance(obj, dict) or obj["id"] in values:
                continue
            name = obj.get("name", "")
            keys = [key for key in row if key not in {"dimension", "values"} and (
                key == name or (name.startswith(key) and name[len(key):len(key)+1] in {"（", "(", "—"}))]
            if len(keys) == 1 and sum(other.get("name", "").startswith(keys[0]) for other in objects if isinstance(other, dict)) == 1:
                values[obj["id"]] = row[keys[0]]
        row["values"] = values
    return result
