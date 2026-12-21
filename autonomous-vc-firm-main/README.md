# 💼 Autonomous AI Due Diligence Platform (7-agent CrewAI system)

Runs startup due diligence end to end with 7 specialised CrewAI agents, a deterministic
Bull/Base/Bear scenario model with sensitivity testing, and a human-in-the-loop trust layer.

## Architecture

```
Pitch ─► Phase 1: research crew (sequential)
          1 Financial Auditor ─► 2 Market Researcher ─► 3 Technical DD Engineer
          ─► 4 Traction Analyst ─► 5 Risk Director
      ─► Scenario model (Python): priority score, Bull/Base/Bear, sensitivity test
      ─► Phase 2: decision crew (sequential)
          6 Investment Memo Writer ─► 7 Managing Partner (INVEST / REVIEW / PASS)
      ─► Trust layer: confidence + evidence check ─► analyst review / override
      ─► SQLite log: time per agent, failure point, schema retries ─► KPI dashboard
```

- **Structured JSON hand-offs:** every agent returns JSON validated against a Pydantic schema
  (`src/vc_firm/schemas.py`). A task guardrail makes the agent retry when its JSON is invalid.
- **Inter-agent context passing:** each task declares which upstream agents' outputs it receives
  (`context=[...]` in `src/vc_firm/crew.py`).
- **Scenario model** (`src/vc_firm/scenarios.py`): prioritization score (0-100) from weighted agent
  scores; Bull/Base/Bear exit multiples and probabilities driven by quality; expected MOIC after
  dilution; one-at-a-time sensitivity test showing which assumption drives the decision.
- **Trust layer** (`src/vc_firm/trust.py`): each agent reports a confidence and quotes evidence;
  quotes not found in the pitch are flagged, missing financials lower confidence, and
  disagreement between the Managing Partner and the model is surfaced for analyst review.
  Analysts can override scores or the decision (with a reason); overrides are logged.
- **KPIs & evaluation** (`evaluate.py`, KPIs tab): completion rate, research time per run,
  failure points by agent, schema-validation retries, agreement with expected labels on
  20 synthetic labelled test pitches (`data/test_cases.json`).

## Setup (Windows, PowerShell)

CrewAI needs **Python 3.10-3.13** (it does not support 3.14 yet).

```powershell
py install 3.13                          # if you only have Python 3.14
py -V:3.13 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env                   # then put your GROQ_API_KEY in .env
```

## Run

```powershell
.\venv\Scripts\python.exe -m streamlit run app.py      # web app
.\venv\Scripts\python.exe run.py                       # one pitch from startup_pitch.txt
.\venv\Scripts\python.exe evaluate.py --limit 5        # evaluation on 5 test cases
.\venv\Scripts\python.exe evaluate.py --resume <batch> # continue a batch later
```

## Notes

- Default model: `openai/gpt-oss-120b` on Groq (the evaluation batch ran mostly on `gpt-oss-20b`; see the report). Groq's free tier allows about 8K tokens per
  minute and 200K tokens per day per model, so a full 20-case evaluation may need to be run
  across sessions (`--resume`). Set `LLM_PROVIDER=ollama` in `.env` to use local Ollama instead.
- Agents analyse the pitch text only; they do not browse the web. Evidence must be quoted
  from the pitch so the trust layer can verify it.
- The 20 test pitches are synthetic, written for evaluation, with an expected label each.
