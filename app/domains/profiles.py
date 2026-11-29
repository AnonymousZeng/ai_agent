"""多成员健康档案（我 / 小朋友 / 家人）与体检、疫苗、生病用药时间线及复查提醒。"""
from __future__ import annotations

import datetime as dt
import json
import time
from typing import Any

from app.db import get_db

RELATIONS = ("self", "child", "partner", "parent", "other")
RELATION_LABELS = {
    "self": "本人",
    "child": "小朋友",
    "partner": "伴侣",
    "parent": "长辈",
    "other": "家人",
}
EVENT_KINDS = ("checkup", "vaccine", "illness", "medication", "growth")
EVENT_KIND_LABELS = {
    "checkup": "体检/复查",
    "vaccine": "疫苗接种",
    "illness": "生病/发热",
    "medication": "用药记录",
    "growth": "身高体重",
}


def _clean_date(value: str | None, required: bool = False) -> str:
    raw = (value or "").strip()[:10]
    if not raw:
        if required:
            return dt.date.today().isoformat()
        return ""
    try:
        return dt.date.fromisoformat(raw).isoformat()
    except ValueError as exc:
        raise ValueError("日期格式需为 YYYY-MM-DD") from exc


async def ensure_default_profile(uid: int, default_name: str = "我自己") -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM health_profiles WHERE uid = ? ORDER BY is_default DESC, id ASC LIMIT 1",
            (uid,),
        )
        row = await cur.fetchone()
        if row:
            return dict(row)
        now = int(time.time())
        cur2 = await db.execute(
            """
            INSERT INTO health_profiles(uid, name, relation, is_default, created_at, updated_at)
            VALUES (?, ?, 'self', 1, ?, ?)
            """,
            (uid, default_name.strip()[:40] or "我自己", now, now),
        )
        pid = cur2.lastrowid
        await db.commit()
        cur3 = await db.execute("SELECT * FROM health_profiles WHERE id = ?", (pid,))
        return dict(await cur3.fetchone())


async def list_profiles(uid: int) -> list[dict[str, Any]]:
    await ensure_default_profile(uid)
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM health_profiles WHERE uid = ? ORDER BY is_default DESC, id ASC",
            (uid,),
        )
        return [dict(r) for r in await cur.fetchall()]


