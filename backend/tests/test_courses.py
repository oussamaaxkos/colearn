import asyncio
import importlib
import json
from io import BytesIO

import db
import pytest
from fastapi import HTTPException, UploadFile


@pytest.fixture(scope="module")
def main_module():
    original_init_db = db.init_db
    db.init_db = lambda: None
    try:
        return importlib.import_module("main")
    finally:
        db.init_db = original_init_db


class FakeResult:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows or []

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, has_messages=False, pdf_status="not_indexed", exists=True):
        self.has_messages = has_messages
        self.pdf_status = pdf_status
        self.exists = exists
        self.queries = []
        self.recent_messages = []
        self.eligible_courses = []
        self.conversation_ids = {55}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query, parameters=None):
        self.queries.append((query, parameters))
        if query.startswith("SELECT id, module_id FROM courses"):
            return FakeResult({"id": 7, "module_id": 3})
        if query.startswith("SELECT c.id, c.module_id FROM courses"):
            return FakeResult({"id": 7, "module_id": 3})
        if query.startswith("SELECT m.id, m.major_id, major.owner_teacher_id"):
            return FakeResult({"id": 3, "major_id": 2, "owner_teacher_id": 1})
        if query.startswith("SELECT id FROM courses"):
            return FakeResult({"id": 7} if self.exists else None)
        if query.startswith("SELECT 1 FROM messages"):
            return FakeResult({"exists": 1} if self.has_messages else None)
        if query.startswith("SELECT question, CASE"):
            return FakeResult(rows=self.recent_messages)
        if query.startswith("SELECT id FROM conversations"):
            return FakeResult(
                {"id": parameters[0]} if parameters[0] in self.conversation_ids else None
            )
        if query.startswith("SELECT DISTINCT c.id, c.title, m.name AS module_name"):
            return FakeResult(rows=self.eligible_courses)
        if query.startswith("SELECT level FROM courses"):
            return FakeResult({"level": 3})
        if query.startswith("SELECT COUNT(*) AS total"):
            return FakeResult({"total": 0})
        if query.startswith("SELECT pdf_status FROM courses"):
            return FakeResult({"pdf_status": self.pdf_status})
        if query.startswith("UPDATE courses SET title"):
            return FakeResult({
                "id": 7,
            })
        if query.startswith("UPDATE courses SET pdf_status = 'indexed'"):
            return FakeResult({"id": 7})
        if query.startswith("INSERT INTO messages"):
            return FakeResult({"id": 88})
        if query.startswith("INSERT INTO conversations"):
            self.conversation_ids.add(177)
            return FakeResult({"id": 177})
        if query.startswith("SELECT c.id, c.title, c.level"):
            return FakeResult({
                "id": 7,
                "title": "Algebra",
                "level": 3,
                "pdf_status": self.pdf_status,
                "indexed_chunks": 0,
                "module_id": 3,
                "module_name": "Math",
                "major_id": 2,
                "major_name": "Science",
            })
        return FakeResult(None)


def mineru_input():
    return {
        "pdf_info": [
            {
                "preproc_blocks": [
                    {
                        "index": 0,
                        "type": "text",
                        "lines": [{"spans": [{"content": "MinerU block"}]}],
                    }
                ]
            }
        ]
    }


def test_delete_course_refuses_to_delete_student_history(main_module, monkeypatch):
    connection = FakeConnection(has_messages=True)
    deleted_indexes = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(main_module, "delete_course_index", deleted_indexes.append)

    with pytest.raises(HTTPException) as error:
        main_module.delete_course(7, {"sub": "1"})

    assert error.value.status_code == 409
    assert deleted_indexes == []


def test_delete_course_removes_graph_index_when_course_is_empty(main_module, monkeypatch):
    connection = FakeConnection()
    deleted_indexes = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(main_module, "delete_course_index", deleted_indexes.append)
    monkeypatch.setattr(main_module, "get_course_pdf_object_key", lambda course_id: None)

    assert main_module.delete_course(7, {"sub": "1"}) == {"id": 7}
    assert deleted_indexes == [7]


