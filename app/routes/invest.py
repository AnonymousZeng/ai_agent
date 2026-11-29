"""投资研究与复盘路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.domains import invest
from app.llm import llm_router

router = APIRouter(prefix="/api/invest", tags=["invest"])


class CreateThesisPayload(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    symbol: str = Field(default="", max_length=30)
    status: str = Field(default="watching")
    thesis: str = Field(min_length=1, max_length=3000)
    key_assumptions: str = Field(default="", max_length=1500)
    invalidation_conditions: str = Field(default="", max_length=1500)
    target_review_date: str = Field(default="", max_length=10)


class UpdateThesisPayload(BaseModel):
    status: str | None = None
    key_assumptions: str | None = None
    invalidation_conditions: str | None = None
    target_review_date: str | None = None


class AddReviewPayload(BaseModel):
    reality_check: str = Field(min_length=1, max_length=2500)
    triggered_invalidation: bool = False
    conclusion: str = Field(default="", max_length=1000)
    lesson_learned: str = Field(default="", max_length=500)
    next_review_date: str = Field(default="", max_length=10)
    new_status: str | None = None


@router.get("/theses")
async def list_theses_route(
    status: str | None = None,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return {
        "theses": await invest.list_theses(user["id"], status=status),
        "upcoming": await invest.upcoming_invest_reviews(user["id"], within_days=14),
    }


@router.get("/theses/{thesis_id}")
async def get_thesis_route(thesis_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    item = await invest.get_thesis(user["id"], thesis_id)
    if not item:
        raise HTTPException(status_code=404, detail="投资档案不存在")
    return {"thesis": item}


@router.post("/theses")
async def create_thesis_route(
    payload: CreateThesisPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        item = await invest.create_thesis(
            uid=user["id"],
            name=payload.name,
            symbol=payload.symbol,
            status=payload.status,
            thesis=payload.thesis,
            key_assumptions=payload.key_assumptions,
            invalidation_conditions=payload.invalidation_conditions,
            target_review_date=payload.target_review_date,
            llm_router=llm_router,
        )
        return {"thesis": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/theses/{thesis_id}")
async def update_thesis_route(
    thesis_id: int,
    payload: UpdateThesisPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        item = await invest.update_thesis(
            user["id"],
            thesis_id,
            status=payload.status,
            key_assumptions=payload.key_assumptions,
            invalidation_conditions=payload.invalidation_conditions,
            target_review_date=payload.target_review_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not item:
        raise HTTPException(status_code=404, detail="投资档案不存在")
    return {"thesis": item}


@router.delete("/theses/{thesis_id}")
async def delete_thesis_route(thesis_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await invest.delete_thesis(user["id"], thesis_id):
        raise HTTPException(status_code=404, detail="投资档案不存在")
    return {"ok": True}


@router.post("/theses/{thesis_id}/reviews")
async def add_review_route(
    thesis_id: int,
    payload: AddReviewPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        res = await invest.add_review(
            uid=user["id"],
            thesis_id=thesis_id,
            reality_check=payload.reality_check,
            triggered_invalidation=payload.triggered_invalidation,
            conclusion=payload.conclusion,
            lesson_learned=payload.lesson_learned,
            next_review_date=payload.next_review_date,
            new_status=payload.new_status,
        )
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
