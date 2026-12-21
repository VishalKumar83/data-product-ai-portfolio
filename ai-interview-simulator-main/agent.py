"""
LLM logic for the Adaptive AI Interview Platform (Groq via LangChain).

- match_profile:     resume <-> role matching (match score, strengths, gaps, focus areas)
- generate_question: adaptive next question, conditioned on level, profile and history (RAG context)
- evaluate_answer:   real-time answer scoring (1-10) with feedback
- closing_summary:   end-of-interview summary
"""
import json
import os
import re

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_groq import ChatGroq

load_dotenv()

# llama-3.1-8b-instant was shut down by Groq on 16 Aug 2026. gpt-oss-120b has its own daily token quota on Groq.
MODEL_NAME = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

LEVELS = {
    1: ("Easy", "Foundational questions: definitions, basic concepts, simple past-experience questions. "
                "Be encouraging."),
    2: ("Medium", "Applied questions: scenario-based problems, trade-offs, structured behavioural "
                  "questions that need a concrete example."),
    3: ("Hard", "Bar-raiser questions: ambiguous open-ended problems, deep follow-ups that probe "
                "reasoning, edge cases and metrics. Be rigorous."),
}

HISTORY_LIMIT = 12  # last N messages sent to the model, to stay within token limits

# Where each question comes from, when a resume is provided (question_number -> source).
# Alternates between the candidate's resume and the scraped company / role material.
RESUME_PLAN = {1: "resume", 2: "role", 3: "resume", 4: "role", 5: "fit"}

SOURCE_INSTRUCTIONS = {
    "resume": ("QUESTION SOURCE: the candidate's RESUME. Pick ONE specific project, internship, role or "
               "achievement from the resume (name it) and ask them to go deeper: their exact contribution, "
               "decisions, trade-offs, metrics or what they would do differently. Do not pick something "
               "already discussed."),
    "role": ("QUESTION SOURCE: the COMPANY / ROLE MATERIAL. Ask a realistic question for this company and "
             "role, based on the source material (real interview experiences, the job description)."),
    "fit": ("QUESTION SOURCE: RESUME x ROLE FIT. Connect something specific from the candidate's resume to a "
            "core requirement or challenge of this role at this company, and ask how their experience "
            "would transfer."),
}
SOURCE_LABELS = {"resume": "Based on your resume", "role": "Based on company / role material",
                 "fit": "Resume x role fit"}


def question_source(question_number: int, has_resume: bool) -> str:
    if not has_resume:
        return "role"
    return RESUME_PLAN.get(question_number, "resume" if question_number % 2 else "role")


def level_name(level: int) -> str:
    return LEVELS.get(level, LEVELS[2])[0]


def _extract_json(text: str, default: dict) -> dict:
    """Parse a JSON object from model output. Falls back to `default` if parsing fails."""
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"\{.*\}", text or "", re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return default


def _to_messages(history):
    msgs = []
    for role, content in history[-HISTORY_LIMIT:]:
        msgs.append(HumanMessage(content=content) if role == "user" else AIMessage(content=content))
    return msgs