def test_delete_course_is_blocked_while_pdf_is_indexing(main_module, monkeypatch):
    connection = FakeConnection(pdf_status="indexing")
    deleted_indexes = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(main_module, "delete_course_index", deleted_indexes.append)

    with pytest.raises(HTTPException) as error:
        main_module.delete_course(7, {"sub": "1"})

    assert error.value.status_code == 409
    assert deleted_indexes == []


def test_update_course_trims_the_new_title(main_module, monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(main_module, "connect", lambda: connection)

    updated = main_module.update_course(
        7, main_module.CourseIn(title="  Algebra  ", module_id=3), {"sub": "1"}
    )

    assert updated["title"] == "Algebra"
    assert ("Algebra", 3, 7) in [parameters for _, parameters in connection.queries]


def test_update_course_rejects_a_blank_title(main_module, monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(main_module, "connect", lambda: connection)

    with pytest.raises(HTTPException) as error:
        main_module.update_course(
            7, main_module.CourseIn(title="  ", module_id=3), {"sub": "1"}
        )

    assert error.value.status_code == 422
    assert connection.queries == []


def test_course_with_messages_cannot_be_moved_to_another_module(main_module, monkeypatch):
    connection = FakeConnection(has_messages=True)
    monkeypatch.setattr(main_module, "connect", lambda: connection)

    with pytest.raises(HTTPException) as error:
        main_module.update_course(
            7, main_module.CourseIn(title="Algebra", module_id=4), {"sub": "1"}
        )

    assert error.value.status_code == 409
    assert not any(query.startswith("UPDATE courses") for query, _ in connection.queries)


def test_pdf_upload_publishes_new_object_then_removes_old_one(main_module, monkeypatch):
    connection = FakeConnection()
    published = []
    deleted = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module, "parse_pdf", lambda file, filename: (mineru_input(), {"image.png": b"image"})
    )
    monkeypatch.setattr(main_module, "get_course_pdf_object_key", lambda course_id: "old.pdf")
    monkeypatch.setattr(
        main_module,
        "store_course_pdf",
        lambda course_id, file, length: "new.pdf",
    )
    monkeypatch.setattr(
        main_module,
        "store_course_assets",
        lambda key, assets: published.append(("assets", key, assets)),
    )
    monkeypatch.setattr(
        main_module,
        "index_document_tree",
        lambda course_id, tree, key, filename: (
            published.append((course_id, tree, key, filename)) or 1
        ),
    )
    monkeypatch.setattr(main_module, "delete_course_pdf", deleted.append)

    result = main_module.upload_pdf(
        7,
        UploadFile(filename="course.pdf", file=BytesIO(b"%PDF-1.7")),
        {"sub": "1"},
    )

    assert result == {"chunks": 1, "pdf_status": "indexed"}
    assert published[0] == ("assets", "new.pdf", {"image.png": b"image"})
    assert published[1][0] == 7
    assert published[1][2:] == ("new.pdf", "course.pdf")
    assert published[1][1]["children"][0]["children"][0]["text"] == "MinerU block"
    assert deleted == ["old.pdf"]


def test_failed_pdf_replacement_keeps_old_object(main_module, monkeypatch):
    connection = FakeConnection()
    deleted = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module, "parse_pdf", lambda file, filename: (mineru_input(), {})
    )
    monkeypatch.setattr(main_module, "get_course_pdf_object_key", lambda course_id: "old.pdf")
    monkeypatch.setattr(main_module, "store_course_pdf", lambda *args: "new.pdf")
    monkeypatch.setattr(main_module, "store_course_assets", lambda *args: {})

    def fail_index(*args):
        raise RuntimeError("index failed")

    monkeypatch.setattr(main_module, "index_document_tree", fail_index)
    monkeypatch.setattr(main_module, "delete_course_pdf", deleted.append)

    with pytest.raises(RuntimeError, match="index failed"):
        main_module.upload_pdf(
            7,
            UploadFile(filename="course.pdf", file=BytesIO(b"%PDF-1.7")),
            {"sub": "1"},
        )

    assert deleted == ["new.pdf"]
    assert any("pdf_status = 'failed'" in query for query, _ in connection.queries)


