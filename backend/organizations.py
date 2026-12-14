import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from psycopg.errors import UniqueViolation

from auth import current_user, teacher_only
from db import connect

router = APIRouter()


class NameIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class EmailIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class JoinSectionIn(BaseModel):
    code: str = Field(min_length=12, max_length=128)


class BulkEnrollmentIn(BaseModel):
    major_id: int


def clean_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise HTTPException(422, "Name cannot be empty")
    return name


def require_teacher_module(conn, module_id: int, teacher_id: int):
    module = conn.execute(
        "SELECT m.id, m.major_id, major.owner_teacher_id "
        "FROM modules m JOIN majors major ON major.id = m.major_id "
        "WHERE m.id = %s AND (major.owner_teacher_id = %s OR EXISTS ("
        "SELECT 1 FROM sections s JOIN section_teachers st ON st.section_id = s.id "
        "WHERE s.module_id = m.id AND st.teacher_id = %s))",
        (module_id, teacher_id, teacher_id),
    ).fetchone()
    if not module:
        raise HTTPException(404, "Module not found")
    return module


def require_teacher_section(conn, section_id: int, teacher_id: int):
    section = conn.execute(
        "SELECT s.id, s.module_id, s.major_id, major.owner_teacher_id "
        "FROM sections s JOIN majors major ON major.id = s.major_id "
        "WHERE s.id = %s AND (major.owner_teacher_id = %s OR EXISTS ("
        "SELECT 1 FROM section_teachers st "
        "WHERE st.section_id = s.id AND st.teacher_id = %s))",
        (section_id, teacher_id, teacher_id),
    ).fetchone()
    if not section:
        raise HTTPException(404, "Section not found")
    return section


def require_teacher_course(conn, course_id: int, teacher_id: int):
    course = conn.execute(
        "SELECT c.id, c.module_id FROM courses c "
        "JOIN modules m ON m.id = c.module_id "
        "JOIN majors major ON major.id = m.major_id "
        "WHERE c.id = %s AND (major.owner_teacher_id = %s OR EXISTS ("
        "SELECT 1 FROM sections s JOIN section_teachers st ON st.section_id = s.id "
        "WHERE s.module_id = c.module_id AND st.teacher_id = %s))",
        (course_id, teacher_id, teacher_id),
    ).fetchone()
    if not course:
        raise HTTPException(404, "Course not found")
    return course


def require_student_course(conn, course_id: int, student_id: int):
    course = conn.execute(
        "SELECT c.id, c.module_id FROM courses c "
        "WHERE c.id = %s AND EXISTS ("
        "SELECT 1 FROM sections s "
        "JOIN section_students ss ON ss.section_id = s.id "
        "WHERE s.module_id = c.module_id AND ss.student_id = %s)",
        (course_id, student_id),
    ).fetchone()
    if not course:
        raise HTTPException(404, "Course not found")
    return course


def require_teacher_message(conn, message_id: int, teacher_id: int):
    message = conn.execute(
        "SELECT m.id, m.course_id FROM messages m "
        "JOIN courses c ON c.id = m.course_id "
        "WHERE m.id = %s AND EXISTS ("
        "SELECT 1 FROM sections s "
        "JOIN section_teachers st ON st.section_id = s.id "
        "JOIN section_students ss ON ss.section_id = s.id "
        "WHERE s.module_id = c.module_id AND st.teacher_id = %s "
        "AND ss.student_id = m.user_id)",
        (message_id, teacher_id),
    ).fetchone()
    if not message:
        raise HTTPException(404, "Message not found")
    return message


def require_student(user):
    if user.get("role") != "student":
        raise HTTPException(403, "Students only")


@router.get("/majors")
def list_majors(user=Depends(teacher_only)):
    teacher_id = int(user["sub"])
    with connect() as conn:
        return conn.execute(
            "SELECT major.id, major.name, major.owner_teacher_id, "
            "(major.owner_teacher_id = %s) AS is_owner "
            "FROM majors major WHERE major.owner_teacher_id = %s OR EXISTS ("
            "SELECT 1 FROM modules m JOIN sections s ON s.module_id = m.id "
            "JOIN section_teachers st ON st.section_id = s.id "
            "WHERE m.major_id = major.id AND st.teacher_id = %s) "
            "ORDER BY major.name, major.id",
            (teacher_id, teacher_id, teacher_id),
        ).fetchall()


@router.post("/majors")
def create_major(data: NameIn, user=Depends(teacher_only)):
    with connect() as conn:
        try:
            return conn.execute(
                "INSERT INTO majors (name, owner_teacher_id) VALUES (%s, %s) "
                "RETURNING id, name, owner_teacher_id, TRUE AS is_owner",
                (clean_name(data.name), int(user["sub"])),
            ).fetchone()
        except UniqueViolation as error:
            raise HTTPException(409, "You already have a major with this name") from error


