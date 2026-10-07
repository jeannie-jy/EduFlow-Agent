"""Position-only candidate invariants, not semantic citation acceptance."""
from collections import Counter

import pytest

from services.pdf_reading_order import Glyph, ordered_segments


def test_font_fragment_does_not_move_subject_after_sentence():
    # Italic variable is drawn separately and slightly lower than body text.
    glyphs = [Glyph(" is included", 60, 100, 130, 120),
              Glyph("Assume ", 0, 100, 45, 120), Glyph("A", 46, 96, 58, 121)]
    assert ordered_segments(glyphs) == ["Assume A is included"]


def test_wide_column_gap_is_not_merged_into_one_sentence():
    assert ordered_segments([Glyph("left", 0, 0, 20, 10),
                             Glyph("right", 100, 0, 130, 10)]) == ["left", "right"]


def test_lines_do_not_drift_into_each_other():
    glyphs = [Glyph(str(index), index * 10, 100 - index * 3, index * 10 + 8, 110 - index * 3)
              for index in range(5)]
    assert len(ordered_segments(glyphs)) == 3


def test_equations_chinese_and_duplicate_glyphs_keep_exact_inventory():
    glyphs = [Glyph(text, index * 8, 0, index * 8 + 8, 10)
              for index, text in enumerate("中文 A⊆T′−A")]
    output = "".join(ordered_segments(list(reversed(glyphs))))
    assert Counter(output.replace(" ", "")) == Counter("中文A⊆T′−A")


@pytest.mark.parametrize("box", [(0, 0, -1, 1), (0, 1, 1, 1), (float("nan"), 0, 1, 1)])
def test_invalid_glyph_geometry_is_rejected(box):
    with pytest.raises(ValueError, match="glyph box"):
        ordered_segments([Glyph("A", *box)])


def _layout(*, mode=0, upright=True):
    from pdfminer.layout import LTChar, LTPage

    page = LTPage(4, (0, 0, 200, 100))
    char = LTChar.__new__(LTChar)
    char._text = "A"
    char.set_bbox((10, 20, 20, 40))
    char.upright = upright
    if mode is not None:
        char.rendermode = mode
    page.add(char)
    return page


@pytest.mark.parametrize("mode", [3, 7])
def test_candidate_drops_nonpainting_glyphs_before_rotation_check(mode):
    from services.pdf_reading_order import reordered_pdfminer_layout

    assert list(reordered_pdfminer_layout(_layout(mode=mode, upright=False))) == []


def test_candidate_requires_visibility_metadata():
    from services.pdf_reading_order import reordered_pdfminer_layout

    with pytest.raises(ValueError, match="visibility metadata"):
        reordered_pdfminer_layout(_layout(mode=None))


def test_candidate_preserves_page_and_real_segment_box():
    from services.pdf_reading_order import reordered_pdfminer_layout

    original = _layout()
    output = reordered_pdfminer_layout(original)
    assert (output.pageid, output.bbox, output.rotate) == (4, (0, 0, 200, 100), 0)
    assert [(item.get_text(), item.bbox) for item in output] == [("A\n", (10, 20, 20, 40))]
    assert len(list(original)) == 1  # Do not mutate interpreter output.


def test_candidate_rejects_visible_rotation():
    from services.pdf_reading_order import reordered_pdfminer_layout

    with pytest.raises(ValueError, match="Rotated"):
        reordered_pdfminer_layout(_layout(upright=False))


@pytest.mark.parametrize("script_y", [82, 115])
def test_small_script_attaches_to_unique_base_without_inventing_math(script_y):
    # Roman body anchors slightly above italic base, as in real slide fonts.
    glyphs = [Glyph("G", 0, 100, 20, 150),
              Glyph("A", 19, script_y, 34, script_y + 35),
              Glyph(" = graph", 35, 117, 130, 157)]
    assert ordered_segments(glyphs) == ["GA = graph"]


def test_small_annotation_does_not_attach_across_column_gap():
    glyphs = [Glyph("G", 0, 100, 20, 150), Glyph("A", 110, 82, 125, 117)]
    assert ordered_segments(glyphs) == ["G", "A"]


def test_ambiguous_script_is_not_assigned_arbitrarily():
    glyphs = [Glyph("G", 0, 100, 20, 150), Glyph("H", 1, 100, 21, 150),
              Glyph("A", 20, 82, 35, 117)]
    assert ordered_segments(glyphs) == ["GH", "A"]


def test_reordered_line_keeps_real_glyphs_for_upstream_link_mapping():
    from pdfminer.layout import LTChar

    from services.pdf_reading_order import reordered_pdfminer_layout

    original = _layout()
    char = next(iter(original))
    box = next(iter(reordered_pdfminer_layout(original)))
    line = next(iter(box))
    assert [item for item in line if isinstance(item, LTChar)] == [char]
    assert next(iter(line)) is char
    assert char.bbox == (10, 20, 20, 40)
    assert char.get_text() == "A"


def test_candidate_retains_exact_individual_boxes_after_character_sort():
    from copy import copy

    from services.pdf_reading_order import reordered_pdfminer_layout

    page = _layout()
    first = next(iter(page))
    second = copy(first)
    second._text = "B"
    second.set_bbox((22, 20, 32, 40))
    page.add(second)
    page._objs.reverse()
    box = next(iter(reordered_pdfminer_layout(page)))
    line = next(iter(box))
    assert list(line)[:2] == [first, second]
    assert line.get_text() == "AB\n"
