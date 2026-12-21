"""
Evaluation framework: run the 7-agent pipeline over the labelled test cases and report KPIs.

Usage (from the project folder, with the venv active):
    python evaluate.py                 # all 20 cases
    python evaluate.py --limit 5       # first 5 cases (useful on Groq's free tier)
    python evaluate.py --resume BATCH  # continue a batch, skipping cases already completed
    python evaluate.py --report BATCH  # only print the KPI report for a batch

KPIs: completion rate, research time per run (avg / median / p90, % under 2 minutes),
failure points (which agent failed) and schema-validation retries per agent, plus
agreement of the agent decision and the model recommendation with the expected label.
Results are stored in vc_firm_runs.db and written to evaluation_results/<batch>.json / .md
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from vc_firm import storage  # noqa: E402
from vc_firm.pipeline import run_due_diligence  # noqa: E402


def write_report(batch_id: str) -> dict:
    k = storage.kpis(batch_id)
    runs = storage.list_runs(batch_id)
    os.makedirs("evaluation_results", exist_ok=True)

    from collections import Counter
    models = Counter(r["model"] for r in runs if r["status"] == "completed")
    ranked = sorted([r for r in runs if r["status"] == "completed"],
                    key=lambda r: r["priority_score"] or 0, reverse=True)
    lines = [
        f"# Evaluation report: batch {batch_id}",
        "",
        f"- Runs: {k['runs']} (completed {k['completed']}, failed {k['failed']})",
        f"- Completion rate: {k['completion_rate_pct']}% of attempts; "
        f"{k['cases_completed']}/{k['cases']} test cases completed (failed attempts are retried with --resume)",
        f"- Research time per run: avg {k['avg_research_sec']}s, median {k['median_research_sec']}s, "
        f"p90 {k['p90_research_sec']}s; {k['pct_under_2_min']}% of runs under 2 minutes",
        f"- Failure points (agent where failed runs stopped): {k['failure_points'] or 'none'}",
        f"- Schema-validation retries by agent: {k['guardrail_retries_by_agent']}",
        f"- Avg seconds by agent: {k['avg_seconds_by_agent']}",
        f"- Agreement with expected label ({k['labelled_cases']} labelled cases): "
        f"Managing Partner {k['agent_agreement_pct']}%, scenario model {k['model_agreement_pct']}%",
        f"- Avg adjusted confidence: {k['avg_confidence']}; runs with findings flagged for analyst review: "
        f"{k['runs_with_low_conf_findings_pct']}%",
        f"- Models used (completed runs): {dict(models)}",
        "",
        "## Prioritised pipeline",
        "",
        "| Rank | Case | Company | Priority | Exp. MOIC | Model | Partner | Expected | Time (s) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(ranked, 1):
        lines.append(f"| {i} | {r['case_id']} | {r['company']} | {r['priority_score']} | {r['expected_moic']}x | "
                     f"{r['model_recommendation']} | {r['agent_decision']} | {r['expected_label']} | "
                     f"{r['duration_sec']} |")
    failed = [r for r in runs if r["status"] == "failed"]
    if failed:
        lines += ["", "## Failed runs", ""]
        lines += [f"- {r['case_id']}: failed at **{r['failed_stage']}**: {r['error'][:200]}" for r in failed]

    with open(f"evaluation_results/{batch_id}.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    with open(f"evaluation_results/{batch_id}.json", "w", encoding="utf-8") as f:
        json.dump({"batch_id": batch_id, "kpis": k,
                   "runs": [{key: r[key] for key in ("case_id", "company", "status", "failed_stage",
                                                     "duration_sec", "priority_score", "expected_moic",
                                                     "model_recommendation", "agent_decision",
                                                     "expected_label")} for r in runs]},
                  f, indent=2)
    print("\n".join(lines))
    return k


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="data/test_cases.json")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--resume", default=None, help="batch id to continue")
    ap.add_argument("--report", default=None, help="only print the report for this batch id")
    ap.add_argument("--pause", type=float, default=5.0, help="seconds to wait between runs (rate limits)")
    args = ap.parse_args()

    storage.init_db()
    if args.report:
        write_report(args.report)
        return
    from vc_firm.crew import build_llm
    build_llm()  # fail fast if the API key is missing

    with open(args.cases, encoding="utf-8") as f:
        cases = json.load(f)
    if args.limit:
        cases = cases[: args.limit]

    batch_id = args.resume or datetime.now().strftime("eval_%Y%m%d_%H%M%S")
    done = {r["case_id"] for r in storage.list_runs(batch_id, status="completed")}
    todo = [c for c in cases if c["id"] not in done]
    print(f"Batch {batch_id}: {len(todo)} case(s) to run ({len(done)} already completed).\n")

    for i, case in enumerate(todo, 1):
        print(f"[{i}/{len(todo)}] {case['id']} ...", flush=True)
        t = time.time()
        try:
            r = run_due_diligence(case["pitch"], batch_id=batch_id, case_id=case["id"],
                                  expected_label=case.get("expected_label"))
            print(f"    done in {time.time() - t:.0f}s | {r['company']} | priority {r['model']['priority_score']} "
                  f"| model {r['model']['model_recommendation']} | partner {r['agent_decision']} "
                  f"| expected {case.get('expected_label')}")
        except KeyboardInterrupt:
            print(f"\nStopped. Resume later with:  python evaluate.py --resume {batch_id}")
            break
        except Exception as e:
            print(f"    FAILED after {time.time() - t:.0f}s: {type(e).__name__}: {str(e)[:200]}")
        if i < len(todo):
            time.sleep(args.pause)

    print()
    write_report(batch_id)
    print(f"\nSaved: evaluation_results/{batch_id}.md and .json")


if __name__ == "__main__":
    main()
