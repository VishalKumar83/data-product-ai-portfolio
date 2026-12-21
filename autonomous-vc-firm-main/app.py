"""
Autonomous AI Due Diligence Platform - Streamlit UI.

Run:  python -m streamlit run app.py
"""
import json
import os
import sys

import pandas as pd
import streamlit as st

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from vc_firm import storage  # noqa: E402
from vc_firm.pipeline import RESEARCH_STAGES, rescore, run_due_diligence  # noqa: E402

AGENT_NAMES = {
    "financial": "1 · Financial Auditor",
    "market": "2 · Market Researcher",
    "tech": "3 · Technical DD Engineer",
    "traction": "4 · Traction Analyst",
    "risk": "5 · Risk Director",
    "memo": "6 · Memo Writer",
    "verdict": "7 · Managing Partner",
}
SCORE_KEYS = {"financial": "financial_health_score", "market": "market_score", "tech": "tech_score",
              "traction": "traction_score", "risk": "risk_score"}
BADGE = {"High": "🟢 High", "Medium": "🟡 Medium", "Low": "🔴 Low"}
DECISION_ICON = {"INVEST": "✅ INVEST", "REVIEW": "🟡 REVIEW", "PASS": "⛔ PASS"}

st.set_page_config(page_title="AI Due Diligence Platform", page_icon="💼", layout="wide")
storage.init_db()


@st.cache_data
def load_cases():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "test_cases.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def latest_analyst_decision(run_id):
    ov = [o for o in storage.get_overrides(run_id) if o["field"] == "decision"]
    return json.loads(ov[-1]["new_value"]) if ov else None


# ======================================================================
st.title("💼 Autonomous AI Due Diligence Platform")
st.caption("7 CrewAI agents in two sequential workflows · structured JSON hand-offs · Bull/Base/Bear "
           "sensitivity model · human-in-the-loop trust layer")

tab_run, tab_rank, tab_kpi = st.tabs(["🔍 Analyse a startup", "📋 Prioritised pipeline", "📈 KPIs & evaluation"])