def test_pdf_upload_reports_mineru_errors_and_marks_index_failed(main_module, monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(main_module, "connect", lambda: connection)

    def fail_parse(*args):
        raise main_module.MineruError("MinerU parsing timed out")

    monkeypatch.setattr(main_module, "parse_pdf", fail_parse)

    with pytest.raises(HTTPException) as error:
        main_module.upload_pdf(
            7,
            UploadFile(filename="course.pdf", file=BytesIO(b"%PDF-1.7")),
            {"sub": "1"},
        )

    assert error.value.status_code == 502
    assert "MinerU parsing timed out" in error.value.detail
    assert any("pdf_status = 'failed'" in query for query, _ in connection.queries)


def test_student_pdf_route_streams_pdf_after_course_authorization(main_module, monkeypatch):
    class FakePdfObject:
        closed = False
        released = False

        def stream(self, _size):
            yield b"%PDF-1.7 "
            yield b"course"

        def close(self):
            self.closed = True

        def release_conn(self):
            self.released = True

    connection = FakeConnection()
    pdf_object = FakePdfObject()
    access_checks = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module,
        "require_student_course",
        lambda conn, course_id, student_id: access_checks.append((course_id, student_id)),
    )
    monkeypatch.setattr(main_module, "get_course_pdf_object_key", lambda course_id: "courses/7/file.pdf")
    monkeypatch.setattr(main_module, "get_course_pdf", lambda key: pdf_object)

    response = main_module.get_pdf(7, {"sub": "9", "role": "student"})

    async def read_body():
        return b"".join([chunk async for chunk in response.body_iterator])

    assert response.media_type == "application/pdf"
    assert asyncio.run(read_body()) == b"%PDF-1.7 course"
    assert access_checks == [(7, 9)]
    assert pdf_object.closed and pdf_object.released


def test_student_pdf_route_denies_unenrolled_student_before_storage_access(main_module, monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(main_module, "connect", lambda: connection)

    def deny_student(*args):
        raise HTTPException(403, "Not enrolled")

    def fail_if_storage_accessed(*args):
        pytest.fail("PDF storage must not be accessed for an unauthorized student")

    monkeypatch.setattr(main_module, "require_student_course", deny_student)
    monkeypatch.setattr(main_module, "get_course_pdf_object_key", fail_if_storage_accessed)

    with pytest.raises(HTTPException) as error:
        main_module.get_pdf(7, {"sub": "9", "role": "student"})

    assert error.value.status_code == 403


def test_student_can_create_a_teacher_help_request_from_pdf_passage(main_module, monkeypatch):
    connection = FakeConnection()
    events = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(main_module, "log_event", lambda conn, kind, message_id, user: events.append(kind))

    result = main_module.request_teacher_help(
        7,
        main_module.TeacherHelpIn(question="Help with this passage"),
        {"sub": "9", "role": "student"},
    )

    inserted_message = next(
        parameters for query, parameters in connection.queries
        if query.startswith("INSERT INTO messages")
    )
    assert result == {
        "id": 88,
        "answer": main_module.WAITING,
        "needs_help": True,
        "conversation_id": 177,
    }
    assert inserted_message[3] == "Help with this passage"
    assert inserted_message[2] == 177
    assert result["conversation_id"] == 177
    assert events == ["question", "help_request"]


def test_short_student_follow_up_reuses_recent_course_context(main_module, monkeypatch):
    connection = FakeConnection()
    connection.recent_messages = [
        {"question": "Why does sep='_' add underscores?", "reply": "It separates print arguments."},
        {"question": "How does print use sep?", "reply": "sep controls the text between values."},
    ]
    retrieval_queries = []
    tutor_calls = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module,
        "search_chunks",
        lambda course_id, query: retrieval_queries.append((course_id, query)) or [{
            "text": "print extract",
            "source_text": "print extract",
            "page_number": 2,
            "images": ["images/print-example.png"],
            "image_captions": {"images/print-example.png": "Print example."},
        }],
    )
    monkeypatch.setattr(
        main_module,
        "give_hint",
        lambda question, chunks, history: tutor_calls.append((question, chunks, history)) or {
            "answer": "Clear explanation",
            "suggest_teacher": True,
            "suggestion_reason": "The student repeated a clarification request.",
        },
    )

    result = main_module.ask(
        7,
        main_module.QuestionIn(question="Could you clarify?", conversation_id=55),
        {"sub": "9", "role": "student"},
    )

    history_query, history_parameters = next(
        (query, parameters)
        for query, parameters in connection.queries
        if query.startswith("SELECT question, CASE")
    )
    assert "WHERE conversation_id = %s AND user_id = %s" in history_query
    assert history_parameters == (
        main_module.WAITING,
        55,
        9,
        main_module.CONVERSATION_HISTORY_LIMIT,
    )
    assert retrieval_queries[0][0] == 7
    assert "Could you clarify?" in retrieval_queries[0][1]
    assert "How does print use sep?" in retrieval_queries[0][1]
    assert tutor_calls == [
        (
            "Could you clarify?",
            ["[Page 2]\nprint extract"],
            [
                {"question": "How does print use sep?", "answer": "sep controls the text between values."},
                {"question": "Why does sep='_' add underscores?", "answer": "It separates print arguments."},
            ],
        )
    ]
    assert result == {
        "id": 88,
        "answer": "Clear explanation",
        "suggest_teacher": True,
        "suggestion_reason": "The student repeated a clarification request.",
        "conversation_id": 55,
        "sources": [{
            "page_number": 2,
            "text": "print extract",
            "images": ["images/print-example.png"],
            "image_captions": {"images/print-example.png": "Print example."},
        }],
    }
    inserted_message = next(
        parameters for query, parameters in connection.queries
        if query.startswith("INSERT INTO messages")
    )
    assert json.loads(inserted_message[6]) == result["sources"]


