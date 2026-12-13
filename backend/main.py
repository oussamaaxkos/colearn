from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from agent import give_hint
from auth import router as auth_router, current_user, teacher_only
from db import connect, init_db, log_event
from policy import review_reason
from rag import read_pdf_chunks, index_chunks, delete_course_index, search_chunks

WAITING = "Your teacher is checking this hint."

init_db()
app = FastAPI()
app.include_router(auth_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class CourseIn(BaseModel):
    title: str


def normalize_course_title(title: str) -> str:
    title = title.strip()
    if not title:
        raise HTTPException(422, "Course title cannot be empty")
    return title


class QuestionIn(BaseModel):
    question: str


class ReplyIn(BaseModel):
    reply: str


class HintIn(BaseModel):
    answer: str


class LevelIn(BaseModel):
    level: Literal[1, 2, 3]


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- courses ----------

@app.post("/courses", dependencies=[Depends(teacher_only)])
def create_course(course: CourseIn):
    with connect() as conn:
        return conn.execute(
            "INSERT INTO courses (title, pdf_status, indexed_chunks) "
            "VALUES (%s, 'not_indexed', 0) "
            "RETURNING id, title, level, pdf_status, indexed_chunks",
            (normalize_course_title(course.title),),
        ).fetchone()


@app.put("/courses/{course_id}", dependencies=[Depends(teacher_only)])
def update_course(course_id: int, course: CourseIn):
    with connect() as conn:
        row = conn.execute(
            "UPDATE courses SET title = %s WHERE id = %s "
            "RETURNING id, title, level, pdf_status, indexed_chunks",
            (normalize_course_title(course.title), course_id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Course not found")
    return row


@app.delete("/courses/{course_id}", dependencies=[Depends(teacher_only)])
def delete_course(course_id: int):
    with connect() as conn:
        course = conn.execute(
            "SELECT id FROM courses WHERE id = %s FOR UPDATE", (course_id,)
        ).fetchone()
        if not course:
            raise HTTPException(404, "Course not found")
        if conn.execute(
            "SELECT 1 FROM messages WHERE course_id = %s LIMIT 1", (course_id,)
        ).fetchone():
            raise HTTPException(409, "Cannot delete a course with student messages")
        if conn.execute(
            "SELECT pdf_status FROM courses WHERE id = %s", (course_id,)
        ).fetchone()["pdf_status"] == "indexing":
            raise HTTPException(409, "Cannot delete a course while its PDF is indexing")
        delete_course_index(course_id)
        conn.execute("DELETE FROM courses WHERE id = %s", (course_id,))
    return {"id": course_id}


@app.get("/courses", dependencies=[Depends(current_user)])
def list_courses():
    with connect() as conn:
        return conn.execute(
            "SELECT id, title, level, pdf_status, indexed_chunks FROM courses ORDER BY id"
        ).fetchall()


@app.post("/courses/{course_id}/pdf", dependencies=[Depends(teacher_only)])
def upload_pdf(course_id: int, file: UploadFile):
    with connect() as conn:
        course = conn.execute(
            "SELECT pdf_status FROM courses WHERE id = %s FOR UPDATE", (course_id,)
        ).fetchone()
        if not course:
            raise HTTPException(404, "Course not found")
        if course["pdf_status"] == "indexing":
            raise HTTPException(409, "A PDF is already being indexed for this course")
        conn.execute(
            "UPDATE courses SET pdf_status = 'indexing' WHERE id = %s", (course_id,)
        )
    try:
        chunks = read_pdf_chunks(file.file)
        if not chunks:
            raise HTTPException(400, "No text found in this PDF")
        index_chunks(course_id, chunks)
    except Exception:
        with connect() as conn:
            conn.execute(
                "UPDATE courses SET pdf_status = 'failed' WHERE id = %s", (course_id,)
            )
        raise
    with connect() as conn:
        course = conn.execute(
            "UPDATE courses SET pdf_status = 'indexed', indexed_chunks = %s "
            "WHERE id = %s RETURNING id",
            (len(chunks), course_id),
        ).fetchone()
    if not course:
        raise HTTPException(404, "Course not found")
    return {"chunks": len(chunks), "pdf_status": "indexed"}


@app.post("/courses/{course_id}/level", dependencies=[Depends(teacher_only)])
def set_level(course_id: int, data: LevelIn):
    with connect() as conn:
        conn.execute("UPDATE courses SET level = %s WHERE id = %s", (data.level, course_id))
    return {"level": data.level}


# ---------- student ----------

@app.post("/courses/{course_id}/ask")
def ask(course_id: int, data: QuestionIn, user=Depends(current_user)):
    chunks = search_chunks(course_id, data.question)
    if not chunks:
        raise HTTPException(404, "No PDF indexed for this course")
    answer = give_hint(data.question, chunks)
    student_id = int(user["sub"])
    with connect() as conn:
        course = conn.execute("SELECT level FROM courses WHERE id = %s", (course_id,)).fetchone()
        recent_help = conn.execute(
            "SELECT COUNT(*) AS total FROM events e JOIN messages m ON m.id = e.message_id "
            "WHERE m.course_id = %s AND m.user_id = %s AND e.kind = 'help_request' "
            "AND e.created_at > now() - interval '24 hours'",
            (course_id, student_id),
        ).fetchone()["total"]
        reason = review_reason(course["level"], recent_help)
        approved = reason is None
        row = conn.execute(
            "INSERT INTO messages (course_id, user_id, question, answer, approved) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (course_id, student_id, data.question, answer, approved),
        ).fetchone()
        log_event(conn, "question", row["id"], user)
        if approved:
            log_event(conn, "hint_shown", row["id"], user)
        else:
            log_event(conn, "held_for_review", row["id"], user, reason)
    return {"id": row["id"], "answer": answer if approved else WAITING}


@app.get("/courses/{course_id}/my-messages")
def my_messages(course_id: int, user=Depends(current_user)):
    with connect() as conn:
        return conn.execute(
            "SELECT id, question, CASE WHEN approved THEN answer ELSE %s END AS answer, "
            "needs_help, teacher_reply FROM messages "
            "WHERE course_id = %s AND user_id = %s ORDER BY created_at",
            (WAITING, course_id, int(user["sub"])),
        ).fetchall()


@app.post("/messages/{message_id}/help")
def ask_teacher(message_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute(
            "UPDATE messages SET needs_help = TRUE WHERE id = %s AND user_id = %s "
            "RETURNING id, needs_help",
            (message_id, int(user["sub"])),
        ).fetchone()
        if row:
            log_event(conn, "help_request", message_id, user)
    if not row:
        raise HTTPException(404, "Message not found")
    return row


# ---------- teacher ----------

@app.get("/courses/{course_id}/messages", dependencies=[Depends(teacher_only)])
def list_messages(course_id: int):
    with connect() as conn:
        return conn.execute(
            "SELECT m.*, u.email FROM messages m LEFT JOIN users u ON u.id = m.user_id "
            "WHERE m.course_id = %s ORDER BY m.needs_help DESC, m.created_at DESC",
            (course_id,),
        ).fetchall()


@app.post("/messages/{message_id}/reply")
def reply(message_id: int, data: ReplyIn, user=Depends(teacher_only)):
    with connect() as conn:
        row = conn.execute(
            "UPDATE messages SET teacher_reply = %s, needs_help = FALSE "
            "WHERE id = %s RETURNING id, teacher_reply",
            (data.reply, message_id),
        ).fetchone()
        if row:
            log_event(conn, "reply", message_id, user)
    if not row:
        raise HTTPException(404, "Message not found")
    return row


@app.post("/messages/{message_id}/hint")
def send_hint(message_id: int, data: HintIn, user=Depends(teacher_only)):
    with connect() as conn:
        row = conn.execute(
            "UPDATE messages SET "
            "ai_answer = CASE WHEN answer <> %s THEN COALESCE(ai_answer, answer) ELSE ai_answer END, "
            "answer = %s, approved = TRUE, needs_help = FALSE "
            "WHERE id = %s RETURNING id",
            (data.answer, data.answer, message_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Message not found")
        log_event(conn, "teacher_hint", message_id, user)
    return row


@app.get("/notifications", dependencies=[Depends(teacher_only)])
def notifications():
    with connect() as conn:
        return conn.execute(
            "SELECT course_id, COUNT(*) AS pending FROM messages "
            "WHERE needs_help OR NOT approved GROUP BY course_id"
        ).fetchall()


@app.get("/courses/{course_id}/events", dependencies=[Depends(teacher_only)])
def list_events(course_id: int):
    with connect() as conn:
        return conn.execute(
            "SELECT e.kind, e.detail, e.message_id, u.email, e.created_at FROM events e "
            "JOIN messages m ON m.id = e.message_id "
            "JOIN users u ON u.id = e.actor_id "
            "WHERE m.course_id = %s ORDER BY e.id",
            (course_id,),
        ).fetchall()


# ---------- dashboard ----------

def status_of(s):
    if s["open_help"]:
        return "Needs help"
    last = s["last_activity"]
    if last and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)  # Neon stores UTC by default
    if not last or last < datetime.now(timezone.utc) - timedelta(days=7):
        return "Inactive"
    if s["help_requests"] >= 3:
        return "Watch"
    return "Active"


@app.get("/students", dependencies=[Depends(teacher_only)])
def list_students():
    with connect() as conn:
        rows = conn.execute("""
            SELECT u.id, u.email,
                   COUNT(DISTINCT m.id) AS questions,
                   COUNT(DISTINCT m.id) FILTER (WHERE m.needs_help) AS open_help,
                   COUNT(DISTINCT e.id) AS help_requests,
                   MAX(m.created_at) AS last_activity
            FROM users u
            LEFT JOIN messages m ON m.user_id = u.id
            LEFT JOIN events e ON e.message_id = m.id AND e.kind = 'help_request'
            WHERE u.role = 'student'
            GROUP BY u.id, u.email
            ORDER BY open_help DESC, last_activity DESC NULLS LAST
        """).fetchall()
    return [{**r, "status": status_of(r)} for r in rows]


@app.get("/students/{student_id}", dependencies=[Depends(teacher_only)])
def student_detail(student_id: int):
    with connect() as conn:
        student = conn.execute(
            "SELECT email FROM users WHERE id = %s AND role = 'student'", (student_id,)
        ).fetchone()
        if not student:
            raise HTTPException(404, "Student not found")
        messages = conn.execute(
            "SELECT m.id, c.title AS course, m.question, m.answer, m.ai_answer, m.teacher_reply "
            "FROM messages m JOIN courses c ON c.id = m.course_id "
            "WHERE m.user_id = %s ORDER BY m.created_at DESC", (student_id,)
        ).fetchall()
        events = conn.execute(
            "SELECT e.kind, e.detail, e.message_id, e.created_at FROM events e "
            "JOIN messages m ON m.id = e.message_id "
            "WHERE m.user_id = %s ORDER BY e.id", (student_id,)
        ).fetchall()
    for m in messages:
        m["events"] = [e for e in events if e["message_id"] == m["id"]]
    return {"email": student["email"], "messages": messages}