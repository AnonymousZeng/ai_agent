"""统一学习陪练领域：学习目标、资料转习题、开放题 AI 语义判分与 SM-2/FSRS 间隔重复调度。"""
from __future__ import annotations

import time
import unicodedata
from typing import Any

from app.db import get_db
from app.domains import knowledge


async def list_goals(uid: int, include_archived: bool = False) -> list[dict[str, Any]]:
    now = int(time.time())
    async with get_db() as db:
        where = "WHERE g.uid = ?" if include_archived else "WHERE g.uid = ? AND g.status = 'active'"
        cur = await db.execute(
            f"""
            SELECT g.*,
                   (SELECT COUNT(*) FROM study_cards c WHERE c.goal_id = g.id) AS card_count,
                   (SELECT COUNT(*) FROM study_cards c WHERE c.goal_id = g.id AND c.due_at <= ?) AS due_count
            FROM study_goals g
            {where}
            ORDER BY g.updated_at DESC, g.id DESC
            """,
            (now, uid),
        )
        return [dict(r) for r in await cur.fetchall()]


async def create_goal(uid: int, title: str, description: str = "", tags: str = "") -> dict[str, Any]:
    clean_title = title.strip()[:100]
    if not clean_title:
        raise ValueError("学习目标标题不能为空")
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO study_goals(uid, title, description, tags, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'active', ?, ?)
            """,
            (uid, clean_title, description.strip()[:800], tags.strip()[:160], now, now),
        )
        gid = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT * FROM study_goals WHERE id = ?", (gid,))
        item = dict(await cur2.fetchone())
    item["card_count"] = 0
    item["due_count"] = 0
    return item


async def archive_goal(uid: int, goal_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute(
            "UPDATE study_goals SET status = 'archived', updated_at = ? WHERE id = ? AND uid = ?",
            (int(time.time()), goal_id, uid),
        )
        await db.commit()
        return cur.rowcount > 0


async def create_card(
    uid: int,
    goal_id: int,
    prompt: str,
    reference_answer: str,
    explanation: str = "",
    doc_id: int | None = None,
) -> dict[str, Any]:
    q = prompt.strip()[:500]
    a = reference_answer.strip()[:1000]
    if not q or not a:
        raise ValueError("题目与参考要点均不能为空")
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute("SELECT id FROM study_goals WHERE id = ? AND uid = ?", (goal_id, uid))
        if not await cur.fetchone():
            raise ValueError("学习目标不存在")
        cur2 = await db.execute(
            """
            INSERT INTO study_cards(uid, goal_id, doc_id, prompt, reference_answer, explanation, ease_factor, interval_days, repetitions, due_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 2.5, 0, 0, ?, ?, ?)
            """,
            (uid, goal_id, doc_id, q, a, explanation.strip()[:1200], now, now, now),
        )
        cid = cur2.lastrowid
        await db.execute("UPDATE study_goals SET updated_at = ? WHERE id = ?", (now, goal_id))
        await db.commit()
        cur3 = await db.execute("SELECT * FROM study_cards WHERE id = ?", (cid,))
        return dict(await cur3.fetchone())


async def list_cards(uid: int, goal_id: int | None = None) -> list[dict[str, Any]]:
    async with get_db() as db:
        if goal_id is not None:
            cur = await db.execute(
                """
                SELECT c.*, g.title AS goal_title
                FROM study_cards c JOIN study_goals g ON g.id = c.goal_id
                WHERE c.uid = ? AND c.goal_id = ?
                ORDER BY c.due_at ASC, c.id DESC
                """,
                (uid, goal_id),
            )
        else:
            cur = await db.execute(
                """
                SELECT c.*, g.title AS goal_title
                FROM study_cards c JOIN study_goals g ON g.id = c.goal_id
                WHERE c.uid = ? AND g.status = 'active'
                ORDER BY c.due_at ASC, c.id DESC LIMIT 80
                """,
                (uid,),
            )
        return [dict(r) for r in await cur.fetchall()]


async def get_due_cards(uid: int, limit: int = 10) -> list[dict[str, Any]]:
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT c.*, g.title AS goal_title
            FROM study_cards c JOIN study_goals g ON g.id = c.goal_id
            WHERE c.uid = ? AND g.status = 'active' AND c.due_at <= ?
            ORDER BY c.due_at ASC LIMIT ?
            """,
            (uid, now, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def delete_card(uid: int, card_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute("DELETE FROM study_cards WHERE id = ? AND uid = ?", (card_id, uid))
        await db.commit()
        return cur.rowcount > 0


async def generate_cards_from_doc(
    uid: int,
    goal_id: int,
    doc_id: int,
    llm_router: Any,
    count: int = 3,
) -> list[dict[str, Any]]:
    doc = await knowledge.get_document(uid, doc_id)
    if not doc:
        raise ValueError("知识库资料不存在")
    count = max(1, min(5, int(count)))
    if not await llm_router.has_chat_model():
        # 无模型兜底：创建 1 张基于摘要的核心复述卡
        card = await create_card(
            uid=uid,
            goal_id=goal_id,
            prompt=f"请用自己的话复述《{doc['title']}》的核心观点与关键结论。",
            reference_answer=doc["summary"] or doc["raw_content"][:300],
            explanation=doc["raw_content"][:600],
            doc_id=doc_id,
        )
        return [card]

    prompt = [
        {
            "role": "system",
            "content": (
                f"你是个人学习陪练专家。请基于给定的中文学习资料，设计 {count} 道高质量主动回忆/费曼理解题（避免死记硬背，注重概念理解与应用）。"
                "只返回 JSON 对象：{\"cards\": [{\"prompt\": \"问题\", \"reference_answer\": \"核心参考要点(150字内)\", \"explanation\": \"通俗原理解释与常见误区(200字内)\"}]}。"
            ),
        },
        {
            "role": "user",
            "content": f"资料标题：{doc['title']}\n正文：\n{doc['raw_content'][:5000]}",
        },
    ]
    data = await llm_router.complete_json(prompt, tier="fast", timeout=35.0)
    raw_cards = data.get("cards") if isinstance(data, dict) else None
    if not isinstance(raw_cards, list) or not raw_cards:
        raise ValueError("未能从资料中生成有效学习卡")

    created: list[dict[str, Any]] = []
    for item in raw_cards[:count]:
        if not isinstance(item, dict):
            continue
        q = str(item.get("prompt") or "").strip()
        a = str(item.get("reference_answer") or "").strip()
        exp = str(item.get("explanation") or "").strip()
        if q and a:
            created.append(await create_card(uid, goal_id, q, a, exp, doc_id=doc_id))
    return created


def _next_sm2_schedule(ease: float, interval: float, reps: int, rating: int) -> tuple[float, float, int]:
    """rating: 1=忘了, 2=模糊, 3=记得, 4=熟练。返回 (new_ease, new_interval_days, new_reps)。"""
    if rating <= 1:
        return max(1.3, round(ease - 0.2, 2)), 1.0, 0
    if rating == 2:
        new_int = 1.0 if reps == 0 else max(2.0, round(interval * 1.2, 1))
        return max(1.3, round(ease - 0.1, 2)), new_int, reps + 1
    if reps == 0:
        new_int = 3.0 if rating == 3 else 5.0
    elif reps == 1:
        new_int = 7.0 if rating == 3 else 10.0
    else:
        bonus = 1.25 if rating == 4 else 1.0
        new_int = min(90.0, round(interval * ease * bonus, 1))
    delta = 0.0 if rating == 3 else 0.12
    return min(3.0, round(ease + delta, 2)), new_int, reps + 1


def _heuristic_grade(user_answer: str, reference: str) -> tuple[int, int, str]:
    ua = unicodedata.normalize("NFKC", user_answer).casefold().strip()
    ref = unicodedata.normalize("NFKC", reference).casefold().strip()
    if ua == ref:
        return 100, 4, "回答准确完整！"
    ref_chars = {c for c in ref if c.isalnum()}
    ua_chars = {c for c in ua if c.isalnum()}
    overlap = len(ref_chars & ua_chars) / max(1, len(ref_chars))
    score = int(min(95, round(overlap * 100)))
    rating = 4 if score >= 85 else 3 if score >= 65 else 2 if score >= 40 else 1
    feedback = "已核对关键词覆盖度；建议对照下方参考要点补全遗漏细节。"
    return score, rating, feedback


async def submit_card_answer(
    uid: int,
    card_id: int,
    user_answer: str,
    llm_router: Any,
    manual_rating: int | None = None,
) -> dict[str, Any]:
    clean_answer = user_answer.strip()[:2000]
    if not clean_answer:
        raise ValueError("请写下你的回答")
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM study_cards WHERE id = ? AND uid = ?", (card_id, uid))
        card = await cur.fetchone()
    if not card:
        raise ValueError("学习卡不存在")

    score, rating, feedback = _heuristic_grade(clean_answer, card["reference_answer"])
    follow_up = ""
    if await llm_router.has_chat_model():
        prompt = [
            {
                "role": "system",
                "content": (
                    "你是苏格拉底式学习陪练私教。请按语义理解而非死板字面匹配，给用户的回答打分并给简明精准反馈。"
                    "只返回 JSON 对象：{\"score\": 0到100整数, \"rating\": 1(忘了)|2(模糊)|3(记得)|4(熟练), "
                    "\"feedback\": \"指出答对的点与遗漏的盲区(160字内)\", \"follow_up\": \"一个引发更深思考的简短追问(60字内)\"}。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"题目：{card['prompt']}\n"
                    f"参考要点：{card['reference_answer']}\n"
                    f"用户回答：{clean_answer}"
                ),
            },
        ]
        try:
            res = await llm_router.complete_json(prompt, tier="fast", timeout=25.0)
            score = max(0, min(100, int(res.get("score", score))))
            rating = max(1, min(4, int(res.get("rating", rating))))
            feedback = str(res.get("feedback") or feedback).strip()[:500]
            follow_up = str(res.get("follow_up") or "").strip()[:200]
        except Exception:
            pass

    if manual_rating is not None and 1 <= int(manual_rating) <= 4:
        rating = int(manual_rating)

    new_ease, new_interval, new_reps = _next_sm2_schedule(
        float(card["ease_factor"]),
        float(card["interval_days"]),
        int(card["repetitions"]),
        rating,
    )
    now = int(time.time())
    next_due = now + int(new_interval * 86400)

    async with get_db() as db:
        await db.execute(
            """
            UPDATE study_cards
            SET ease_factor = ?, interval_days = ?, repetitions = ?, due_at = ?, last_score = ?, updated_at = ?
            WHERE id = ? AND uid = ?
            """,
            (new_ease, new_interval, new_reps, next_due, score, now, card_id, uid),
        )
        await db.execute(
            """
            INSERT INTO study_reviews(uid, card_id, user_answer, score, feedback, rating, reviewed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (uid, card_id, clean_answer, score, feedback, rating, now),
        )
        await db.commit()

    return {
        "card_id": card_id,
        "score": score,
        "rating": rating,
        "feedback": feedback,
        "follow_up": follow_up,
        "reference_answer": card["reference_answer"],
        "explanation": card["explanation"],
        "next_interval_days": new_interval,
        "next_due_at": next_due,
    }
