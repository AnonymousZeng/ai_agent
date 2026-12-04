"""认证、会话 Cookie、安全限流与密码哈希。"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from http.cookies import CookieError, SimpleCookie
from typing import Any

from fastapi import HTTPException, Request, Response

from app.config import is_https_enabled
from app.db import get_db

COOKIE_NAME = "hj_ai"
SESSION_TTL = 30 * 86400

_LIMITS: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_LAST_PRUNE = 0.0


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_password(password: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        240_000,
    ).hex()


def check_rate_limit(bucket: str, identity: str, max_count: int, window_sec: float) -> None:
    global _LAST_PRUNE
    now = time.monotonic()
    if now - _LAST_PRUNE > 300:
        stale = [k for k, q in _LIMITS.items() if not q or q[-1] < now - 3600]
        for k in stale:
            _LIMITS.pop(k, None)
        _LAST_PRUNE = now

    key = (bucket, identity)
    q = _LIMITS[key]
    cutoff = now - window_sec
    while q and q[0] < cutoff:
        q.popleft()
    if len(q) >= max_count:
        raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试")
    q.append(now)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def extract_session_token(request: Request) -> str:
    # 优先支持原生 Android App / 设备端的 Authorization: Bearer <token>
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        bearer = auth_hdr[7:].strip()
        if bearer:
            return bearer
    raw_cookie = request.headers.get("cookie", "")
    if not raw_cookie:
        return ""
    jar = SimpleCookie()
    try:
        jar.load(raw_cookie)
    except CookieError:
        return ""
    morsel = jar.get(COOKIE_NAME)
    return morsel.value if morsel else ""


def set_session_cookie(response: Response, token: str, max_age: int = SESSION_TTL) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=max_age,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_https_enabled(),
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_https_enabled(),
    )


async def create_session(uid: int, user_agent: str = "", ttl: int = SESSION_TTL) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    async with get_db() as db:
        await db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
        await db.execute(
            "INSERT INTO sessions(hash, uid, expires, user_agent, created_at) VALUES (?, ?, ?, ?, ?)",
            (sha256_hex(token), uid, now + ttl, user_agent[:200], int(now)),
        )
        await db.commit()
    return token


async def get_current_user(request: Request) -> dict[str, Any]:
    token = extract_session_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="请先登录")
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT u.id, u.name, u.username, u.role
            FROM users u
            JOIN sessions s ON s.uid = u.id
            WHERE s.hash = ? AND s.expires > ?
            """,
            (sha256_hex(token), time.time()),
        )
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    return dict(row)


async def require_owner(request: Request) -> dict[str, Any]:
    """严格隐私隔离依赖：仅允许家庭管理员（owner）访问个人投资、办公文件、学习与系统配置。"""
    user = await get_current_user(request)
    if user.get("role") != "owner":
        raise HTTPException(status_code=403, detail="该功能仅管理员本人可用")
    return user


def verify_password(password: str, salt_hex: str, expected_hex: str) -> bool:
    computed = hash_password(password, salt_hex)
    return hmac.compare_digest(computed, expected_hex)
