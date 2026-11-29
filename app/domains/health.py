"""健康习惯追踪领域：低摩擦记录、自定义习惯与多周趋势洞察。"""
from __future__ import annotations

import datetime as dt
import json
import time
from statistics import mean
from typing import Any

from app.db import get_db


def _validate_day(day: str | None) -> str:
    today = dt.date.today()
    if not day:
        return today.isoformat()
    try:
        parsed = dt.date.fromisoformat(day.strip()[:10])
    except ValueError as exc:
        raise ValueError("日期格式需为 YYYY-MM-DD") from exc
    if parsed < dt.date(2000, 1, 1) or parsed > today + dt.timedelta(days=1):
        raise ValueError("记录日期超出合理范围")
    return parsed.isoformat()


def _normalize_row(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["habits"] = json.loads(d.pop("habits_json", "[]") or "[]")
    d["metrics"] = json.loads(d.pop("metrics_json", "{}") or "{}")
    return d


async def log_health(
    uid: int,
    day: str | None = None,
    sleep_hours: float | None = None,
    energy: int | None = None,
    mood: str = "",
    habits: list[str] | None = None,
    metrics: dict[str, Any] | None = None,
    note: str = "",
) -> dict[str, Any]:
    valid_day = _validate_day(day)
    if sleep_hours is not None:
        if not isinstance(sleep_hours, (int, float)) or not (0 <= float(sleep_hours) <= 24):
            raise ValueError("睡眠时长应在 0 至 24 小时之间")
        sleep_hours = round(float(sleep_hours), 2)
    if energy is not None:
        if isinstance(energy, bool) or not isinstance(energy, int) or not (1 <= energy <= 5):
            raise ValueError("精力评分应为 1 至 5 的整数")
    clean_habits = [str(h).strip()[:40] for h in (habits or []) if str(h).strip()][:12]
    clean_metrics = {str(k).strip()[:40]: v for k, v in (metrics or {}).items() if str(k).strip()}
    clean_mood = (mood or "").strip()[:40]
    clean_note = (note or "").strip()[:2000]
    if (
        sleep_hours is None
        and energy is None
        and not clean_mood
        and not clean_habits
        and not clean_metrics
        and not clean_note
    ):
        raise ValueError("请至少填写一项睡眠、精力、习惯或感受记录")

    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO health_logs(uid, day, sleep_hours, energy, mood, habits_json, metrics_json, note, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                valid_day,
                sleep_hours,
                energy,
                clean_mood,
                json.dumps(clean_habits, ensure_ascii=False),
                json.dumps(clean_metrics, ensure_ascii=False),
                clean_note,
                now,
                now,
            ),
        )
        log_id = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT * FROM health_logs WHERE id = ?", (log_id,))
        return _normalize_row(await cur2.fetchone())


async def update_health_log(
    uid: int,
    log_id: int,
    day: str | None = None,
    sleep_hours: float | None = None,
    energy: int | None = None,
    mood: str | None = None,
    habits: list[str] | None = None,
    metrics: dict[str, Any] | None = None,
    note: str | None = None,
) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM health_logs WHERE id = ? AND uid = ?", (log_id, uid))
        row = await cur.fetchone()
        if not row:
            return None
        current = _normalize_row(row)
        new_day = _validate_day(day) if day is not None else current["day"]
        new_sleep = current["sleep_hours"] if sleep_hours is None else round(float(sleep_hours), 2)
        if new_sleep is not None and not (0 <= new_sleep <= 24):
            raise ValueError("睡眠时长应在 0 至 24 小时之间")
        new_energy = current["energy"] if energy is None else energy
        if new_energy is not None and (isinstance(new_energy, bool) or not (1 <= int(new_energy) <= 5)):
            raise ValueError("精力评分应为 1 至 5 的整数")
        new_mood = current["mood"] if mood is None else mood.strip()[:40]
        new_habits = current["habits"] if habits is None else [str(h).strip()[:40] for h in habits if str(h).strip()][:12]
        new_metrics = current["metrics"] if metrics is None else metrics
        new_note = current["note"] if note is None else note.strip()[:2000]
        now = int(time.time())
        await db.execute(
            """
            UPDATE health_logs
            SET day = ?, sleep_hours = ?, energy = ?, mood = ?, habits_json = ?, metrics_json = ?, note = ?, updated_at = ?
            WHERE id = ? AND uid = ?
            """,
            (
                new_day,
                new_sleep,
                new_energy,
                new_mood,
                json.dumps(new_habits, ensure_ascii=False),
                json.dumps(new_metrics, ensure_ascii=False),
                new_note,
                now,
                log_id,
                uid,
            ),
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM health_logs WHERE id = ?", (log_id,))
        return _normalize_row(await cur2.fetchone())


async def delete_health_log(uid: int, log_id: int) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM health_logs WHERE id = ? AND uid = ?", (log_id, uid))
        row = await cur.fetchone()
        if not row:
            return None
        await db.execute("DELETE FROM health_logs WHERE id = ? AND uid = ?", (log_id, uid))
        await db.commit()
        return _normalize_row(row)


async def list_health_logs(uid: int, limit: int = 40) -> list[dict[str, Any]]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM health_logs WHERE uid = ? ORDER BY day DESC, id DESC LIMIT ?",
            (uid, limit),
        )
        return [_normalize_row(r) for r in await cur.fetchall()]


