"""Conservative guards for observed example-to-universal generalizations.

These recognize specific unsafe forms; passing is not semantic validation.
"""

import re


def example_scope_issues(statement: str, quotes: str) -> list[str]:
    example = re.search(r"\b(?:in|for)\s+(?:(?:this|the|our)\s+)?(?:example|case|figure)\b|\bfigure\s+\d|本例|图\s*\d", quotes, re.I)
    qualified = re.search(r"本例|此例|该例|这个例|图\s*\d|所示|\b(?:example|figure|this case)\b", statement, re.I)
    if not example or qualified:
        return []
    negative = re.search(r"negative|负权|负边", quotes, re.I) and re.search(
        r"(?:负权|负边|negative).*(?:不终止|不会终止|永不|永远|无法退出|不会退出|不退出|never|not terminate)", statement, re.I)
    gray_queue = re.search(r"gray|grey|灰", quotes, re.I) and re.search(
        r"(?:灰色|gray|grey).*(?:队列中|队列里|等待扩展|on the queue|in the queue)", statement, re.I)
    return ["example_scope_generalized"] if negative or gray_queue else []
