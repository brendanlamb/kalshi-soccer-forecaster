"""One Claude call per match -> validated probabilities. Invalid output is rejected, never repaired."""
import hashlib
import json
from pathlib import Path

OUTCOMES = ("home", "draw", "away")
SCHEMA = {
    "type": "object",
    "properties": {
        "p_home": {"type": "number"}, "p_draw": {"type": "number"}, "p_away": {"type": "number"},
        "confidence_note": {"type": "string"},
        "key_factors": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["p_home", "p_draw", "p_away", "confidence_note", "key_factors"],
    "additionalProperties": False,
}


# Which inputs each prompt version is given. Frozen with the prompt: never change an existing entry.
INPUT_SPEC = {"v1": {"context": False}, "v2": {"context": True}}


def input_spec(version):
    return INPUT_SPEC[version]


class Rejected(Exception):
    pass


def load_prompt(version):
    text = (Path(__file__).parent / f"prompt_{version}.txt").read_text()
    return text, hashlib.sha256(text.encode()).hexdigest()


def validate(raw_text):
    """Return the parsed estimate or raise Rejected with the reason."""
    try:
        data = json.loads(raw_text)
    except (TypeError, ValueError) as e:
        raise Rejected(f"not valid JSON: {e}")
    if not isinstance(data, dict):
        raise Rejected("not a JSON object")
    probs = []
    for key in ("p_home", "p_draw", "p_away"):
        v = data.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise Rejected(f"{key} missing or not a number")
        if not 0.01 <= v <= 0.99:
            raise Rejected(f"{key}={v} outside [0.01, 0.99]")
        probs.append(v)
    if abs(sum(probs) - 1) > 0.01:
        raise Rejected(f"probabilities sum to {sum(probs):.4f}")
    if not isinstance(data.get("confidence_note"), str) or not isinstance(data.get("key_factors"), list):
        raise Rejected("confidence_note or key_factors missing or wrong type")
    return data


def call_claude(client, cfg, prompt, inputs):
    """Return (raw_text, stop_reason, (input_tokens, output_tokens)). No model fallback."""
    response = client.messages.create(
        model=cfg["model"],
        max_tokens=cfg["max_tokens"],
        system=prompt,
        messages=[{"role": "user", "content": json.dumps(inputs, sort_keys=True)}],
        output_config={"effort": cfg["effort"], "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    text = next((b.text for b in response.content if b.type == "text"), None)
    usage = getattr(response, "usage", None)
    tokens = (getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None))
    return text, response.stop_reason, tokens


def estimate(client, cfg, inputs):
    """Return a dict with status 'ok' or 'rejected' plus everything needed to reproduce the call."""
    prompt, sha = load_prompt(cfg["prompt_version"])
    out = {"model": cfg["model"], "effort": cfg["effort"], "prompt_version": cfg["prompt_version"],
           "prompt_sha256": sha, "raw_response": None, "status": "rejected", "reject_reason": None,
           "input_tokens": None, "output_tokens": None}
    try:
        raw, stop_reason, (out["input_tokens"], out["output_tokens"]) = call_claude(client, cfg, prompt, inputs)
        out["raw_response"] = raw
        if stop_reason != "end_turn":
            raise Rejected(f"stop_reason={stop_reason}")
        data = validate(raw)
    except Rejected as r:
        out["reject_reason"] = str(r)
        return out
    out.update(status="ok", probs={o: data[f"p_{o}"] for o in OUTCOMES},
               confidence_note=data["confidence_note"], key_factors=data["key_factors"])
    return out
