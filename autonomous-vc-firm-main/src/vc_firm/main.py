"""Command-line run on startup_pitch.txt:  python -m vc_firm.main  (from the src folder) or  python run.py"""
import json
import os
import sys

from vc_firm.pipeline import run_due_diligence


def run():
    file_path = "startup_pitch.txt"
    if not os.path.exists(file_path):
        print(f"ERROR: Could not find '{file_path}'. Create it and paste a pitch inside.")
        sys.exit(1)
    with open(file_path, encoding="utf-8") as f:
        pitch = f.read()

    print("Running the 7-agent due-diligence pipeline...")
    r = run_due_diligence(pitch, progress=lambda stage, n: print(f"  [{n}/7] {stage} done"))
    m = r["model"]
    print(f"\nCompany: {r['company']}")
    print(f"Managing Partner: {r['agent_decision']} | Scenario model: {m['model_recommendation']}")
    print(f"Priority score: {m['priority_score']}/100 | Expected MOIC: {m['expected_moic']}x | "
          f"Time: {r['duration_sec']}s")
    print(f"Needs analyst review: {len(r['trust']['needs_review'])} finding(s)")

    with open("due_diligence_report.md", "w", encoding="utf-8") as f:
        f.write(r["outputs"]["memo"].get("memo_markdown", ""))
    with open("partner_verdict.md", "w", encoding="utf-8") as f:
        v = r["outputs"]["verdict"]
        f.write(f"**{v.get('decision')}** (conviction {v.get('conviction')})\n\n{v.get('justification', '')}\n")
    with open("last_run.json", "w", encoding="utf-8") as f:
        json.dump(r, f, indent=2)
    print("Saved due_diligence_report.md, partner_verdict.md and last_run.json")


if __name__ == "__main__":
    run()