class InterviewerAgent:
    def __init__(self):
        if not os.getenv("GROQ_API_KEY"):
            raise ValueError("GROQ_API_KEY is missing from your .env file!")
        self.llm = ChatGroq(model=MODEL_NAME, temperature=0.7)   # interviewer
        self.judge = ChatGroq(model=MODEL_NAME, temperature=0)   # evaluator / matcher

    # ---------- resume <-> role matching ----------
    def match_profile(self, resume: str, company: str, position: str, context: str) -> dict:
        prompt = (
            f"You are a recruiter at {company} screening a candidate for a {position} role.\n"
            f"ROLE / COMPANY MATERIAL:\n\"\"\"\n{context[:3000]}\n\"\"\"\n\n"
            f"CANDIDATE RESUME:\n\"\"\"\n{resume[:4000]}\n\"\"\"\n\n"
            "Return ONLY a JSON object with these keys:\n"
            '{"match_score": <integer 0-100>, "strengths": [<max 3 short strings>], '
            '"gaps": [<max 3 short strings>], "focus_areas": [<max 3 topics the interview should probe>]}'
        )
        default = {"match_score": None, "strengths": [], "gaps": [], "focus_areas": []}
        result = _extract_json(self.judge.invoke([HumanMessage(content=prompt)]).content, default)
        try:
            result["match_score"] = max(0, min(100, int(result.get("match_score"))))
        except (TypeError, ValueError):
            result["match_score"] = None
        for k in ("strengths", "gaps", "focus_areas"):
            if not isinstance(result.get(k), list):
                result[k] = []
        return result

    # ---------- adaptive questioning ----------
    def generate_question(self, company, position, context, level, history,
                          resume="", focus_areas=None, question_number=1, max_questions=5,
                          source=None) -> str:
        name, style = LEVELS.get(level, LEVELS[2])
        source = source or question_source(question_number, bool(resume))
        profile = ""
        if resume:
            profile = f"\nCANDIDATE RESUME:\n\"\"\"\n{resume[:4000]}\n\"\"\"\n"
        focus = ""
        if focus_areas:
            focus = "\nPRIORITY AREAS TO PROBE (from resume-role matching): " + "; ".join(focus_areas) + "\n"

        system = (
            f"You are an expert interviewer and hiring manager at {company}, interviewing a candidate "
            f"for a {position} role.\n\n"
            f"SOURCE MATERIAL (real interview experiences / role info scraped from the web):\n"
            f"\"\"\"\n{context}\n\"\"\"\n"
            f"{profile}{focus}\n"
            f"CURRENT DIFFICULTY: Level {level} of 3 ({name}). {style}\n"
            f"This is question {question_number} of {max_questions}.\n"
            f"{SOURCE_INSTRUCTIONS[source]}\n\n"
            "RULES:\n"
            f"1. Adopt the tone and style of an interviewer at {company}.\n"
            "2. Use the source material and the candidate's profile to choose realistic, personalised questions.\n"
            "3. Build on the candidate's previous answers where useful; do not repeat a question already asked.\n"
            "4. Stay in character. Never mention 'the context' or 'the source material'. You may refer to "
            "the candidate's resume naturally (e.g. 'I see you worked on X...').\n"
            "5. Ask exactly ONE clear question. Do not answer it, and do not grade the previous answer."
        )
        msgs = [SystemMessage(content=system)] + _to_messages(history)
        if not history or history[-1][0] != "user":
            msgs.append(HumanMessage(content="I'm ready. Please begin the interview."))
        return self.llm.invoke(msgs).content.strip()

    # ---------- real-time answer evaluation ----------
    def evaluate_answer(self, company, position, level, question, answer) -> dict:
        name, _ = LEVELS.get(level, LEVELS[2])
        prompt = (
            f"You are evaluating a candidate's interview answer for a {position} role at {company}. "
            f"The question difficulty is Level {level} ({name}).\n\n"
            f"QUESTION:\n{question}\n\nCANDIDATE ANSWER:\n{answer}\n\n"
            "Score the answer for relevance, structure, depth and use of concrete examples or metrics, "
            "relative to the difficulty level.\n"
            "Return ONLY a JSON object:\n"
            '{"score": <integer 1-10>, "feedback": "<one or two sentences>", '
            '"strength": "<short phrase>", "improvement": "<short phrase>"}'
        )
        default = {"score": None, "feedback": "Evaluation unavailable for this answer.",
                   "strength": "", "improvement": ""}
        result = _extract_json(self.judge.invoke([HumanMessage(content=prompt)]).content, default)
        try:
            result["score"] = max(1, min(10, int(result.get("score"))))
        except (TypeError, ValueError):
            result["score"] = None
        return result

    # ---------- end of interview ----------
    def closing_summary(self, company, position, evaluations) -> str:
        lines = []
        for e in evaluations:
            fb = _extract_json(e.get("feedback_json") or "{}", {})
            lines.append(f"Q{e['question_number']} (Level {e['level']}): score {e['score']}/10. "
                         f"Strength: {fb.get('strength', '')}. Improve: {fb.get('improvement', '')}")
        prompt = (
            f"You are the interviewer at {company} for a {position} role. The interview is over. "
            "Here are the per-question evaluations:\n" + "\n".join(lines) + "\n\n"
            "Write a short closing message to the candidate (max 120 words): thank them, give an overall "
            "verdict, their top 2 strengths and top 2 things to improve. Plain text, no markdown tables."
        )
        return self.judge.invoke([HumanMessage(content=prompt)]).content.strip()


def adapt_level(level: int, evaluations: list) -> int:
    """
    Dynamic difficulty: look at the last two scored answers given at the CURRENT level
    (only answers since the most recent level change count).
    avg >= 8 -> move up a level; avg <= 4 -> move down a level; otherwise stay.
    `evaluations` is a list of dicts with 'level' and 'score', oldest first.
    """
    streak = []
    for e in reversed(evaluations):
        if e["level"] != level:
            break
        if e["score"] is not None:
            streak.append(e["score"])
    recent = streak[:2]
    if len(recent) < 2:
        return level
    avg = sum(recent) / len(recent)
    if avg >= 8 and level < 3:
        return level + 1
    if avg <= 4 and level > 1:
        return level - 1
    return level
