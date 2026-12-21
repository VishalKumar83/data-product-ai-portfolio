"""
7 specialised CrewAI agents, run as two sequential workflows:

  Phase 1 - Research crew (sequential):
      1 Financial Auditor -> 2 Market Researcher -> 3 Technical DD Engineer
      -> 4 Traction Analyst -> 5 Risk Director
  [deterministic Bull/Base/Bear model + sensitivity testing in Python]
  Phase 2 - Decision crew (sequential):
      6 Investment Memo Writer -> 7 Managing Partner

Inter-agent context passing: each task declares `context=[...]` so it receives the
structured JSON outputs of the specific upstream agents it depends on. Every task is
guarded by a JSON-schema guardrail (guardrails.py).
"""
from __future__ import annotations

import os

from crewai import LLM, Agent, Crew, Process, Task
from dotenv import load_dotenv

from .guardrails import GuardrailStats, make_schema_guardrail
from .schemas import (TEMPLATES, FinancialAnalysis, InvestmentMemo, MarketAnalysis, PartnerVerdict,
                      RiskAnalysis, TechAnalysis, TractionAnalysis)

load_dotenv()

JSON_RULES = ("Respond with ONLY one valid JSON object (no markdown fences, no extra text). "
              "Quote evidence word-for-word from the pitch. Use null for numbers the pitch does not state; "
              "never invent figures. 'confidence' means how sure you are that YOUR ASSESSMENT is correct "
              "given the evidence - NOT how good the startup is. A clearly weak startup with clear evidence "
              "deserves a LOW score but HIGH confidence; lower confidence only when the evidence is missing, "
              "vague or contradictory.")


def build_llm() -> LLM:
    """
    Default: Groq (OpenAI-compatible endpoint). Optional: local Ollama, as in the original project.
    Set LLM_PROVIDER=ollama in .env to use Ollama.
    """
    provider = os.getenv("LLM_PROVIDER", "groq").lower()
    if provider == "ollama":
        return LLM(model=os.getenv("OLLAMA_MODEL", "ollama/llama3.2"),
                   base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
                   temperature=0.2)
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY is missing. Add it to the .env file in the project folder.")
    return LLM(
        model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        provider="openai",                               # Groq exposes an OpenAI-compatible API
        base_url="https://api.groq.com/openai/v1",
        api_key=api_key,
        temperature=0.2,
        max_retries=8,                                   # back off and retry on rate limits (HTTP 429)
        additional_params={"reasoning_effort": os.getenv("REASONING_EFFORT", "low")},
    )


def model_label() -> str:
    if os.getenv("LLM_PROVIDER", "groq").lower() == "ollama":
        return os.getenv("OLLAMA_MODEL", "ollama/llama3.2")
    return "groq/" + os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")


