"""投资研究与复盘领域：标的档案、核心假设与失效条件留痕、魔鬼代言人质询及个人原则库沉淀。"""
from __future__ import annotations

import datetime as dt
import time
from typing import Any

from app import memory
from app.db import get_db

INVEST_STATUSES = ("watching", "holding", "closed")
INVEST_STATUS_LABELS = {"watching": "观察中", "holding": "持有跟踪", "closed": "已了结"}


def _clean_date(value: str | None) -> str:
    raw = (value or "").strip()[:10]
    if not raw:
        return ""
    try:
        return dt.date.fromisoformat(raw).isoformat()
    except ValueError as exc:
        raise ValueError("复盘日期格式需为 YYYY-MM-DD") from exc


async def list_theses(uid: int, status: str | None = None) -> list[dict[str, Any]]:
    async with get_db() as db:
        if status and status in INVEST_STATUSES:
            cur = await db.execute(
                """
                SELECT t.*, (SELECT COUNT(*) FROM invest_reviews r WHERE r.thesis_id = t.id) AS review_count
                FROM invest_theses t WHERE t.uid = ? AND t.status = ?
                ORDER BY t.updated_at DESC, t.id DESC
                """,
                (uid, status),
            )
        else:
            cur = await db.execute(
                """
                SELECT t.*, (SELECT COUNT(*) FROM invest_reviews r WHERE r.thesis_id = t.id) AS review_count
                FROM invest_theses t WHERE t.uid = ?
                ORDER BY t.updated_at DESC, t.id DESC
                """,
                (uid,),
            )
        return [dict(r) for r in await cur.fetchall()]


async def get_thesis(uid: int, thesis_id: int) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM invest_theses WHERE id = ? AND uid = ?", (thesis_id, uid))
        row = await cur.fetchone()
        if not row:
            return None
        cur2 = await db.execute(
            "SELECT * FROM invest_reviews WHERE thesis_id = ? AND uid = ? ORDER BY review_date DESC, id DESC",
            (thesis_id, uid),
        )
        reviews = [dict(r) for r in await cur2.fetchall()]
    item = dict(row)
    item["reviews"] = reviews
    return item


async def _generate_devil_advocate(
    uid: int,
    name: str,
    symbol: str,
    thesis: str,
    assumptions: str,
    invalidation: str,
    llm_router: Any | None,
) -> str:
    if llm_router is None or not await llm_router.has_chat_model():
        return ""
    principles = await memory.list_memories(uid, kind="principle", limit=8)
    principle_text = "\n".join(f"- {p['content']}" for p in principles) or "（暂无历史投资原则）"
    prompt = [
        {
            "role": "system",
            "content": (
                "你是冷静克制的投资研究魔鬼代言人（Devil's Advocate）。不给出买卖指令，而是站在反方视角，"
                "基于用户写下的逻辑与假设提出 3 条最尖锐的风险质询或盲区检查（240字以内，条理分明）。"
                "如果与用户的历史个人原则有冲突，直接指出。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"标的：{name} ({symbol or '未填代码'})\n"
                f"核心逻辑：{thesis}\n"
                f"关键假设：{assumptions or '未填'}\n"
                f"失效条件：{invalidation or '未填'}\n"
                f"用户历史原则：\n{principle_text}"
            ),
        },
    ]
    try:
        return (await llm_router.complete_text(prompt, tier="fast", timeout=25.0))[:800]
    except Exception:
        return ""


async def create_thesis(
    uid: int,
    name: str,
    thesis: str,
    symbol: str = "",
    status: str = "watching",
    key_assumptions: str = "",
    invalidation_conditions: str = "",
    target_review_date: str = "",
    llm_router: Any | None = None,
) -> dict[str, Any]:
    clean_name = name.strip()[:80]
    clean_thesis = thesis.strip()[:3000]
    if not clean_name or not clean_thesis:
        raise ValueError("标的名称与核心逻辑不能为空")
    st = status if status in INVEST_STATUSES else "watching"
    review_day = _clean_date(target_review_date)
    devil = await _generate_devil_advocate(
        uid, clean_name, symbol.strip(), clean_thesis, key_assumptions.strip(), invalidation_conditions.strip(), llm_router
    )
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO invest_theses(uid, symbol, name, status, thesis, key_assumptions, invalidation_conditions, devil_advocate, target_review_date, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                symbol.strip()[:30],
                clean_name,
                st,
                clean_thesis,
                key_assumptions.strip()[:1500],
                invalidation_conditions.strip()[:1500],
                devil,
                review_day,
                now,
                now,
            ),
        )
        tid = cur.lastrowid
        await db.commit()
    return await get_thesis(uid, tid)


