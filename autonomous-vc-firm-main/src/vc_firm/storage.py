"""
SQLite storage for runs, analyst overrides and KPI reporting.

KPIs
----
completion rate   = runs that finished all 7 agents / runs started
research time     = wall-clock seconds per run (and per agent)
failure points    = which agent a failed run stopped at + schema-validation retries per agent
"""
from __future__ import annotations

import json
import os
import sqlite3
import statistics
import time

DB_PATH = os.getenv("VC_DB_PATH", "vc_firm_runs.db")

STAGES = ["financial", "market", "tech", "traction", "risk", "memo", "verdict"]


def _conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    c = _conn()
    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS runs (
            id               TEXT PRIMARY KEY,
            batch_id         TEXT,
            case_id          TEXT,
            company          TEXT,
            pitch            TEXT,
            model            TEXT,
            status           TEXT,      -- running | completed | failed
            failed_stage     TEXT,
            error            TEXT,
            started_at       REAL,
            duration_sec     REAL,
            stage_seconds    TEXT,      -- JSON {stage: seconds}
            guardrail_retries TEXT,     -- JSON {stage: retries}
            priority_score   REAL,
            expected_moic    REAL,
            model_recommendation TEXT,
            agent_decision   TEXT,
            avg_confidence   REAL,
            low_conf_findings INTEGER,
            expected_label   TEXT,      -- for evaluation test cases
            result_json      TEXT
        );
        CREATE TABLE IF NOT EXISTS overrides (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id       TEXT,
            field        TEXT,
            old_value    TEXT,
            new_value    TEXT,
            reason       TEXT,
            created_at   REAL
        );
        """
    )
    c.commit()
    c.close()


def start_run(run_id, company, pitch, model, batch_id=None, case_id=None, expected_label=None):
    c = _conn()
    c.execute(
        "INSERT INTO runs (id, batch_id, case_id, company, pitch, model, status, started_at, expected_label) "
        "VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?)",
        (run_id, batch_id, case_id, company, pitch, model, time.time(), expected_label),
    )
    c.commit()
    c.close()


def finish_run(run_id, **fields):
    for k in ("stage_seconds", "guardrail_retries", "result_json"):
        if k in fields and not isinstance(fields[k], str):
            fields[k] = json.dumps(fields[k])
    cols = ", ".join(f"{k} = ?" for k in fields)
    c = _conn()
    c.execute(f"UPDATE runs SET {cols} WHERE id = ?", (*fields.values(), run_id))
    c.commit()
    c.close()


def get_run(run_id):
    c = _conn()
    r = c.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    c.close()
    return dict(r) if r else None


def list_runs(batch_id=None, status=None):
    q, p = "SELECT * FROM runs WHERE 1=1", []
    if batch_id:
        q += " AND batch_id = ?"
        p.append(batch_id)
    if status:
        q += " AND status = ?"
        p.append(status)
    c = _conn()
    rows = [dict(r) for r in c.execute(q + " ORDER BY started_at DESC", p).fetchall()]
    c.close()
    return rows


def list_batches():
    c = _conn()
    rows = [r[0] for r in c.execute(
        "SELECT batch_id FROM runs WHERE batch_id IS NOT NULL GROUP BY batch_id ORDER BY MAX(started_at) DESC"
    ).fetchall()]
    c.close()
    return rows


def add_override(run_id, field, old_value, new_value, reason):
    c = _conn()
    c.execute(
        "INSERT INTO overrides (run_id, field, old_value, new_value, reason, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (run_id, field, json.dumps(old_value), json.dumps(new_value), reason, time.time()),
    )
    c.commit()
    c.close()


def get_overrides(run_id=None):
    c = _conn()
    if run_id:
        rows = c.execute("SELECT * FROM overrides WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
    else:
        rows = c.execute("SELECT * FROM overrides ORDER BY id").fetchall()
    c.close()
    return [dict(r) for r in rows]


def kpis(batch_id=None) -> dict:
    """Completion rate, research time, failure points, agreement with expected labels."""
    runs = [r for r in list_runs(batch_id) if r["status"] != "running"]
    total = len(runs)
    done = [r for r in runs if r["status"] == "completed"]
    failed = [r for r in runs if r["status"] == "failed"]
    durations = sorted(r["duration_sec"] for r in done if r["duration_sec"] is not None)

    fail_points = {}
    for r in failed:
        fail_points[r["failed_stage"] or "unknown"] = fail_points.get(r["failed_stage"] or "unknown", 0) + 1

    retries = {s: 0 for s in STAGES}
    stage_time = {s: [] for s in STAGES}
    for r in runs:
        for s, n in json.loads(r["guardrail_retries"] or "{}").items():
            retries[s] = retries.get(s, 0) + n
        for s, sec in json.loads(r["stage_seconds"] or "{}").items():
            stage_time.setdefault(s, []).append(sec)

    labelled = [r for r in done if r["expected_label"]]
    agree_agent = sum(1 for r in labelled if r["agent_decision"] == r["expected_label"])
    agree_model = sum(1 for r in labelled if r["model_recommendation"] == r["expected_label"])
    run_ids = {r["id"] for r in done}
    overridden = {o["run_id"] for o in get_overrides() if o["run_id"] in run_ids}

    def pct(n, d):
        return round(100.0 * n / d, 1) if d else None

    def p90(xs):
        return round(xs[min(len(xs) - 1, int(round(0.9 * (len(xs) - 1))))], 1) if xs else None

    case_ids = {r["case_id"] for r in runs if r["case_id"]}
    cases_done = {r["case_id"] for r in done if r["case_id"]}

    return {
        "cases": len(case_ids),
        "cases_completed": len(cases_done),
        "runs": total,
        "completed": len(done),
        "failed": len(failed),
        "completion_rate_pct": pct(len(done), total),
        "avg_research_sec": round(statistics.mean(durations), 1) if durations else None,
        "median_research_sec": round(statistics.median(durations), 1) if durations else None,
        "p90_research_sec": p90(durations),
        "pct_under_2_min": pct(sum(1 for d in durations if d < 120), len(durations)),
        "failure_points": fail_points,
        "guardrail_retries_by_agent": retries,
        "avg_seconds_by_agent": {s: round(statistics.mean(v), 1) for s, v in stage_time.items() if v},
        "labelled_cases": len(labelled),
        "agent_agreement_pct": pct(agree_agent, len(labelled)),
        "model_agreement_pct": pct(agree_model, len(labelled)),
        "avg_confidence": round(statistics.mean([r["avg_confidence"] for r in done
                                                 if r["avg_confidence"] is not None]), 2)
        if done else None,
        "runs_with_low_conf_findings_pct": pct(sum(1 for r in done if (r["low_conf_findings"] or 0) > 0),
                                               len(done)),
        "override_rate_pct": pct(len(overridden), len(done)),
    }
