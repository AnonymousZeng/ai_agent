"""V3 自我进化引擎 API 路由：动态技能库（版本/回滚）、反思错题本与睡眠期自我进化整理。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import evolution
from app.auth import get_current_user
from app.llm import llm_router

router = APIRouter(prefix="/api/evolution", tags=["evolution"])


class UpsertSkillPayload(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    trigger_hint: str = Field(default="全局", max_length=200)
    instructions: str = Field(min_length=1, max_length=2500)
    change_note: str = Field(default="", max_length=160)


class ToggleSkillPayload(BaseModel):
    enabled: bool


class RollbackPayload(BaseModel):
    version: int | None = None


class ReflectionStatusPayload(BaseModel):
    status: str = Field(pattern="^(active|applied|dismissed)$")


@router.get("/overview")
async def evolution_overview(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    skills = await evolution.list_skills(user["id"])
    reflections = await evolution.list_reflections(user["id"], limit=30)
    runs = await evolution.list_evolution_runs(user["id"], limit=12)
    return {"skills": skills, "reflections": reflections, "runs": runs}


@router.post("/skills")
async def upsert_skill_route(
    payload: UpsertSkillPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        sk = await evolution.upsert_skill(
            uid=user["id"],
            name=payload.name,
            trigger_hint=payload.trigger_hint,
            instructions=payload.instructions,
            auto_evolved=False,
            change_note=payload.change_note or "手动维护",
        )
        return {"skill": sk}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/skills/{skill_id}/toggle")
async def toggle_skill_route(
    skill_id: int,
    payload: ToggleSkillPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    sk = await evolution.toggle_skill(user["id"], skill_id, payload.enabled)
    if not sk:
        raise HTTPException(status_code=404, detail="技能不存在")
    return {"skill": sk}


@router.post("/skills/{skill_id}/rollback")
async def rollback_skill_route(
    skill_id: int,
    payload: RollbackPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        sk = await evolution.rollback_skill(user["id"], skill_id, payload.version)
        return {"skill": sk}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/skills/{skill_id}")
async def delete_skill_route(skill_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await evolution.delete_skill(user["id"], skill_id):
        raise HTTPException(status_code=404, detail="技能不存在")
    return {"ok": True}


@router.put("/reflections/{reflection_id}")
async def update_reflection_route(
    reflection_id: int,
    payload: ReflectionStatusPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if not await evolution.update_reflection_status(user["id"], reflection_id, payload.status):
        raise HTTPException(status_code=404, detail="反思记录不存在")
    return {"ok": True}


@router.post("/run")
async def run_evolution_route(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    run = await evolution.run_self_evolution(user["id"], llm_router, run_type="manual")
    return {"run": run}
