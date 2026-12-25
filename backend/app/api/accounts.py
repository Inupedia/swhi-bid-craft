"""注册、登录、会话撤销、管理员授权和 DeepSeek 设置。"""
import secrets
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from dotenv import set_key
from fastapi import APIRouter, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, SecretStr

from app.core import accounts
from app.core.accounts import COOKIE, FIELDS, digest
from app.core.config import PROJECT_ROOT, settings
from app.core.database import connect, execute, query

router = APIRouter(prefix="/api/auth", tags=["账号"])
admin = APIRouter(prefix="/api/admin", tags=["系统管理"])
hasher = PasswordHasher()
dummy = hasher.hash(secrets.token_hex(32))
_attempts = defaultdict(deque)
_lock = Lock()


class Login(BaseModel):
    username: str = Field(min_length=2, max_length=40, pattern=r"^[\w.-]+$")
    password: SecretStr = Field(min_length=1, max_length=128)


class Credentials(Login):
    password: SecretStr = Field(min_length=8, max_length=128)


class PasswordChange(BaseModel):
    current: SecretStr = Field(min_length=1, max_length=128)
    replacement: SecretStr = Field(min_length=8, max_length=128)


def throttle(request):
    now = time.monotonic()
    with _lock:
        events = _attempts[request.client.host]
        while events and events[0] < now - 60:
            events.popleft()
        if len(events) >= 20:
            raise HTTPException(429, "操作过于频繁，请稍后重试")
        events.append(now)


def issue(conn, user, request, response):
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM bidcraft_auth.sessions WHERE expires_at <= now() OR digest=%s",
                 (digest(request.cookies.get(COOKIE, "")),))
    conn.execute("INSERT INTO bidcraft_auth.sessions VALUES (%s,%s,now()+interval '7 days')",
                 (digest(token), user["id"]))
    response.set_cookie(COOKIE, token, max_age=604800, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https")
    return user


@router.post("/register", status_code=201)
def register(body: Credentials, request: Request, response: Response):
    throttle(request)
    hashed = hasher.hash(body.password.get_secret_value())
    try:
        with connect() as conn, conn.transaction():
            user = accounts.register(conn, body.username.lower(), hashed)
            return issue(conn, user, request, response)
    except UniqueViolation:
        raise HTTPException(409, "用户名已被注册") from None


@router.post("/login")
def login(body: Login, request: Request, response: Response):
    throttle(request)
    with connect() as conn, conn.transaction():
        user = conn.execute(f"SELECT {FIELDS}, password_hash FROM bidcraft_auth.users "
                            "WHERE username=%s FOR SHARE", (body.username.lower(),)).fetchone()
        try:
            hasher.verify(user.pop("password_hash") if user else dummy, body.password.get_secret_value())
        except VerificationError:
            raise HTTPException(401, "用户名或密码错误") from None
        if not user or not user["enabled"]:
            raise HTTPException(403, "账号已停用")
        return issue(conn, user, request, response)


@router.post("/password")
def change_password(body: PasswordChange, request: Request, response: Response):
    """核对当前密码，更新密码并注销其他设备。"""
    throttle(request)
    uid = request.state.user["id"]
    with connect() as conn, conn.transaction():
        row = conn.execute("SELECT password_hash FROM bidcraft_auth.users WHERE id=%s FOR UPDATE",
                           (uid,)).fetchone()
        try:
            hasher.verify(row["password_hash"], body.current.get_secret_value())
        except VerificationError:
            raise HTTPException(400, "当前密码不正确") from None
        if body.current.get_secret_value() == body.replacement.get_secret_value():
            raise HTTPException(400, "新密码须与当前密码不同")
        conn.execute("UPDATE bidcraft_auth.users SET password_hash=%s WHERE id=%s",
                     (hasher.hash(body.replacement.get_secret_value()), uid))
        conn.execute("DELETE FROM bidcraft_auth.sessions WHERE user_id=%s", (uid,))
        return issue(conn, request.state.user, request, response)


@router.post("/logout")
def logout(request: Request, response: Response):
    execute("DELETE FROM bidcraft_auth.sessions WHERE digest=%s", (digest(request.cookies.get(COOKIE, "")),))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/me")
def me(request: Request):
    return request.state.user


@admin.get("/users")
def users():
    return query(f"SELECT {FIELDS} FROM bidcraft_auth.users ORDER BY id")


class Grants(BaseModel):
    role: Literal["admin", "editor", "viewer"]
    enabled: bool
    can_ai: bool
    can_export: bool


@admin.patch("/users/{user_id}")
def set_grants(user_id: int, body: Grants, request: Request):
    if request.state.user["id"] == user_id:
        raise HTTPException(409, "不能修改自己的管理员权限")
    with connect() as conn, conn.transaction():
        conn.execute("LOCK TABLE bidcraft_auth.users IN SHARE ROW EXCLUSIVE MODE")
        if not conn.execute("SELECT 1 FROM bidcraft_auth.users WHERE id=%s AND enabled AND role='admin'",
                            (request.state.user["id"],)).fetchone():
            raise HTTPException(403, "管理员权限已变更")
        user = conn.execute(
            f"UPDATE bidcraft_auth.users SET role=%s, enabled=%s, can_ai=%s, can_export=%s "
            f"WHERE id=%s RETURNING {FIELDS}",
            (body.role, body.enabled, body.role != "viewer" and body.can_ai, body.can_export, user_id),
        ).fetchone()
        if not user:
            raise HTTPException(404, "用户不存在")
        conn.execute("DELETE FROM bidcraft_auth.sessions WHERE user_id=%s", (user_id,))
        return user


class ModelConfig(BaseModel):
    model: Literal["deepseek-flash", "deepseek-v4-pro"]
    api_key: SecretStr | None = None


@admin.get("/model")
def model_config():
    return {"provider": "DeepSeek", "model": settings.text_model,
            "configured": bool(settings.llm_api_key)}


@admin.put("/model")
def configure(body: ModelConfig):
    key = body.api_key.get_secret_value().strip() if body.api_key else ""
    if key and (not key.startswith("sk-") or not key[3:].isalnum() or not 16 <= len(key) <= 128):
        raise HTTPException(422, "密钥格式不正确")
    with _lock:
        path = PROJECT_ROOT / ".env"
        if key:
            set_key(path, "LLM_API_KEY", key)
            settings.llm_api_key = key
        set_key(path, "TEXT_MODEL", body.model)
        settings.text_model = body.model
    return model_config()
