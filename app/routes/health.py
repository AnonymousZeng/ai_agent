"""健康与习惯追踪路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.domains import health

router = APIRouter(prefix="/api/health", tags=["health"])


class HealthLogPayload(BaseModel):
    day: str | None = None
    sleep_hours: float | None = None
    energy: int | None = None
    mood: str = Field(default="", max_length=40)
    habits: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    note: str = Field(default="", max_length=2000)


class HabitPayload(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    unit: str = Field(default="次", max_length=16)
    target: float = Field(default=1.0, gt=0)


@router.get("/logs")
async def list_logs(limit: int = 40, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"logs": await health.list_health_logs(user["id"], limit=min(100, max(1, limit)))}


@router.post("/logs")
async def create_log(
    payload: HealthLogPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        entry = await health.log_health(
            uid=user["id"],
            day=payload.day,
            sleep_hours=payload.sleep_hours,
            energy=payload.energy,
            mood=payload.mood,
            habits=payload.habits,
            metrics=payload.metrics,
            note=payload.note,
        )
        return {"log": entry}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/logs/{log_id}")
async def update_log(
    log_id: int,
    payload: HealthLogPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        updated = await health.update_health_log(
            uid=user["id"],
            log_id=log_id,
            day=payload.day,
            sleep_hours=payload.sleep_hours,
            energy=payload.energy,
            mood=payload.mood,
            habits=payload.habits,
            metrics=payload.metrics,
            note=payload.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="健康记录不存在")
    return {"log": updated}


@router.delete("/logs/{log_id}")
async def delete_log(log_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    deleted = await health.delete_health_log(user["id"], log_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="健康记录不存在")
    return {"ok": True}


@router.get("/analytics")
async def get_analytics(
    days: int = 14,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return await health.health_analytics(user["id"], days=days)


@router.get("/habits")
async def get_habits(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"habits": await health.list_habits(user["id"])}


@router.post("/habits")
async def save_habit(
    payload: HabitPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return {"habit": await health.upsert_habit(user["id"], payload.name, payload.unit, payload.target)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
