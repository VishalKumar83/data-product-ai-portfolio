"""
Human-in-the-loop trust layer.

For each agent finding we compute an *adjusted confidence* that combines:
  - the agent's self-reported confidence, and
  - whether its cited evidence can actually be found in the pitch text
    (quotes that don't appear in the pitch are flagged as unverified),
plus rule-based flags (e.g. missing financial data).

Findings below the threshold are surfaced to the analyst for review / override.
"""
from __future__ import annotations

import re

LOW = 0.5
HIGH = 0.75


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9$%.]+", " ", (s or "").lower()).strip()


def evidence_found(quote: str, pitch: str) -> bool:
    """True if the quote (or most of its words, in order-insensitive form) appears in the pitch."""
    q, p = _norm(quote), _norm(pitch)
    if not q:
        return False
    if q in p:
        return True
    words = [w for w in q.split() if len(w) > 2]
    if not words:
        return False
    hits = sum(1 for w in words if w in p.split())
    return hits / len(words) >= 0.8


def level(conf: float) -> str:
    if conf >= HIGH:
        return "High"
    if conf >= LOW:
        return "Medium"
    return "Low"


def assess(stage_outputs: dict, pitch: str) -> dict:
    """
    stage_outputs: {"financial": dict, "market": dict, "tech": dict, "traction": dict, "risk": dict}
    Returns per-stage trust info and a list of findings that need analyst review.
    """
    per_stage = {}
    review = []
    for stage, out in stage_outputs.items():
        ev = out.get("evidence") or []
        verified = [e for e in ev if evidence_found(e, pitch)]
        unverified = [e for e in ev if not evidence_found(e, pitch)]
        ratio = (len(verified) / len(ev)) if ev else 0.0
        self_conf = float(out.get("confidence", 0.5))
        adjusted = round(self_conf * (0.5 + 0.5 * ratio), 2)

        flags = []
        if self_conf < LOW:
            flags.append(f"Agent reported low confidence ({self_conf:.2f})")
        if not ev:
            flags.append("No evidence quoted from the pitch")
        if unverified:
            flags.append(f"{len(unverified)} cited quote(s) not found in the pitch")
        if stage == "financial":
            # only the core numbers count as missing financial data
            missing = [k for k in ("ask_usd", "valuation_usd", "annual_revenue_usd", "monthly_burn_usd")
                       if out.get(k) is None]
            if missing:
                flags.append("Missing financial data: " + ", ".join(missing))
                adjusted = round(adjusted * (1 - 0.08 * min(len(missing), 5)), 2)

        info = {
            "self_confidence": self_conf,
            "evidence_verified": len(verified),
            "evidence_total": len(ev),
            "unverified_evidence": unverified,
            "adjusted_confidence": adjusted,
            "level": level(adjusted),
            "flags": flags,
        }
        per_stage[stage] = info
        if info["level"] == "Low" or unverified:
            review.append({"stage": stage, "adjusted_confidence": adjusted, "flags": flags})

    avg = round(sum(s["adjusted_confidence"] for s in per_stage.values()) / max(len(per_stage), 1), 2)
    return {"per_stage": per_stage, "needs_review": review, "avg_confidence": avg,
            "overall_level": level(avg)}