def test_conversation_history_is_scoped_to_thread_and_student(main_module):
    connection = FakeConnection()
    connection.recent_messages = [
        {"question": "second", "reply": "two"},
        {"question": "first", "reply": "one"},
    ]

    history = main_module.recent_conversation(connection, 55, 9)

    query, parameters = connection.queries[0]
    assert "WHERE conversation_id = %s AND user_id = %s" in query
    assert "course_id" not in query
    assert parameters == (
        main_module.WAITING,
        55,
        9,
        main_module.CONVERSATION_HISTORY_LIMIT,
    )
    assert history == [
        {"question": "first", "answer": "one"},
        {"question": "second", "answer": "two"},
    ]


def test_student_cannot_use_another_students_conversation(main_module, monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module,
        "search_chunks",
        lambda *args: pytest.fail("AI retrieval must not run for another student's thread"),
    )

    with pytest.raises(HTTPException) as error:
        main_module.ask(
            7,
            main_module.QuestionIn(question="Continue this", conversation_id=999),
            {"sub": "9", "role": "student"},
        )

    assert error.value.status_code == 404


def test_conversation_message_endpoint_filters_by_owner_and_thread(main_module, monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(main_module, "connect", lambda: connection)

    main_module.student_conversation_messages(55, {"sub": "9", "role": "student"})

    query, parameters = connection.queries[-1]
    assert "WHERE m.conversation_id = %s AND m.user_id = %s" in query
    assert parameters == (main_module.WAITING, 55, 9)


def test_section_search_uses_bm25_only_for_courses_in_joined_sections(main_module, monkeypatch):
    connection = FakeConnection()
    connection.eligible_courses = [
        {
            "id": 7,
            "title": "Python Basics",
            "module_name": "Programming",
            "major_name": "Computer Science",
        },
        {
            "id": 8,
            "title": "Databases",
            "module_name": "Data",
            "major_name": "Computer Science",
        },
    ]
    ranked_course_ids = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module,
        "rank_course_candidates",
        lambda course_ids, query, limit: (
            ranked_course_ids.append((course_ids, query, limit))
            or [
                {"course_id": 7, "bm25_score": 2.5, "evidence": "Python print sep"},
                {"course_id": 8, "bm25_score": 1.5, "evidence": "database"},
            ]
        ),
    )
    monkeypatch.setattr(
        main_module,
        "rerank_course_candidates",
        lambda query, candidates: [
            {**candidates[0], "llm_score": 96},
            {**candidates[1], "llm_score": 52},
        ],
    )
    monkeypatch.setattr(
        main_module,
        "search_chunks",
        lambda course_id, query: [{
            "text": "Python print separator extract",
            "source_text": "Python print separator extract",
            "page_number": None,
            "images": [],
        }],
    )
    monkeypatch.setattr(
        main_module,
        "give_hint",
        lambda question, chunks, history: {
            "answer": "The separator goes between printed values.",
            "suggest_teacher": False,
            "suggestion_reason": "",
        },
    )

    result = main_module.ask_across_sections(
        main_module.SectionSearchQuestionIn(question="How does print sep work?"),
        {"sub": "9", "role": "student"},
    )

    eligible_query, eligible_parameters = next(
        (query, parameters)
        for query, parameters in connection.queries
        if query.startswith("SELECT DISTINCT c.id, c.title, m.name AS module_name")
    )
    assert "JOIN section_students ss ON ss.section_id = s.id" in eligible_query
    assert "WHERE ss.student_id = %s AND c.pdf_status = 'indexed'" in eligible_query
    assert eligible_parameters == (9,)
    assert ranked_course_ids == [([7, 8], "How does print sep work?", 5)]
    assert result == {
        "id": 88,
        "answer": "The separator goes between printed values.",
        "suggest_teacher": False,
        "suggestion_reason": "",
        "conversation_id": 177,
        "course_id": 7,
        "course_title": "Python Basics",
        "module_name": "Programming",
        "major_name": "Computer Science",
        "sources": [],
    }


