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


def test_distant_diagram_label_cannot_be_the_body_line_anchor():
    glyphs = [Glyph("label", 200, 110, 230, 130),
              Glyph("body ", 0, 100, 100, 130), Glyph("u", 100, 88, 112, 120),
              Glyph(".", 112, 100, 118, 130)]
    assert ordered_segments(glyphs) == ["body u.", "label"]


def test_neighboring_font_runs_keep_a_lower_variable_in_the_body():
    glyphs = [Glyph("diagram", 300, 60, 350, 90),
              Glyph("of ", 0, 43, 40, 91), Glyph("u", 40, 30, 65, 81),
              Glyph(", and ", 65, 43, 150, 91), Glyph("v", 150, 30, 173, 81),
              Glyph(".", 173, 43, 180, 91)]
    assert ordered_segments(glyphs) == ["of u, and v.", "diagram"]


def test_nearby_but_vertically_distinct_lines_are_not_joined():
    glyphs = [Glyph("first", 0, 100, 50, 120), Glyph("second", 0, 70, 50, 90)]
    assert ordered_segments(glyphs) == ["first", "second"]


def test_local_font_fallback_cannot_seed_a_new_vertical_anchor():
    glyphs = [Glyph("label", 200, 110, 230, 130), Glyph("body ", 0, 100, 100, 130),
              Glyph("u", 100, 88, 112, 120), Glyph(".", 112, 100, 118, 130),
              Glyph("w", 118, 76, 130, 108)]
    assert ordered_segments(glyphs) == ["body u.", "label", "w"]


def test_local_font_fallback_requires_body_references_on_both_sides():
    glyphs = [Glyph("label", 200, 110, 230, 130),
              Glyph("body ", 0, 100, 100, 130), Glyph("u", 100, 88, 112, 120)]
    assert ordered_segments(glyphs) == ["body", "label", "u"]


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
    char.matrix = (1, 0, 0, 1, 0, 0)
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


def test_contiguous_multicharacter_script_moves_as_a_run():
    glyphs = [Glyph("u", 0, 100, 15, 150),
              Glyph("k", 15, 82, 24, 117),
              Glyph("-", 24, 82, 30, 117),
              Glyph("1", 30, 82, 40, 117),
              Glyph(",u", 40, 100, 62, 150)]
    assert ordered_segments(glyphs) == ["uk-1,u"]


def test_script_run_does_not_cross_wide_gap():
    glyphs = [Glyph("u", 0, 100, 15, 130), Glyph("k", 15, 100, 24, 120),
              Glyph("-1", 80, 100, 100, 120)]
    assert ordered_segments(glyphs) == ["uk", "-1"]


def test_script_run_does_not_propagate_ambiguous_anchor():
    glyphs = [Glyph("u", 0, 100, 15, 150), Glyph("v", 1, 100, 16, 150),
              Glyph("k", 15, 82, 24, 117), Glyph("-1", 24, 82, 40, 117)]
    assert ordered_segments(glyphs) == ["uv", "k-1"]


def test_script_run_does_not_attach_different_size_neighbor():
    glyphs = [Glyph("u", 0, 100, 15, 150), Glyph("k", 15, 82, 24, 117),
              Glyph("1", 24, 70, 30, 80)]
    assert ordered_segments(glyphs) == ["uk", "1"]


def test_script_run_does_not_pull_prefix_via_trailing_anchor():
    # Only final h can anchor to the larger glyph on its left; never move i/t.
    glyphs = [Glyph("B", 10, 100, 20, 150), Glyph("i", 0, 82, 8, 117),
              Glyph("t", 8, 82, 16, 117), Glyph("h", 20, 82, 30, 117)]
    assert ordered_segments(glyphs) == ["Bh", "it"]


def test_script_run_does_not_bridge_base_font_boundary():
    from types import SimpleNamespace

    italic = SimpleNamespace(fontname="Italic")
    regular = SimpleNamespace(fontname="Regular")
    glyphs = [Glyph("v", 0, 100, 15, 150, original=italic),
              Glyph("7", 15, 82, 27, 117, original=regular),
              Glyph("-1", 27, 82, 39, 117, original=regular)]
    assert ordered_segments(glyphs) == ["v7", "-1"]


