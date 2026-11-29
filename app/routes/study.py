"""统一学习陪练路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.domains import study
from app.llm import llm_router

router = APIRouter(prefix="/api/study", tags=["study"])


class CreateGoalPayload(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=800)
    tags: str = Field(default="", max_length=160)


class CreateCardPayload(BaseModel):
    goal_id: int
    prompt: str = Field(min_length=1, max_length=500)
    reference_answer: str = Field(min_length=1, max_length=1000)
    explanation: str = Field(default="", max_length=1200)
    doc_id: int | None = None


class GenerateCardsPayload(BaseModel):
    goal_id: int
    doc_id: int
    count: int = Field(default=3, ge=1, le=5)


class SubmitAnswerPayload(BaseModel):
    user_answer: str = Field(min_length=1, max_length=2000)
    manual_rating: int | None = Field(default=None, ge=1, le=4)


@router.get("/overview")
async def study_overview(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    goals = await study.list_goals(user["id"])
    due_cards = await study.get_due_cards(user["id"], limit=12)
    all_cards = await study.list_cards(user["id"])
    return {"goals": goals, "due_cards": due_cards, "cards": all_cards}


@router.post("/goals")
async def create_goal_route(
    payload: CreateGoalPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return {"goal": await study.create_goal(user["id"], payload.title, payload.description, payload.tags)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/goals/{goal_id}/archive")
async def archive_goal_route(goal_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await study.archive_goal(user["id"], goal_id):
        raise HTTPException(status_code=404, detail="学习目标不存在")
    return {"ok": True}


@router.post("/cards")
async def create_card_route(
    payload: CreateCardPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        card = await study.create_card(
            user["id"], payload.goal_id, payload.prompt, payload.reference_answer, payload.explanation, payload.doc_id
        )
        return {"card": card}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/cards/generate")
async def generate_cards_route(
    payload: GenerateCardsPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        cards = await study.generate_cards_from_doc(user["id"], payload.goal_id, payload.doc_id, llm_router, payload.count)
        return {"cards": cards}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/cards/{card_id}/answer")
async def answer_card_route(
    card_id: int,
    payload: SubmitAnswerPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await study.submit_card_answer(user["id"], card_id, payload.user_answer, llm_router, payload.manual_rating)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/cards/{card_id}")
async def delete_card_route(card_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await study.delete_card(user["id"], card_id):
        raise HTTPException(status_code=404, detail="学习卡不存在")
    return {"ok": True}
