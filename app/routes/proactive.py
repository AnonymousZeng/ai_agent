"""主动智能路由：后台深度调研任务、每日晨报、信息雷达、定时心跳与站内消息中心。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import autonomous
from app.auth import get_current_user
from app.domains import monitors, reminders
from app.llm import llm_router

router = APIRouter(prefix="/api/proactive", tags=["proactive"])


class StartTaskPayload(BaseModel):
    task_type: str = Field(default="deep_research")
    title: str = Field(min_length=1, max_length=100)
    goal: str = Field(min_length=1, max_length=2000)
    notify_feishu: bool = True


class WatchSourcePayload(BaseModel):
    kind: str = Field(default="keyword")
    name: str = Field(min_length=1, max_length=60)
    target: str = Field(min_length=1, max_length=400)
    topic: str = Field(default="general", max_length=40)


class ScheduledJobPayload(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    job_type: str = Field(default="briefing")
    cron_expr: str = Field(min_length=9, max_length=60)
    prompt: str = Field(default="", max_length=1200)
    notify_feishu: bool = True


class ToggleJobPayload(BaseModel):
    enabled: bool


class ReminderPayload(BaseModel):
    title: str = Field(min_length=1, max_length=140)
    due_at: str = Field(default="", max_length=40)
    note: str = Field(default="", max_length=800)
    priority: str = Field(default="normal")
    notify_feishu: bool = True


class ToggleReminderPayload(BaseModel):
    done: bool = True


class AutopilotPayload(BaseModel):
    briefing_time: str = Field(default="08:00", max_length=10)


class WatchRulePayload(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    rule_type: str = Field(default="stock_move")
    target: str = Field(min_length=1, max_length=400)
    condition: dict[str, Any] = Field(default_factory=dict)
    cooldown_minutes: int = Field(default=180, ge=5, le=1440)
    notify_feishu: bool = True


class ToggleWatchRulePayload(BaseModel):
    enabled: bool


@router.get("/overview")
async def proactive_overview(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    tasks = await autonomous.list_tasks(user["id"], limit=20)
    sources = await autonomous.list_watch_sources(user["id"])
    jobs = await autonomous.list_scheduled_jobs(user["id"])
    notifs, unread = await autonomous.list_notifications(user["id"], limit=30)
    rem_list = await reminders.list_reminders(user["id"], status="all", limit=30)
    rules_list = await monitors.list_watch_rules(user["id"])
    return {
        "tasks": tasks,
        "watch_sources": sources,
        "watch_rules": rules_list,
        "scheduled_jobs": jobs,
        "reminders": rem_list,
        "notifications": notifs,
        "unread_count": unread,
    }


@router.post("/tasks")
async def create_task_route(
    payload: StartTaskPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    task = await autonomous.start_background_task(
        uid=user["id"],
        task_type=payload.task_type,
        title=payload.title,
        goal=payload.goal,
        llm_router=llm_router,
        notify_feishu=payload.notify_feishu,
    )
    return {"task": task}


@router.get("/tasks/{task_id}")
async def get_task_route(task_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    task = await autonomous.get_task(user["id"], task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"task": task}


@router.post("/watch")
async def add_watch_route(
    payload: WatchSourcePayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        src = await autonomous.add_watch_source(user["id"], payload.kind, payload.name, payload.target, payload.topic)
        return {"source": src}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/watch/{source_id}")
async def delete_watch_route(source_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await autonomous.delete_watch_source(user["id"], source_id):
        raise HTTPException(status_code=404, detail="订阅源不存在")
    return {"ok": True}


@router.post("/jobs")
async def create_job_route(
    payload: ScheduledJobPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        job = await autonomous.create_scheduled_job(
            uid=user["id"],
            name=payload.name,
            job_type=payload.job_type,
            cron_expr=payload.cron_expr,
            prompt=payload.prompt,
            notify_feishu=payload.notify_feishu,
        )
        return {"job": job}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/jobs/{job_id}/toggle")
async def toggle_job_route(
    job_id: int,
    payload: ToggleJobPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    job = await autonomous.toggle_scheduled_job(user["id"], job_id, payload.enabled)
    if not job:
        raise HTTPException(status_code=404, detail="定时任务不存在")
    return {"job": job}


@router.delete("/jobs/{job_id}")
async def delete_job_route(job_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await autonomous.delete_scheduled_job(user["id"], job_id):
        raise HTTPException(status_code=404, detail="定时任务不存在")
    return {"ok": True}


@router.post("/notifications/read")
async def mark_read_route(
    notification_id: int | None = None,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    await autonomous.mark_notifications_read(user["id"], notification_id)
    return {"ok": True}


@router.post("/reminders")
async def create_reminder_route(
    payload: ReminderPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        item = await reminders.create_reminder(
            uid=user["id"],
            title=payload.title,
            due_at=payload.due_at,
            note=payload.note,
            priority=payload.priority,
            notify_feishu=payload.notify_feishu,
        )
        return {"reminder": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/reminders/{reminder_id}/toggle")
async def toggle_reminder_route(
    reminder_id: int,
    payload: ToggleReminderPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    item = await reminders.toggle_reminder_status(user["id"], reminder_id, done=payload.done)
    if not item:
        raise HTTPException(status_code=404, detail="提醒事项不存在")
    return {"reminder": item}


@router.delete("/reminders/{reminder_id}")
async def delete_reminder_route(reminder_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await reminders.delete_reminder(user["id"], reminder_id):
        raise HTTPException(status_code=404, detail="提醒事项不存在")
    return {"ok": True}


@router.post("/autopilot")
async def setup_autopilot_route(
    payload: AutopilotPayload | None = None,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    b_time = payload.briefing_time if payload else "08:00"
    res = await autonomous.setup_personal_autopilot(user["id"], briefing_time=b_time)
    return {"autopilot": res}


@router.post("/watch-rules")
async def create_watch_rule_route(
    payload: WatchRulePayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        rule = await monitors.create_watch_rule(
            uid=user["id"],
            name=payload.name,
            rule_type=payload.rule_type,
            target=payload.target,
            condition=payload.condition,
            cooldown_minutes=payload.cooldown_minutes,
            notify_feishu=payload.notify_feishu,
        )
        return {"rule": rule}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/watch-rules/{rule_id}/toggle")
async def toggle_watch_rule_route(
    rule_id: int,
    payload: ToggleWatchRulePayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    rule = await monitors.toggle_watch_rule(user["id"], rule_id, payload.enabled)
    if not rule:
        raise HTTPException(status_code=404, detail="监控规则不存在")
    return {"rule": rule}


@router.delete("/watch-rules/{rule_id}")
async def delete_watch_rule_route(rule_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await monitors.delete_watch_rule(user["id"], rule_id):
        raise HTTPException(status_code=404, detail="监控规则不存在")
    return {"ok": True}


@router.post("/watch-rules/check-now")
async def check_watch_rules_now_route(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    alerts = await monitors.evaluate_watch_rules(llm_router, uid=user["id"], force=True)
    return {"checked": True, "alerts": alerts}
