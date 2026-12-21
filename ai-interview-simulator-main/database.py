"""
SQLite storage for the Adaptive AI Interview Platform.

Tables
------
sessions     one row per interview (company, role, A/B variant, levels, status, timing)
messages     every interviewer question and candidate answer, per session
evaluations  real-time score + feedback for each candidate answer
events       product-analytics event log (session_start, level_change, completed, ...)
"""
import json
import sqlite3
import time

DB_NAME = "interview_platform.db"


def _connect():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = _connect()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            id              TEXT PRIMARY KEY,
            company         TEXT,
            position        TEXT,
            url             TEXT,
            variant         TEXT,          -- 'A' or 'B'
            start_level     INTEGER,
            current_level   INTEGER,
            max_questions   INTEGER,
            questions_asked INTEGER DEFAULT 0,
            resume_provided INTEGER DEFAULT 0,
            match_score     INTEGER,
            match_json      TEXT,
            resume_text     TEXT,
            status          TEXT,          -- 'active' | 'completed' | 'abandoned'
            started_at      REAL,
            ended_at        REAL
        );
        CREATE TABLE IF NOT EXISTS messages (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id  TEXT,
            role        TEXT,              -- 'user' | 'assistant'
            content     TEXT,
            level       INTEGER,
            created_at  REAL
        );
        CREATE TABLE IF NOT EXISTS evaluations (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id      TEXT,
            question_number INTEGER,
            level           INTEGER,
            score           INTEGER,       -- 1-10, NULL if evaluation failed
            feedback_json   TEXT,
            answer_words    INTEGER,
            created_at      REAL
        );
        CREATE TABLE IF NOT EXISTS events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id  TEXT,
            event_type  TEXT,
            detail      TEXT,
            created_at  REAL
        );
        """
    )
    # Migration for databases created before resume upload existed
    cols = [r[1] for r in cur.execute("PRAGMA table_info(sessions)").fetchall()]
    if "resume_text" not in cols:
        cur.execute("ALTER TABLE sessions ADD COLUMN resume_text TEXT")
    conn.commit()
    conn.close()


# ---------- sessions ----------

def create_session(session_id, company, position, url, variant, level, max_questions,
                   resume_text, match):
    now = time.time()
    conn = _connect()
    conn.execute(
        """INSERT INTO sessions (id, company, position, url, variant, start_level, current_level,
                                 max_questions, questions_asked, resume_provided, match_score,
                                 match_json, resume_text, status, started_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, 'active', ?)""",
        (session_id, company, position, url, variant, level, level, max_questions,
         1 if resume_text else 0,
         (match or {}).get("match_score"),
         json.dumps(match) if match else None,
         resume_text or None,
         now),
    )
    conn.commit()
    conn.close()


def get_session(session_id):
    conn = _connect()
    row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def update_session(session_id, **fields):
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn = _connect()
    conn.execute(f"UPDATE sessions SET {cols} WHERE id = ?", (*fields.values(), session_id))
    conn.commit()
    conn.close()


# ---------- messages ----------

def add_message(session_id, role, content, level):
    conn = _connect()
    conn.execute(
        "INSERT INTO messages (session_id, role, content, level, created_at) VALUES (?, ?, ?, ?, ?)",
        (session_id, role, content, level, time.time()),
    )
    conn.commit()
    conn.close()


def get_messages(session_id):
    """Returns [("assistant", "..."), ("user", "..."), ...] in order."""
    conn = _connect()
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id ASC", (session_id,)
    ).fetchall()
    conn.close()
    return [(r["role"], r["content"]) for r in rows]


# ---------- evaluations ----------

def add_evaluation(session_id, question_number, level, evaluation, answer_words):
    conn = _connect()
    conn.execute(
        """INSERT INTO evaluations (session_id, question_number, level, score, feedback_json,
                                    answer_words, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (session_id, question_number, level, evaluation.get("score"),
         json.dumps(evaluation), answer_words, time.time()),
    )
    conn.commit()
    conn.close()


def get_evaluations(session_id):
    conn = _connect()
    rows = conn.execute(
        "SELECT question_number, level, score, feedback_json FROM evaluations "
        "WHERE session_id = ? ORDER BY id ASC", (session_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------- events ----------

def log_event(session_id, event_type, detail=None):
    conn = _connect()
    conn.execute(
        "INSERT INTO events (session_id, event_type, detail, created_at) VALUES (?, ?, ?, ?)",
        (session_id, event_type, json.dumps(detail) if detail is not None else None, time.time()),
    )
    conn.commit()
    conn.close()


# ---------- product analytics ----------

def _metrics(conn, where="", params=()):
    """Core product metrics for the sessions matching an optional WHERE clause."""
    s = conn.execute(
        f"""SELECT COUNT(*)                                             AS sessions_started,
                   SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS sessions_completed,
                   SUM(CASE WHEN status = 'abandoned' THEN 1 ELSE 0 END) AS sessions_abandoned,
                   AVG(CASE WHEN status = 'completed'
                            THEN (ended_at - started_at) / 60.0 END)    AS avg_minutes_to_complete
            FROM sessions s {where}""",
        params,
    ).fetchone()
    e = conn.execute(
        f"""SELECT AVG(e.score)        AS avg_answer_score,
                   AVG(e.answer_words) AS avg_answer_words,
                   COUNT(e.id)         AS answers_submitted
            FROM evaluations e JOIN sessions s ON s.id = e.session_id {where}""",
        params,
    ).fetchone()
    started = s["sessions_started"] or 0
    completed = s["sessions_completed"] or 0
    answers = e["answers_submitted"] or 0

    def r(x, n=2):
        return round(x, n) if x is not None else None

    return {
        "sessions_started": started,
        "sessions_completed": completed,
        "sessions_abandoned": s["sessions_abandoned"] or 0,
        "completion_rate_pct": r(100.0 * completed / started, 1) if started else None,
        "avg_answer_score": r(e["avg_answer_score"]),          # answer quality (1-10)
        "avg_answers_per_session": r(answers / started) if started else None,  # engagement
        "avg_answer_words": r(e["avg_answer_words"], 1),      # engagement
        "avg_minutes_to_complete": r(s["avg_minutes_to_complete"]),  # time-to-completion
    }


def analytics():
    conn = _connect()
    overall = _metrics(conn)
    by_variant = {v: _metrics(conn, "WHERE s.variant = ?", (v,)) for v in ("A", "B")}
    by_resume = {"with_resume": _metrics(conn, "WHERE s.resume_provided = 1"),
                 "without_resume": _metrics(conn, "WHERE s.resume_provided = 0")}

    combos = conn.execute(
        "SELECT DISTINCT company, position FROM sessions ORDER BY company, position"
    ).fetchall()
    by_combo = []
    for c in combos:
        m = _metrics(conn, "WHERE s.company = ? AND s.position = ?", (c["company"], c["position"]))
        by_combo.append({"company": c["company"], "position": c["position"], **m})

    by_level = conn.execute(
        """SELECT level, COUNT(*) AS answers, ROUND(AVG(score), 2) AS avg_score
           FROM evaluations GROUP BY level ORDER BY level"""
    ).fetchall()
    level_changes = conn.execute(
        "SELECT COUNT(*) FROM events WHERE event_type = 'level_change'"
    ).fetchone()[0]
    conn.close()

    return {
        "overall": overall,
        "by_variant": by_variant,
        "by_resume": by_resume,
        "by_company_role": by_combo,
        "company_role_combinations": len(by_combo),
        "by_level": [dict(r) for r in by_level],
        "difficulty_level_changes": level_changes,
    }
