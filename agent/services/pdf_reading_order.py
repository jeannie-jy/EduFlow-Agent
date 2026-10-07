"""Experimental position-only PDF text order; NOT the published parser.

No knowledge of topics, equations or expected answers is used. Candidate
output must be reviewed before integration into the Unstructured adapter.
"""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Glyph:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    original: object = field(default=None, compare=False, repr=False)


def ordered_segments(glyphs: list[Glyph]) -> list[str]:
    return [text for text, _ in positioned_segments(glyphs)]


def positioned_segments(glyphs: list[Glyph]) -> list[tuple[str, tuple[float, float, float, float]]]:
    return [(text, bbox) for text, bbox, _ in _positioned_runs(glyphs)]


def _positioned_runs(glyphs: list[Glyph]):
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
    fixed_members: dict[int, list[Glyph]] = {}
    fixed_heights: dict[int, float] = {}

    def local_font_anchor_matches(glyph, row):
        anchor_height = row[0].y1 - row[0].y0
        # A differently sized distant diagram label may have become the row's
        # first anchor. Only original fixed-anchor members can provide a local
        # body reference; newly attached variables cannot propagate drift.
        # Require body references on both sides: a one-sided prefix or formula
        # must not be pulled into a different row by this fallback.
        if fixed_heights[id(row)] < 1.25 * anchor_height:
            return False
        height = glyph.y1 - glyph.y0
        left = right = False
        for reference in fixed_members[id(row)]:
            reference_height = reference.y1 - reference.y0
            scale = max(height, reference_height)
            if (reference.text.strip() and reference_height >= 1.25 * anchor_height
                    and 0.8 <= height / reference_height <= 1.25
                    and max(reference.x0 - glyph.x1, glyph.x0 - reference.x1, 0) <= 0.5 * scale
                    and abs((glyph.y0 + glyph.y1 - reference.y0 - reference.y1) / 2) <= 0.35 * scale):
                left |= reference.x1 <= glyph.x0 + 0.12 * scale
                right |= reference.x0 >= glyph.x1 - 0.12 * scale
        return left and right
    # A fixed row anchor prevents gradual vertical drift from joining lines.
    for glyph in sorted(glyphs, key=lambda item: (-(item.y0 + item.y1) / 2, item.x0)):
        center = (glyph.y0 + glyph.y1) / 2
        row = next((row for row in rows
                    if abs(center - (row[0].y0 + row[0].y1) / 2)
                    <= 0.35 * max(glyph.y1 - glyph.y0, row[0].y1 - row[0].y0)), None)
        fixed_match = row is not None
        if row is None:
            candidates = [row for row in rows if local_font_anchor_matches(glyph, row)]
            if len(candidates) == 1:
                row = candidates[0]
        if row is None:
            row = [glyph]
            rows.append(row)
            fixed_members[id(row)] = [glyph]
            fixed_heights[id(row)] = glyph.y1 - glyph.y0
        else:
            row.append(glyph)
            if fixed_match:
                fixed_members[id(row)].append(glyph)
                fixed_heights[id(row)] = max(fixed_heights[id(row)], glyph.y1 - glyph.y0)
    # A smaller script may miss the fixed body-row anchor when italic and
    # roman glyphs have different font boxes. Attach only to a unique nearby
    # larger glyph, not to an entire line or a topic-specific variable name.
    # Keep every original character; no '_'/'^' or inferred equation is added.
    owners = {id(glyph): row for row in rows for glyph in row}
    original_rows = [tuple(row) for row in rows]
    original_owners = dict(owners)
    ambiguous = set()
    anchors = {}
    by_right = sorted(glyphs, key=lambda item: item.x1)
    right_edges = [item.x1 for item in by_right]
    max_height = max((item.y1 - item.y0 for item in glyphs), default=1)
    for glyph in sorted(glyphs, key=lambda item: -(item.y1 - item.y0)):
        if not glyph.text.strip():
            continue
        height = glyph.y1 - glyph.y0
        candidates = []
        nearby = by_right[bisect_left(right_edges, glyph.x0 - 0.2 * max_height):
                          bisect_right(right_edges, glyph.x0 + 0.12 * max_height)]
        for base in nearby:
            base_height = base.y1 - base.y0
            if base is glyph or not base.text.strip() or not 0.45 <= height / base_height <= 0.8:
                continue
            gap = glyph.x0 - base.x1
            offset = ((glyph.y0 + glyph.y1) - (base.y0 + base.y1)) / (2 * base_height)
            if (-0.12 * base_height <= gap <= 0.2 * base_height
                    and 0.12 <= abs(offset) <= 0.65 and glyph.x1 - glyph.x0 <= base_height):
                candidates.append(base)
        if len(candidates) == 1:
            destination = owners[id(candidates[0])]
            origin = owners[id(glyph)]
            if destination is not origin:
                origin.remove(glyph)
                destination.append(glyph)
                owners[id(glyph)] = destination
                anchors[id(glyph)] = candidates[0]
        elif len(candidates) > 1:
            ambiguous.add(id(glyph))
    # A multi-character script is a contiguous, same-size run in its original
    # row. After a uniquely anchored member moves, its adjacent peers must not
    # become standalone "-1" list items downstream. Do not infer math, bridge
    # spaces/columns or propagate through an ambiguous anchor.
    for original_row in original_rows:
        runs: list[list[Glyph]] = []
        for glyph in sorted(original_row, key=lambda item: item.x0):
            if not glyph.text.strip():
                runs.append([])
                continue
            previous = runs[-1][-1] if runs and runs[-1] else None
            joins = False
            if previous is not None:
                height = glyph.y1 - glyph.y0
                previous_height = previous.y1 - previous.y0
                scale = max(height, previous_height)
                gap = glyph.x0 - previous.x1
                joins = (0.8 <= height / previous_height <= 1.25
                         and -0.12 * scale <= gap <= 0.2 * scale
                         and abs((glyph.y0 + glyph.y1 - previous.y0 - previous.y1) / 2)
                         <= 0.15 * scale)
            if joins:
                runs[-1].append(glyph)
            else:
                runs.append([glyph])
        for run in runs:
            if len(run) < 2 or any(id(glyph) in ambiguous for glyph in run):
                continue
            # Pure letter/digit runs are ambiguous with ordinals and adjacent
            # diagram labels. Leave their previous grouping unchanged. Only
            # propagate operator-bearing runs, whose detached punctuation can
            # otherwise be destructively interpreted as a list marker.
            if not any(char in "+-−*/×÷=" for glyph in run for char in glyph.text):
                continue
            # A trailing ordinal/parenthesis must not pull the beginning of
            # its run out of another line. Also require a consistent font
            # with the actual base when interpreter font metadata exists;
            # nearby diagram labels can otherwise look like script peers.
            base = anchors.get(id(run[0]))
            if base is None:
                continue
            fonts = [getattr(item.original, "fontname", None) for item in [base, *run]]
            if any(font is not None for font in fonts) and (fonts[0] is None or any(font != fonts[0] for font in fonts)):
                continue
            destinations = {id(owners[id(glyph)]): owners[id(glyph)] for glyph in run
                            if owners[id(glyph)] is not original_owners[id(glyph)]}
            if len(destinations) != 1:
                continue
            destination = next(iter(destinations.values()))
            base_height = destination[0].y1 - destination[0].y0
            if any((glyph.y1 - glyph.y0) > 0.8 * base_height for glyph in run):
                continue
            for glyph in run:
                origin = owners[id(glyph)]
                if origin is not destination:
                    origin.remove(glyph)
                    destination.append(glyph)
                    owners[id(glyph)] = destination
    rows = [row for row in rows if row]
    segments = []
    def append_segment(text, members):
        if text.strip():
            segments.append((text.strip(), (min(item.x0 for item in members),
                                           min(item.y0 for item in members),
                                           max(item.x1 for item in members),
                                           max(item.y1 for item in members)), tuple(members)))

    for row in rows:
        text = ""
        members: list[Glyph] = []
        previous: Glyph | None = None
        for glyph in sorted(row, key=lambda item: item.x0):
            if previous is not None:
                height = max(glyph.y1 - glyph.y0, previous.y1 - previous.y0)
                gap = glyph.x0 - previous.x1
                if gap > 1.5 * height:
                    append_segment(text, members)
                    text = ""
                    members = []
                elif gap > 0.15 * height and text and not text[-1].isspace() and not glyph.text[:1].isspace():
                    text += " "
            text += glyph.text
            members.append(glyph)
            previous = glyph
        append_segment(text, members)
    def inventory(text):
        return Counter(char for char in text if not char.isspace())

    if inventory("".join(text for text, _, _ in segments)) != inventory("".join(glyph.text for glyph in glyphs)):
        raise ValueError("PDF glyph inventory changed")
    return segments


