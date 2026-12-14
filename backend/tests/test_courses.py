import importlib

import db
import pytest
from fastapi import HTTPException


@pytest.fixture(scope="module")
def main_module():
    original_init_db = db.init_db
    db.init_db = lambda: None
    try:
        return importlib.import_module("main")
    finally:
        db.init_db = original_init_db


class FakeResult:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, has_messages=False, pdf_status="not_indexed", exists=True):
        self.has_messages = has_messages
        self.pdf_status = pdf_status
        self.exists = exists
        self.queries = []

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
        if query.startswith("SELECT pdf_status FROM courses"):
            return FakeResult({"pdf_status": self.pdf_status})
        if query.startswith("UPDATE courses SET title"):
            return FakeResult({
                "id": 7,
            })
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
