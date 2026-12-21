"""
Task guardrails: validate every agent's output against its JSON schema.

If the output is not valid JSON for the schema, CrewAI sends the error back to the
agent and it retries (up to guardrail_max_retries). Retries are counted so the
evaluation framework can report which agents fail validation most often.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

try:  # json_repair ships with crewai
    import json_repair
except Exception:  # pragma: no cover
    json_repair = None

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str) -> Any:
    """Pull a JSON object out of an LLM answer (handles ```json fences and extra prose)."""
    text = (text or "").strip()
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    try:
        return json.loads(text, strict=False)   # strict=False: allow raw newlines inside strings
    except Exception:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        chunk = text[start:end + 1]
        try:
            return json.loads(chunk, strict=False)
        except Exception:
            if json_repair is not None:
                try:
                    return json_repair.loads(chunk)
                except Exception:
                    pass
    raise ValueError("No valid JSON object found in the answer.")


class GuardrailStats:
    """Counts validation failures (retries) per agent for KPI / failure-point analysis."""

    def __init__(self):
        self.retries: dict[str, int] = defaultdict(int)
        self.fallbacks: dict[str, int] = defaultdict(int)

    def as_dict(self) -> dict[str, int]:
        return dict(self.retries)


def make_schema_guardrail(model: type[BaseModel], stage: str, stats: GuardrailStats,
                          template: str, raw_fallback_field: str | None = None) -> Callable:
    """
    raw_fallback_field: for free-text agents (the memo writer), if the answer is not JSON but is
    substantial text, accept it as that field instead of failing the run (counted as a fallback).
    """
    def guardrail(output):  # no return annotation: CrewAI validates it strictly
        raw = getattr(output, "raw", output)
        try:
            data = extract_json(str(raw))
            if not isinstance(data, dict):
                raise ValueError("Top-level JSON must be an object.")
            obj = model.model_validate(data)
            return True, obj.model_dump_json()
        except (ValueError, ValidationError) as e:
            text = str(raw).split("Final Answer:")[-1].strip()
            if raw_fallback_field and len(text) > 80 and "{" not in text[:20]:
                stats.fallbacks[stage] += 1
                return True, model.model_validate({raw_fallback_field: text}).model_dump_json()
            stats.retries[stage] += 1
            return False, (f"Your answer was not valid JSON for the required schema ({e}). "
                           f"Reply with ONLY one JSON object, no prose, exactly in this shape: {template}")
    return guardrail
