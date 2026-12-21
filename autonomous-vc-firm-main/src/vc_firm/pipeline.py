"""
End-to-end due-diligence pipeline for one startup pitch.

  research crew (agents 1-5) -> scenario model + sensitivity -> decision crew (agents 6-7)
  -> trust layer -> logged to SQLite with timing, failure point and retries.
"""
from __future__ import annotations

import json
import time
import uuid

from . import storage
from .crew import VcFirmCrew, model_label
from .guardrails import extract_json
from .scenarios import format_for_agents, full_model
from .trust import assess

RESEARCH_STAGES = ["financial", "market", "tech", "traction", "risk"]
DECISION_STAGES = ["memo", "verdict"]


def _scores(outputs: dict) -> dict:
    return {
        "market": float(outputs["market"].get("market_score", 5)),
        "tech": float(outputs["tech"].get("tech_score", 5)),
        "traction": float(outputs["traction"].get("traction_score", 5)),
        "financial": float(outputs["financial"].get("financial_health_score", 5)),
        "risk": float(outputs["risk"].get("risk_score", 5)),
    }


def _compact(outputs: dict) -> str:
    """Compact JSON of the research outputs for the decision crew (drops long evidence lists)."""
    slim = {}
    for k in RESEARCH_STAGES:
        o = dict(outputs[k])
        o.pop("evidence", None)
        o.pop("assumptions", None)
        slim[k] = o
    return json.dumps(slim, separators=(",", ":"))


def run_due_diligence(pitch: str, *, batch_id=None, case_id=None, expected_label=None,
                      progress=None, verbose=False) -> dict:
    """
    Runs all 7 agents on one pitch and returns the full result dict.
    `progress(stage, done_count)` is called after each agent finishes (for the UI).
    On failure, the run is still logged (status='failed', failed_stage=<agent>) and the error re-raised.
    """
    storage.init_db()
    run_id = uuid.uuid4().hex[:12]
    storage.start_run(run_id, None, pitch, model_label(), batch_id, case_id, expected_label)

    t0 = time.time()
    last = [t0]
    stage_seconds: dict[str, float] = {}
    completed: list[str] = []
    all_stages = RESEARCH_STAGES + ["scenario_model"] + DECISION_STAGES

    def on_task_done(_output):
        stage = [s for s in RESEARCH_STAGES + DECISION_STAGES if s not in completed][0]
        now = time.time()
        stage_seconds[stage] = round(now - last[0], 1)
        last[0] = now
        completed.append(stage)
        if progress:
            progress(stage, len([s for s in completed if s != "scenario_model"]))

    vc = None
    try:
        vc = VcFirmCrew(verbose=verbose)
        # ---- Phase 1: research crew (agents 1-5) ----
        research = vc.research_crew(task_callback=on_task_done).kickoff(inputs={"pitch_data": pitch})
        outputs = {s: extract_json(t.raw) for s, t in zip(RESEARCH_STAGES, research.tasks_output)}

        # ---- Deterministic Bull/Base/Bear model + sensitivity testing ----
        scores = _scores(outputs)
        model = full_model(scores)
        completed.append("scenario_model")
        stage_seconds["scenario_model"] = round(time.time() - last[0], 2)
        last[0] = time.time()

        # ---- Phase 2: decision crew (agents 6-7) ----
        decision = vc.decision_crew(task_callback=on_task_done).kickoff(inputs={
            "pitch_data": pitch,
            "analysis_json": _compact(outputs),
            "model_summary": format_for_agents(model),
            "risk_json": json.dumps(outputs["risk"], separators=(",", ":")),
        })
        for s, t in zip(DECISION_STAGES, decision.tasks_output):
            outputs[s] = extract_json(t.raw)

        # ---- Trust layer ----
        trust = assess({k: outputs[k] for k in RESEARCH_STAGES}, pitch)
        agent_decision = outputs["verdict"].get("decision", "REVIEW")
        if agent_decision != model["model_recommendation"]:
            trust["needs_review"].append({
                "stage": "verdict",
                "adjusted_confidence": outputs["verdict"].get("conviction"),
                "flags": [f"Managing Partner says {agent_decision} but the scenario model says "
                          f"{model['model_recommendation']}"],
            })

        duration = round(time.time() - t0, 1)
        result = {
            "run_id": run_id,
            "company": outputs["financial"].get("company_name") or "Unknown",
            "pitch": pitch,
            "model_name": model_label(),
            "duration_sec": duration,
            "stage_seconds": stage_seconds,
            "guardrail_retries": vc.stats.as_dict(),
            "outputs": outputs,
            "scores": scores,
            "model": model,
            "trust": trust,
            "agent_decision": agent_decision,
        }
        storage.finish_run(
            run_id, company=result["company"], status="completed", duration_sec=duration,
            stage_seconds=stage_seconds, guardrail_retries=vc.stats.as_dict(),
            priority_score=model["priority_score"], expected_moic=model["expected_moic"],
            model_recommendation=model["model_recommendation"], agent_decision=agent_decision,
            avg_confidence=trust["avg_confidence"], low_conf_findings=len(trust["needs_review"]),
            result_json=result,
        )
        return result

    except Exception as e:
        failed_stage = next((s for s in all_stages if s not in completed), "unknown")
        storage.finish_run(
            run_id, status="failed", failed_stage=failed_stage, error=f"{type(e).__name__}: {e}"[:2000],
            duration_sec=round(time.time() - t0, 1), stage_seconds=stage_seconds,
            guardrail_retries=vc.stats.as_dict() if vc else {},
        )
        raise


def rescore(result: dict, score_overrides: dict) -> dict:
    """Recompute priority score, scenarios and sensitivity after an analyst overrides agent scores."""
    scores = {**result["scores"], **score_overrides}
    return full_model(scores)
