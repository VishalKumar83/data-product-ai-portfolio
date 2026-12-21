"""
Structured JSON schemas exchanged between the 7 agents.

Every agent must return ONE JSON object matching its schema. A task guardrail
(see guardrails.py) validates the output against these Pydantic models and makes
the agent retry if the JSON is missing or invalid.

Validators are deliberately forgiving (clamp scores, normalise labels, parse "$2M")
so that small formatting slips don't fail a whole run.
"""
from __future__ import annotations

import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator


# ---------- helpers ----------

def to_number(v: Any) -> Optional[float]:
    """Parse numbers like 2000000, "2M", "$2.5 million", "1,200,000", "₹5 crore" -> float USD-agnostic."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().lower().replace(",", "")
    if s in {"", "null", "none", "n/a", "na", "unknown", "not stated", "not provided"}:
        return None
    m = re.search(r"-?\d+(\.\d+)?", s)
    if not m:
        return None
    num = float(m.group(0))
    tail = s[m.end():].strip()
    mult = 1.0
    if tail.startswith(("billion", "bn", "b")):
        mult = 1e9
    elif tail.startswith(("million", "mn", "mm", "m")):
        mult = 1e6
    elif tail.startswith(("thousand", "k")):
        mult = 1e3
    elif tail.startswith("crore"):
        mult = 1e7
    elif tail.startswith("lakh"):
        mult = 1e5
    return num * mult


def clamp(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


def norm_label(v: Any, allowed: tuple[str, ...], default: str) -> str:
    s = str(v or "").strip().lower().replace("_", " ").replace("-", " ")
    for a in allowed:
        if s == a or s.startswith(a):
            return a
    return default


class AgentOutput(BaseModel):
    """Fields every analysis agent returns (feeds the human-in-the-loop trust layer)."""
    confidence: float = Field(0.5, description="0-1, how confident the agent is in its findings")
    evidence: list[str] = Field(default_factory=list, description="Exact quotes from the pitch")
    assumptions: list[str] = Field(default_factory=list)
    summary: str = ""

    @field_validator("confidence", mode="before")
    @classmethod
    def _conf(cls, v):
        x = clamp(v, 0, 100, 0.5)
        return x / 100 if x > 1 else x

    @field_validator("evidence", "assumptions", mode="before")
    @classmethod
    def _list(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            return [v] if v.strip() else []
        return [str(x) for x in v if str(x).strip()]


def _score(v):
    return clamp(v, 0, 10, 5.0)


# ---------- 1. Financial Auditor ----------

class FinancialAnalysis(AgentOutput):
    company_name: str = "Unknown"
    core_product: str = ""
    stage: str = "unknown"
    ask_usd: Optional[float] = None
    valuation_usd: Optional[float] = None
    valuation_type: str = "unknown"          # pre-money | post-money | unknown
    annual_revenue_usd: Optional[float] = None
    monthly_burn_usd: Optional[float] = None
    runway_months: Optional[float] = None
    missing_fields: list[str] = Field(default_factory=list)
    financial_health_score: float = 5.0      # 0-10

    _nums = field_validator("ask_usd", "valuation_usd", "annual_revenue_usd", "monthly_burn_usd",
                            "runway_months", mode="before")(lambda cls, v: to_number(v))
    _score = field_validator("financial_health_score", mode="before")(lambda cls, v: _score(v))

    @field_validator("valuation_type", mode="before")
    @classmethod
    def _vt(cls, v):
        return norm_label(v, ("pre money", "post money"), "unknown").replace(" ", "-")


# ---------- 2. Market Researcher ----------

class MarketAnalysis(AgentOutput):
    market_category: str = ""
    competition_level: str = "unknown"       # low | medium | high | unknown
    likely_competitors: list[str] = Field(default_factory=list)
    differentiation: str = ""
    market_score: float = 5.0

    _score = field_validator("market_score", mode="before")(lambda cls, v: _score(v))
    _lvl = field_validator("competition_level", mode="before")(
        lambda cls, v: norm_label(v, ("low", "medium", "high"), "unknown"))


# ---------- 3. Technical DD Engineer ----------

class TechAnalysis(AgentOutput):
    feasibility: str = "unknown"             # realistic | ambitious | vaporware | unknown
    technical_red_flags: list[str] = Field(default_factory=list)
    tech_score: float = 5.0

    _score = field_validator("tech_score", mode="before")(lambda cls, v: _score(v))
    _f = field_validator("feasibility", mode="before")(
        lambda cls, v: norm_label(v, ("realistic", "ambitious", "vaporware"), "unknown"))


# ---------- 4. Traction Analyst ----------

class TractionAnalysis(AgentOutput):
    demand_signal: str = "unknown"           # strong | moderate | weak | none | unknown
    traction_metrics: list[str] = Field(default_factory=list)
    traction_score: float = 5.0

    _score = field_validator("traction_score", mode="before")(lambda cls, v: _score(v))
    _d = field_validator("demand_signal", mode="before")(
        lambda cls, v: norm_label(v, ("strong", "moderate", "weak", "none"), "unknown"))


# ---------- 5. Risk Director ----------

class Risk(BaseModel):
    title: str
    category: str = "other"
    severity: str = "medium"                 # low | medium | high | critical

    _s = field_validator("severity", mode="before")(
        lambda cls, v: norm_label(v, ("low", "medium", "high", "critical"), "medium"))


class RiskAnalysis(AgentOutput):
    risks: list[Risk] = Field(default_factory=list)
    deal_breakers: list[str] = Field(default_factory=list)
    risk_score: float = 5.0                  # 0-10, HIGHER = RISKIER

    _score = field_validator("risk_score", mode="before")(lambda cls, v: _score(v))

    @field_validator("risks", mode="before")
    @classmethod
    def _risks(cls, v):
        out = []
        for r in v or []:
            if isinstance(r, str):
                out.append({"title": r})
            elif isinstance(r, dict) and (r.get("title") or r.get("risk")):
                out.append({**r, "title": r.get("title") or r.get("risk")})
        return out


# ---------- 6. Memo Writer ----------

class InvestmentMemo(BaseModel):
    headline: str = ""
    memo_markdown: str = ""
    key_questions_for_founders: list[str] = Field(default_factory=list)
    confidence: float = 0.5

    _conf = field_validator("confidence", mode="before")(
        lambda cls, v: (lambda x: x / 100 if x > 1 else x)(clamp(v, 0, 100, 0.5)))


# ---------- 7. Managing Partner ----------

class PartnerVerdict(BaseModel):
    decision: Literal["INVEST", "REVIEW", "PASS"] = "REVIEW"
    conviction: float = 0.5                  # 0-1
    justification: str = ""
    conditions: list[str] = Field(default_factory=list)

    @field_validator("decision", mode="before")
    @classmethod
    def _dec(cls, v):
        s = str(v or "").upper()
        if "INVEST" in s or s.startswith("YES"):
            return "INVEST"
        if "PASS" in s or s.startswith("NO"):
            return "PASS"
        return "REVIEW"

    _conv = field_validator("conviction", mode="before")(
        lambda cls, v: (lambda x: x / 100 if x > 1 else x)(clamp(v, 0, 100, 0.5)))


# JSON templates shown to the agents (kept compact to save tokens)
TEMPLATES = {
    "financial": '{"company_name": str, "core_product": str, "stage": str, "ask_usd": number|null, '
                 '"valuation_usd": number|null, "valuation_type": "pre-money"|"post-money"|"unknown", '
                 '"annual_revenue_usd": number|null, "monthly_burn_usd": number|null, "runway_months": number|null, '
                 '"missing_fields": [str], "financial_health_score": 0-10, "confidence": 0-1, '
                 '"evidence": [exact quotes from pitch], "assumptions": [str], "summary": str}',
    "market": '{"market_category": str, "competition_level": "low"|"medium"|"high"|"unknown", '
              '"likely_competitors": [str], "differentiation": str, "market_score": 0-10, "confidence": 0-1, '
              '"evidence": [exact quotes from pitch], "assumptions": [str], "summary": str}',
    "tech": '{"feasibility": "realistic"|"ambitious"|"vaporware"|"unknown", "technical_red_flags": [str], '
            '"tech_score": 0-10, "confidence": 0-1, "evidence": [exact quotes from pitch], '
            '"assumptions": [str], "summary": str}',
    "traction": '{"demand_signal": "strong"|"moderate"|"weak"|"none"|"unknown", "traction_metrics": [str], '
                '"traction_score": 0-10, "confidence": 0-1, "evidence": [exact quotes from pitch], '
                '"assumptions": [str], "summary": str}',
    "risk": '{"risks": [{"title": str, "category": str, "severity": "low"|"medium"|"high"|"critical"}], '
            '"deal_breakers": [str], "risk_score": 0-10 (higher = riskier), "confidence": 0-1, '
            '"evidence": [exact quotes from pitch], "assumptions": [str], "summary": str}',
    "memo": '{"headline": str, "memo_markdown": str, "key_questions_for_founders": [str], "confidence": 0-1}',
    "verdict": '{"decision": "INVEST"|"REVIEW"|"PASS", "conviction": 0-1, "justification": str, '
               '"conditions": [str]}',
}
