"""
Adaptive AI Interview Platform - FastAPI backend.

Flow:  POST /api/session/start  -> resume-role match + first question (A/B variant assigned)
       POST /api/chat           -> real-time evaluation of the answer, dynamic difficulty, next question
       POST /api/session/end    -> candidate quits early (counted as abandoned)
       GET  /api/analytics      -> completion rate, answer quality, engagement, time-to-completion
"""
import json
import random
import time
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agent import SOURCE_LABELS, InterviewerAgent, adapt_level, level_name, question_source
from database import (add_evaluation, add_message, analytics, create_session, get_evaluations,
                      get_messages, get_session, init_db, log_event, update_session)
from resume_parser import ResumeParseError, extract_resume_text
from scraper import scrape_interview_data

MAX_QUESTIONS = 5        # a session counts as "completed" when all 5 questions are answered
CONTEXT_CHARS = 5000     # cap scraped text sent to the model (Groq token limits)
NO_CONTEXT = "No background material available. Rely on typical interviews for this company and role."

# A/B experiment: does showing real-time feedback after every answer change
# completion rate and answer quality?
#   A = control:   answers are scored silently, feedback only in the closing summary
#   B = treatment: score + feedback shown after every answer
VARIANTS = ("A", "B")

app = FastAPI(title="Adaptive AI Interview Platform")
init_db()
agent = InterviewerAgent()
scrape_cache = {}  # url -> scraped text, so we don't re-scrape the same page


def get_context(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return NO_CONTEXT
    if url not in scrape_cache:
        text = scrape_interview_data(url)
        if not text:
            return NO_CONTEXT  # fallback: interview still runs without scraped material
        scrape_cache[url] = text[:CONTEXT_CHARS]
    return scrape_cache[url]


class StartRequest(BaseModel):
    company: str
    position: str
    url: str = ""
    resume: str = ""
    start_level: int = 2


class ChatRequest(BaseModel):
    session_id: str
    message: str


class EndRequest(BaseModel):
    session_id: str


def _llm_error(e: Exception):
    print(f"LLM/API error: {e!r}")
    raise HTTPException(status_code=502, detail=f"AI service error: {type(e).__name__}: {e}")


@app.post("/api/resume/parse")
async def parse_resume(request: Request, filename: str):
    """Upload a resume as the raw request body (PDF / DOCX / TXT); returns the extracted text."""
    data = await request.body()
    try:
        text = extract_resume_text(filename, data)
    except ResumeParseError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"filename": filename, "chars": len(text), "text": text}


@app.post("/api/session/start")
def start_session(req: StartRequest):
    level = max(1, min(3, req.start_level))
    variant = random.choice(VARIANTS)
    context = get_context(req.url)
    resume = req.resume.strip()

    try:
        match = agent.match_profile(resume, req.company, req.position, context) if resume else None
        focus = (match or {}).get("focus_areas") or []
        source = question_source(1, bool(resume))
        question = agent.generate_question(
            req.company, req.position, context, level, history=[], resume=resume,
            focus_areas=focus, question_number=1, max_questions=MAX_QUESTIONS, source=source)
    except Exception as e:
        _llm_error(e)

    session_id = uuid.uuid4().hex
    create_session(session_id, req.company.strip(), req.position.strip(), req.url.strip(), variant,
                   level, MAX_QUESTIONS, resume, match)
    add_message(session_id, "assistant", question, level)
    update_session(session_id, questions_asked=1)
    log_event(session_id, "session_start", {"variant": variant, "level": level,
                                            "resume_provided": bool(resume)})

    return {
        "session_id": session_id,
        "variant": variant,
        "show_feedback": variant == "B",
        "level": level,
        "level_name": level_name(level),
        "question_number": 1,
        "max_questions": MAX_QUESTIONS,
        "match": match,
        "resume_used": bool(resume),
        "question_source": SOURCE_LABELS[source],
        "reply": question,
    }


@app.post("/api/chat")
def chat(req: ChatRequest):
    s = get_session(req.session_id)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found. Start a new interview.")
    if s["status"] != "active":
        raise HTTPException(status_code=400, detail="This interview has ended. Start a new one.")

    answer = req.message.strip()
    history = get_messages(req.session_id)
    last_question = next((c for r, c in reversed(history) if r == "assistant"), "")
    q_num = s["questions_asked"]
    level = s["current_level"]
    context = get_context(s["url"])
    match = json.loads(s["match_json"]) if s["match_json"] else {}

    # 1. Real-time evaluation of this answer (all LLM calls happen before anything is saved,
    #    so a failed call doesn't leave half-written data)
    try:
        evaluation = agent.evaluate_answer(s["company"], s["position"], level, last_question, answer)
        past = get_evaluations(req.session_id)
        all_evals = past + [{"question_number": q_num, "level": level, "score": evaluation["score"],
                             "feedback_json": json.dumps(evaluation)}]

        # 2. Dynamic difficulty
        new_level = adapt_level(level, all_evals)

        # 3. Next question, or closing summary after the last question
        finished = q_num >= s["max_questions"]
        resume = s.get("resume_text") or ""
        source = question_source(q_num + 1, bool(resume))
        if finished:
            reply = agent.closing_summary(s["company"], s["position"], all_evals)
        else:
            reply = agent.generate_question(
                s["company"], s["position"], context, new_level,
                history=history + [("user", answer)], resume=resume,
                focus_areas=match.get("focus_areas"),
                question_number=q_num + 1, max_questions=s["max_questions"], source=source)
    except Exception as e:
        _llm_error(e)

    # 4. Persist
    add_message(req.session_id, "user", answer, level)
    add_evaluation(req.session_id, q_num, level, evaluation, len(answer.split()))
    add_message(req.session_id, "assistant", reply, new_level)
    log_event(req.session_id, "answer_submitted", {"q": q_num, "score": evaluation["score"]})
    if new_level != level:
        log_event(req.session_id, "level_change", {"from": level, "to": new_level})

    if finished:
        update_session(req.session_id, current_level=new_level, status="completed",
                       ended_at=time.time())
        log_event(req.session_id, "session_completed")
    else:
        update_session(req.session_id, current_level=new_level, questions_asked=q_num + 1)

    return {
        "reply": reply,
        "evaluation": evaluation,
        "show_feedback": s["variant"] == "B",
        "level": new_level,
        "level_name": level_name(new_level),
        "level_changed": new_level != level,
        "question_number": q_num if finished else q_num + 1,
        "max_questions": s["max_questions"],
        "completed": finished,
        "question_source": None if finished else SOURCE_LABELS[source],
    }


@app.post("/api/session/end")
async def end_session(req: EndRequest):
    s = get_session(req.session_id)
    if s and s["status"] == "active":
        update_session(req.session_id, status="abandoned", ended_at=time.time())
        log_event(req.session_id, "session_abandoned", {"answered": s["questions_asked"] - 1})
    return {"ok": True}


@app.get("/api/analytics")
async def get_analytics():
    return analytics()


@app.get("/")
async def root():
    return FileResponse("index.html")


@app.get("/analytics")
async def analytics_page():
    return FileResponse("analytics.html")