# ======================================================================
with tab_run:
    left, right = st.columns([3, 1])
    with right:
        cases = load_cases()
        sample = st.selectbox("Load a sample pitch", ["—"] + [f"{c['id']}: {c['pitch'][:40]}..." for c in cases])
        past = storage.list_runs(status="completed")
        past_opt = st.selectbox("Or open a past run", ["—"] + [f"{r['id']} · {r['company']}" for r in past])
        if past_opt != "—" and past_opt != st.session_state.get("loaded_past"):
            run = storage.get_run(past_opt.split(" · ")[0])
            st.session_state["result"] = json.loads(run["result_json"])
        st.session_state["loaded_past"] = past_opt
    with left:
        default = ""
        if sample != "—":
            default = next(c["pitch"] for c in cases if c["id"] == sample.split(":")[0])
        pitch = st.text_area("Startup pitch", value=default, height=160,
                             placeholder="e.g. LedgerLoop is raising $3M at a $15M valuation. ARR is $1.2M ...")
        go = st.button("Run due diligence 🚀", type="primary")

    if go:
        if not pitch.strip():
            st.error("Please enter a startup pitch first.")
        else:
            bar = st.progress(0.0, text="Starting the 7-agent team...")

            def progress(stage, n):
                try:
                    bar.progress(min(n / 7, 1.0), text=f"{AGENT_NAMES.get(stage, stage)} finished ({n}/7)")
                except Exception:
                    pass

            try:
                with st.spinner("Agents are working... (usually 1-3 minutes)"):
                    st.session_state["result"] = run_due_diligence(pitch, progress=progress)
                bar.progress(1.0, text="Done")
            except Exception as e:
                bar.empty()
                st.error(f"The run failed: {type(e).__name__}: {e}")
                st.info("The failure was logged with the agent it stopped at (see the KPIs tab). "
                        "If it says 'rate limit', wait a minute and try again.")

    res = st.session_state.get("result")
    if res:
        out, model, trust = res["outputs"], res["model"], res["trust"]
        verdict = out["verdict"]
        st.divider()
        st.subheader(f"{res['company']}")
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Managing Partner", DECISION_ICON.get(verdict.get("decision"), verdict.get("decision")))
        c2.metric("Scenario model", DECISION_ICON.get(model["model_recommendation"]))
        c3.metric("Priority score", f"{model['priority_score']}/100")
        c4.metric("Expected MOIC", f"{model['expected_moic']}x")
        c5.metric("Research time", f"{res['duration_sec']}s")
        st.caption(f"Overall confidence: {BADGE[trust['overall_level']]} ({trust['avg_confidence']}) · "
                   f"model: {res['model_name']} · run id: {res['run_id']}")
        st.write(f"**Partner's reasoning:** {verdict.get('justification', '')}")

        # ---------------- trust layer ----------------
        if trust["needs_review"]:
            with st.container(border=True):
                st.markdown("#### ⚠️ Needs analyst review")
                for item in trust["needs_review"]:
                    st.markdown(f"- **{AGENT_NAMES.get(item['stage'], item['stage'])}** "
                                f"(confidence {item['adjusted_confidence']}): " + "; ".join(item["flags"]))
        else:
            st.success("No low-confidence findings.")

        # ---------------- agent findings ----------------
        st.markdown("### Agent findings")
        for stage in RESEARCH_STAGES:
            o, t = out[stage], trust["per_stage"][stage]
            score = o.get(SCORE_KEYS[stage])
            label = "risk" if stage == "risk" else "score"
            with st.expander(f"{AGENT_NAMES[stage]} · {label} {score}/10 · confidence {BADGE[t['level']]} "
                             f"({t['adjusted_confidence']})"):
                st.write(o.get("summary", ""))
                show = {k: v for k, v in o.items()
                        if k not in ("summary", "evidence", "assumptions", "confidence")}
                st.json(show, expanded=False)
                st.markdown(f"**Evidence** ({t['evidence_verified']}/{t['evidence_total']} quotes found in the pitch)")
                for e in o.get("evidence", []):
                    mark = "❌ not found in pitch" if e in t["unverified_evidence"] else "✅"
                    st.markdown(f"- \"{e}\" {mark}")
                if o.get("assumptions"):
                    st.markdown("**Assumptions:** " + "; ".join(o["assumptions"]))
                if t["flags"]:
                    st.warning(" · ".join(t["flags"]))

        # ---------------- scenarios & sensitivity ----------------
        st.markdown("### Bull / Base / Bear scenarios")
        sc = model["scenarios"]
        st.dataframe(pd.DataFrame([
            {"Scenario": k.title(), "Probability": f"{v['probability']:.0%}",
             "Exit value (× entry valuation)": v["exit_multiple"], "MOIC after dilution": v["moic"]}
            for k, v in sc.items()]), hide_index=True)
        st.caption(f"Quality index {model['quality_index']}/10 · dilution before exit "
                   f"{model['assumptions']['dilution_before_exit']:.0%} · expected MOIC = Σ probability × MOIC")
        st.markdown("**Sensitivity test** (one assumption changed at a time, sorted by impact)")
        st.dataframe(pd.DataFrame([
            {"Driver": r["driver"], "Low case": f"{r['expected_moic_low']}x", "Base": f"{r['expected_moic_base']}x",
             "High case": f"{r['expected_moic_high']}x", "Swing": r["swing"],
             "Decision flips?": "Yes" if r["decision_flips"] else "No"} for r in model["sensitivity"]]),
            hide_index=True)

        # ---------------- memo ----------------
        st.markdown("### Investment memo")
        memo = out["memo"]
        if memo.get("headline"):
            st.markdown(f"**{memo['headline']}**")
        st.markdown(memo.get("memo_markdown", ""))
        if memo.get("key_questions_for_founders"):
            st.markdown("**Questions for the founders:**\n" +
                        "\n".join(f"- {q}" for q in memo["key_questions_for_founders"]))

        # ---------------- analyst override ----------------
        st.markdown("### 🧑‍💼 Analyst override")
        st.caption("Adjust any agent score or the final decision. The scenario model recomputes instantly and "
                   "every change is logged with your reason.")
        with st.form(f"override_{res['run_id']}"):
            cols = st.columns(5)
            new_scores = {}
            names = {"financial": "Financial health", "market": "Market", "tech": "Tech",
                     "traction": "Traction", "risk": "Risk (higher = riskier)"}
            for col, (k, name) in zip(cols, names.items()):
                new_scores[k] = col.slider(name, 0.0, 10.0, float(res["scores"][k]), 0.5)
            current = latest_analyst_decision(res["run_id"]) or verdict.get("decision", "REVIEW")
            new_decision = st.selectbox("Final decision", ["INVEST", "REVIEW", "PASS"],
                                        index=["INVEST", "REVIEW", "PASS"].index(current))
            reason = st.text_input("Reason for override (required)")
            submitted = st.form_submit_button("Apply override")

        if submitted:
            changed = {k: v for k, v in new_scores.items() if v != res["scores"][k]}
            if not reason.strip() and (changed or new_decision != current):
                st.error("Please give a reason for the override.")
            else:
                for k, v in changed.items():
                    storage.add_override(res["run_id"], f"score:{k}", res["scores"][k], v, reason)
                if new_decision != current:
                    storage.add_override(res["run_id"], "decision", current, new_decision, reason)
                st.session_state[f"rescored_{res['run_id']}"] = rescore(res, new_scores)
                st.success("Override saved.")

        rescored = st.session_state.get(f"rescored_{res['run_id']}")
        if rescored:
            a, b, c = st.columns(3)
            a.metric("Priority (after override)", f"{rescored['priority_score']}/100",
                     delta=round(rescored["priority_score"] - model["priority_score"], 1))
            b.metric("Expected MOIC (after override)", f"{rescored['expected_moic']}x",
                     delta=round(rescored["expected_moic"] - model["expected_moic"], 2))
            c.metric("Model recommendation", DECISION_ICON[rescored["model_recommendation"]])
        log = storage.get_overrides(res["run_id"])
        if log:
            st.markdown("**Override log**")
            st.dataframe(pd.DataFrame([{"Field": o["field"], "From": json.loads(o["old_value"]),
                                        "To": json.loads(o["new_value"]), "Reason": o["reason"]} for o in log]),
                         hide_index=True)

