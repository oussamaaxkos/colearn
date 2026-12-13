import os
from datetime import datetime, timedelta, timezone
import bcrypt
import jwt
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from db import connect
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer()

router = APIRouter()


class Credentials(BaseModel):
    email: str
    password: str = Field(min_length=8)

@router.post("/register")
def register(data: Credentials):
    hashed = bcrypt.hashpw(data.password.encode()[:72], bcrypt.gensalt()).decode()
    with connect() as conn:
        user = conn.execute(
            "INSERT INTO users (email, password_hash) VALUES (%s, %s) "
            "ON CONFLICT (email) DO NOTHING RETURNING id, email, role",
            (data.email.lower(), hashed),
        ).fetchone()
    if not user:
        raise HTTPException(409, "Email already used")
    return user

@router.post("/login")
def login(data: Credentials):
    with connect() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE email = %s", (data.email.lower(),)
        ).fetchone()
    if not user or not bcrypt.checkpw(data.password.encode()[:72], user["password_hash"].encode()):
        raise HTTPException(401, "Wrong email or password")
    token = jwt.encode(
        {"sub": str(user["id"]), "role": user["role"],
         "exp": datetime.now(timezone.utc) + timedelta(hours=8)},
        os.environ["JWT_SECRET"], algorithm="HS256")
    return {"token": token, "role": user["role"]}

def current_user(token: HTTPAuthorizationCredentials = Depends(bearer)):
    try:
        return jwt.decode(token.credentials, os.environ["JWT_SECRET"], algorithms=["HS256"])
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Please log in again")

def teacher_only(user = Depends(current_user)):
    if user["role"] != "teacher":
        raise HTTPException(403, "Teachers only")
    return user