def test_script_run_does_not_infer_digit_only_label_or_ordinal():
    glyphs = [Glyph("v", 0, 100, 15, 150), Glyph("7", 15, 82, 27, 117),
              Glyph("9", 27, 82, 39, 117)]
    assert ordered_segments(glyphs) == ["v7", "9"]


def test_contiguous_operator_script_preserves_plus_without_inference():
    glyphs = [Glyph("x", 0, 100, 15, 150), Glyph("q", 15, 82, 24, 117),
              Glyph("+", 24, 82, 30, 117), Glyph("2", 30, 82, 40, 117)]
    assert ordered_segments(glyphs) == ["xq+2"]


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


@pytest.mark.parametrize("matrix,boxes", [
    ((0, -1, 1, 0, 0, 0), [(10, 40, 30, 50), (10, 30, 30, 40)]),
    ((0, 1, -1, 0, 0, 0), [(10, 30, 30, 40), (10, 40, 30, 50)]),
    ((-1, 0, 0, -1, 0, 0), [(40, 10, 50, 30), (30, 10, 40, 30)]),
])
def test_axis_rotated_labels_recover_order_but_keep_real_boxes(matrix, boxes):
    from copy import copy

    from services.pdf_reading_order import reordered_pdfminer_layout

    page = _layout(upright=False)
    first = next(iter(page))
    first.matrix = matrix
    first.set_bbox(boxes[0])
    second = copy(first)
    second._text = "B"
    second.set_bbox(boxes[1])
    page.add(second)
    page._objs.reverse()
    box = next(iter(reordered_pdfminer_layout(page)))
    line = next(iter(box))
    assert line.get_text() == "AB\n"
    assert list(line)[:2] == [first, second]
    assert first.bbox == boxes[0] and second.bbox == boxes[1]
    assert first.matrix == matrix and second.matrix == matrix
    assert box.bbox == (min(b[0] for b in boxes), min(b[1] for b in boxes),
                        max(b[2] for b in boxes), max(b[3] for b in boxes))


@pytest.mark.parametrize("matrix", [None, (0, 0, 0, 1, 0, 0),
                                    (-1, 0, 0, 1, 0, 0), (0, 1, -1, 0.2, 0, 0)])
def test_candidate_rejects_missing_degenerate_mirrored_or_sheared_direction(matrix):
    from services.pdf_reading_order import reordered_pdfminer_layout

    page = _layout(upright=False)
    next(iter(page)).matrix = matrix
    with pytest.raises(ValueError, match="direction|Rotated"):
        reordered_pdfminer_layout(page)


def test_arbitrary_orthogonal_rotation_is_normalized_without_changing_page_boxes():
    from copy import copy

    from services.pdf_reading_order import reordered_pdfminer_layout

    page = _layout()
    first = next(iter(page))
    first.matrix = (1, 1, -1, 1, 0, 0)
    first.set_bbox((0, 0, 15, 15))
    second = copy(first)
    second._text = "B"
    second.set_bbox((10, 10, 25, 25))
    page.add(second)
    page._objs.reverse()
    box = next(iter(reordered_pdfminer_layout(page)))
    assert box.get_text() == "AB\n"
    assert box.bbox == (0, 0, 25, 25)
    assert first.matrix == (1, 1, -1, 1, 0, 0)
    assert first.bbox == (0, 0, 15, 15)


def test_rotated_and_horizontal_glyphs_cannot_share_a_run():
    from copy import copy

    from services.pdf_reading_order import reordered_pdfminer_layout

    page = _layout()
    rotated = copy(next(iter(page)))
    rotated._text = "B"
    rotated.upright = False
    rotated.matrix = (0, -1, 1, 0, 0, 0)
    page.add(rotated)
    assert [box.get_text() for box in reordered_pdfminer_layout(page)] == ["A\n", "B\n"]
