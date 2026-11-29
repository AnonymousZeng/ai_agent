"""长期个人记忆透明管理路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import memory
from app.auth import get_current_user

router = APIRouter(prefix="/api/memory", tags=["memory"])


class CreateMemoryPayload(BaseModel):
    kind: str = Field(default="fact")
    content: str = Field(min_length=1, max_length=500)
    pinned: bool = False


class UpdateMemoryPayload(BaseModel):
    kind: str | None = None
    content: str | None = Field(default=None, max_length=500)
    pinned: bool | None = None


@router.get("")
async def list_memories_route(
    kind: str | None = None,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return {
        "memories": await memory.list_memories(user["id"], kind=kind),
        "kinds": memory.MEMORY_KIND_LABELS,
    }


@router.post("")
async def create_memory_route(
    payload: CreateMemoryPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        item = await memory.add_memory(user["id"], payload.content, kind=payload.kind, pinned=payload.pinned)
        return {"memory": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/{memory_id}")
async def update_memory_route(
    memory_id: int,
    payload: UpdateMemoryPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        updated = await memory.update_memory(
            user["id"],
            memory_id,
            content=payload.content,
            kind=payload.kind,
            pinned=payload.pinned,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="记忆不存在")
    return {"memory": updated}


@router.delete("/{memory_id}")
async def delete_memory_route(
    memory_id: int,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    deleted = await memory.delete_memory(user["id"], memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="记忆不存在")
    return {"ok": True}