class VcFirmCrew:
    """Builds the 7 agents and their tasks. One instance per due-diligence run."""

    def __init__(self, llm: LLM | None = None, verbose: bool = False):
        self.llm = llm or build_llm()
        self.verbose = verbose
        self.stats = GuardrailStats()
        self._agents: dict[str, Agent] = {}
        self._tasks: dict[str, Task] = {}

    # ---------- agents ----------
    def _agent(self, key, role, goal, backstory) -> Agent:
        if key not in self._agents:
            self._agents[key] = Agent(role=role, goal=goal, backstory=backstory, llm=self.llm,
                                      verbose=self.verbose, allow_delegation=False, max_iter=3)
        return self._agents[key]

    def financial_auditor(self):
        return self._agent("financial", "Principal Financial Auditor",
                           "Extract exact financial metrics from the startup pitch.",
                           "A meticulous auditor. You report only numbers the founders actually stated "
                           "and explicitly list what is missing.")

    def market_researcher(self):
        return self._agent("market", "Market Research Analyst",
                           "Assess market size, competition and differentiation.",
                           "A sector analyst who knows the competitive landscape of most startup categories.")

    def tech_engineer(self):
        return self._agent("tech", "Technical Due Diligence Engineer",
                           "Judge whether the technology claims are realistic or vaporware.",
                           "A sceptical ex-big-tech engineer who calls out buzzwords without substance.")

    def traction_analyst(self):
        return self._agent("traction", "Traction Analyst",
                           "Measure real customer demand from the evidence in the pitch.",
                           "A growth analyst who trusts revenue, retention and paying customers over hype.")

    def risk_director(self):
        return self._agent("risk", "Risk Assessment Director",
                           "Synthesise all upstream findings into a ranked list of investment risks.",
                           "A highly sceptical VC risk analyst.")

    def memo_writer(self):
        return self._agent("memo", "Investment Committee Memo Writer",
                           "Write a concise, evidence-backed investment memo.",
                           "You write Wall-Street-grade memos that tie every claim to the findings.")

    def managing_partner(self):
        return self._agent("verdict", "Managing Partner",
                           "Make the final INVEST / REVIEW / PASS decision.",
                           "You run the fund. You weigh the memo, the risks and the scenario model.")

    # ---------- tasks ----------
    def _task(self, key, agent, description, schema, context=None, raw_fallback_field=None) -> Task:
        if key not in self._tasks:
            self._tasks[key] = Task(
                description=description + "\n\n" + JSON_RULES,
                expected_output="JSON object: " + TEMPLATES[key],
                agent=agent,
                context=context or [],
                guardrail=make_schema_guardrail(schema, key, self.stats, TEMPLATES[key], raw_fallback_field),
                guardrail_max_retries=2,
            )
        return self._tasks[key]

    def financial_task(self):
        return self._task("financial", self.financial_auditor(),
                          "Extract the company name, core product, stage, funding ask, valuation, revenue, "
                          "monthly burn and runway from this pitch, and rate financial health 0-10.\n"
                          "PITCH:\n{pitch_data}", FinancialAnalysis)

    def market_task(self):
        return self._task("market", self.market_researcher(),
                          "Using the pitch and the financial auditor's output, assess the market category, "
                          "competition level, likely competitors and differentiation. Rate market attractiveness 0-10.\n"
                          "PITCH:\n{pitch_data}", MarketAnalysis, context=[self.financial_task()])

    def tech_task(self):
        return self._task("tech", self.tech_engineer(),
                          "Evaluate the feasibility of the technology claims in the pitch. List technical red "
                          "flags and rate technical credibility 0-10.\nPITCH:\n{pitch_data}",
                          TechAnalysis, context=[self.financial_task()])

    def traction_task(self):
        return self._task("traction", self.traction_analyst(),
                          "Assess real demand: revenue, users, growth, retention, pilots, waitlists. "
                          "Rate traction 0-10 (0 = no evidence of demand).\nPITCH:\n{pitch_data}",
                          TractionAnalysis, context=[self.financial_task()])

    def risk_task(self):
        return self._task("risk", self.risk_director(),
                          "Review the financial, market, tech and traction findings. List the top risks with "
                          "severity, any deal-breakers, and an overall risk score 0-10 (10 = extremely risky).\n"
                          "PITCH:\n{pitch_data}", RiskAnalysis,
                          context=[self.financial_task(), self.market_task(), self.tech_task(),
                                   self.traction_task()])

    def memo_task(self):
        return self._task("memo", self.memo_writer(),
                          "Write an investment memo for the investment committee.\n"
                          "PITCH:\n{pitch_data}\n\nRESEARCH FINDINGS (JSON from 5 agents):\n{analysis_json}\n\n"
                          "SCENARIO MODEL (Bull/Base/Bear + sensitivity):\n{model_summary}\n\n"
                          "memo_markdown must have 4 short sections: ## Thesis, ## Evidence, ## Scenarios & "
                          "Sensitivity, ## Risks. Max 300 words. Do not add facts that are not in the findings. "
                          "Put the memo inside the JSON string field memo_markdown (escape newlines as \\n).",
                          InvestmentMemo, raw_fallback_field="memo_markdown")

    def verdict_task(self):
        return self._task("verdict", self.managing_partner(),
                          "Read the memo, the risk findings and the scenario model, then decide: INVEST, "
                          "REVIEW (take a meeting / needs more data) or PASS. Give a one-sentence justification "
                          "and any conditions.\n\nSCENARIO MODEL:\n{model_summary}\n\n"
                          "RISK FINDINGS:\n{risk_json}", PartnerVerdict, context=[self.memo_task()])

    # ---------- crews (two sequential workflows) ----------
    def research_crew(self, task_callback=None) -> Crew:
        return Crew(
            agents=[self.financial_auditor(), self.market_researcher(), self.tech_engineer(),
                    self.traction_analyst(), self.risk_director()],
            tasks=[self.financial_task(), self.market_task(), self.tech_task(), self.traction_task(),
                   self.risk_task()],
            process=Process.sequential,
            verbose=self.verbose,
            task_callback=task_callback,
        )

    def decision_crew(self, task_callback=None) -> Crew:
        return Crew(
            agents=[self.memo_writer(), self.managing_partner()],
            tasks=[self.memo_task(), self.verdict_task()],
            process=Process.sequential,
            verbose=self.verbose,
            task_callback=task_callback,
        )
