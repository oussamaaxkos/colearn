from datetime import datetime, timezone

import bcrypt
import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

import auth


class FakeResult:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, user):
        self.user = user
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query, parameters=None):
        self.queries.append((query, parameters))
        if query.startswith("SELECT * FROM users"):
            return FakeResult(self.user)
        return FakeResult()


class FakeVerificationConnection:
    def __init__(self, user):
        self.user = user
        self.queries = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query, parameters=None):
        self.queries.append((query, parameters))
        if query.startswith("SELECT id, role, must_change_password, email_otp_hash"):
            return FakeResult(self.user)
        if query.startswith("UPDATE users SET email_verified = TRUE"):
            return FakeResult({
                "id": self.user["id"],
                "role": self.user["role"],
                "must_change_password": self.user["must_change_password"],
            })
        return FakeResult()


class FakePasswordConnection:
    def __init__(self, password_hash):
        self.user = {
            "id": 8,
            "role": "student",
            "password_hash": password_hash,
            "must_change_password": True,
        }

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query, parameters=None):
        if query.startswith("SELECT password_hash, must_change_password"):
            return FakeResult(self.user.copy())
        if query.startswith("UPDATE users SET password_hash"):
            self.user["password_hash"] = parameters[0]
            self.user["must_change_password"] = False
            return FakeResult({
                "id": self.user["id"],
                "role": self.user["role"],
                "must_change_password": False,
            })
        return FakeResult()


def test_public_registration_is_disabled():
    with pytest.raises(HTTPException) as error:
        auth.register_disabled(auth.Credentials(email="student@school.edu", password="somepass123"))

    assert error.value.status_code == 403


def test_first_login_sends_code_to_admin_entered_personal_email(monkeypatch):
    password = "temporary-password"
    user = {
        "id": 8,
        "email": "student@school.edu",
        "role": "student",
        "password_hash": bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
        "personal_email": "student.personal@gmail.com",
        "email_verified": False,
        "email_otp_last_sent_at": None,
    }
    connection = FakeConnection(user)
    sent = []
    monkeypatch.setattr(auth, "connect", lambda: connection)
    monkeypatch.setattr(auth, "_send_first_login_code", lambda recipient, code: sent.append((recipient, code)))
    monkeypatch.setenv("JWT_SECRET", "test-secret-for-unit-tests-only-32b")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_FROM", "noreply@example.com")

    result = auth.login(auth.Credentials(email="Student@School.edu", password=password))

    assert result["requires_otp"] is True
    assert result["delivery_address"] == "s***@gmail.com"
    assert sent[0][0] == "student.personal@gmail.com"
    assert len(sent[0][1]) == 6 and sent[0][1].isdigit()
    stored_hash = next(
        parameters[1]
        for query, parameters in connection.queries
        if query.startswith("UPDATE users SET email_otp_challenge_hash")
    )
    assert stored_hash != sent[0][1]


def test_temporary_token_cannot_access_normal_routes(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret-for-unit-tests-only-32b")
    token = jwt.encode(
        {
            "sub": "8",
            "role": "student",
            "must_change_password": True,
            "exp": datetime.now(timezone.utc).timestamp() + 300,
        },
        "test-secret-for-unit-tests-only-32b",
        algorithm="HS256",
    )

    with pytest.raises(HTTPException) as error:
        auth.current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))

    assert error.value.status_code == 403


def test_correct_first_login_code_verifies_email_and_returns_limited_token(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret-for-unit-tests-only-32b")
    challenge = "a" * 43
    code = "123456"
    user = {
        "id": 8,
        "role": "student",
        "must_change_password": True,
        "email_otp_hash": auth._otp_hash(challenge, code),
        "email_otp_attempts": 0,
    }
    connection = FakeVerificationConnection(user)
    monkeypatch.setattr(auth, "connect", lambda: connection)

    result = auth.verify_first_login(auth.FirstLoginCode(challenge=challenge, code=code))
    payload = jwt.decode(
        result["token"],
        "test-secret-for-unit-tests-only-32b",
        algorithms=["HS256"],
    )

    assert result["must_change_password"] is True
    assert payload["must_change_password"] is True
    assert any(query.startswith("UPDATE users SET email_verified = TRUE") for query, _ in connection.queries)


def test_temporary_password_token_cannot_be_reused_after_password_change(monkeypatch):
    secret = "test-secret-for-unit-tests-only-32b"
    temporary_password = "temporary-password"
    connection = FakePasswordConnection(
        bcrypt.hashpw(temporary_password.encode(), bcrypt.gensalt()).decode()
    )
    user = {
        "sub": "8",
        "role": "student",
        "must_change_password": True,
    }
    token = jwt.encode(
        {**user, "exp": datetime.now(timezone.utc).timestamp() + 300},
        secret,
        algorithm="HS256",
    )
    monkeypatch.setattr(auth, "connect", lambda: connection)
    monkeypatch.setenv("JWT_SECRET", secret)

    result = auth.change_temporary_password(
        auth.ChangePasswordIn(password="a-new-password-longer-than-12"),
        user,
    )
    payload = jwt.decode(result["token"], secret, algorithms=["HS256"])

    assert payload["must_change_password"] is False
    with pytest.raises(HTTPException) as error:
        auth.change_temporary_password(
            auth.ChangePasswordIn(password="another-new-password-1234"),
            jwt.decode(token, secret, algorithms=["HS256"]),
        )
    assert error.value.status_code == 403
