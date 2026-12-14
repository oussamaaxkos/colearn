import logging
import os
import re
import secrets
from typing import Literal

import bcrypt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import admin_only
from db import connect

logger = logging.getLogger(__name__)
router = APIRouter()


class AccountDetails(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    personal_email: str = Field(min_length=3, max_length=320)


class ProvisionAccountsIn(BaseModel):
    role: Literal["student", "teacher"]
    major_id: int | None = None
    accounts: list[AccountDetails] = Field(min_length=1, max_length=100)


class ChangeStudentMajorIn(BaseModel):
    major_id: int = Field(gt=0)


def _email(value: str) -> str:
    value = value.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise HTTPException(422, "Enter a valid email address")
    return value


def ensure_admin_account():
    email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("ADMIN_PASSWORD", "")
    if not email and not password:
        logger.warning("Admin bootstrap skipped; configure ADMIN_EMAIL and ADMIN_PASSWORD")
        return
    if not email or not password:
        raise RuntimeError("Set both ADMIN_EMAIL and ADMIN_PASSWORD")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise RuntimeError("ADMIN_EMAIL must be a valid email address")
    if len(password.encode()) > 72:
        raise RuntimeError("ADMIN_PASSWORD must not exceed 72 bytes")

    with connect() as conn:
        existing = conn.execute(
            "SELECT id, role FROM users WHERE lower(email) = %s",
            (email,),
        ).fetchone()
        if existing:
            if existing["role"] != "admin":
                raise RuntimeError(
                    "ADMIN_EMAIL belongs to a non-admin account; choose a separate admin email"
                )
            return
        password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
        conn.execute(
            "INSERT INTO users (email, password_hash, role) VALUES (%s, %s, 'admin')",
            (email, password_hash),
        )


@router.get("/admin/majors")
def list_admin_majors(_user=Depends(admin_only)):
    with connect() as conn:
        return conn.execute(
            "SELECT id, name FROM majors ORDER BY name, id"
        ).fetchall()


@router.get("/admin/students")
def list_admin_students(_user=Depends(admin_only)):
    with connect() as conn:
        return conn.execute(
            "SELECT u.id, u.email, membership.major_id, major.name AS major_name "
            "FROM users u "
            "LEFT JOIN major_students membership ON membership.student_id = u.id "
            "LEFT JOIN majors major ON major.id = membership.major_id "
            "WHERE u.role = 'student' ORDER BY lower(u.email), u.id"
        ).fetchall()


@router.put("/admin/students/{student_id}/major")
def change_student_major(
    student_id: int,
    data: ChangeStudentMajorIn,
    user=Depends(admin_only),
):
    with connect() as conn:
        student = conn.execute(
            "SELECT id, role FROM users WHERE id = %s FOR UPDATE",
            (student_id,),
        ).fetchone()
        if not student:
            raise HTTPException(404, "Student account not found")
        if student["role"] != "student":
            raise HTTPException(409, "Only student accounts can be assigned to a major")

        major = conn.execute(
            "SELECT id FROM majors WHERE id = %s",
            (data.major_id,),
        ).fetchone()
        if not major:
            raise HTTPException(404, "Major not found")

        membership = conn.execute(
            "SELECT major_id FROM major_students WHERE student_id = %s FOR UPDATE",
            (student_id,),
        ).fetchone()
        previous_major_id = membership["major_id"] if membership else None
        if previous_major_id == data.major_id:
            return {
                "student_id": student_id,
                "major_id": data.major_id,
                "previous_major_id": previous_major_id,
                "changed": False,
                "removed_section_enrollments": 0,
            }

        removed_sections = conn.execute(
            "DELETE FROM section_students WHERE student_id = %s AND major_id <> %s "
            "RETURNING section_id",
            (student_id, data.major_id),
        ).fetchall()
        if membership:
            conn.execute(
                "UPDATE major_students SET major_id = %s, assigned_by = %s, assigned_at = now() "
                "WHERE student_id = %s",
                (data.major_id, int(user["sub"]), student_id),
            )
        else:
            conn.execute(
                "INSERT INTO major_students (student_id, major_id, assigned_by) "
                "VALUES (%s, %s, %s)",
                (student_id, data.major_id, int(user["sub"])),
            )
    return {
        "student_id": student_id,
        "major_id": data.major_id,
        "previous_major_id": previous_major_id,
        "changed": True,
        "removed_section_enrollments": len(removed_sections),
    }


@router.post("/admin/accounts")
def provision_accounts(data: ProvisionAccountsIn, user=Depends(admin_only)):
    if data.role == "student" and data.major_id is None:
        raise HTTPException(422, "Choose a major for student accounts")
    if data.role == "teacher" and data.major_id is not None:
        raise HTTPException(422, "Teachers are assigned to sections, not student majors")

    accounts = []
    seen_emails = set()
    for account in data.accounts:
        email = _email(account.email)
        personal_email = _email(account.personal_email)
        if email == personal_email:
            raise HTTPException(422, "Use a separate personal email for verification")
        if email in seen_emails:
            raise HTTPException(422, "The account list contains a duplicate login email")
        seen_emails.add(email)
        accounts.append((email, personal_email))

    created = []
    with connect() as conn:
        if data.role == "student":
            major = conn.execute(
                "SELECT id FROM majors WHERE id = %s", (data.major_id,)
            ).fetchone()
            if not major:
                raise HTTPException(404, "Major not found")

        for email, personal_email in accounts:
            temporary_password = secrets.token_urlsafe(18)
            password_hash = bcrypt.hashpw(
                temporary_password.encode(), bcrypt.gensalt()
            ).decode()
            existing = conn.execute(
                "SELECT id, role FROM users WHERE lower(email) = %s FOR UPDATE",
                (email,),
            ).fetchone()

            if existing:
                if existing["role"] != data.role:
                    raise HTTPException(409, f"An account already exists for {email} with another role")
                if data.role == "student":
                    membership = conn.execute(
                        "SELECT major_id FROM major_students WHERE student_id = %s FOR UPDATE",
                        (existing["id"],),
                    ).fetchone()
                    if membership and membership["major_id"] != data.major_id:
                        raise HTTPException(409, f"{email} already belongs to another major")
                    conn.execute(
                        "INSERT INTO major_students (student_id, major_id, assigned_by) "
                        "VALUES (%s, %s, %s) ON CONFLICT (student_id) DO NOTHING",
                        (existing["id"], data.major_id, int(user["sub"])),
                    )
                account_id = existing["id"]
                conn.execute(
                    "UPDATE users SET password_hash = %s, personal_email = %s, "
                    "must_change_password = TRUE, email_verified = FALSE, "
                    "email_otp_challenge_hash = NULL, email_otp_hash = NULL, "
                    "email_otp_expires_at = NULL, email_otp_attempts = 0, "
                    "email_otp_last_sent_at = NULL WHERE id = %s",
                    (password_hash, personal_email, account_id),
                )
            else:
                account_id = conn.execute(
                    "INSERT INTO users (email, password_hash, role, personal_email, "
                    "must_change_password, email_verified) "
                    "VALUES (%s, %s, %s, %s, TRUE, FALSE) RETURNING id",
                    (email, password_hash, data.role, personal_email),
                ).fetchone()["id"]
                if data.role == "student":
                    conn.execute(
                        "INSERT INTO major_students (student_id, major_id, assigned_by) "
                        "VALUES (%s, %s, %s)",
                        (account_id, data.major_id, int(user["sub"])),
                    )
            created.append({"email": email, "temporary_password": temporary_password})
    return {"role": data.role, "accounts": created}
