"""健康、多成员健康档案（含小朋友）与体检/疫苗/用药事件路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.domains import health, profiles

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


class ProfilePayload(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    relation: str = Field(default="child")
    birth_date: str = Field(default="", max_length=10)
    blood_type: str = Field(default="", max_length=16)
    allergies: str = Field(default="", max_length=240)
    notes: str = Field(default="", max_length=1000)


class HealthEventPayload(BaseModel):
    profile_id: int | None = None
    kind: str = Field(default="checkup")
    title: str = Field(min_length=1, max_length=120)
    event_date: str | None = None
    next_due_date: str = Field(default="", max_length=10)
    metrics: dict[str, Any] = Field(default_factory=dict)
    details: str = Field(default="", max_length=2000)


@router.get("/logs")
async def list_logs(limit: int = 40, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"logs": await health.list_health_logs(user["id"], limit=min(100, max(1, limit)))}


@router.post("/logs")
async def create_log(payload: HealthLogPayload, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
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
async def update_log(log_id: int, payload: HealthLogPayload, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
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
    if not await health.delete_health_log(user["id"], log_id):
        raise HTTPException(status_code=404, detail="健康记录不存在")
    return {"ok": True}


@router.get("/analytics")
async def get_analytics(days: int = 14, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return await health.health_analytics(user["id"], days=days)


@router.get("/habits")
async def get_habits(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"habits": await health.list_habits(user["id"])}


@router.post("/habits")
async def save_habit(payload: HabitPayload, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return {"habit": await health.upsert_habit(user["id"], payload.name, payload.unit, payload.target)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- 多成员健康档案与儿童/家人健康事件 ---
@router.get("/profiles")
async def list_profiles_route(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {
        "profiles": await profiles.list_profiles(user["id"]),
        "relations": profiles.RELATION_LABELS,
        "event_kinds": profiles.EVENT_KIND_LABELS,
    }


@router.post("/profiles")
async def create_profile_route(payload: ProfilePayload, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        p = await profiles.upsert_profile(
            user["id"], payload.name, payload.relation, payload.birth_date, payload.blood_type, payload.allergies, payload.notes
        )
        return {"profile": p}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/profiles/{profile_id}")
async def delete_profile_route(profile_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        ok = await profiles.delete_profile(user["id"], profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=404, detail="健康档案不存在")
    return {"ok": True}


@router.get("/events")
async def list_events_route(
    profile_id: int | None = None,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    return {
        "events": await profiles.list_health_events(user["id"], profile_id=profile_id),
        "upcoming": await profiles.upcoming_health_events(user["id"], within_days=30),
    }


@router.post("/events")
async def create_event_route(payload: HealthEventPayload, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        ev = await profiles.log_health_event(
            uid=user["id"],
            profile_id=payload.profile_id,
            kind=payload.kind,
            title=payload.title,
            event_date=payload.event_date,
            next_due_date=payload.next_due_date,
            metrics=payload.metrics,
            details=payload.details,
        )
        return {"event": ev}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/events/{event_id}")
async def delete_event_route(event_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await profiles.delete_health_event(user["id"], event_id):
        raise HTTPException(status_code=404, detail="健康事件不存在")
    return {"ok": True}
