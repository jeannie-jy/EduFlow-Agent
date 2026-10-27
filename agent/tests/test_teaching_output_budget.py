import pytest

from scripts.audit_teaching_output_budget import stage_output_bound


@pytest.mark.parametrize("stage,tokens", [("baseline", 196608), ("candidate", 190464)])
def test_counts_expanded_format_attempts_and_gateway_reservations(stage, tokens):
    once = stage_output_bound(stage, 40, gateway_attempts=1)
    retried = stage_output_bound(stage, 40, gateway_attempts=3)
    assert once["allowed_output_tokens"] == tokens * 40
    assert retried["allowed_output_tokens"] == once["allowed_output_tokens"] * 3
    assert retried["generation_requests"] == once["generation_requests"] * 3
    frames = next(row for row in retried["phases"] if row["phase"] == "frames")
    assert frames["format_attempt_output_caps"] == [8192, 16384]
    assert frames["provider_requests"] == 40 * 6 * 2 * 3


@pytest.mark.parametrize("stage,count,attempts", [("other", 40, 3), ("baseline", 0, 3), ("baseline", 40, 0)])
def test_rejects_invalid_bounds(stage, count, attempts):
    with pytest.raises(ValueError):
        stage_output_bound(stage, count, gateway_attempts=attempts)
