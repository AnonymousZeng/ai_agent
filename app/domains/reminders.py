"""通用待办与一次性定时提醒领域模块（支持自然时间解析、到期自动飞书推送与晨报汇总）。"""
from __future__ import annotations

import datetime as dt
import re
import time
from typing import Any

from app.db import get_db

_DATETIME_PATTERNS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y/%m/%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d",
)


def parse_due_timestamp(raw: str | int | None) -> int:
    """将 ISO / 常见日期时间字符串或 Unix 秒级时间戳解析为本地时区时间戳；空字符串返回 0（无期限待办）。"""
    if raw is None:
        return 0
    if isinstance(raw, (int, float)):
        return max(0, int(raw))
    text = str(raw).strip()
    if not text:
        return 0
    if text.isdigit():
        return int(text)
    # 兼容带中文“年/月/日”格式
    norm = re.sub(r"[年/]", "-", text)
    norm = norm.replace("月", "-").replace("日", " ").replace("号", " ").strip()
    norm = re.sub(r"\s+", " ", norm)
    for fmt in _DATETIME_PATTERNS:
        try:
            parsed = dt.datetime.strptime(norm, fmt)
            if fmt in ("%Y-%m-%d", "%Y/%m/%d"):
                parsed = parsed.replace(hour=9, minute=0, second=0)
            return int(parsed.timestamp())
        except ValueError:
            continue
    # 兼容 Python fromisoformat（含时区偏移）
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        return int(parsed.timestamp())
    except ValueError as exc:
        raise ValueError(f"无法识别的提醒时间格式：{raw}（请使用 YYYY-MM-DD HH:MM）") from exc


def format_due_label(ts: int) -> str:
    if not ts:
        return "无截止时间"
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


async def create_reminder(
    uid: int,
    title: str,
    due_at: str | int | None = "",
    note: str = "",
    priority: str = "normal",
    notify_feishu: bool = True,
) -> dict[str, Any]:
    clean_title = (title or "").strip()[:140]
    if not clean_title:
        raise ValueError("提醒事项标题不能为空")
    due_ts = parse_due_timestamp(due_at)
    prio = priority if priority in ("low", "normal", "high") else "normal"
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO reminders(uid, title, note, due_at, priority, status, notify_feishu, notified_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?, 0, ?, ?)
            """,
            (uid, clean_title, (note or "").strip()[:800], due_ts, prio, int(notify_feishu), now, now),
        )
        rid = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT * FROM reminders WHERE id = ?", (rid,))
        row = dict(await cur2.fetchone())
    row["due_label"] = format_due_label(row["due_at"])
    return row


async def list_reminders(uid: int, status: str = "all", limit: int = 40) -> list[dict[str, Any]]:
    async with get_db() as db:
        if status in ("pending", "done", "cancelled"):
            cur = await db.execute(
                """
                SELECT * FROM reminders
                WHERE uid = ? AND status = ?
                ORDER BY CASE WHEN due_at = 0 THEN 1 ELSE 0 END ASC, due_at ASC, id DESC
                LIMIT ?
                """,
                (uid, status, max(1, min(100, limit))),
            )
        else:
            cur = await db.execute(
                """
                SELECT * FROM reminders
                WHERE uid = ? AND status != 'cancelled'
                ORDER BY CASE WHEN status = 'pending' THEN 0 ELSE 1 END ASC,
                         CASE WHEN due_at = 0 THEN 1 ELSE 0 END ASC,
                         due_at ASC, id DESC
                LIMIT ?
                """,
                (uid, max(1, min(100, limit))),
            )
        rows = [dict(r) for r in await cur.fetchall()]
    now = int(time.time())
    for r in rows:
        r["due_label"] = format_due_label(r["due_at"])
        r["overdue"] = bool(r["status"] == "pending" and r["due_at"] and r["due_at"] < now)
    return rows


async def upcoming_reminders(uid: int, within_hours: int = 72) -> list[dict[str, Any]]:
    now = int(time.time())
    upper = now + within_hours * 3600
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT * FROM reminders
            WHERE uid = ? AND status = 'pending' AND due_at > 0 AND due_at <= ?
            ORDER BY due_at ASC LIMIT 12
            """,
            (uid, upper),
        )
        rows = [dict(r) for r in await cur.fetchall()]
    for r in rows:
        r["due_label"] = format_due_label(r["due_at"])
        r["overdue"] = bool(r["due_at"] < now)
    return rows


async def toggle_reminder_status(uid: int, reminder_id: int, done: bool = True) -> dict[str, Any] | None:
    new_status = "done" if done else "pending"
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            "UPDATE reminders SET status = ?, updated_at = ? WHERE id = ? AND uid = ?",
            (new_status, now, reminder_id, uid),
        )
        await db.commit()
        if cur.rowcount == 0:
            return None
        cur2 = await db.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,))
        row = dict(await cur2.fetchone())
    row["due_label"] = format_due_label(row["due_at"])
    return row


async def delete_reminder(uid: int, reminder_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute("DELETE FROM reminders WHERE id = ? AND uid = ?", (reminder_id, uid))
        await db.commit()
        return cur.rowcount > 0


async def fire_due_reminders(now_ts: int | None = None) -> int:
    """扫描所有到期且尚未通知的提醒，原子去重后生成站内通知并推送飞书。"""
    from app.autonomous import create_notification

    now = now_ts or int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT * FROM reminders
            WHERE status = 'pending' AND due_at > 0 AND due_at <= ? AND notified_at = 0
            ORDER BY due_at ASC LIMIT 20
            """,
            (now,),
        )
        due_rows = [dict(r) for r in await cur.fetchall()]

    fired = 0
    for r in due_rows:
        async with get_db() as db:
            cur = await db.execute(
                "UPDATE reminders SET notified_at = ?, updated_at = ? WHERE id = ? AND notified_at = 0",
                (now, now, r["id"]),
            )
            await db.commit()
            if cur.rowcount == 0:
                continue
        prio_tag = {"high": "【高优】", "low": "【低优】"}.get(r["priority"], "")
        body = f"⏰ 到期时间：{format_due_label(r['due_at'])}\n\n**事项**：{r['title']}"
        if r.get("note"):
            body += f"\n\n**备注**：{r['note']}"
        body += "\n\n完成后可在网页「主动」面板勾选完成，或在飞书回复我“已完成该提醒”。"
        await create_notification(
            uid=r["uid"],
            title=f"⏰ 提醒到期：{prio_tag}{r['title'][:45]}",
            body=body,
            kind="reminder",
            link_tab="proactive",
            push_feishu=bool(r["notify_feishu"]),
            feishu_color="orange",
        )
        fired += 1
    return fired