def test_unique_explicit_course_name_overrides_uncertain_llm_ranking(main_module, monkeypatch):
    connection = FakeConnection()
    connection.eligible_courses = [
        {
            "id": 7,
            "title": "PythonDSE",
            "module_name": "Software engineer",
            "major_name": "DSE",
        },
        {
            "id": 8,
            "title": "JavaDSE",
            "module_name": "Software engineer",
            "major_name": "DSE",
        },
        {
            "id": 9,
            "title": "C++DSE",
            "module_name": "Software engineer",
            "major_name": "DSE",
        },
    ]
    searched_courses = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module,
        "rank_course_candidates",
        lambda *args, **kwargs: [
            {"course_id": 7, "bm25_score": 2.0, "evidence": "Python variables"},
            {"course_id": 8, "bm25_score": 1.8, "evidence": "Java variables"},
            {"course_id": 9, "bm25_score": 1.7, "evidence": "C++ variables"},
        ],
    )
    monkeypatch.setattr(
        main_module,
        "rerank_course_candidates",
        lambda *args: pytest.fail("A unique explicit course-name match is decisive"),
    )
    monkeypatch.setattr(
        main_module,
        "search_chunks",
        lambda course_id, query: (
            searched_courses.append(course_id) or [{
                "text": "Python variable extract",
                "source_text": "Python variable extract",
                "page_number": None,
                "images": [],
            }]
        ),
    )
    monkeypatch.setattr(
        main_module,
        "give_hint",
        lambda question, chunks, history: {
            "answer": "A variable stores a value.",
            "suggest_teacher": False,
            "suggestion_reason": "",
        },
    )

    result = main_module.ask_across_sections(
        main_module.SectionSearchQuestionIn(
            question="In python how to declare a variable?"
        ),
        {"sub": "9", "role": "student"},
    )

    assert searched_courses == [7]
    assert result["course_id"] == 7
    assert result["course_title"] == "PythonDSE"


def test_section_search_asks_student_when_llm_ranking_is_not_confident(main_module, monkeypatch):
    connection = FakeConnection()
    connection.eligible_courses = [
        {
            "id": 7,
            "title": "Python Basics",
            "module_name": "Programming",
            "major_name": "Computer Science",
        },
        {
            "id": 8,
            "title": "Databases",
            "module_name": "Data",
            "major_name": "Computer Science",
        },
    ]
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module,
        "rank_course_candidates",
        lambda *args, **kwargs: [
            {"course_id": 8, "bm25_score": 2.5, "evidence": "database"},
            {"course_id": 7, "bm25_score": 2.0, "evidence": "Python"},
        ],
    )
    monkeypatch.setattr(
        main_module,
        "rerank_course_candidates",
        lambda query, candidates: [
            {**candidates[1], "llm_score": 78},
            {**candidates[0], "llm_score": 72},
        ],
    )
    monkeypatch.setattr(
        main_module,
        "search_chunks",
        lambda *args: pytest.fail("No answer should be generated before selection"),
    )

    result = main_module.ask_across_sections(
        main_module.SectionSearchQuestionIn(question="Explain this topic"),
        {"sub": "9", "role": "student"},
    )

    assert result == {
        "selection_required": True,
        "conversation_id": None,
        "candidates": [
            {
                "course_id": 7,
                "course_title": "Python Basics",
                "module_name": "Programming",
                "major_name": "Computer Science",
            },
            {
                "course_id": 8,
                "course_title": "Databases",
                "module_name": "Data",
                "major_name": "Computer Science",
            },
        ],
    }


