import hashlib

from services.web_body import body_span
from services.web_retrieval import snapshot_sources, validate_web_source


def test_navigation_and_related_links_never_become_evidence_but_offsets_stay_original():
    navigation = "* [Home](https://example.edu/home)\n" * 6
    main = "# Graph traversal\n\n" + "Vertices are discovered before they enter the queue. " * 35
    body = navigation + main + "\n## Related articles\nFooter should not enter evidence."
    rows = snapshot_sources({"url": "https://example.edu/bfs", "raw_content": body}, "2026-10-29T00:00:00Z")
    assert rows and rows[0]["web_snapshot"]["start"] == len(navigation)
    assert rows[-1]["web_snapshot"]["end"] == len(navigation + main + "\n")
    for row in rows:
        validate_web_source(row)
        span = row["web_snapshot"]
        assert row["content"] == body[span["start"]:span["end"]]
        assert row["version"] == hashlib.sha256(body.encode()).hexdigest()
        assert "Footer" not in row["content"] and "[Home]" not in row["content"]


def test_code_heading_and_closing_fence_are_not_footer_markers():
    body = "Introduction. " * 10 + "\n````markdown\n## Related articles\n```\n## About the author\n````\nAfter code."
    assert body_span(body) == (0, len(body))


def test_meaningful_intro_faq_and_citations_are_preserved():
    body = "Important premise. " * 10 + "\n# Main topic\n## Frequently asked questions\nFIFO.\n## References\nSource."
    assert body_span(body) == (0, len(body))


def test_plain_text_and_unmarked_biography_are_not_claimed_semantically_filtered():
    body = "Algorithm explanation. " * 20 + "Author biography without a structural marker."
    assert body_span(body) == (0, len(body))


def test_non_ascii_offsets_and_tilde_fences_remain_exact():
    body = "队列按先进先出顺序处理顶点。" * 30 + "\n~~~\n## 作者简介\n~~~\n## 作者简介\n不应选中"
    start, end = body_span(body)
    assert start == 0 and body[end:].startswith("## 作者简介\n不应选中")
