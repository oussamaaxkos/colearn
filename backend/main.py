from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from agent import give_hint
from auth import router as auth_router, current_user, teacher_only
from db import connect, init_db
from rag import read_pdf_chunks, index_chunks, search_chunks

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

class QuestionIn(BaseModel):
    question: str

@app.get("/health")
def health():
    return {"status":"ok"}

@app.post("/courses", dependencies=[Depends(teacher_only)])
def create_course(course: CourseIn):
    with connect() as conn:
        return conn.execute(
            "INSERT INTO courses (title) VALUES (%s) RETURNING id, title",
            (course.title,),
        ).fetchone()

@app.get("/courses", dependencies=[Depends(current_user)])
def list_courses():
    with connect() as conn:
        return conn.execute("SELECT id, title FROM courses").fetchall()

@app.post("/courses/{course_id}/pdf", dependencies=[Depends(teacher_only)])
def upload_pdf(course_id: int, file: UploadFile):
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM courses WHERE id = %s", (course_id,)).fetchone():
            raise HTTPException(404, "Course not found")
    chunks = read_pdf_chunks(file.file)
    if not chunks:
        raise HTTPException(400, "No text found in this PDF")
    index_chunks(course_id, chunks)
    return {"chunks": len(chunks)}

@app.post("/courses/{course_id}/ask", dependencies=[Depends(current_user)])
def ask(course_id: int, data: QuestionIn):
    chunks = search_chunks(course_id, data.question)
    if not chunks:
        raise HTTPException(404, "No PDF indexed for this course")
    answer = give_hint(data.question, chunks)
    with connect() as conn:
        return conn.execute(
            "INSERT INTO messages (course_id, question, answer) VALUES (%s, %s, %s) RETURNING id, answer",
            (course_id, data.question, answer),
        ).fetchone()

@app.post("/messages/{message_id}/help", dependencies=[Depends(current_user)])
def ask_teacher(message_id: int):
    with connect() as conn:
        row = conn.execute(
            "UPDATE messages SET needs_help = TRUE WHERE id = %s RETURNING id, needs_help",
            (message_id,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Message not found")
    return row


@app.get("/courses/{course_id}/messages", dependencies=[Depends(teacher_only)])
def list_messages(course_id: int):
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM messages WHERE course_id = %s ORDER BY needs_help DESC, created_at DESC",
            (course_id,),
        ).fetchall()