def test_student_selected_pdf_must_be_in_joined_sections(main_module, monkeypatch):
    connection = FakeConnection()
    connection.eligible_courses = [
        {
            "id": 7,
            "title": "Python Basics",
            "module_name": "Programming",
            "major_name": "Computer Science",
        },
    ]
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module,
        "rank_course_candidates",
        lambda *args, **kwargs: pytest.fail("A user-selected PDF skips reranking"),
    )

    with pytest.raises(HTTPException) as error:
        main_module.ask_across_sections(
            main_module.SectionSearchQuestionIn(
                question="Explain databases",
                selected_course_id=999,
            ),
            {"sub": "9", "role": "student"},
        )

    assert error.value.status_code == 404


def test_student_selected_pdf_is_used_without_reranking(main_module, monkeypatch):
    connection = FakeConnection()
    connection.eligible_courses = [
        {
            "id": 7,
            "title": "Python Basics",
            "module_name": "Programming",
            "major_name": "Computer Science",
        },
        {
            "id": 8,
            "title": "Databases",
            "module_name": "Data",
            "major_name": "Computer Science",
        },
    ]
    searched_courses = []
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module,
        "rank_course_candidates",
        lambda *args, **kwargs: pytest.fail("A user-selected PDF skips reranking"),
    )
    monkeypatch.setattr(
        main_module,
        "search_chunks",
        lambda course_id, query: (
            searched_courses.append(course_id) or [{
                "text": "Database extract",
                "source_text": "Database extract",
                "page_number": None,
                "images": [],
            }]
        ),
    )
    monkeypatch.setattr(
        main_module,
        "give_hint",
        lambda question, chunks, history: {
            "answer": "A database stores information.",
            "suggest_teacher": False,
            "suggestion_reason": "",
        },
    )

    result = main_module.ask_across_sections(
        main_module.SectionSearchQuestionIn(
            question="Explain this",
            selected_course_id=8,
        ),
        {"sub": "9", "role": "student"},
    )

    assert searched_courses == [8]
    assert result["course_id"] == 8
    assert result["course_title"] == "Databases"


def test_section_search_offers_courses_when_bm25_finds_no_match(main_module, monkeypatch):
    connection = FakeConnection()
    connection.eligible_courses = [
        {
            "id": 7,
            "title": "Python Basics",
            "module_name": "Programming",
            "major_name": "Computer Science",
        },
    ]
    monkeypatch.setattr(main_module, "connect", lambda: connection)
    monkeypatch.setattr(
        main_module,
        "rank_course_candidates",
        lambda *args, **kwargs: [],
    )
    monkeypatch.setattr(
        main_module,
        "search_chunks",
        lambda *args: pytest.fail("No answer should be generated before selection"),
    )

    result = main_module.ask_across_sections(
        main_module.SectionSearchQuestionIn(question="Quantum astrophysics"),
        {"sub": "9", "role": "student"},
    )

    assert result == {
        "selection_required": True,
        "conversation_id": None,
        "candidates": [
            {
                "course_id": 7,
                "course_title": "Python Basics",
                "module_name": "Programming",
                "major_name": "Computer Science",
            },
        ],
    }


def test_section_search_rejects_when_no_indexed_joined_pdfs_exist(main_module, monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(main_module, "connect", lambda: connection)

    with pytest.raises(HTTPException) as error:
        main_module.ask_across_sections(
            main_module.SectionSearchQuestionIn(question="Quantum astrophysics"),
            {"sub": "9", "role": "student"},
        )

    assert error.value.status_code == 404
    assert "no indexed PDFs" in error.value.detail
