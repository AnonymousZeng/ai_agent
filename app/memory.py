"""三层记忆系统：会话上下文与滚动摘要、个人长期记忆 CRUD 与自动提炼。"""
from __future__ import annotations

import json
import time
from typing import Any

from app.db import get_db

MEMORY_KINDS = ("preference", "fact", "goal", "principle")
MEMORY_KIND_LABELS = {
    "preference": "偏好习惯",
    "fact": "背景事实",
    "goal": "阶段目标",
    "principle": "个人原则",
}


async def list_memories(uid: int, kind: str | None = None, limit: int = 80) -> list[dict[str, Any]]:
    async with get_db() as db:
        if kind and kind in MEMORY_KINDS:
            cur = await db.execute(
                "SELECT * FROM memories WHERE uid = ? AND kind = ? ORDER BY pinned DESC, updated_at DESC LIMIT ?",
                (uid, kind, limit),
            )
        else:
            cur = await db.execute(
                "SELECT * FROM memories WHERE uid = ? ORDER BY pinned DESC, updated_at DESC LIMIT ?",
                (uid, limit),
            )
        return [dict(r) for r in await cur.fetchall()]


async def add_memory(
    uid: int,
    content: str,
    kind: str = "fact",
    pinned: bool = False,
    source_session_id: int | None = None,
    confidence: float = 0.85,
) -> dict[str, Any]:
    clean = content.strip()[:500]
    if not clean:
        raise ValueError("记忆内容不能为空")
    if kind not in MEMORY_KINDS:
        kind = "fact"
    now = int(time.time())
    async with get_db() as db:
        # 避免写入完全重复的记忆
        cur = await db.execute(
            "SELECT * FROM memories WHERE uid = ? AND kind = ? AND content = ?",
            (uid, kind, clean),
        )
        existing = await cur.fetchone()
        if existing:
            await db.execute(
                "UPDATE memories SET updated_at = ?, pinned = MAX(pinned, ?) WHERE id = ?",
                (now, int(pinned), existing["id"]),
            )
            await db.commit()
            cur2 = await db.execute("SELECT * FROM memories WHERE id = ?", (existing["id"],))
            return dict(await cur2.fetchone())

        cur = await db.execute(
            """
            INSERT INTO memories(uid, kind, content, source_session_id, pinned, confidence, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (uid, kind, clean, source_session_id, int(pinned), confidence, now, now),
        )
        mid = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT * FROM memories WHERE id = ?", (mid,))
        return dict(await cur2.fetchone())


async def update_memory(
    uid: int,
    memory_id: int,
    content: str | None = None,
    kind: str | None = None,
    pinned: bool | None = None,
) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM memories WHERE id = ? AND uid = ?", (memory_id, uid))
        row = await cur.fetchone()
        if not row:
            return None
        new_content = content.strip()[:500] if content is not None else row["content"]
        if not new_content:
            raise ValueError("记忆内容不能为空")
        new_kind = kind if kind in MEMORY_KINDS else row["kind"]
        new_pinned = int(pinned) if pinned is not None else row["pinned"]
        now = int(time.time())
        await db.execute(
            "UPDATE memories SET content = ?, kind = ?, pinned = ?, updated_at = ? WHERE id = ? AND uid = ?",
            (new_content, new_kind, new_pinned, now, memory_id, uid),
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM memories WHERE id = ?", (memory_id,))
        return dict(await cur2.fetchone())


async def delete_memory(uid: int, memory_id: int) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM memories WHERE id = ? AND uid = ?", (memory_id, uid))
        row = await cur.fetchone()
        if not row:
            return None
        await db.execute("DELETE FROM memories WHERE id = ? AND uid = ?", (memory_id, uid))
        await db.commit()
        return dict(row)


async def format_memories_for_prompt(uid: int, max_items: int = 20) -> str:
    items = await list_memories(uid, limit=max_items)
    if not items:
        return "（尚无长期个人记忆）"
    lines = []
    for m in items:
        pin_mark = "★ " if m["pinned"] else ""
        label = MEMORY_KIND_LABELS.get(m["kind"], m["kind"])
        lines.append(f"- {pin_mark}[{label}] {m['content']}")
    return "\n".join(lines)


async def get_session_context(
    uid: int,
    session_id: int,
    max_recent: int = 10,
    max_history_chars: int = 1000,
) -> tuple[str, list[dict[str, str]]]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT summary FROM chat_sessions WHERE id = ? AND uid = ?",
            (session_id, uid),
        )
        session = await cur.fetchone()
        summary = session["summary"] if session else ""
        cur2 = await db.execute(
            """
            SELECT role, content FROM chat_messages
            WHERE session_id = ? AND uid = ? AND role IN ('user', 'assistant')
            ORDER BY id DESC LIMIT ?
            """,
            (session_id, uid, max_recent),
        )
        rows = list(reversed(await cur2.fetchall()))

    messages: list[dict[str, str]] = []
    last_idx = len(rows) - 1
    for idx, r in enumerate(rows):
        content = r["content"] or ""
        # 保留当前最新一条用户消息全文；更早的超长历史回复做截断以节省 Token
        if idx < last_idx and len(content) > max_history_chars:
            content = content[:max_history_chars].rstrip() + "\n…（前文较长已自动压缩，完整内容保存在历史记录中）"
        messages.append({"role": r["role"], "content": content})
    return summary, messages


async def maybe_compact_session_summary(uid: int, session_id: int, llm_router: Any) -> None:
    """当对话超过 16 条消息时，用 fast 模型异步滚动压缩早期对话摘要。"""
    if not await llm_router.has_chat_model():
        return
    async with get_db() as db:
        cur = await db.execute(
            "SELECT COUNT(*) FROM chat_messages WHERE session_id = ? AND uid = ?",
            (session_id, uid),
        )
        total = (await cur.fetchone())[0]
        if total < 16 or total % 8 != 0:
            return
        cur2 = await db.execute(
            "SELECT summary FROM chat_sessions WHERE id = ? AND uid = ?",
            (session_id, uid),
        )
        row = await cur2.fetchone()
        prev_summary = row["summary"] if row else ""
        cur3 = await db.execute(
            """
            SELECT role, content FROM chat_messages
            WHERE session_id = ? AND uid = ? AND role IN ('user', 'assistant')
            ORDER BY id DESC LIMIT 16
            """,
            (session_id, uid),
        )
        recent = list(reversed(await cur3.fetchall()))
    transcript = "\n".join(f"{r['role']}: {r['content'][:400]}" for r in recent)
    prompt = [
        {
            "role": "system",
            "content": "将已有对话摘要与最新片段合并为不超过 260 字的简洁中文工作记忆，保留关键结论、待办、决策和用户偏好。",
        },
        {
            "role": "user",
            "content": f"已有摘要：{prev_summary or '无'}\n\n最新对话：\n{transcript}",
        },
    ]
    try:
        new_summary = await llm_router.complete_text(prompt, tier="fast", timeout=20.0)
        if new_summary:
            async with get_db() as db:
                await db.execute(
                    "UPDATE chat_sessions SET summary = ?, updated_at = ? WHERE id = ? AND uid = ?",
                    (new_summary[:600], int(time.time()), session_id, uid),
                )
                await db.commit()
    except Exception:
        pass


async def extract_memories_from_turn(
    uid: int,
    session_id: int,
    user_text: str,
    assistant_text: str,
    llm_router: Any,
) -> list[dict[str, Any]]:
    """从一轮对话中静默提炼高价值长期个人记忆（低噪声、防重复）。"""
    if len(user_text.strip()) < 10 or not await llm_router.has_chat_model():
        return []
    existing = await format_memories_for_prompt(uid, max_items=25)
    prompt = [
        {
            "role": "system",
            "content": (
                "你是个人长期记忆提炼器。仅在用户明确表达了值得长期记住的偏好、个人背景事实、阶段目标或个人原则时提取；"
                "一次性闲聊、临时提问或已有记忆中已包含的信息不要重复提取。"
                "只返回 JSON 对象：{\"memories\": [{\"kind\": \"preference|fact|goal|principle\", \"content\": \"简明中文一句\"}]}。"
                "没有值得保存的则返回 {\"memories\": []}。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"已有记忆：\n{existing}\n\n"
                f"本轮用户输入：{user_text[:1200]}\n\n"
                f"助手回复摘要：{assistant_text[:600]}"
            ),
        },
    ]
    try:
        data = await llm_router.complete_json(prompt, tier="fast", timeout=18.0)
        items = data.get("memories") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return []
        saved: list[dict[str, Any]] = []
        for item in items[:3]:
            if not isinstance(item, dict):
                continue
            text = str(item.get("content", "")).strip()
            kind = str(item.get("kind", "fact")).strip()
            if len(text) >= 4 and kind in MEMORY_KINDS:
                saved.append(
                    await add_memory(
                        uid=uid,
                        content=text,
                        kind=kind,
                        source_session_id=session_id,
                    )
                )
        return saved
    except Exception:
        return []