# ======================================================================
with tab_rank:
    st.markdown("All completed due-diligence runs, ranked by prioritization score.")
    runs = storage.list_runs(status="completed")
    if not runs:
        st.info("No completed runs yet.")
    else:
        rows = []
        for r in sorted(runs, key=lambda x: x["priority_score"] or 0, reverse=True):
            rows.append({
                "Company": r["company"], "Priority": r["priority_score"], "Exp. MOIC": r["expected_moic"],
                "Model": r["model_recommendation"], "Partner": r["agent_decision"],
                "Analyst": latest_analyst_decision(r["id"]) or "",
                "Confidence": r["avg_confidence"], "Flags": r["low_conf_findings"],
                "Time (s)": r["duration_sec"], "Case": r["case_id"] or "", "Run id": r["id"],
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True)

# ======================================================================
with tab_kpi:
    batches = storage.list_batches()
    # default to the formal evaluation batch, if it exists
    order = (["final_eval"] if "final_eval" in batches else []) + [b for b in batches if b != "final_eval"]
    choice = st.selectbox("Scope", order + ["All runs"])
    k = storage.kpis(None if choice == "All runs" else choice)
    if not k["runs"]:
        st.info("No runs yet. Analyse a pitch, or run the evaluation:  python evaluate.py --limit 5")
    else:
        r1 = st.columns(4)
        r1[0].metric("Completion rate", f"{k['completion_rate_pct']}%", help=f"{k['completed']}/{k['runs']} attempts")
        r1[1].metric("Avg research time", f"{k['avg_research_sec']}s")
        r1[2].metric("p90 research time", f"{k['p90_research_sec']}s")
        r1[3].metric("Runs under 2 min", f"{k['pct_under_2_min']}%")
        if k.get("cases"):
            st.caption(f"Test cases completed: {k.get('cases_completed')}/{k.get('cases')}. Completion rate counts every "
                       f"attempt, including failed attempts that were later retried.")
        r2 = st.columns(4)
        r2[0].metric("Partner agrees with label", f"{k['agent_agreement_pct']}%" if k['labelled_cases'] else "—",
                     help=f"{k['labelled_cases']} labelled test cases")
        r2[1].metric("Model agrees with label", f"{k['model_agreement_pct']}%" if k['labelled_cases'] else "—")
        r2[2].metric("Runs flagged for review", f"{k['runs_with_low_conf_findings_pct']}%")
        r2[3].metric("Analyst override rate", f"{k['override_rate_pct']}%")

        st.markdown("#### Failure points")
        if k["failure_points"]:
            st.bar_chart(pd.Series(k["failure_points"], name="failed runs"))
        else:
            st.success("No failed runs.")
        cA, cB = st.columns(2)
        with cA:
            st.markdown("#### Schema-validation retries by agent")
            st.bar_chart(pd.Series(k["guardrail_retries_by_agent"], name="retries"))
        with cB:
            st.markdown("#### Avg seconds by agent")
            if k["avg_seconds_by_agent"]:
                st.bar_chart(pd.Series(k["avg_seconds_by_agent"], name="seconds"))
