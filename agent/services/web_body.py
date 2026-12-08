"""Conservative Markdown chrome exclusion, preserving original byte-independent offsets.

This is a structural filter, never a semantic support or source-quality verdict.
Unmarked biographies and irrelevant prose still require evidence review.
"""

from __future__ import annotations

import re

FOOTERS = {"related articles", "recommended articles", "about the author", "about the authors",
           "相关文章", "相关推荐", "作者简介", "关于作者"}


def body_span(content: str) -> tuple[int, int]:
    start, end, offset = 0, len(content), 0
    fence = None
    for line in content.splitlines(keepends=True):
        stripped = line.strip()
        marker = re.match(r"^(`{3,}|~{3,})", stripped)
        if marker:
            value = marker.group(1)
            if fence is None:
                fence = value
            elif value[0] == fence[0] and len(value) >= len(fence) and not stripped[len(value):].strip():
                fence = None
        elif fence is None:
            heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line.rstrip())
            if heading:
                level, title = len(heading.group(1)), heading.group(2).casefold()
                if level == 1 and start == 0:
                    prefix = [row.strip() for row in content[:offset].splitlines() if row.strip()]
                    links = sum(bool(re.search(r"\[[^]]+\]\([^)]+\)", row)) for row in prefix)
                    if links >= 3 and links / len(prefix) >= .6:
                        start = offset
                if level >= 2 and title in FOOTERS and offset - start >= 80:
                    end = offset
                    break
        offset += len(line)
    return start, end
