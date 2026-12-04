"""家庭共享空间路由（供「合家 · 家庭版」Android App 与管理员家庭成员管理使用）。"""
from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import check_rate_limit, client_ip, get_current_user, require_owner
from app.domains import family, profiles
from app.llm import llm_router

router = APIRouter(prefix="/api/family", tags=["family"])


class CreateInvitePayload(BaseModel):
    label: str = Field(default="家人", max_length=24)
    ttl_hours: int = Field(default=24, ge=1, le=168)


class JoinFamilyPayload(BaseModel):
    code: str = Field(min_length=4, max_length=20)
    username: str = Field(min_length=3, max_length=24)
    name: str = Field(default="", max_length=32)
    password: str = Field(min_length=6, max_length=128)


class FamilyLoginPayload(BaseModel):
    username: str = Field(default="", max_length=32)
    name: str = Field(default="", max_length=32)
    password: str = Field(min_length=6, max_length=128)


class FamilyTodoPayload(BaseModel):
    title: str = Field(min_length=1, max_length=140)
    due_at: str = Field(default="", max_length=40)
    note: str = Field(default="", max_length=600)
    priority: str = Field(default="normal")


class ToggleDonePayload(BaseModel):
    done: bool = True


class GroceryPayload(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    category: str = Field(default="日用", max_length=20)


class ToggleBoughtPayload(BaseModel):
    bought: bool = True


class FamilyHealthEventPayload(BaseModel):
    profile_id: int
    kind: str = Field(default="checkup")
    title: str = Field(min_length=1, max_length=120)
    event_date: str = Field(default="")
    details: str = Field(default="", max_length=1000)
    next_due_date: str = Field(default="")
    auto_remind_hours: int = Field(default=0, ge=0, le=72)


class FamilyChatPayload(BaseModel):
    message: str = Field(default="", max_length=3000)
    image_base64: str = Field(default="", max_length=6_000_000)
    image_mime: str = Field(default="image/jpeg", max_length=40)


# --- 公开接入：家庭邀请码加入 & 账号密码登录（返回 Bearer Token） ---
@router.post("/join")
async def join_family_route(payload: JoinFamilyPayload, request: Request) -> dict[str, Any]:
    check_rate_limit("family_join", client_ip(request), 15, 900)
    try:
        return await family.join_by_invite(
            code=payload.code,
            username=payload.username,
            name=payload.name,
            password=payload.password,
            user_agent=request.headers.get("user-agent", "HejiaFamilyAndroid"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/login")
async def family_login_route(payload: FamilyLoginPayload, request: Request) -> dict[str, Any]:
    check_rate_limit("family_login", client_ip(request), 20, 900)
    try:
        return await family.family_login(
            username=payload.username,
            name=payload.name,
            password=payload.password,
            user_agent=request.headers.get("user-agent", "HejiaFamilyAndroid"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


# --- 管理员专属：邀请码与成员管理 ---
@router.get("/members")
async def list_members_route(owner: dict[str, Any] = Depends(require_owner)) -> dict[str, Any]:
    return await family.list_members_and_invites(owner["id"])


@router.post("/invites")
async def create_invite_route(
    payload: CreateInvitePayload,
    owner: dict[str, Any] = Depends(require_owner),
) -> dict[str, Any]:
    inv = await family.create_invite_code(owner["id"], label=payload.label, ttl_hours=payload.ttl_hours)
    return {"invite": inv}


@router.delete("/members/{member_id}")
async def revoke_member_route(member_id: int, owner: dict[str, Any] = Depends(require_owner)) -> dict[str, Any]:
    try:
        ok = await family.revoke_member(owner["id"], member_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=404, detail="成员不存在")
    return {"ok": True}


# --- 家庭成员共享接口（owner 与 member 均可访问，仅限家庭共享范围） ---
@router.get("/home")
async def family_home_route(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return await family.get_family_home(user)


@router.post("/todos")
async def create_family_todo_route(
    payload: FamilyTodoPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    owner_id = await family.get_owner_id()
    try:
        item = await family.create_family_todo(
            owner_id=owner_id,
            title=payload.title,
            due_at=payload.due_at,
            note=payload.note,
            priority=payload.priority,
            added_by=user["name"],
        )
        return {"todo": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/todos/{todo_id}/toggle")
async def toggle_family_todo_route(
    todo_id: int,
    payload: ToggleDonePayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    owner_id = await family.get_owner_id()
    item = await family.toggle_family_todo(owner_id, todo_id, done=payload.done)
    if not item:
        raise HTTPException(status_code=404, detail="家庭待办不存在")
    return {"todo": item}


@router.delete("/todos/{todo_id}")
async def delete_family_todo_route(todo_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    owner_id = await family.get_owner_id()
    if not await family.delete_family_todo(owner_id, todo_id):
        raise HTTPException(status_code=404, detail="家庭待办不存在")
    return {"ok": True}


@router.post("/groceries")
async def add_grocery_route(
    payload: GroceryPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    owner_id = await family.get_owner_id()
    try:
        item = await family.add_grocery(owner_id, payload.name, added_by=user["name"], category=payload.category)
        return {"grocery": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/groceries/{grocery_id}/toggle")
async def toggle_grocery_route(
    grocery_id: int,
    payload: ToggleBoughtPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    owner_id = await family.get_owner_id()
    item = await family.toggle_grocery(owner_id, grocery_id, bought=payload.bought)
    if not item:
        raise HTTPException(status_code=404, detail="菜篮子条目不存在")
    return {"grocery": item}


@router.delete("/groceries/{grocery_id}")
async def delete_grocery_route(grocery_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    owner_id = await family.get_owner_id()
    if not await family.delete_grocery(owner_id, grocery_id):
        raise HTTPException(status_code=404, detail="菜篮子条目不存在")
    return {"ok": True}


@router.post("/health/events")
async def log_family_health_event_route(
    payload: FamilyHealthEventPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    owner_id = await family.get_owner_id()
    try:
        ev = await profiles.log_health_event(
            uid=owner_id,
            profile_id=payload.profile_id,
            kind=payload.kind,
            title=payload.title,
            event_date=payload.event_date,
            details=(payload.details + (f"（由{user['name']}记录）" if user["name"] not in payload.details else "")).strip(),
            next_due_date=payload.next_due_date,
        )
        if payload.auto_remind_hours > 0:
            due_dt = dt.datetime.now() + dt.timedelta(hours=payload.auto_remind_hours)
            await family.create_family_todo(
                owner_id=owner_id,
                title=f"复测/跟进：{payload.title[:40]}",
                due_at=due_dt.strftime("%Y-%m-%d %H:%M"),
                note=f"{payload.auto_remind_hours} 小时后复测提醒",
                priority="high",
                added_by=user["name"],
            )
        return {"event": ev}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/chat")
async def family_chat_route(
    payload: FamilyChatPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    check_rate_limit("family_chat", str(user["id"]), 40, 3600)
    try:
        return await family.run_family_chat_turn(
            user=user,
            message=payload.message,
            llm_router=llm_router,
            image_base64=payload.image_base64,
            image_mime=payload.image_mime,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