async def upsert_profile(
    uid: int,
    name: str,
    relation: str = "child",
    birth_date: str = "",
    blood_type: str = "",
    allergies: str = "",
    notes: str = "",
    profile_id: int | None = None,
) -> dict[str, Any]:
    clean_name = name.strip()[:40]
    if not clean_name:
        raise ValueError("档案名称不能为空")
    rel = relation if relation in RELATIONS else "other"
    bday = _clean_date(birth_date, required=False)
    now = int(time.time())
    async with get_db() as db:
        if profile_id is not None:
            cur = await db.execute(
                "SELECT id FROM health_profiles WHERE id = ? AND uid = ?",
                (profile_id, uid),
            )
            if not await cur.fetchone():
                raise ValueError("健康档案不存在")
            await db.execute(
                """
                UPDATE health_profiles
                SET name = ?, relation = ?, birth_date = ?, blood_type = ?, allergies = ?, notes = ?, updated_at = ?
                WHERE id = ? AND uid = ?
                """,
                (clean_name, rel, bday, blood_type.strip()[:16], allergies.strip()[:240], notes.strip()[:1000], now, profile_id, uid),
            )
            pid = profile_id
        else:
            cur = await db.execute(
                "SELECT id FROM health_profiles WHERE uid = ? AND name = ?",
                (uid, clean_name),
            )
            existing = await cur.fetchone()
            if existing:
                pid = existing["id"]
                await db.execute(
                    """
                    UPDATE health_profiles
                    SET relation = ?, birth_date = ?, blood_type = ?, allergies = ?, notes = ?, updated_at = ?
                    WHERE id = ? AND uid = ?
                    """,
                    (rel, bday, blood_type.strip()[:16], allergies.strip()[:240], notes.strip()[:1000], now, pid, uid),
                )
            else:
                cur2 = await db.execute(
                    """
                    INSERT INTO health_profiles(uid, name, relation, birth_date, blood_type, allergies, notes, is_default, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (uid, clean_name, rel, bday, blood_type.strip()[:16], allergies.strip()[:240], notes.strip()[:1000], now, now),
                )
                pid = cur2.lastrowid
        await db.commit()
        cur3 = await db.execute("SELECT * FROM health_profiles WHERE id = ?", (pid,))
        return dict(await cur3.fetchone())


async def delete_profile(uid: int, profile_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT is_default FROM health_profiles WHERE id = ? AND uid = ?",
            (profile_id, uid),
        )
        row = await cur.fetchone()
        if not row:
            return False
        if row["is_default"]:
            raise ValueError("不能删除默认本人档案")
        await db.execute("DELETE FROM health_profiles WHERE id = ? AND uid = ?", (profile_id, uid))
        await db.commit()
        return True


def _decode_event(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["metrics"] = json.loads(d.pop("metrics_json", "{}") or "{}")
    return d


async def log_health_event(
    uid: int,
    profile_id: int | None,
    kind: str,
    title: str,
    event_date: str | None = None,
    next_due_date: str = "",
    metrics: dict[str, Any] | None = None,
    details: str = "",
) -> dict[str, Any]:
    if profile_id is None:
        default_p = await ensure_default_profile(uid)
        profile_id = default_p["id"]
    clean_title = title.strip()[:120]
    if not clean_title:
        raise ValueError("记录标题不能为空")
    ev_kind = kind if kind in EVENT_KINDS else "checkup"
    ev_day = _clean_date(event_date, required=True)
    due_day = _clean_date(next_due_date, required=False)
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute("SELECT id, name FROM health_profiles WHERE id = ? AND uid = ?", (profile_id, uid))
        prof = await cur.fetchone()
        if not prof:
            raise ValueError("指定的成员档案不存在")
        cur2 = await db.execute(
            """
            INSERT INTO health_events(uid, profile_id, kind, title, event_date, next_due_date, metrics_json, details, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'recorded', ?, ?)
            """,
            (
                uid,
                profile_id,
                ev_kind,
                clean_title,
                ev_day,
                due_day,
                json.dumps(metrics or {}, ensure_ascii=False),
                details.strip()[:2000],
                now,
                now,
            ),
        )
        eid = cur2.lastrowid
        await db.commit()
        cur3 = await db.execute(
            """
            SELECT e.*, p.name AS profile_name, p.relation AS profile_relation
            FROM health_events e JOIN health_profiles p ON p.id = e.profile_id
            WHERE e.id = ?
            """,
            (eid,),
        )
        return _decode_event(await cur3.fetchone())


async def list_health_events(uid: int, profile_id: int | None = None, limit: int = 40) -> list[dict[str, Any]]:
    async with get_db() as db:
        if profile_id is not None:
            cur = await db.execute(
                """
                SELECT e.*, p.name AS profile_name, p.relation AS profile_relation
                FROM health_events e JOIN health_profiles p ON p.id = e.profile_id
                WHERE e.uid = ? AND e.profile_id = ?
                ORDER BY e.event_date DESC, e.id DESC LIMIT ?
                """,
                (uid, profile_id, limit),
            )
        else:
            cur = await db.execute(
                """
                SELECT e.*, p.name AS profile_name, p.relation AS profile_relation
                FROM health_events e JOIN health_profiles p ON p.id = e.profile_id
                WHERE e.uid = ?
                ORDER BY e.event_date DESC, e.id DESC LIMIT ?
                """,
                (uid, limit),
            )
        return [_decode_event(r) for r in await cur.fetchall()]


async def delete_health_event(uid: int, event_id: int) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM health_events WHERE id = ? AND uid = ?", (event_id, uid))
        row = await cur.fetchone()
        if not row:
            return None
        await db.execute("DELETE FROM health_events WHERE id = ? AND uid = ?", (event_id, uid))
        await db.commit()
        return _decode_event(row)


async def upcoming_health_events(uid: int, within_days: int = 14) -> list[dict[str, Any]]:
    today = dt.date.today()
    end = (today + dt.timedelta(days=within_days)).isoformat()
    start = (today - dt.timedelta(days=7)).isoformat()
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT e.*, p.name AS profile_name, p.relation AS profile_relation
            FROM health_events e JOIN health_profiles p ON p.id = e.profile_id
            WHERE e.uid = ? AND e.next_due_date != '' AND e.next_due_date BETWEEN ? AND ?
            ORDER BY e.next_due_date ASC
            """,
            (uid, start, end),
        )
        return [_decode_event(r) for r in await cur.fetchall()]
