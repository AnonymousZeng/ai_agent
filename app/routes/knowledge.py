"""知识沉淀与混合检索路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.domains import knowledge
from app.llm import llm_router

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


class CreateDocPayload(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=40000)
    source_type: str = Field(default="note")
    tags: str = Field(default="", max_length=160)
    summary: str = Field(default="", max_length=400)


class IngestUrlPayload(BaseModel):
    url: str = Field(min_length=8, max_length=512)
    title: str = Field(default="", max_length=120)
    tags: str = Field(default="", max_length=160)


class UpdateDocPayload(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    content: str | None = Field(default=None, max_length=40000)
    tags: str | None = Field(default=None, max_length=160)
    summary: str | None = Field(default=None, max_length=400)


class SearchPayload(BaseModel):
    query: str = Field(min_length=1, max_length=400)
    limit: int = Field(default=6, ge=1, le=12)
    source_type: str | None = None


@router.get("/docs")
async def list_docs(
    source_type: str | None = None,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    docs = await knowledge.list_documents(user["id"], source_type=source_type)
    return {"docs": docs}


@router.get("/docs/{doc_id}")
async def get_doc(doc_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    doc = await knowledge.get_document(user["id"], doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="资料不存在")
    return {"doc": doc}


@router.post("/docs")
async def create_doc(
    payload: CreateDocPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        doc = await knowledge.ingest_document(
            uid=user["id"],
            title=payload.title,
            content=payload.content,
            source_type=payload.source_type,
            tags=payload.tags,
            summary=payload.summary,
            llm_router=llm_router,
        )
        return {"doc": doc}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/ingest-url")
async def ingest_url_route(
    payload: IngestUrlPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        doc = await knowledge.ingest_url(
            uid=user["id"],
            url=payload.url,
            tags=payload.tags,
            title_override=payload.title,
            llm_router=llm_router,
        )
        return {"doc": doc}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"抓取网页失败：{exc}") from exc


@router.put("/docs/{doc_id}")
async def update_doc(
    doc_id: int,
    payload: UpdateDocPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        doc = await knowledge.update_document(
            uid=user["id"],
            doc_id=doc_id,
            title=payload.title,
            content=payload.content,
            tags=payload.tags,
            summary=payload.summary,
            llm_router=llm_router,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not doc:
        raise HTTPException(status_code=404, detail="资料不存在")
    return {"doc": doc}


@router.delete("/docs/{doc_id}")
async def delete_doc(doc_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    deleted = await knowledge.delete_document(user["id"], doc_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="资料不存在")
    return {"ok": True}


@router.post("/search")
async def search_docs(
    payload: SearchPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    hits = await knowledge.search_knowledge(
        uid=user["id"],
        query=payload.query,
        limit=payload.limit,
        source_type=payload.source_type,
        llm_router=llm_router,
    )
    return {"hits": hits}