@router.get("/majors/{major_id}/modules")
def list_modules(major_id: int, user=Depends(teacher_only)):
    teacher_id = int(user["sub"])
    with connect() as conn:
        major = conn.execute(
            "SELECT id, owner_teacher_id FROM majors "
            "WHERE id = %s AND (owner_teacher_id = %s OR EXISTS ("
            "SELECT 1 FROM modules m JOIN sections s ON s.module_id = m.id "
            "JOIN section_teachers st ON st.section_id = s.id "
            "WHERE m.major_id = majors.id AND st.teacher_id = %s))",
            (major_id, teacher_id, teacher_id),
        ).fetchone()
        if not major:
            raise HTTPException(404, "Major not found")
        return conn.execute(
            "SELECT m.id, m.major_id, m.name, major.owner_teacher_id = %s AS is_owner "
            "FROM modules m JOIN majors major ON major.id = m.major_id "
            "WHERE m.major_id = %s AND (major.owner_teacher_id = %s OR EXISTS ("
            "SELECT 1 FROM sections s JOIN section_teachers st ON st.section_id = s.id "
            "WHERE s.module_id = m.id AND st.teacher_id = %s)) "
            "ORDER BY m.name, m.id",
            (teacher_id, major_id, teacher_id, teacher_id),
        ).fetchall()


@router.post("/majors/{major_id}/modules")
def create_module(major_id: int, data: NameIn, user=Depends(teacher_only)):
    with connect() as conn:
        owner = conn.execute(
            "SELECT id FROM majors WHERE id = %s AND owner_teacher_id = %s",
            (major_id, int(user["sub"])),
        ).fetchone()
        if not owner:
            raise HTTPException(404, "Major not found")
        try:
            return conn.execute(
                "INSERT INTO modules (major_id, name) VALUES (%s, %s) "
                "RETURNING id, major_id, name, TRUE AS is_owner",
                (major_id, clean_name(data.name)),
            ).fetchone()
        except UniqueViolation as error:
            raise HTTPException(409, "This major already has a module with this name") from error


@router.get("/modules/{module_id}/sections")
def list_sections(module_id: int, user=Depends(teacher_only)):
    teacher_id = int(user["sub"])
    with connect() as conn:
        module = require_teacher_module(conn, module_id, teacher_id)
        if module["owner_teacher_id"] == teacher_id:
            return conn.execute(
                "SELECT id, module_id, major_id, name, TRUE AS is_owner "
                "FROM sections WHERE module_id = %s ORDER BY name, id",
                (module_id,),
            ).fetchall()
        return conn.execute(
            "SELECT s.id, s.module_id, s.major_id, s.name, FALSE AS is_owner "
            "FROM sections s JOIN section_teachers st ON st.section_id = s.id "
            "WHERE s.module_id = %s AND st.teacher_id = %s ORDER BY s.name, s.id",
            (module_id, teacher_id),
        ).fetchall()


@router.post("/modules/{module_id}/sections")
def create_section(module_id: int, data: NameIn, user=Depends(teacher_only)):
    teacher_id = int(user["sub"])
    with connect() as conn:
        module = require_teacher_module(conn, module_id, teacher_id)
        if module["owner_teacher_id"] != teacher_id:
            raise HTTPException(403, "Only the major owner can create sections")
        try:
            section = conn.execute(
                "INSERT INTO sections (module_id, major_id, name) VALUES (%s, %s, %s) "
                "RETURNING id, module_id, major_id, name, TRUE AS is_owner",
                (module_id, module["major_id"], clean_name(data.name)),
            ).fetchone()
        except UniqueViolation as error:
            raise HTTPException(409, "This module already has a section with this name") from error
        conn.execute(
            "INSERT INTO section_teachers (section_id, teacher_id, assigned_by) "
            "VALUES (%s, %s, %s)",
            (section["id"], teacher_id, teacher_id),
        )
        return section


@router.get("/sections/{section_id}/roster")
def section_roster(section_id: int, user=Depends(teacher_only)):
    teacher_id = int(user["sub"])
    with connect() as conn:
        section = require_teacher_section(conn, section_id, teacher_id)
        teachers = conn.execute(
            "SELECT u.id, u.email FROM section_teachers st "
            "JOIN users u ON u.id = st.teacher_id "
            "WHERE st.section_id = %s ORDER BY u.email",
            (section_id,),
        ).fetchall()
        students = conn.execute(
            "SELECT u.id, u.email, ss.enrolled_at FROM section_students ss "
            "JOIN users u ON u.id = ss.student_id "
            "WHERE ss.section_id = %s ORDER BY u.email",
            (section_id,),
        ).fetchall()
    return {
        "section_id": section_id,
        "is_owner": section["owner_teacher_id"] == teacher_id,
        "teachers": teachers,
        "students": students,
    }


@router.post("/sections/{section_id}/teachers")
def assign_section_teacher(section_id: int, data: EmailIn, user=Depends(teacher_only)):
    teacher_id = int(user["sub"])
    email = data.email.strip().lower()
    with connect() as conn:
        section = require_teacher_section(conn, section_id, teacher_id)
        if section["owner_teacher_id"] != teacher_id:
            raise HTTPException(403, "Only the major owner can assign teachers")
        teacher = conn.execute(
            "SELECT id FROM users WHERE lower(email) = %s AND role = 'teacher'",
            (email,),
        ).fetchone()
        if not teacher:
            raise HTTPException(404, "Teacher account not found")
        conn.execute(
            "INSERT INTO section_teachers (section_id, teacher_id, assigned_by) "
            "VALUES (%s, %s, %s) ON CONFLICT (section_id, teacher_id) DO NOTHING",
            (section_id, teacher["id"], teacher_id),
        )
    return {"section_id": section_id, "teacher_id": teacher["id"]}


