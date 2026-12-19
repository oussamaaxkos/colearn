import json
import logging
import mimetypes
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from neo4j.exceptions import Neo4jError
from pydantic import BaseModel, Field

from admin import ensure_admin_account, router as admin_router
from agent import (
    CONVERSATION_HISTORY_LIMIT,
    ConversationTurn,
    build_retrieval_query,
    find_unique_course_title_match,
    give_hint,
    is_confident_course_match,
    rerank_course_candidates,
)
from auth import router as auth_router, current_user, teacher_only
from db import connect, init_db, log_event, run_with_retry
from build_tree import build_tree, validate_tree
from mineru import MineruError, parse_pdf
from organizations import (
    require_student,
    require_student_course,
    require_teacher_course,
    require_teacher_message,
    require_teacher_module,
    router as organization_router,
)
from pdf_storage import (
    PdfObjectNotFound,
    PdfStorageError,
    delete_course_pdf,
    get_course_pdf,
    get_course_pdf_asset,
    store_course_assets,
    store_course_pdf,
)
from policy import review_reason
from rag import (
    delete_course_index,
    get_course_pdf_object_key,
    index_document_tree,
    rank_course_candidates,
    search_chunks,
)

logger = logging.getLogger(__name__)
WAITING = "Your teacher is checking this hint."

