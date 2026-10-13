import json
import sys
from pathlib import Path

sys.path.insert(0, "agent")
from evals.graders.evidence_spans import validate_gold
from services.teaching_evidence import digest

base = Path("agent/evals/datasets/teaching_independent_candidates_20261013")
sid = "TheBubbleSort"
doc = json.loads((base / "canonical" / (sid + ".document.json")).read_text(encoding="utf-8"))
loc = "section:1"
text = doc["sections"][loc]
items = [
    ("Basic bubble sort makes multiple passes through a list.", "The **bubble sort** makes multiple passes through a list."),
    ("Bubble sort compares adjacent items.", "It compares\nadjacent items and exchanges those that are out of order."),
    ("Out-of-order adjacent items are exchanged.", "It compares\nadjacent items and exchanges those that are out of order."),
    ("Each completed pass places the next largest value in its proper position.", "Each pass\nthrough the list places the next largest value in its proper place."),
    ("For a list of n items with n at least one, the first pass compares n-1 adjacent pairs.", "If there are\n:math:`n` items in the list, then there are :math:`n-1` pairs of items that\nneed to be compared on the first pass."),
    ("Once a maximum value participates in a pair, it keeps moving along until the pass completes.", "once\nthe largest value in the list is part of a pair, it will continually be\nmoved along until the pass is complete."),
    ("At the start of the second pass the largest value is already in place.", "At the start of the second pass, the largest value is now in place."),
    ("For n at least two, the second pass has n-1 remaining items and n-2 pairs to compare.", "There are :math:`n-1` items left to sort, meaning that there will be\n:math:`n-2` pairs."),
    ("The basic fixed-pass algorithm uses n-1 passes for a list of n items, n at least one.", "Since each pass places the next largest value in\nplace, the total number of passes necessary will be :math:`n-1`."),
    ("After the n-1 passes, the smallest item is correctly placed without further processing, for n at least one.", "After\ncompleting the :math:`n-1` passes, the smallest item must be in the\ncorrect position with no further processing required."),
    ("The provided bubble_sort function modifies the passed list by exchanging its items.", "It takes the list as a\nparameter and modifies it by exchanging items as necessary."),
    ("The demonstrated three-assignment swap preserves a displaced value in temporary storage.", "    temp = a_list[i]\n    a_list[i] = a_list[j]\n    a_list[j] = temp"),
    ("Omitting temporary storage in the described sequential swap overwrites one of the values.", "Without the\ntemporary storage, one of the values would be overwritten."),
    ("Python's simultaneous assignment can express the exchange in one statement.", "Using simultaneous\nassignment, the exchange operation can be done in one statement."),
    ("The basic function iterates its outer bound from len(a_list)-1 down to one.", "    def bubble_sort(a_list):\n        for i in range(len(a_list) - 1, 0, -1):"),
    ("For each basic outer bound i, the inner loop uses range(i) to compare indexes j and j+1.", "            for j in range(i):\n                if a_list[j] > a_list[j + 1]:"),
    ("The basic function swaps adjacent items only when the left value is strictly greater.", "                if a_list[j] > a_list[j + 1]:\n                    temp = a_list[j]\n                    a_list[j] = a_list[j + 1]\n                    a_list[j + 1] = temp"),
    ("The basic fixed-pass implementation performs n-1 passes regardless of the initial arrangement, for n at least one.", "regardless of how the\nitems are arranged in the initial list, :math:`n - 1` passes will be\nmade to sort a list of size :math:`n`."),
    ("The basic comparison total is the sum of the first n-1 positive integers.", "The total number of comparisons is the sum\nof the first :math:`n - 1` integers."),
    ("The displayed basic comparison sum equals one half n squared minus one half n.", "The sum of\nthe first :math:`n - 1` integers is\n:math:`\\frac{1}{2}n^{2} + \\frac{1}{2}n - n`, which is\n:math:`\\frac{1}{2}n^{2} - \\frac{1}{2}n`."),
    ("The source bounds the basic comparison count by O(n squared).", "This is still\n:math:`O(n^{2})` comparisons."),
    ("For an already ordered list, basic bubble sort makes no exchanges.", "In the best case, if the list is already\nordered, no exchanges will be made."),
    ("In the stated worst case, every comparison causes an exchange.", "However, in the worst case, every\ncomparison will cause an exchange."),
    ("A complete pass with no exchanges establishes that the list is sorted.", "if during a pass there are no exchanges, then we\nknow that the list must be sorted."),
    ("Short bubble sort modifies the algorithm to stop early when it finds the list sorted.", "A bubble sort can be modified to stop\nearly if it finds that the list has become sorted."),
    ("The shown short version resets exchanges to False at the start of every outer pass.", "    def bubble_sort_short(a_list):\n        for i in range(len(a_list) - 1, 0, -1):\n            exchanges = False"),
    ("An out-of-order pair sets the short version's exchanges flag to True.", "                if a_list[j] > a_list[j + 1]:\n                    exchanges = True"),
    ("The shown short version swaps with simultaneous assignment.", "                    a_list[j], a_list[j + 1] = a_list[j + 1], a_list[j]"),
    ("The short version breaks out of the outer loop when the pass has no exchanges.", "            if not exchanges:\n                break"),
]
facts = []
for i, (statement, quote) in enumerate(items, 1):
    low, high = 0, len(text)
    if 15 <= i <= 17:
        low = text.index(".. activecode:: lst_bubble")
        high = text.index("The following animation", low)
    elif i >= 26:
        low = text.index(".. activecode:: lst_shortbubble")
        high = text.index(".. Finally", low)
    assert text[low:high].count(quote) == 1, (i, quote, text[low:high].count(quote))
    start = text.index(quote, low, high)
    facts.append({"gold_fact_id": f"runestone-bubble:{i:02d}", "statement": statement,
                  "evidence_groups": [[{"source_id": sid, "locator": loc, "start": start,
                                        "end": start + len(quote), "quote": quote}]]})
validate_gold(facts, {sid: doc})
(base / "bubble-gold-draft.json").write_text(json.dumps({
    "status": "source_reviewed_draft_not_frozen", "source_id": sid, "document_sha256": digest(doc),
    "reviewer_type": "self_source_review", "premises_checked": True,
    "identity_dedup_checked": False, "formal_preflight_passed": False,
    "limits": "Text and included code only; missing figures excluded. Average swap frequency excluded because distribution premise is unstated. Final cross-source identity review and 40-case allocation pending.",
    "facts": facts, "provider_calls": 0}, ensure_ascii=False, indent=2), encoding="utf-8")
print("source-reviewed draft facts", len(facts))