def page_glyphs(layout, *, require_render_mode: bool = False) -> list[Glyph]:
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
            mode = getattr(item, "rendermode", None)
            if require_render_mode and mode not in range(8):
                raise ValueError("PDF glyph visibility metadata missing")
            if mode in (3, 7):
                return
            if not item.upright:
                raise ValueError("Rotated PDF text needs separate review")
            result.append(Glyph(item.get_text(), *item.bbox, original=item))
        elif isinstance(item, LTContainer):
            for child in item:
                visit(child)

    visit(layout)
    return result


def reordered_pdfminer_layout(layout):
    """Experimental trusted-interpreter page adapter for Unstructured fast.

    Keep exact page dimensions and real segment boxes. No layout analysis is
    rerun (which would undo the spatial order). Missing visibility metadata
    or unsupported transforms reject this candidate, never fall back. Rotated
    rotated labels keep their real page boxes and separate text runs.
    """
    from pdfminer.layout import (
        LTAnno,
        LTContainer,
        LTPage,
        LTTextBoxHorizontal,
        LTTextLineHorizontal,
    )

    ordered = LTPage(layout.pageid, layout.bbox, layout.rotate)
    runs = [run for glyphs in _oriented_glyphs(layout).values() for run in _positioned_runs(glyphs)]
    for text, _, members in runs:
        line = LTTextLineHorizontal(word_margin=0.1)
        previous = None
        for glyph in members:
            if previous is not None:
                gap = glyph.x0 - previous.x1
                height = max(glyph.y1 - glyph.y0, previous.y1 - previous.y0)
                if (gap > 0.15 * height and not previous.text[-1:].isspace()
                        and not glyph.text[:1].isspace()):
                    LTContainer.add(line, LTAnno(" "))
            # Keep actual LTChar objects: upstream link-to-word mapping uses
            # their individual boxes, not only a segment's aggregate bbox.
            LTContainer.add(line, glyph.original)
            previous = glyph
        LTContainer.add(line, LTAnno("\n"))  # Flush the final word for link mapping.
        if line.get_text().strip() != text:
            raise ValueError("Reordered PDF line differs from checked glyph run")
        # Ordering uses a rotated coordinate frame; citations/links must use
        # ORIGINAL page boxes, never the normalized frame.
        line.set_bbox((min(g.original.x0 for g in members), min(g.original.y0 for g in members),
                       max(g.original.x1 for g in members), max(g.original.y1 for g in members)))
        box = LTTextBoxHorizontal()
        box.add(line)
        ordered.add(box)
    return ordered


