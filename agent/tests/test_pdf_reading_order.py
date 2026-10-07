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
