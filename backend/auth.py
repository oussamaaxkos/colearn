import hashlib
import hmac
import logging
import os
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from db import connect

logger = logging.getLogger(__name__)
bearer = HTTPBearer()
router = APIRouter()


class Credentials(BaseModel):
    email: str
    password: str = Field(min_length=8)


class FirstLoginCode(BaseModel):
    challenge: str = Field(min_length=32, max_length=128)
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ChangePasswordIn(BaseModel):
    password: str = Field(min_length=12, max_length=72)


def _normalize_email(email: str) -> str:
    email = email.strip().lower()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise HTTPException(422, "Enter a valid email address")
    return email


def _issue_token(user) -> str:
    return jwt.encode(
        {
            "sub": str(user["id"]),
            "role": user["role"],
            "must_change_password": bool(user.get("must_change_password", False)),
            "exp": datetime.now(timezone.utc) + timedelta(hours=8),
        },
        os.environ["JWT_SECRET"],
        algorithm="HS256",
    )


def _smtp_settings():
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip()
    username = os.getenv("SMTP_USERNAME", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    if not host or not sender or bool(username) != bool(password):
        raise HTTPException(503, "Email delivery is not configured")
    try:
        port = int(os.getenv("SMTP_PORT", "587"))
    except ValueError as error:
        raise HTTPException(503, "SMTP_PORT must be a valid port number") from error
    use_tls = os.getenv("SMTP_USE_TLS", "true").strip().lower() == "true"
    return host, port, sender, username, password, use_tls


def _send_first_login_code(recipient: str, code: str):
    host, port, sender, username, password, use_tls = _smtp_settings()
    message = EmailMessage()
    message["Subject"] = "Your CoLearn verification code"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(
        f"Your CoLearn first-login code is {code}. It expires in 10 minutes."
    )
    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            if use_tls:
                server.starttls()
            if username:
                server.login(username, password)
            server.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        logger.error("Could not send first-login verification email")
        raise HTTPException(503, "Could not send the verification email; try again later") from error


def _otp_hash(challenge: str, code: str) -> str:
    secret = os.environ["JWT_SECRET"].encode()
    value = f"{challenge}:{code}".encode()
    return hmac.new(secret, value, hashlib.sha256).hexdigest()


def _mask_email(email: str) -> str:
    local, separator, domain = email.partition("@")
    visible = local[:1] if local else ""
    return f"{visible}***@{domain}" if separator else "***"


def _begin_first_login(user):
    recipient = user.get("personal_email")
    if not recipient:
        raise HTTPException(409, "Contact the administrator to add your personal email")
    _smtp_settings()
    last_sent = user.get("email_otp_last_sent_at")
    if last_sent:
        if last_sent.tzinfo is None:
            last_sent = last_sent.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - last_sent < timedelta(seconds=60):
            raise HTTPException(429, "Wait a minute before requesting another code")

    challenge = secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge_hash = hashlib.sha256(challenge.encode()).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    with connect() as conn:
        conn.execute(
            "UPDATE users SET email_otp_challenge_hash = %s, email_otp_hash = %s, "
            "email_otp_expires_at = %s, email_otp_attempts = 0, email_otp_last_sent_at = now() "
            "WHERE id = %s AND email_verified = FALSE",
            (challenge_hash, _otp_hash(challenge, code), expires_at, user["id"]),
        )
    try:
        _send_first_login_code(recipient, code)
    except HTTPException:
        with connect() as conn:
            conn.execute(
                "UPDATE users SET email_otp_challenge_hash = NULL, email_otp_hash = NULL, "
                "email_otp_expires_at = NULL WHERE id = %s AND email_otp_challenge_hash = %s",
                (user["id"], challenge_hash),
            )
        raise
    return {
        "requires_otp": True,
        "challenge": challenge,
        "delivery_address": _mask_email(recipient),
    }


@router.post("/register")
def register_disabled(_data: Credentials):
    raise HTTPException(403, "Accounts are created by the administrator")


@router.post("/login")
def login(data: Credentials):
    email = _normalize_email(data.email)
    with connect() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE lower(email) = %s",
            (email,),
        ).fetchone()
    if not user or not bcrypt.checkpw(data.password.encode()[:72], user["password_hash"].encode()):
        raise HTTPException(401, "Wrong email or password")
    if user["role"] in ("student", "teacher") and not user["email_verified"]:
        return _begin_first_login(user)
    return {
        "token": _issue_token(user),
        "role": user["role"],
        "must_change_password": bool(user.get("must_change_password", False)),
    }


