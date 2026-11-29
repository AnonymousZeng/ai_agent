"""认证与账号安全路由。"""
from __future__ import annotations

import secrets
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.auth import (
    check_rate_limit,
    clear_session_cookie,
    client_ip,
    create_session,
    extract_session_token,
    get_current_user,
    hash_password,
    set_session_cookie,
    sha256_hex,
    verify_password,
)
from app.db import get_db
from app.llm import llm_router

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SetupPayload(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=8, max_length=150)


class LoginPayload(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=8, max_length=150)


class PasswordChangePayload(BaseModel):
    old_password: str = Field(min_length=8, max_length=150)
    new_password: str = Field(min_length=8, max_length=150)


@router.get("/status")
async def auth_status(request: Request) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute("SELECT COUNT(*) FROM users")
        user_count = (await cur.fetchone())[0]
    user = None
    try:
        user = await get_current_user(request)
    except HTTPException:
        pass
    has_model = await llm_router.has_chat_model() if user else False
    return {"initialized": user_count > 0, "user": user, "has_model": has_model}


@router.post("/setup")
async def setup_owner(payload: SetupPayload, request: Request, response: Response) -> dict[str, Any]:
    check_rate_limit("auth", client_ip(request), 20, 300)
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="称呼不能为空")
    salt = secrets.token_hex(16)
    pw_hash = hash_password(payload.password, salt)
    now = int(time.time())
    async with get_db() as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute("SELECT COUNT(*) FROM users")
        if (await cur.fetchone())[0] > 0:
            await db.rollback()
            raise HTTPException(status_code=409, detail="助手已完成初始化，请直接登录")
        cur2 = await db.execute(
            "INSERT INTO users(name, salt, passwd, role, created_at) VALUES (?, ?, ?, 'owner', ?)",
            (clean_name, salt, pw_hash, now),
        )
        uid = cur2.lastrowid
        await db.commit()
    token = await create_session(uid, request.headers.get("user-agent", ""))
    set_session_cookie(response, token)
    return {"user": {"id": uid, "name": clean_name, "role": "owner"}}


@router.post("/login")
async def login(payload: LoginPayload, request: Request, response: Response) -> dict[str, Any]:
    check_rate_limit("auth", client_ip(request), 30, 300)
    clean_name = payload.name.strip()
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM users WHERE name = ?", (clean_name,))
        row = await cur.fetchone()
    # 无论用户是否存在都执行一次哈希以降低时序枚举风险
    salt = row["salt"] if row else "00" * 16
    expected = row["passwd"] if row else "00" * 32
    ok = verify_password(payload.password, salt, expected)
    if not row or not ok:
        raise HTTPException(status_code=403, detail="称呼或密码有误")
    token = await create_session(row["id"], request.headers.get("user-agent", ""))
    set_session_cookie(response, token)
    return {"user": {"id": row["id"], "name": row["name"], "role": row["role"]}}


@router.post("/logout")
async def logout(request: Request, response: Response) -> dict[str, Any]:
    token = extract_session_token(request)
    if token:
        async with get_db() as db:
            await db.execute("DELETE FROM sessions WHERE hash = ?", (sha256_hex(token),))
            await db.commit()
    clear_session_cookie(response)
    return {"ok": True}


@router.post("/logout-all")
async def logout_all_other_devices(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    token = extract_session_token(request)
    current_hash = sha256_hex(token) if token else ""
    async with get_db() as db:
        await db.execute("DELETE FROM sessions WHERE uid = ? AND hash != ?", (user["id"], current_hash))
        await db.commit()
    return {"ok": True}


@router.post("/password")
async def change_password(
    payload: PasswordChangePayload,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute("SELECT salt, passwd FROM users WHERE id = ?", (user["id"],))
        row = await cur.fetchone()
        if not row or not verify_password(payload.old_password, row["salt"], row["passwd"]):
            raise HTTPException(status_code=403, detail="原密码不正确")
        new_salt = secrets.token_hex(16)
        new_hash = hash_password(payload.new_password, new_salt)
        current_hash = sha256_hex(extract_session_token(request))
        await db.execute(
            "UPDATE users SET salt = ?, passwd = ? WHERE id = ?",
            (new_salt, new_hash, user["id"]),
        )
        await db.execute("DELETE FROM sessions WHERE uid = ? AND hash != ?", (user["id"], current_hash))
        await db.commit()
    return {"ok": True}
