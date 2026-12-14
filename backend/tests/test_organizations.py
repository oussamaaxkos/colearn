import pytest
from fastapi import HTTPException

import organizations


class FakeResult:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows or []

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, *, student_major=9, section_exists=True, bulk_count=0):
        self.student_major = student_major
        self.section_exists = section_exists
        self.bulk_count = bulk_count
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query, parameters=None):
        self.queries.append((query, parameters))
        if query.startswith("SELECT s.id, s.module_id, s.major_id, major.owner_teacher_id"):
            return FakeResult(
                {"id": 20, "module_id": 3, "major_id": 9, "owner_teacher_id": 1}
            )
        if query.startswith("INSERT INTO section_students"):
            return FakeResult(
                rows=[{"student_id": student_id} for student_id in range(self.bulk_count)]
            )
        if query.startswith("SELECT id FROM users WHERE lower(email)"):
            return FakeResult({"id": 5})
        if query.startswith("SELECT major_id FROM major_students"):
            return FakeResult(
                {"major_id": self.student_major} if self.student_major is not None else None
            )
        if query.startswith("SELECT id, module_id, major_id FROM sections"):
            return FakeResult(
                {"id": 20, "module_id": 3, "major_id": 9} if self.section_exists else None
            )
        if query.startswith("SELECT c.id, c.module_id FROM courses"):
            return FakeResult(None)
        if query.startswith("SELECT m.id, m.course_id FROM messages"):
            return FakeResult(None)
        if query.startswith("SELECT s.id, s.name AS section"):
            return FakeResult({"id": 20, "section": "A", "module": "Math", "major": "Science"})
        return FakeResult()


def test_student_cannot_be_assigned_to_a_second_major(monkeypatch):
    connection = FakeConnection(student_major=8)
    monkeypatch.setattr(organizations, "connect", lambda: connection)

    with pytest.raises(HTTPException) as error:
        organizations.assign_section_student(
            20, organizations.EmailIn(email="student@example.com"), {"sub": "1"}
        )

    assert error.value.status_code == 409
    assert not any(query.startswith("INSERT INTO section_students") for query, _ in connection.queries)


def test_student_can_join_another_section_in_the_same_major(monkeypatch):
    connection = FakeConnection(student_major=9)
    monkeypatch.setattr(organizations, "connect", lambda: connection)

    result = organizations.assign_section_student(
        20, organizations.EmailIn(email="student@example.com"), {"sub": "1"}
    )

    assert result == {"section_id": 20, "student_id": 5}
    assert any(query.startswith("INSERT INTO section_students") for query, _ in connection.queries)


def test_teacher_can_bulk_enroll_the_selected_majors_students(monkeypatch):
    connection = FakeConnection(bulk_count=3)
    monkeypatch.setattr(organizations, "connect", lambda: connection)

    result = organizations.bulk_assign_section_students(
        20, organizations.BulkEnrollmentIn(major_id=9), {"sub": "1"}
    )

    assert result == {"section_id": 20, "added": 3}


def test_teacher_cannot_bulk_enroll_a_different_major(monkeypatch):
    connection = FakeConnection(bulk_count=3)
    monkeypatch.setattr(organizations, "connect", lambda: connection)

    with pytest.raises(HTTPException) as error:
        organizations.bulk_assign_section_students(
            20, organizations.BulkEnrollmentIn(major_id=10), {"sub": "1"}
        )

    assert error.value.status_code == 409
    assert not any(query.startswith("INSERT INTO section_students") for query, _ in connection.queries)


def test_invalid_or_expired_join_code_is_rejected(monkeypatch):
    connection = FakeConnection(section_exists=False)
    monkeypatch.setattr(organizations, "connect", lambda: connection)

    with pytest.raises(HTTPException) as error:
        organizations.join_section(
            organizations.JoinSectionIn(code="not-a-valid-class-code"),
            {"sub": "5", "role": "student"},
        )

    assert error.value.status_code == 404
    assert not any(query.startswith("INSERT INTO section_students") for query, _ in connection.queries)


def test_join_code_cannot_move_a_student_to_another_major(monkeypatch):
    connection = FakeConnection(student_major=8)
    monkeypatch.setattr(organizations, "connect", lambda: connection)

    with pytest.raises(HTTPException) as error:
        organizations.join_section(
            organizations.JoinSectionIn(code="valid-class-code-123"),
            {"sub": "5", "role": "student"},
        )

    assert error.value.status_code == 409
    assert not any(query.startswith("INSERT INTO section_students") for query, _ in connection.queries)


def test_teacher_cannot_access_unassigned_course_or_message():
    connection = FakeConnection()

    with pytest.raises(HTTPException) as course_error:
        organizations.require_teacher_course(connection, 100, 1)
    with pytest.raises(HTTPException) as message_error:
        organizations.require_teacher_message(connection, 200, 1)

    assert course_error.value.status_code == 404
    assert message_error.value.status_code == 404
