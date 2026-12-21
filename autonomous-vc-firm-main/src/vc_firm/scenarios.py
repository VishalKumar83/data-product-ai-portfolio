"""
Deterministic investment model: prioritization score + Bull/Base/Bear scenarios + sensitivity testing.

Kept in plain Python (not the LLM) so results are reproducible and explainable:
the agents produce the scores, this module turns them into numbers a partner can act on.

Model
-----
quality (0-10)  = weighted average of agent scores, penalised by risk
Scenarios       = exit value as a multiple of today's entry valuation, with probabilities
                  that shift with quality:
                    Bull: big outcome      Base: modest outcome      Bear: write-off (0x)
MOIC per case   = exit multiple x (1 - dilution before exit)
Expected MOIC   = probability-weighted MOIC
Sensitivity     = one-at-a-time stress test of each assumption (tornado table)
"""
from __future__ import annotations

from copy import deepcopy

# Prioritization weights (sum to 1). Risk is inverted: lower risk -> higher priority.
WEIGHTS = {"market": 0.25, "tech": 0.20, "traction": 0.20, "financial": 0.15, "risk_inverse": 0.20}

DEFAULT_ASSUMPTIONS = {
    "dilution_before_exit": 0.40,   # future rounds dilute today's ownership by 40%
    "bull_multiple_base": 10.0,     # bull exit multiple = 10x + 2x per quality point
    "bull_multiple_per_q": 2.0,
    "base_multiple_base": 1.0,      # base exit multiple = 1x + 0.5x per quality point
    "base_multiple_per_q": 0.5,
    "p_bull_base": 0.05,            # P(bull) = 5% + 2.5pp per quality point
    "p_bull_per_q": 0.025,
    "p_bear_base": 0.70,            # P(bear) = 70% - 4pp per quality point
    "p_bear_per_q": -0.04,
}

# Decision thresholds on expected MOIC (tune these against the labelled evaluation cases)
THRESHOLDS = {"invest_moic": 3.5, "review_moic": 2.0}


def priority_score(scores: dict) -> float:
    """0-100 prioritization score from agent scores (each 0-10; risk is 'higher = riskier')."""
    s = (WEIGHTS["market"] * scores["market"]
         + WEIGHTS["tech"] * scores["tech"]
         + WEIGHTS["traction"] * scores["traction"]
         + WEIGHTS["financial"] * scores["financial"]
         + WEIGHTS["risk_inverse"] * (10 - scores["risk"]))
    return round(10 * s, 1)


def quality_index(scores: dict) -> float:
    """0-10 quality used to set scenario multiples and probabilities."""
    return round(priority_score(scores) / 10, 2)


def scenarios(scores: dict, assumptions: dict | None = None, quality_shift: float = 0.0) -> dict:
    a = {**DEFAULT_ASSUMPTIONS, **(assumptions or {})}
    q = max(0.0, min(10.0, quality_index(scores) + quality_shift))

    p_bull = max(0.0, min(0.9, a["p_bull_base"] + a["p_bull_per_q"] * q))
    p_bear = max(0.0, min(0.95, a["p_bear_base"] + a["p_bear_per_q"] * q))
    p_base = 1.0 - p_bull - p_bear
    if p_base < 0:  # renormalise if a stress test pushes probabilities over 100%
        total = p_bull + p_bear
        p_bull, p_bear, p_base = p_bull / total, p_bear / total, 0.0

    keep = 1.0 - a["dilution_before_exit"]
    cases = {
        "bull": {"probability": p_bull, "exit_multiple": a["bull_multiple_base"] + a["bull_multiple_per_q"] * q},
        "base": {"probability": p_base, "exit_multiple": a["base_multiple_base"] + a["base_multiple_per_q"] * q},
        "bear": {"probability": p_bear, "exit_multiple": 0.0},
    }
    for c in cases.values():
        c["moic"] = round(c["exit_multiple"] * keep, 2)
        c["probability"] = round(c["probability"], 3)
        c["exit_multiple"] = round(c["exit_multiple"], 2)
    expected = sum(c["probability"] * c["moic"] for c in cases.values())
    return {"quality_index": round(q, 2), "cases": cases, "expected_moic": round(expected, 2),
            "assumptions": a}