init_db()
ensure_admin_account()
app = FastAPI()
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(organization_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class CourseIn(BaseModel):
    title: str
    module_id: int


def normalize_course_title(title: str) -> str:
    title = title.strip()
    if not title:
        raise HTTPException(422, "Course title cannot be empty")
    return title


class QuestionIn(BaseModel):
    question: str
    conversation_id: int | None = None


class SectionSearchQuestionIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None
    selected_course_id: int | None = None


class TeacherHelpIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None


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

@app.post("/courses")
def create_course(course: CourseIn, user=Depends(teacher_only)):
    title = normalize_course_title(course.title)
    with connect() as conn:
        require_teacher_module(conn, course.module_id, int(user["sub"]))
        row = conn.execute(
            "INSERT INTO courses (title, module_id, pdf_status, indexed_chunks) "
            "VALUES (%s, %s, 'not_indexed', 0) RETURNING id",
            (title, course.module_id),
        ).fetchone()
        return conn.execute(
            "SELECT c.id, c.title, c.level, c.pdf_status, c.indexed_chunks, c.module_id, "
            "m.name AS module_name, major.id AS major_id, major.name AS major_name "
            "FROM courses c JOIN modules m ON m.id = c.module_id "
            "JOIN majors major ON major.id = m.major_id WHERE c.id = %s",
            (row["id"],),
        ).fetchone()


@app.put("/courses/{course_id}")
def update_course(course_id: int, course: CourseIn, user=Depends(teacher_only)):
    title = normalize_course_title(course.title)
    with connect() as conn:
        locked_course = conn.execute(
            "SELECT id, module_id FROM courses WHERE id = %s FOR UPDATE", (course_id,)
        ).fetchone()
        if not locked_course:
            raise HTTPException(404, "Course not found")
        require_teacher_course(conn, course_id, int(user["sub"]))
        require_teacher_module(conn, course.module_id, int(user["sub"]))
        if locked_course["module_id"] != course.module_id and conn.execute(
            "SELECT 1 FROM messages WHERE course_id = %s LIMIT 1", (course_id,)
        ).fetchone():
            raise HTTPException(409, "Cannot move a course with student messages")
        row = conn.execute(
            "UPDATE courses SET title = %s, module_id = %s WHERE id = %s "
            "RETURNING id",
            (title, course.module_id, course_id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Course not found")
    with connect() as conn:
        return conn.execute(
            "SELECT c.id, c.title, c.level, c.pdf_status, c.indexed_chunks, c.module_id, "
            "m.name AS module_name, major.id AS major_id, major.name AS major_name "
            "FROM courses c JOIN modules m ON m.id = c.module_id "
            "JOIN majors major ON major.id = m.major_id WHERE c.id = %s",
            (row["id"],),
        ).fetchone()


@app.delete("/courses/{course_id}")
def delete_course(course_id: int, user=Depends(teacher_only)):
    pdf_object_key = None
    with connect() as conn:
        require_teacher_course(conn, course_id, int(user["sub"]))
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
        pdf_object_key = get_course_pdf_object_key(course_id)
        delete_course_index(course_id)
        conn.execute("DELETE FROM courses WHERE id = %s", (course_id,))
    if pdf_object_key:
        try:
            delete_course_pdf(pdf_object_key)
        except PdfStorageError:
            logger.warning(
                "Could not remove the PDF object for deleted course %s",
                course_id,
                exc_info=True,
            )
    return {"id": course_id}


@app.get("/courses")
def list_courses(user=Depends(current_user)):
    user_id = int(user["sub"])
    with connect() as conn:
        if user.get("role") == "teacher":
            return conn.execute(
                "SELECT DISTINCT c.id, c.title, c.level, c.pdf_status, c.indexed_chunks, "
                "c.module_id, m.name AS module_name, major.id AS major_id, "
                "major.name AS major_name FROM courses c "
                "JOIN modules m ON m.id = c.module_id "
                "JOIN majors major ON major.id = m.major_id "
                "WHERE major.owner_teacher_id = %s OR EXISTS ("
                "SELECT 1 FROM sections s JOIN section_teachers st ON st.section_id = s.id "
                "WHERE s.module_id = c.module_id AND st.teacher_id = %s) "
                "ORDER BY major_name, module_name, title",
                (user_id, user_id),
            ).fetchall()
        require_student(user)
        return conn.execute(
            "SELECT DISTINCT c.id, c.title, c.level, c.pdf_status, c.indexed_chunks, "
            "c.module_id, m.name AS module_name, major.id AS major_id, "
            "major.name AS major_name FROM courses c "
            "JOIN modules m ON m.id = c.module_id "
            "JOIN majors major ON major.id = m.major_id "
            "JOIN sections s ON s.module_id = m.id "
            "JOIN section_students ss ON ss.section_id = s.id "
            "WHERE ss.student_id = %s ORDER BY major_name, module_name, title",
            (user_id,),
        ).fetchall()


@app.post("/courses/{course_id}/pdf")
def upload_pdf(course_id: int, file: UploadFile, user=Depends(teacher_only)):
    with connect() as conn:
        require_teacher_course(conn, course_id, int(user["sub"]))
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
    pdf_object_key = None
    old_pdf_object_key = None
    index_published = False
    try:
        file.file.seek(0, 2)
        file_size = file.file.tell()
        file.file.seek(0)
        if file_size <= 0:
            raise HTTPException(400, "The uploaded PDF is empty")
        input_json, image_assets = parse_pdf(file.file, file.filename or "")
        tree = build_tree(input_json)
        validate_tree(input_json, tree)
        old_pdf_object_key = get_course_pdf_object_key(course_id)
        pdf_object_key = store_course_pdf(course_id, file.file, file_size)
        store_course_assets(pdf_object_key, image_assets)
        indexed_blocks = index_document_tree(
            course_id,
            tree,
            pdf_object_key,
            file.filename or "course.pdf",
        )
        index_published = True
    except Exception as error:
        if pdf_object_key and not index_published:
            try:
                delete_course_pdf(pdf_object_key)
            except PdfStorageError:
                logger.warning(
                    "Could not remove an unindexed PDF object for course %s",
                    course_id,
                    exc_info=True,
                )
        with connect() as conn:
            conn.execute(
                "UPDATE courses SET pdf_status = 'failed' WHERE id = %s", (course_id,)
            )
        if isinstance(error, MineruError):
            raise HTTPException(502, str(error)) from error
        if isinstance(error, ValueError):
            raise HTTPException(502, f"MinerU returned invalid document structure: {error}") from error
        raise
    with connect() as conn:
        course = conn.execute(
            "UPDATE courses SET pdf_status = 'indexed', indexed_chunks = %s "
            "WHERE id = %s RETURNING id",
            (indexed_blocks, course_id),
        ).fetchone()
    if not course:
        raise HTTPException(404, "Course not found")
    if old_pdf_object_key:
        try:
            delete_course_pdf(old_pdf_object_key)
        except PdfStorageError:
            logger.warning(
                "Could not remove the replaced PDF object for course %s",
                course_id,
                exc_info=True,
            )
    return {"chunks": indexed_blocks, "pdf_status": "indexed"}


@app.get("/courses/{course_id}/pdf")
def get_pdf(course_id: int, user=Depends(current_user)):
    with connect() as conn:
        if user.get("role") == "student":
            require_student(user)
            require_student_course(conn, course_id, int(user["sub"]))
        elif user.get("role") == "teacher":
            require_teacher_course(conn, course_id, int(user["sub"]))
        else:
            raise HTTPException(403, "Students and assigned teachers only")

    try:
        object_key = get_course_pdf_object_key(course_id)
    except Neo4jError as error:
        raise HTTPException(503, "The course PDF index is unavailable") from error
    if not object_key:
        raise HTTPException(404, "No original PDF is stored for this course; ask the teacher to upload it again")
    try:
        pdf_object = get_course_pdf(object_key)
    except PdfObjectNotFound as error:
        raise HTTPException(404, "The stored PDF is missing; ask the teacher to upload it again") from error
    except PdfStorageError as error:
        raise HTTPException(503, "Course PDF storage is unavailable") from error

    def stream_pdf():
        try:
            yield from pdf_object.stream(64 * 1024)
        finally:
            pdf_object.close()
            pdf_object.release_conn()

    return StreamingResponse(
        stream_pdf(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="course-{course_id}.pdf"',
            "Cache-Control": "private, no-store",
        },
    )


@app.get("/courses/{course_id}/pdf/image")
def get_pdf_image(
    course_id: int,
    path: str = Query(min_length=1, max_length=512),
    user=Depends(current_user),
):
    with connect() as conn:
        if user.get("role") == "student":
            require_student(user)
            require_student_course(conn, course_id, int(user["sub"]))
        elif user.get("role") == "teacher":
            require_teacher_course(conn, course_id, int(user["sub"]))
        else:
            raise HTTPException(403, "Students and assigned teachers only")

    media_type = mimetypes.guess_type(path)[0]
    if not media_type or not media_type.startswith("image/"):
        raise HTTPException(404, "PDF image not found")
    try:
        pdf_object_key = get_course_pdf_object_key(course_id)
    except Neo4jError as error:
        raise HTTPException(503, "The course PDF index is unavailable") from error
    if not pdf_object_key:
        raise HTTPException(404, "No original PDF is stored for this course")
    try:
        image_object = get_course_pdf_asset(pdf_object_key, path)
    except PdfObjectNotFound as error:
        raise HTTPException(404, "PDF image not found") from error
    except PdfStorageError as error:
        raise HTTPException(503, "Course PDF storage is unavailable") from error

    def stream_image():
        try:
            yield from image_object.stream(64 * 1024)
        finally:
            image_object.close()
            image_object.release_conn()

    return StreamingResponse(
        stream_image(),
        media_type=media_type,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post("/courses/{course_id}/level")
def set_level(course_id: int, data: LevelIn, user=Depends(teacher_only)):
    with connect() as conn:
        require_teacher_course(conn, course_id, int(user["sub"]))
        conn.execute("UPDATE courses SET level = %s WHERE id = %s", (data.level, course_id))
    return {"level": data.level}


# ---------- student ----------

def require_student_conversation(conn, conversation_id: int, student_id: int):
    conversation = conn.execute(
        "SELECT id FROM conversations WHERE id = %s AND user_id = %s",
        (conversation_id, student_id),
    ).fetchone()
    if not conversation:
        raise HTTPException(404, "Conversation not found")
    return conversation


def recent_conversation(
    conn,
    conversation_id: int | None,
    student_id: int,
) -> list[ConversationTurn]:
    if conversation_id is None:
        return []
    rows = conn.execute(
        "SELECT question, CASE "
        "WHEN NULLIF(BTRIM(teacher_reply), '') IS NOT NULL THEN teacher_reply "
        "WHEN approved AND answer <> %s THEN answer ELSE '' END AS reply "
        "FROM messages WHERE conversation_id = %s AND user_id = %s "
        "ORDER BY created_at DESC, id DESC LIMIT %s",
        (WAITING, conversation_id, student_id, CONVERSATION_HISTORY_LIMIT),
    ).fetchall()
    return [
        {"question": row["question"], "answer": row["reply"]}
        for row in reversed(rows)
    ]


def latest_conversation_course(conn, conversation_id: int, student_id: int):
    row = conn.execute(
        "SELECT course_id FROM messages "
        "WHERE conversation_id = %s AND user_id = %s "
        "ORDER BY created_at DESC, id DESC LIMIT 1",
        (conversation_id, student_id),
    ).fetchone()
    return row["course_id"] if row else None


def get_or_create_conversation(
    conn,
    user_id: int,
    course_id: int,
    question: str,
    conversation_id: int | None,
) -> int:
    if conversation_id is not None:
        require_student_conversation(conn, conversation_id, user_id)
        return conversation_id
    title = " ".join(question.split())[:80] or "New conversation"
    row = conn.execute(
        "INSERT INTO conversations (user_id, course_id, title) "
        "VALUES (%s, %s, %s) RETURNING id",
        (user_id, course_id, title),
    ).fetchone()
    return row["id"]


def create_course_answer(
    course_id: int,
    question: str,
    user,
    history: list[ConversationTurn],
    conversation_id: int | None,
):
    student_id = int(user["sub"])
    retrieval_query = build_retrieval_query(question, history)
    retrieved_chunks = search_chunks(course_id, retrieval_query)
    if not retrieved_chunks:
        raise HTTPException(404, "No PDF indexed for this course")
    chunks = [
        (
            f"[Page {chunk['page_number']}]\n{chunk['text']}"
            if chunk["page_number"] is not None
            else chunk["text"]
        )
        for chunk in retrieved_chunks
    ]
    sources = [
        {
            "page_number": chunk["page_number"],
            "text": chunk["source_text"],
            "images": chunk["images"],
            "image_captions": chunk.get("image_captions", {}),
        }
        for chunk in retrieved_chunks
        if chunk["page_number"] is not None
    ]
    hint = give_hint(question, chunks, history)
    if isinstance(hint, str):
        hint = {
            "answer": hint,
            "suggest_teacher": False,
            "suggestion_reason": "",
        }
    answer = hint["answer"]
    with connect() as conn:
        conversation_id = get_or_create_conversation(
            conn,
            student_id,
            course_id,
            question,
            conversation_id,
        )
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
            "INSERT INTO messages "
            "(course_id, user_id, conversation_id, question, answer, approved, sources) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb) RETURNING id",
            (
                course_id,
                student_id,
                conversation_id,
                question,
                answer,
                approved,
                json.dumps(sources, ensure_ascii=False),
            ),
        ).fetchone()
        conn.execute(
            "UPDATE conversations SET updated_at = now() WHERE id = %s",
            (conversation_id,),
        )
        log_event(conn, "question", row["id"], user)
        if approved:
            log_event(conn, "hint_shown", row["id"], user)
        else:
            log_event(conn, "held_for_review", row["id"], user, reason)
    return {
        "id": row["id"],
        "answer": answer if approved else WAITING,
        "suggest_teacher": hint["suggest_teacher"] if approved else False,
        "suggestion_reason": hint["suggestion_reason"] if approved else "",
        "conversation_id": conversation_id,
        "sources": sources if approved else [],
    }


@app.post("/courses/{course_id}/ask")
def ask(course_id: int, data: QuestionIn, user=Depends(current_user)):
    require_student(user)
    student_id = int(user["sub"])
    with connect() as conn:
        require_student_course(conn, course_id, student_id)
        if data.conversation_id is not None:
            require_student_conversation(conn, data.conversation_id, student_id)
        history = recent_conversation(conn, data.conversation_id, student_id)
    return create_course_answer(
        course_id,
        data.question,
        user,
        history,
        data.conversation_id,
    )


def course_selection_response(candidates: list[dict], conversation_id: int | None):
    return {
        "selection_required": True,
        "conversation_id": conversation_id,
        "candidates": [
            {
                "course_id": candidate.get("course_id", candidate.get("id")),
                "course_title": candidate["title"],
                "module_name": candidate["module_name"],
                "major_name": candidate["major_name"],
            }
            for candidate in candidates
        ],
    }


@app.post("/student/ask")
def ask_across_sections(data: SectionSearchQuestionIn, user=Depends(current_user)):
    require_student(user)
    student_id = int(user["sub"])
    question = data.question.strip()
    if not question:
        raise HTTPException(422, "Question cannot be empty")

    with connect() as conn:
        courses = conn.execute(
            "SELECT DISTINCT c.id, c.title, m.name AS module_name, "
            "major.name AS major_name FROM courses c "
            "JOIN modules m ON m.id = c.module_id "
            "JOIN majors major ON major.id = m.major_id "
            "JOIN sections s ON s.module_id = m.id "
            "JOIN section_students ss ON ss.section_id = s.id "
            "WHERE ss.student_id = %s AND c.pdf_status = 'indexed' "
            "ORDER BY major.name, m.name, c.title, c.id",
            (student_id,),
        ).fetchall()
        course_by_id = {course["id"]: course for course in courses}
        if not course_by_id:
            raise HTTPException(404, "There are no indexed PDFs in your joined sections")

        context_course_id = None
        context_history = []
        if data.conversation_id is not None:
            require_student_conversation(conn, data.conversation_id, student_id)
            context_history = recent_conversation(
                conn,
                data.conversation_id,
                student_id,
            )
            latest_course_id = latest_conversation_course(
                conn,
                data.conversation_id,
                student_id,
            )
            if latest_course_id in course_by_id:
                context_course_id = latest_course_id

    if data.selected_course_id is not None:
        matched_course = course_by_id.get(data.selected_course_id)
        if matched_course is None:
            raise HTTPException(404, "Selected PDF is not available in your joined sections")
    else:
        ranking_history = context_history if len(question) < 120 else []
        ranking_query = build_retrieval_query(question, ranking_history)
        bm25_candidates = rank_course_candidates(
            list(course_by_id),
            ranking_query,
            limit=5,
        )
        if not bm25_candidates and context_course_id is not None:
            bm25_candidates = [{
                "course_id": context_course_id,
                "bm25_score": 0.0,
                "evidence": "",
            }]
        if not bm25_candidates:
            return course_selection_response(
                list(course_by_id.values()),
                data.conversation_id,
            )

        candidates = [
            {
                **course_by_id[candidate["course_id"]],
                **candidate,
            }
            for candidate in bm25_candidates
            if candidate["course_id"] in course_by_id
        ]
        if not candidates:
            return course_selection_response(
                list(course_by_id.values()),
                data.conversation_id,
            )
        matched_course = find_unique_course_title_match(question, candidates)
        if matched_course is None:
            reranked_candidates = rerank_course_candidates(ranking_query, candidates)
            if reranked_candidates is None:
                reranked_candidates = candidates
            if not is_confident_course_match(reranked_candidates):
                return course_selection_response(
                    reranked_candidates,
                    data.conversation_id,
                )
            matched_course = reranked_candidates[0]

    matched_course_id = matched_course["id"]
    result = create_course_answer(
        matched_course_id,
        question,
        user,
        context_history,
        data.conversation_id,
    )
    return {
        **result,
        "course_id": matched_course_id,
        "course_title": matched_course["title"],
        "module_name": matched_course["module_name"],
        "major_name": matched_course["major_name"],
    }


@app.get("/courses/{course_id}/my-messages")
def my_messages(course_id: int, user=Depends(current_user)):
    require_student(user)
    with connect() as conn:
        require_student_course(conn, course_id, int(user["sub"]))
        return conn.execute(
            "SELECT id, question, CASE WHEN approved THEN answer ELSE %s END AS answer, "
            "needs_help, teacher_reply, "
            "CASE WHEN approved THEN sources ELSE '[]'::jsonb END AS sources FROM messages "
            "WHERE course_id = %s AND user_id = %s ORDER BY created_at",
            (WAITING, course_id, int(user["sub"])),
        ).fetchall()


@app.get("/student/conversations")
def list_student_conversations(user=Depends(current_user)):
    require_student(user)
    student_id = int(user["sub"])
    return run_with_retry(
        lambda conn: conn.execute(
            "SELECT conversation.id, conversation.title, conversation.updated_at, "
            "COALESCE(latest.course_id, conversation.course_id) AS course_id, "
            "latest.course_title, latest.module_name, latest.major_name "
            "FROM conversations conversation "
            "LEFT JOIN LATERAL ("
            "SELECT m.course_id, c.title AS course_title, mod.name AS module_name, "
            "major.name AS major_name FROM messages m "
            "JOIN courses c ON c.id = m.course_id "
            "JOIN modules mod ON mod.id = c.module_id "
            "JOIN majors major ON major.id = mod.major_id "
            "WHERE m.conversation_id = conversation.id "
            "ORDER BY m.created_at DESC, m.id DESC LIMIT 1"
            ") latest ON TRUE "
            "WHERE conversation.user_id = %s "
            "ORDER BY conversation.updated_at DESC, conversation.id DESC",
            (student_id,),
        ).fetchall()
    )


@app.get("/student/conversations/{conversation_id}/messages")
def student_conversation_messages(
    conversation_id: int,
    user=Depends(current_user),
):
    require_student(user)
    student_id = int(user["sub"])

    def _fetch(conn):
        require_student_conversation(conn, conversation_id, student_id)
        return conn.execute(
            "SELECT m.id, m.conversation_id, m.course_id, m.question, "
            "CASE WHEN m.approved THEN m.answer ELSE %s END AS answer, "
            "m.needs_help, m.teacher_reply, m.approved, "
            "CASE WHEN m.approved THEN m.sources ELSE '[]'::jsonb END AS sources, "
            "c.title AS course_title, "
            "mod.name AS module_name, major.name AS major_name "
            "FROM messages m JOIN courses c ON c.id = m.course_id "
            "JOIN modules mod ON mod.id = c.module_id "
            "JOIN majors major ON major.id = mod.major_id "
            "WHERE m.conversation_id = %s AND m.user_id = %s "
            "ORDER BY m.created_at, m.id",
            (WAITING, conversation_id, student_id),
        ).fetchall()

    return run_with_retry(_fetch)


@app.post("/courses/{course_id}/help")
def request_teacher_help(
    course_id: int,
    data: TeacherHelpIn,
    user=Depends(current_user),
):
    require_student(user)
    question = data.question.strip()
    if not question:
        raise HTTPException(422, "Select a passage or enter a question for your teacher")
    student_id = int(user["sub"])
    with connect() as conn:
        require_student_course(conn, course_id, student_id)
        conversation_id = get_or_create_conversation(
            conn,
            student_id,
            course_id,
            question,
            data.conversation_id,
        )
        row = conn.execute(
            "INSERT INTO messages "
            "(course_id, user_id, conversation_id, question, answer, approved, needs_help) "
            "VALUES (%s, %s, %s, %s, %s, TRUE, TRUE) RETURNING id",
            (course_id, student_id, conversation_id, question, WAITING),
        ).fetchone()
        conn.execute(
            "UPDATE conversations SET updated_at = now() WHERE id = %s",
            (conversation_id,),
        )
        log_event(conn, "question", row["id"], user)
        log_event(conn, "help_request", row["id"], user)
    return {
        "id": row["id"],
        "answer": WAITING,
        "needs_help": True,
        "conversation_id": conversation_id,
    }


@app.post("/messages/{message_id}/help")
def ask_teacher(message_id: int, user=Depends(current_user)):
    require_student(user)
    with connect() as conn:
        message = conn.execute(
            "SELECT course_id FROM messages WHERE id = %s AND user_id = %s",
            (message_id, int(user["sub"])),
        ).fetchone()
        if not message:
            raise HTTPException(404, "Message not found")
        require_student_course(conn, message["course_id"], int(user["sub"]))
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

@app.get("/courses/{course_id}/messages")
def list_messages(course_id: int, user=Depends(teacher_only)):
    with connect() as conn:
        require_teacher_course(conn, course_id, int(user["sub"]))
        return conn.execute(
            "SELECT m.*, u.email FROM messages m LEFT JOIN users u ON u.id = m.user_id "
            "WHERE m.course_id = %s AND EXISTS ("
            "SELECT 1 FROM courses c JOIN sections s ON s.module_id = c.module_id "
            "JOIN section_teachers st ON st.section_id = s.id "
            "JOIN section_students ss ON ss.section_id = s.id "
            "WHERE c.id = m.course_id AND st.teacher_id = %s AND ss.student_id = m.user_id) "
            "ORDER BY m.needs_help DESC, m.created_at DESC",
            (course_id, int(user["sub"])),
        ).fetchall()


@app.post("/messages/{message_id}/reply")
def reply(message_id: int, data: ReplyIn, user=Depends(teacher_only)):
    with connect() as conn:
        require_teacher_message(conn, message_id, int(user["sub"]))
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
        require_teacher_message(conn, message_id, int(user["sub"]))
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


@app.get("/notifications")
def notifications(user=Depends(teacher_only)):
    with connect() as conn:
        return conn.execute(
            "SELECT m.course_id, COUNT(*) AS pending FROM messages m "
            "JOIN courses c ON c.id = m.course_id "
            "WHERE (m.needs_help OR NOT m.approved) AND EXISTS ("
            "SELECT 1 FROM sections s "
            "JOIN section_teachers st ON st.section_id = s.id "
            "JOIN section_students ss ON ss.section_id = s.id "
            "WHERE s.module_id = c.module_id AND st.teacher_id = %s "
            "AND ss.student_id = m.user_id) "
            "GROUP BY m.course_id",
            (int(user["sub"]),),
        ).fetchall()


@app.get("/courses/{course_id}/events")
def list_events(course_id: int, user=Depends(teacher_only)):
    with connect() as conn:
        require_teacher_course(conn, course_id, int(user["sub"]))
        return conn.execute(
            "SELECT e.kind, e.detail, e.message_id, u.email, e.created_at FROM events e "
            "JOIN messages m ON m.id = e.message_id "
            "JOIN users u ON u.id = e.actor_id "
            "WHERE m.course_id = %s AND EXISTS ("
            "SELECT 1 FROM courses c JOIN sections s ON s.module_id = c.module_id "
            "JOIN section_teachers st ON st.section_id = s.id "
            "JOIN section_students ss ON ss.section_id = s.id "
            "WHERE c.id = m.course_id AND st.teacher_id = %s AND ss.student_id = m.user_id) "
            "ORDER BY e.id",
            (course_id, int(user["sub"])),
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


@app.get("/students")
def list_students(user=Depends(teacher_only)):
    with connect() as conn:
        rows = conn.execute("""
            SELECT u.id, u.email,
                   array_agg(DISTINCT major.name ORDER BY major.name) AS majors,
                   array_agg(DISTINCT s.name ORDER BY s.name) AS sections,
                   COUNT(DISTINCT m.id) AS questions,
                   COUNT(DISTINCT m.id) FILTER (WHERE m.needs_help) AS open_help,
                   COUNT(DISTINCT e.id) AS help_requests,
                   MAX(m.created_at) AS last_activity
            FROM users u
            JOIN section_students ss ON ss.student_id = u.id
            JOIN sections s ON s.id = ss.section_id
            JOIN section_teachers st ON st.section_id = s.id
            JOIN majors major ON major.id = s.major_id
            LEFT JOIN messages m ON m.user_id = u.id AND EXISTS (
                SELECT 1 FROM courses c
                WHERE c.id = m.course_id AND c.module_id = s.module_id
            )
            LEFT JOIN events e ON e.message_id = m.id AND e.kind = 'help_request'
            WHERE u.role = 'student' AND st.teacher_id = %s
            GROUP BY u.id, u.email
            ORDER BY open_help DESC, last_activity DESC NULLS LAST
        """, (int(user["sub"]),)).fetchall()
    return [{**r, "status": status_of(r)} for r in rows]


@app.get("/students/{student_id}")
def student_detail(student_id: int, user=Depends(teacher_only)):
    with connect() as conn:
        student = conn.execute(
            "SELECT u.email, array_agg(DISTINCT major.name ORDER BY major.name) AS majors, "
            "array_agg(DISTINCT s.name ORDER BY s.name) AS sections, "
            "array_agg(DISTINCT mod.name ORDER BY mod.name) AS modules "
            "FROM users u JOIN section_students ss ON ss.student_id = u.id "
            "JOIN sections s ON s.id = ss.section_id "
            "JOIN section_teachers st ON st.section_id = s.id "
            "JOIN majors major ON major.id = s.major_id "
            "JOIN modules mod ON mod.id = s.module_id "
            "WHERE u.id = %s AND u.role = 'student' AND st.teacher_id = %s "
            "GROUP BY u.id, u.email",
            (student_id, int(user["sub"])),
        ).fetchone()
        if not student:
            raise HTTPException(404, "Student not found")
        messages = conn.execute(
            "SELECT m.id, c.title AS course, mod.name AS module, m.question, m.answer, "
            "m.ai_answer, m.teacher_reply FROM messages m "
            "JOIN courses c ON c.id = m.course_id "
            "JOIN modules mod ON mod.id = c.module_id "
            "WHERE m.user_id = %s AND EXISTS ("
            "SELECT 1 FROM sections s JOIN section_teachers st ON st.section_id = s.id "
            "JOIN section_students ss ON ss.section_id = s.id "
            "WHERE s.module_id = c.module_id AND st.teacher_id = %s "
            "AND ss.student_id = m.user_id) ORDER BY m.created_at DESC",
            (student_id, int(user["sub"])),
        ).fetchall()
        events = conn.execute(
            "SELECT e.kind, e.detail, e.message_id, e.created_at FROM events e "
            "JOIN messages m ON m.id = e.message_id "
            "JOIN courses c ON c.id = m.course_id "
            "WHERE m.user_id = %s AND EXISTS ("
            "SELECT 1 FROM sections s JOIN section_teachers st ON st.section_id = s.id "
            "JOIN section_students ss ON ss.section_id = s.id "
            "WHERE s.module_id = c.module_id AND st.teacher_id = %s "
            "AND ss.student_id = m.user_id) ORDER BY e.id",
            (student_id, int(user["sub"])),
        ).fetchall()
    for m in messages:
        m["events"] = [e for e in events if e["message_id"] == m["id"]]
    return {**student, "messages": messages}