@router.post("/verify-first-login")
def verify_first_login(data: FirstLoginCode):
    challenge_hash = hashlib.sha256(data.challenge.encode()).hexdigest()
    expected_hash = _otp_hash(data.challenge, data.code)
    failure = None
    verified_user = None
    with connect() as conn:
        user = conn.execute(
            "SELECT id, role, must_change_password, email_otp_hash, email_otp_attempts "
            "FROM users WHERE email_otp_challenge_hash = %s AND email_otp_expires_at > now() "
            "AND email_verified = FALSE FOR UPDATE",
            (challenge_hash,),
        ).fetchone()
        if not user:
            failure = "The code is invalid or expired"
        elif user["email_otp_attempts"] >= 5:
            conn.execute(
                "UPDATE users SET email_otp_challenge_hash = NULL, email_otp_hash = NULL, "
                "email_otp_expires_at = NULL WHERE id = %s",
                (user["id"],),
            )
            failure = "Too many attempts; log in again to request a new code"
        elif not hmac.compare_digest(user["email_otp_hash"], expected_hash):
            attempts = user["email_otp_attempts"] + 1
            conn.execute(
                "UPDATE users SET email_otp_attempts = %s, "
                "email_otp_challenge_hash = CASE WHEN %s >= 5 THEN NULL ELSE email_otp_challenge_hash END, "
                "email_otp_hash = CASE WHEN %s >= 5 THEN NULL ELSE email_otp_hash END, "
                "email_otp_expires_at = CASE WHEN %s >= 5 THEN NULL ELSE email_otp_expires_at END "
                "WHERE id = %s",
                (attempts, attempts, attempts, attempts, user["id"]),
            )
            failure = (
                "Too many attempts; log in again to request a new code"
                if attempts >= 5 else "The code is incorrect"
            )
        else:
            verified_user = conn.execute(
                "UPDATE users SET email_verified = TRUE, email_otp_challenge_hash = NULL, "
                "email_otp_hash = NULL, email_otp_expires_at = NULL, email_otp_attempts = 0 "
                "WHERE id = %s RETURNING id, role, must_change_password",
                (user["id"],),
            ).fetchone()
    if failure:
        raise HTTPException(400, failure)
    return {
        "token": _issue_token(verified_user),
        "role": verified_user["role"],
        "must_change_password": bool(verified_user["must_change_password"]),
    }


def _decode_token(token: HTTPAuthorizationCredentials):
    try:
        user = jwt.decode(
            token.credentials,
            os.environ["JWT_SECRET"],
            algorithms=["HS256"],
        )
    except jwt.InvalidTokenError as error:
        raise HTTPException(401, "Please log in again") from error
    if user.get("role") not in {"student", "teacher", "admin"}:
        raise HTTPException(401, "Please log in again")
    return user


def current_user(token: HTTPAuthorizationCredentials = Depends(bearer)):
    user = _decode_token(token)
    if user.get("must_change_password"):
        raise HTTPException(403, "Change your temporary password to continue")
    return user


def password_change_user(token: HTTPAuthorizationCredentials = Depends(bearer)):
    user = _decode_token(token)
    if not user.get("must_change_password"):
        raise HTTPException(403, "Password change is not required")
    return user


@router.post("/change-temporary-password")
def change_temporary_password(
    data: ChangePasswordIn,
    user=Depends(password_change_user),
):
    password_bytes = data.password.encode()
    if len(password_bytes) > 72:
        raise HTTPException(422, "Password must not exceed 72 encoded bytes")
    with connect() as conn:
        existing = conn.execute(
            "SELECT password_hash, must_change_password FROM users WHERE id = %s FOR UPDATE",
            (int(user["sub"]),),
        ).fetchone()
        if not existing:
            raise HTTPException(404, "Account not found")
        if not existing["must_change_password"]:
            raise HTTPException(403, "Password change is not required")
        if bcrypt.checkpw(password_bytes, existing["password_hash"].encode()):
            raise HTTPException(422, "Choose a password different from your temporary password")
        password_hash = bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode()
        updated = conn.execute(
            "UPDATE users SET password_hash = %s, must_change_password = FALSE "
            "WHERE id = %s RETURNING id, role, must_change_password",
            (password_hash, int(user["sub"])),
        ).fetchone()
    if not updated:
        raise HTTPException(404, "Account not found")
    return {
        "token": _issue_token(updated),
        "role": updated["role"],
        "must_change_password": False,
    }


def teacher_only(user=Depends(current_user)):
    if user["role"] != "teacher":
        raise HTTPException(403, "Teachers only")
    return user


def admin_only(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Administrators only")
    return user