@router.post("/sections/{section_id}/students")
def assign_section_student(section_id: int, data: EmailIn, user=Depends(teacher_only)):
    teacher_id = int(user["sub"])
    email = data.email.strip().lower()
    with connect() as conn:
        section = require_teacher_section(conn, section_id, teacher_id)
        student = conn.execute(
            "SELECT id FROM users WHERE lower(email) = %s AND role = 'student'",
            (email,),
        ).fetchone()
        if not student:
            raise HTTPException(404, "Student account not found")
        conn.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (student["id"],))
        membership = conn.execute(
            "SELECT major_id FROM major_students WHERE student_id = %s FOR UPDATE",
            (student["id"],),
        ).fetchone()
        if membership and membership["major_id"] != section["major_id"]:
            raise HTTPException(409, "Student already belongs to another major")
        conn.execute(
            "INSERT INTO major_students (student_id, major_id, assigned_by) "
            "VALUES (%s, %s, %s) ON CONFLICT (student_id) DO NOTHING",
            (student["id"], section["major_id"], teacher_id),
        )
        conn.execute(
            "INSERT INTO section_students (student_id, major_id, section_id, enrolled_by) "
            "VALUES (%s, %s, %s, %s) ON CONFLICT (student_id, section_id) DO NOTHING",
            (student["id"], section["major_id"], section_id, teacher_id),
        )
    return {"section_id": section_id, "student_id": student["id"]}


@router.post("/sections/{section_id}/students/bulk")
def bulk_assign_section_students(
    section_id: int,
    data: BulkEnrollmentIn,
    user=Depends(teacher_only),
):
    teacher_id = int(user["sub"])
    with connect() as conn:
        section = require_teacher_section(conn, section_id, teacher_id)
        if data.major_id != section["major_id"]:
            raise HTTPException(409, "Choose the major that owns this section")
        rows = conn.execute(
            "INSERT INTO section_students (student_id, major_id, section_id, enrolled_by) "
            "SELECT membership.student_id, membership.major_id, %s, %s "
            "FROM major_students membership WHERE membership.major_id = %s "
            "ON CONFLICT (student_id, section_id) DO NOTHING RETURNING student_id",
            (section_id, teacher_id, data.major_id),
        ).fetchall()
    return {"section_id": section_id, "added": len(rows)}


@router.post("/sections/{section_id}/join-code")
def create_join_code(section_id: int, user=Depends(teacher_only)):
    teacher_id = int(user["sub"])
    code = secrets.token_urlsafe(24)
    expires_at = datetime.now(timezone.utc) + timedelta(days=7)
    code_hash = hashlib.sha256(code.encode()).hexdigest()
    with connect() as conn:
        require_teacher_section(conn, section_id, teacher_id)
        conn.execute(
            "UPDATE sections SET join_code_hash = %s, join_code_expires_at = %s "
            "WHERE id = %s",
            (code_hash, expires_at, section_id),
        )
    return {"code": code, "expires_at": expires_at}


@router.post("/section-enrollments/join")
def join_section(data: JoinSectionIn, user=Depends(current_user)):
    require_student(user)
    student_id = int(user["sub"])
    code_hash = hashlib.sha256(data.code.strip().encode()).hexdigest()
    with connect() as conn:
        section = conn.execute(
            "SELECT id, module_id, major_id FROM sections "
            "WHERE join_code_hash = %s AND join_code_expires_at > now() FOR UPDATE",
            (code_hash,),
        ).fetchone()
        if not section:
            raise HTTPException(404, "Join code is invalid or expired")
        conn.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (student_id,))
        membership = conn.execute(
            "SELECT major_id FROM major_students WHERE student_id = %s FOR UPDATE",
            (student_id,),
        ).fetchone()
        if membership and membership["major_id"] != section["major_id"]:
            raise HTTPException(409, "You already belong to another major")
        conn.execute(
            "INSERT INTO major_students (student_id, major_id, assigned_by) "
            "VALUES (%s, %s, NULL) ON CONFLICT (student_id) DO NOTHING",
            (student_id, section["major_id"]),
        )
        conn.execute(
            "INSERT INTO section_students (student_id, major_id, section_id) "
            "VALUES (%s, %s, %s) ON CONFLICT (student_id, section_id) DO NOTHING",
            (student_id, section["major_id"], section["id"]),
        )
        return conn.execute(
            "SELECT s.id, s.name AS section, m.name AS module, major.name AS major "
            "FROM sections s JOIN modules m ON m.id = s.module_id "
            "JOIN majors major ON major.id = s.major_id WHERE s.id = %s",
            (section["id"],),
        ).fetchone()