def model_recommendation(expected_moic: float) -> str:
    if expected_moic >= THRESHOLDS["invest_moic"]:
        return "INVEST"
    if expected_moic >= THRESHOLDS["review_moic"]:
        return "REVIEW"
    return "PASS"


def sensitivity(scores: dict, assumptions: dict | None = None) -> list[dict]:
    """
    One-at-a-time stress tests. For each driver, compute expected MOIC at a low and high
    setting; the 'swing' shows which assumption the decision is most sensitive to.
    """
    base_a = {**DEFAULT_ASSUMPTIONS, **(assumptions or {})}
    base = scenarios(scores, base_a)["expected_moic"]

    def run(change: dict | None = None, q_shift: float = 0.0) -> float:
        a = deepcopy(base_a)
        if change:
            a.update(change)
        return scenarios(scores, a, quality_shift=q_shift)["expected_moic"]

    tests = [
        ("Agent scores (quality ±1 pt)", run(q_shift=-1), run(q_shift=+1)),
        ("Dilution before exit (55% / 25%)", run({"dilution_before_exit": 0.55}),
         run({"dilution_before_exit": 0.25})),
        ("Bull exit multiple (×0.5 / ×1.5)",
         run({"bull_multiple_base": base_a["bull_multiple_base"] * 0.5,
              "bull_multiple_per_q": base_a["bull_multiple_per_q"] * 0.5}),
         run({"bull_multiple_base": base_a["bull_multiple_base"] * 1.5,
              "bull_multiple_per_q": base_a["bull_multiple_per_q"] * 1.5})),
        ("Base exit multiple (×0.5 / ×1.5)",
         run({"base_multiple_base": base_a["base_multiple_base"] * 0.5,
              "base_multiple_per_q": base_a["base_multiple_per_q"] * 0.5}),
         run({"base_multiple_base": base_a["base_multiple_base"] * 1.5,
              "base_multiple_per_q": base_a["base_multiple_per_q"] * 1.5})),
        ("Probability of write-off (+10pp / −10pp)",
         run({"p_bear_base": base_a["p_bear_base"] + 0.10}),
         run({"p_bear_base": base_a["p_bear_base"] - 0.10})),
    ]
    rows = []
    for name, low, high in tests:
        rows.append({
            "driver": name,
            "expected_moic_low": low,
            "expected_moic_base": base,
            "expected_moic_high": high,
            "swing": round(abs(high - low), 2),
            "decision_flips": len({model_recommendation(low), model_recommendation(base),
                                   model_recommendation(high)}) > 1,
        })
    rows.sort(key=lambda r: r["swing"], reverse=True)
    return rows


def full_model(scores: dict, assumptions: dict | None = None) -> dict:
    sc = scenarios(scores, assumptions)
    return {
        "scores": scores,
        "priority_score": priority_score(scores),
        "quality_index": sc["quality_index"],
        "scenarios": sc["cases"],
        "expected_moic": sc["expected_moic"],
        "model_recommendation": model_recommendation(sc["expected_moic"]),
        "sensitivity": sensitivity(scores, assumptions),
        "assumptions": sc["assumptions"],
    }


def format_for_agents(model: dict) -> str:
    """Compact text version of the model output, passed to the Memo Writer and Managing Partner."""
    c = model["scenarios"]
    lines = [
        f"Prioritization score: {model['priority_score']}/100 (quality index {model['quality_index']}/10)",
        f"Bull: {c['bull']['probability']:.0%} chance, {c['bull']['moic']}x MOIC",
        f"Base: {c['base']['probability']:.0%} chance, {c['base']['moic']}x MOIC",
        f"Bear: {c['bear']['probability']:.0%} chance, {c['bear']['moic']}x MOIC (write-off)",
        f"Probability-weighted expected MOIC: {model['expected_moic']}x -> model recommendation "
        f"{model['model_recommendation']} (INVEST >= {THRESHOLDS['invest_moic']}x, REVIEW >= {THRESHOLDS['review_moic']}x)",
        "Most sensitive drivers: " + "; ".join(
            f"{r['driver']}: {r['expected_moic_low']}x-{r['expected_moic_high']}x"
            + (" (decision flips)" if r["decision_flips"] else "")
            for r in model["sensitivity"][:3]),
    ]
    return "\n".join(lines)