async def list_habits(uid: int) -> list[dict[str, Any]]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM habit_definitions WHERE uid = ? AND active = 1 ORDER BY id ASC",
            (uid,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def upsert_habit(uid: int, name: str, unit: str = "次", target: float = 1.0) -> dict[str, Any]:
    clean = name.strip()[:40]
    if not clean:
        raise ValueError("习惯名称不能为空")
    now = int(time.time())
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO habit_definitions(uid, name, unit, target, active, created_at)
            VALUES (?, ?, ?, ?, 1, ?)
            ON CONFLICT(uid, name) DO UPDATE SET unit = excluded.unit, target = excluded.target, active = 1
            """,
            (uid, clean, (unit or "次").strip()[:16], float(target), now),
        )
        await db.commit()
        cur = await db.execute("SELECT * FROM habit_definitions WHERE uid = ? AND name = ?", (uid, clean))
        return dict(await cur.fetchone())


async def health_analytics(uid: int, days: int = 14, end_day: str | None = None) -> dict[str, Any]:
    days = max(7, min(90, int(days)))
    end = dt.date.fromisoformat(_validate_day(end_day)) if end_day else dt.date.today()
    start = end - dt.timedelta(days=days - 1)

    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT * FROM health_logs
            WHERE uid = ? AND day BETWEEN ? AND ?
            ORDER BY day DESC, id DESC
            """,
            (uid, start.isoformat(), end.isoformat()),
        )
        rows = [_normalize_row(r) for r in await cur.fetchall()]

    # 按日聚合：同日睡眠/精力取最新，习惯取并集
    by_day: dict[str, dict[str, Any]] = {}
    for row in rows:
        slot = by_day.setdefault(
            row["day"],
            {"day": row["day"], "sleep_hours": None, "energy": None, "mood": "", "habits": [], "notes": []},
        )
        if slot["sleep_hours"] is None and row["sleep_hours"] is not None:
            slot["sleep_hours"] = row["sleep_hours"]
        if slot["energy"] is None and row["energy"] is not None:
            slot["energy"] = row["energy"]
        if not slot["mood"] and row["mood"]:
            slot["mood"] = row["mood"]
        for h in row["habits"]:
            if h not in slot["habits"]:
                slot["habits"].append(h)
        if row["note"]:
            slot["notes"].append(row["note"])

    series: list[dict[str, Any]] = []
    for offset in range(days):
        d_str = (start + dt.timedelta(days=offset)).isoformat()
        series.append(
            by_day.get(
                d_str,
                {"day": d_str, "sleep_hours": None, "energy": None, "mood": "", "habits": [], "notes": []},
            )
        )

    def _avg(values: list[float]) -> float | None:
        return round(mean(values), 2) if values else None

    recent7 = series[-7:]
    sleep_7 = [d["sleep_hours"] for d in recent7 if d["sleep_hours"] is not None]
    energy_7 = [d["energy"] for d in recent7 if d["energy"] is not None]
    sleep_all = [d["sleep_hours"] for d in series if d["sleep_hours"] is not None]
    energy_all = [d["energy"] for d in series if d["energy"] is not None]

    # 统计习惯频次与睡眠不足/低精力提醒
    habit_counts: dict[str, int] = {}
    for d in series:
        for h in d["habits"]:
            habit_counts[h] = habit_counts.get(h, 0) + 1

    insights: list[str] = []
    recent_logged = [d for d in reversed(series) if d["sleep_hours"] is not None or d["energy"] is not None]
    low_sleep_streak = 0
    for d in recent_logged:
        if d["sleep_hours"] is not None and d["sleep_hours"] < 6.5:
            low_sleep_streak += 1
        else:
            break
    if low_sleep_streak >= 3:
        insights.append(f"最近连续 {low_sleep_streak} 天记录的睡眠不足 6.5 小时，建议适当调松安排。")

    low_energy_streak = 0
    for d in recent_logged:
        if d["energy"] is not None and d["energy"] <= 2:
            low_energy_streak += 1
        else:
            break
    if low_energy_streak >= 2:
        insights.append(f"最近连续 {low_energy_streak} 天精力偏低（≤2/5），优先做省力且关键的事。")

    # 运动/习惯与次日精力简单相关性观察
    if habit_counts:
        top_habit = max(habit_counts, key=habit_counts.get)
        with_h, without_h = [], []
        for idx in range(len(series) - 1):
            nxt_e = series[idx + 1]["energy"]
            if nxt_e is None:
                continue
            if top_habit in series[idx]["habits"]:
                with_h.append(nxt_e)
            else:
                without_h.append(nxt_e)
        if len(with_h) >= 2 and len(without_h) >= 2:
            diff = round(mean(with_h) - mean(without_h), 1)
            if diff >= 0.4:
                insights.append(f"完成「{top_habit}」后的次日平均精力高出 {diff} 分。")

    if not insights and by_day:
        insights.append(f"近 {days} 天共记录 {len(by_day)} 天，保持稳定觉察即可。")

    return {
        "days": days,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "recorded_days": len(by_day),
        "avg_sleep_7d": _avg(sleep_7),
        "avg_energy_7d": _avg(energy_7),
        "avg_sleep_period": _avg(sleep_all),
        "avg_energy_period": _avg(energy_all),
        "habit_counts": habit_counts,
        "insights": insights,
        "series": series,
    }
