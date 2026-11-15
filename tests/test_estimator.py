import json
from types import SimpleNamespace

import pytest

from src.estimator.estimator import Rejected, estimate, validate

CFG = {"model": "m", "effort": "high", "max_tokens": 100, "prompt_version": "v1"}
GOOD = {"p_home": 0.5, "p_draw": 0.25, "p_away": 0.25, "confidence_note": "n", "key_factors": ["a"]}


class FakeClaude:
    def __init__(self, text, stop_reason="end_turn"):
        self.kwargs = None
        self.messages = SimpleNamespace(create=self._create)
        self._text, self._stop = text, stop_reason

    def _create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(content=[SimpleNamespace(type="thinking"),
                                        SimpleNamespace(type="text", text=self._text)],
                               stop_reason=self._stop)


def test_validate_accepts_good_estimate():
    assert validate(json.dumps(GOOD))["p_home"] == 0.5


@pytest.mark.parametrize("change,reason", [
    ({"p_home": 0.6}, "sum to"),
    ({"p_home": 0.995, "p_draw": 0.0025, "p_away": 0.0025}, "outside"),
    ({"p_home": "0.5"}, "not a number"),
    ({"key_factors": "x"}, "wrong type"),
])
def test_validate_rejects(change, reason):
    with pytest.raises(Rejected, match=reason):
        validate(json.dumps({**GOOD, **change}))


def test_validate_rejects_non_json():
    with pytest.raises(Rejected, match="not valid JSON"):
        validate("p_home is 0.5")


def test_sum_tolerance_boundary():
    validate(json.dumps({**GOOD, "p_home": 0.509}))          # 1.009 is inside 1 +/- 0.01
    with pytest.raises(Rejected):
        validate(json.dumps({**GOOD, "p_home": 0.52}))


def test_estimate_ok_records_model_and_prompt():
    fake = FakeClaude(json.dumps(GOOD))
    out = estimate(fake, CFG, {"home": "A"})
    assert out["status"] == "ok" and out["probs"] == {"home": 0.5, "draw": 0.25, "away": 0.25}
    assert out["model"] == "m" and out["prompt_version"] == "v1" and len(out["prompt_sha256"]) == 64
    assert fake.kwargs["output_config"]["effort"] == "high"
    assert json.loads(fake.kwargs["messages"][0]["content"]) == {"home": "A"}


def test_estimate_rejects_without_fixing():
    out = estimate(FakeClaude(json.dumps({**GOOD, "p_home": 0.7})), CFG, {})
    assert out["status"] == "rejected" and "sum to" in out["reject_reason"] and "probs" not in out
    assert out["raw_response"] is not None        # the bad output is kept for the log


def test_estimate_rejects_truncated_or_refused_response():
    out = estimate(FakeClaude(json.dumps(GOOD), stop_reason="max_tokens"), CFG, {})
    assert out["status"] == "rejected" and "max_tokens" in out["reject_reason"]
