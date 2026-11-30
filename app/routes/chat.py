"""流式对话会话、工具确认与撤销路由。"""
from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app import ingest
from app.agent import run_agent_turn
from app.auth import check_rate_limit, get_current_user
from app.db import get_db
from app.llm import llm_router
from app.tools import cancel_action, confirm_action, undo_action

router = APIRouter(prefix="/api/chat", tags=["chat"])


class CreateSessionPayload(BaseModel):
    title: str = Field(default="新对话", max_length=60)


class SendMessagePayload(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    tier: str = Field(default="strong")


@router.get("/sessions")
async def list_sessions(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, title, summary, created_at, updated_at FROM chat_sessions WHERE uid = ? ORDER BY updated_at DESC, id DESC LIMIT 50",
            (user["id"],),
        )
        sessions = [dict(r) for r in await cur.fetchall()]
    return {"sessions": sessions}


@router.post("/sessions")
async def create_session_route(
    payload: CreateSessionPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    now = int(time.time())
    title = payload.title.strip()[:60] or "新对话"
    async with get_db() as db:
        cur = await db.execute(
            "INSERT INTO chat_sessions(uid, title, summary, created_at, updated_at) VALUES (?, ?, '', ?, ?)",
            (user["id"], title, now, now),
        )
        sid = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT id, title, summary, created_at, updated_at FROM chat_sessions WHERE id = ?", (sid,))
        row = dict(await cur2.fetchone())
    return {"session": row}


@router.delete("/sessions/{session_id}")
async def delete_session_route(
    session_id: int,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute(
            "DELETE FROM chat_sessions WHERE id = ? AND uid = ?",
            (session_id, user["id"]),
        )
        await db.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="会话不存在")
    return {"ok": True}


@router.get("/sessions/{session_id}/messages")
async def get_session_messages(
    session_id: int,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, title, summary, created_at, updated_at FROM chat_sessions WHERE id = ? AND uid = ?",
            (session_id, user["id"]),
        )
        session = await cur.fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="会话不存在")
        cur2 = await db.execute(
            """
            SELECT id, role, content, tool_trace, citations, actions, files, created_at
            FROM chat_messages WHERE session_id = ? AND uid = ? ORDER BY id ASC LIMIT 200
            """,
            (session_id, user["id"]),
        )
        raw_messages = await cur2.fetchall()
        cur3 = await db.execute(
            "SELECT id, status, summary FROM pending_actions WHERE uid = ? AND session_id = ?",
            (user["id"], session_id),
        )
        action_status = {r["id"]: dict(r) for r in await cur3.fetchall()}

    messages = []
    for m in raw_messages:
        item = dict(m)
        item["tool_trace"] = json.loads(item["tool_trace"] or "[]")
        item["citations"] = json.loads(item["citations"] or "[]")
        acts = json.loads(item["actions"] or "[]")
        for a in acts:
            if a.get("id") in action_status:
                a["status"] = action_status[a["id"]]["status"]
                a["summary"] = action_status[a["id"]]["summary"]
        item["actions"] = acts
        item["files"] = json.loads(item.get("files") or "[]")
        messages.append(item)
    return {"session": dict(session), "messages": messages}


@router.post("/upload")
async def upload_chat_attachment(
    file: UploadFile = File(...),
    hint: str = Form(default=""),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """上传 PDF / Word / Excel / PPT / 文本或图片，自动解析文本/识图并沉淀到知识库。"""
    check_rate_limit("chat_upload", str(user["id"]), 30, 3600)
    raw = await file.read(ingest.MAX_UPLOAD_BYTES + 1)
    if len(raw) > ingest.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="单个附件不能超过 15 MB")
    try:
        res = await ingest.parse_and_ingest_attachment(
            uid=user["id"],
            filename=file.filename or "attachment",
            raw_bytes=raw,
            llm_router=llm_router,
            mime_type=file.content_type or "",
            user_hint=hint,
            save_to_knowledge=True,
        )
        return {"attachment": res}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/stream")
async def stream_turn(
    session_id: int,
    payload: SendMessagePayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> StreamingResponse:
    check_rate_limit("chat", str(user["id"]), 60, 3600)
    tier = payload.tier if payload.tier in ("strong", "fast") else "strong"

    async with get_db() as db:
        cur = await db.execute("SELECT 1 FROM chat_sessions WHERE id = ? AND uid = ?", (session_id, user["id"]))
        if not await cur.fetchone():
            raise HTTPException(status_code=404, detail="对话会话不存在")

    async def event_generator():
        try:
            async for ev in run_agent_turn(
                uid=user["id"],
                user_name=user["name"],
                session_id=session_id,
                user_text=payload.content,
                llm_router=llm_router,
                tier=tier,
            ):
                yield f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
        except Exception as exc:
            err = {"type": "error", "error": str(exc)}
            yield f"event: error\ndata: {json.dumps(err, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/actions/{action_id}/confirm")
async def confirm_action_route(
    action_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await confirm_action(user["id"], action_id, llm_router)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/actions/{action_id}/cancel")
async def cancel_action_route(
    action_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await cancel_action(user["id"], action_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/actions/{action_id}/undo")
async def undo_action_route(
    action_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await undo_action(user["id"], action_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