async def update_thesis(
    uid: int,
    thesis_id: int,
    status: str | None = None,
    key_assumptions: str | None = None,
    invalidation_conditions: str | None = None,
    target_review_date: str | None = None,
) -> dict[str, Any] | None:
    existing = await get_thesis(uid, thesis_id)
    if not existing:
        return None
    new_status = status if status in INVEST_STATUSES else existing["status"]
    new_assump = existing["key_assumptions"] if key_assumptions is None else key_assumptions.strip()[:1500]
    new_inv = existing["invalidation_conditions"] if invalidation_conditions is None else invalidation_conditions.strip()[:1500]
    new_due = existing["target_review_date"] if target_review_date is None else _clean_date(target_review_date)
    async with get_db() as db:
        await db.execute(
            """
            UPDATE invest_theses
            SET status = ?, key_assumptions = ?, invalidation_conditions = ?, target_review_date = ?, updated_at = ?
            WHERE id = ? AND uid = ?
            """,
            (new_status, new_assump, new_inv, new_due, int(time.time()), thesis_id, uid),
        )
        await db.commit()
    return await get_thesis(uid, thesis_id)


async def delete_thesis(uid: int, thesis_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute("DELETE FROM invest_theses WHERE id = ? AND uid = ?", (thesis_id, uid))
        await db.commit()
        return cur.rowcount > 0


async def add_review(
    uid: int,
    thesis_id: int,
    reality_check: str,
    triggered_invalidation: bool = False,
    conclusion: str = "",
    lesson_learned: str = "",
    next_review_date: str = "",
    new_status: str | None = None,
) -> dict[str, Any]:
    existing = await get_thesis(uid, thesis_id)
    if not existing:
        raise ValueError("投资标的档案不存在")
    clean_reality = reality_check.strip()[:2500]
    if not clean_reality:
        raise ValueError("请填写复盘事实对照")
    review_day = dt.date.today().isoformat()
    next_due = _clean_date(next_review_date)
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO invest_reviews(uid, thesis_id, review_date, reality_check, triggered_invalidation, conclusion, lesson_learned, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                thesis_id,
                review_day,
                clean_reality,
                int(triggered_invalidation),
                conclusion.strip()[:1000],
                lesson_learned.strip()[:500],
                now,
            ),
        )
        rid = cur.lastrowid
        status_val = new_status if new_status in INVEST_STATUSES else existing["status"]
        due_val = next_due if next_review_date else existing["target_review_date"]
        await db.execute(
            "UPDATE invest_theses SET status = ?, target_review_date = ?, updated_at = ? WHERE id = ? AND uid = ?",
            (status_val, due_val, now, thesis_id, uid),
        )
        await db.commit()

    # 若提炼了复盘经验，自动沉淀到个人长期记忆（principle）
    if lesson_learned.strip():
        try:
            await memory.add_memory(
                uid=uid,
                kind="principle",
                content=f"[投资复盘·{existing['name']}] {lesson_learned.strip()[:380]}",
                pinned=False,
            )
        except Exception:
            pass

    return {"id": rid, "thesis_id": thesis_id, "review_date": review_day, "saved_principle": bool(lesson_learned.strip())}


async def upcoming_invest_reviews(uid: int, within_days: int = 7) -> list[dict[str, Any]]:
    today = dt.date.today()
    start = (today - dt.timedelta(days=14)).isoformat()
    end = (today + dt.timedelta(days=within_days)).isoformat()
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT * FROM invest_theses
            WHERE uid = ? AND status != 'closed' AND target_review_date != ''
              AND target_review_date BETWEEN ? AND ?
            ORDER BY target_review_date ASC
            """,
            (uid, start, end),
        )
        return [dict(r) for r in await cur.fetchall()]
