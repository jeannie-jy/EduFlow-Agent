"""Experimental position-only PDF text order; NOT the published parser.

No knowledge of topics, equations or expected answers is used. Candidate
output must be reviewed before integration into the Unstructured adapter.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass


@dataclass(frozen=True)
class Glyph:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


def ordered_segments(glyphs: list[Glyph]) -> list[str]:
    """Reorder visible horizontal glyphs within a page, separating wide gaps.

    Geometry alone cannot establish semantic reading order (especially tables
    and diagrams). Reject invalid boxes, preserve every glyph, and never join
    distinct pages here. Whitespace can change; non-whitespace cannot.
    """
    for glyph in glyphs:
        if (not all(math.isfinite(value) for value in (glyph.x0, glyph.y0, glyph.x1, glyph.y1))
                or glyph.x1 < glyph.x0 or glyph.y1 <= glyph.y0):
            raise ValueError("Invalid PDF glyph box")
    rows: list[list[Glyph]] = []
    # A fixed row anchor prevents gradual vertical drift from joining lines.
    for glyph in sorted(glyphs, key=lambda item: (-(item.y0 + item.y1) / 2, item.x0)):
        center = (glyph.y0 + glyph.y1) / 2
        row = next((row for row in rows
                    if abs(center - (row[0].y0 + row[0].y1) / 2)
                    <= 0.35 * max(glyph.y1 - glyph.y0, row[0].y1 - row[0].y0)), None)
        if row is None:
            rows.append([glyph])
        else:
            row.append(glyph)
    segments: list[str] = []
    for row in rows:
        text = ""
        previous: Glyph | None = None
        for glyph in sorted(row, key=lambda item: item.x0):
            if previous is not None:
                height = max(glyph.y1 - glyph.y0, previous.y1 - previous.y0)
                gap = glyph.x0 - previous.x1
                if gap > 1.5 * height:
                    if text.strip():
                        segments.append(text.strip())
                    text = ""
                elif gap > 0.15 * height and text and not text[-1].isspace() and not glyph.text[:1].isspace():
                    text += " "
            text += glyph.text
            previous = glyph
        if text.strip():
            segments.append(text.strip())
    def inventory(text):
        return Counter(char for char in text if not char.isspace())

    if inventory("".join(segments)) != inventory("".join(glyph.text for glyph in glyphs)):
        raise ValueError("PDF glyph inventory changed")
    return segments


def page_glyphs(layout) -> list[Glyph]:
    """Read horizontal pdfminer characters; fail closed on rotated text.

    Skipping hidden characters is consistent with visible-page citations.
    The trusted Unstructured interpreter supplies rendermode when available.
    A plain pdfminer diagnostic lacks that attribute and does NOT establish
    that every extracted glyph was visible in the rendered PDF.
    """
    from pdfminer.layout import LTChar, LTContainer

    result: list[Glyph] = []

    def visit(item):
        if isinstance(item, LTChar):
            if getattr(item, "rendermode", 0) == 3:
                return
            if not item.upright:
                raise ValueError("Rotated PDF text needs separate review")
            result.append(Glyph(item.get_text(), *item.bbox))
        elif isinstance(item, LTContainer):
            for child in item:
                visit(child)

    visit(layout)
    return result