def _oriented_glyphs(layout) -> dict[float, list[Glyph]]:
    """Trusted visible characters, grouped by reliable rotation direction.

    Only temporary Glyph boxes are normalized. Original LTChar objects and
    matrices remain untouched. Angles never share a line or script anchor.
    """
    from pdfminer.layout import LTChar, LTContainer

    groups: dict[float, list[Glyph]] = {}

    def visit(item):
        if isinstance(item, LTContainer):
            for child in item:
                visit(child)
            return
        if not isinstance(item, LTChar):
            return
        mode = getattr(item, "rendermode", None)
        if mode not in range(8):
            raise ValueError("PDF glyph visibility metadata missing")
        if mode in (3, 7):
            return
        matrix = getattr(item, "matrix", None)
        if (not isinstance(matrix, (tuple, list)) or len(matrix) != 6
                or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in matrix)):
            raise ValueError("PDF glyph direction metadata missing")
        a, b, c, d, _, _ = matrix
        scale_x, scale_y = math.hypot(a, b), math.hypot(c, d)
        if scale_x == 0 or scale_y == 0 or a * d - b * c <= 0:
            raise ValueError("Rotated or mirrored PDF text needs separate review")
        angle = math.degrees(math.atan2(b, a)) % 360
        direction = (round(angle / 90) * 90) % 360
        difference = abs((angle - direction + 180) % 360 - 180)
        if difference > 1e-5:
            # Float-scaled fonts share the same rotation with tiny rounding
            # differences. Do not mix genuinely different label directions.
            direction = round(angle, 4)
        if direction == 0:
            if not item.upright:
                raise ValueError("Rotated PDF text has inconsistent direction")
        elif abs(a * c + b * d) > 1e-6 * scale_x * scale_y:
            raise ValueError("Rotated PDF text has unsupported shear")

        def normalize(x, y):
            if direction == 90:
                return y, -x
            if direction == 180:
                return -x, -y
            if direction == 270:
                return -y, x
            if direction == 0:
                return x, y
            radians = math.radians(direction)
            cosine, sine = math.cos(radians), math.sin(radians)
            return cosine * x + sine * y, -sine * x + cosine * y

        corners = [normalize(x, y) for x in (item.x0, item.x1) for y in (item.y0, item.y1)]
        groups.setdefault(direction, []).append(Glyph(
            item.get_text(), min(x for x, _ in corners), min(y for _, y in corners),
            max(x for x, _ in corners), max(y for _, y in corners), original=item,
        ))

    visit(layout)
    return groups
