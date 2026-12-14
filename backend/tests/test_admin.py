import pytest
from fastapi import HTTPException

import admin


class FakeResult:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row

    def fetchall(self):
        if self.row is None:
            return []
        return self.row if isinstance(self.row, list) else [self.row]


class FakeConnection:
    def __init__(self, *, existing=None, membership=None):
        self.existing = existing
        self.membership = membership
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query, parameters=None):
        self.queries.append((query, parameters))
        if query.startswith("SELECT id FROM majors"):
            return FakeResult({"id": 4})
        if query.startswith("SELECT id, role FROM users"):
            return FakeResult(self.existing)
        if query.startswith("SELECT major_id FROM major_students"):
            return FakeResult(
                {"major_id": self.membership} if self.membership is not None else None
            )
        if query.startswith("INSERT INTO users"):
            return FakeResult({"id": 7})
        return FakeResult()


class FakeMajorChangeConnection:
    def __init__(self, *, student, membership=None, removed_sections=None, students=None):
        self.student = student
        self.membership = membership
        self.removed_sections = removed_sections or []
        self.students = students or []
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query, parameters=None):
        self.queries.append((query, parameters))
        if query.startswith("SELECT u.id, u.email"):
            return FakeResult(self.students)
        if query.startswith("SELECT id, role FROM users"):
            return FakeResult(self.student)
        if query.startswith("SELECT id FROM majors"):
            return FakeResult({"id": parameters[0]})
        if query.startswith("SELECT major_id FROM major_students"):
            return FakeResult(
                {"major_id": self.membership} if self.membership is not None else None
            )
        if query.startswith("DELETE FROM section_students"):
            return FakeResult(self.removed_sections)
        return FakeResult()


def test_admin_provisions_temporary_student_account_and_assigns_major(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(admin, "connect", lambda: connection)

    result = admin.provision_accounts(
        admin.ProvisionAccountsIn(
            role="student",
            major_id=4,
            accounts=[{
                "email": "Student@School.edu",
                "personal_email": "student@gmail.com",
            }],
        ),
        {"sub": "2"},
    )

    assert result["role"] == "student"
    assert result["accounts"][0]["email"] == "student@school.edu"
    assert len(result["accounts"][0]["temporary_password"]) >= 20
    assert any(query.startswith("INSERT INTO major_students") for query, _ in connection.queries)


def test_admin_does_not_transfer_an_existing_student_between_majors(monkeypatch):
    connection = FakeConnection(
        existing={"id": 7, "role": "student"},
        membership=99,
    )
    monkeypatch.setattr(admin, "connect", lambda: connection)

    with pytest.raises(HTTPException) as error:
        admin.provision_accounts(
            admin.ProvisionAccountsIn(
                role="student",
                major_id=4,
                accounts=[{
                    "email": "student@school.edu",
                    "personal_email": "student@gmail.com",
                }],
            ),
            {"sub": "2"},
        )

    assert error.value.status_code == 409
    assert not any(query.startswith("UPDATE users") for query, _ in connection.queries)


def test_admin_batch_rejects_duplicate_login_emails_before_database_access(monkeypatch):
    def fail_if_connected():
        pytest.fail("Database should not be queried for duplicate input")

    monkeypatch.setattr(admin, "connect", fail_if_connected)

    with pytest.raises(HTTPException) as error:
        admin.provision_accounts(
            admin.ProvisionAccountsIn(
                role="teacher",
                accounts=[
                    {"email": "teacher@school.edu", "personal_email": "one@gmail.com"},
                    {"email": "TEACHER@SCHOOL.EDU", "personal_email": "two@gmail.com"},
                ],
            ),
            {"sub": "2"},
        )

    assert error.value.status_code == 422


def test_admin_lists_existing_students_with_their_major(monkeypatch):
    rows = [{
        "id": 7,
        "email": "student@school.edu",
        "major_id": 4,
        "major_name": "DSE",
    }]
    connection = FakeMajorChangeConnection(
        student=None,
        students=rows,
    )
    monkeypatch.setattr(admin, "connect", lambda: connection)

    result = admin.list_admin_students({"sub": "2"})

    assert result == rows
    assert "WHERE u.role = 'student'" in connection.queries[0][0]


def test_admin_changes_major_and_removes_old_section_enrollments(monkeypatch):
    connection = FakeMajorChangeConnection(
        student={"id": 7, "role": "student"},
        membership=1,
        removed_sections=[{"section_id": 10}, {"section_id": 11}],
    )
    monkeypatch.setattr(admin, "connect", lambda: connection)

    result = admin.change_student_major(
        7,
        admin.ChangeStudentMajorIn(major_id=4),
        {"sub": "2"},
    )

    assert result == {
        "student_id": 7,
        "major_id": 4,
        "previous_major_id": 1,
        "changed": True,
        "removed_section_enrollments": 2,
    }
    queries = [query for query, _ in connection.queries]
    assert queries.index(next(q for q in queries if q.startswith("DELETE FROM section_students"))) < (
        queries.index(next(q for q in queries if q.startswith("UPDATE major_students")))
    )
    assert not any(query.startswith("DELETE FROM messages") for query in queries)


def test_admin_assigns_major_to_existing_unassigned_student(monkeypatch):
    connection = FakeMajorChangeConnection(
        student={"id": 7, "role": "student"},
    )
    monkeypatch.setattr(admin, "connect", lambda: connection)

    result = admin.change_student_major(
        7,
        admin.ChangeStudentMajorIn(major_id=4),
        {"sub": "2"},
    )

    assert result["changed"] is True
    assert any(query.startswith("INSERT INTO major_students") for query, _ in connection.queries)


def test_admin_cannot_assign_a_teacher_to_a_major(monkeypatch):
    connection = FakeMajorChangeConnection(
        student={"id": 7, "role": "teacher"},
    )
    monkeypatch.setattr(admin, "connect", lambda: connection)

    with pytest.raises(HTTPException) as error:
        admin.change_student_major(
            7,
            admin.ChangeStudentMajorIn(major_id=4),
            {"sub": "2"},
        )

    assert error.value.status_code == 409
    assert not any(query.startswith("DELETE FROM section_students") for query, _ in connection.queries)
