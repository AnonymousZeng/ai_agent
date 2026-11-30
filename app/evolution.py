"""V3 自我进化引擎：动态技能库（SOP 版本化与回滚）、反思错题本、睡眠期自我整理与能力缺口审计。"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from app import memory, rag
from app.db import get_db

CORRECTION_RE = re.compile(
    r"(?:^[？?！!]+$|不对|错了|搞错了|不是这样|不要这样|别这样|太乱|排版|以后记得|以后每次|下次记得|记住以后|以后不要|重新|不准确|没命中|答非所问)",
    re.I,
)


# ---------------------------------------------------------------------------
# 1. 动态技能库（Self-Evolving Skills / Playbooks，带完整版本历史与回滚）
# ---------------------------------------------------------------------------
async def list_skills(uid: int, only_enabled: bool = False) -> list[dict[str, Any]]:
    async with get_db() as db:
        sql = "SELECT * FROM agent_skills WHERE uid = ?"
        if only_enabled:
            sql += " AND enabled = 1"
        sql += " ORDER BY enabled DESC, use_count DESC, updated_at DESC"
        cur = await db.execute(sql, (uid,))
        skills = [dict(r) for r in await cur.fetchall()]
        for s in skills:
            cur2 = await db.execute(
                "SELECT version, change_note, created_at FROM skill_revisions WHERE skill_id = ? ORDER BY version DESC LIMIT 8",
                (s["id"],),
            )
            s["revisions"] = [dict(rv) for rv in await cur2.fetchall()]
    return skills


async def upsert_skill(
    uid: int,
    name: str,
    instructions: str,
    trigger_hint: str = "",
    auto_evolved: bool = False,
    change_note: str = "",
) -> dict[str, Any]:
    clean_name = name.strip()[:80]
    clean_inst = instructions.strip()[:2500]
    clean_hint = trigger_hint.strip()[:200]
    if not clean_name or not clean_inst:
        raise ValueError("技能名称与执行规范均不能为空")

    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM agent_skills WHERE uid = ? AND name = ?", (uid, clean_name))
        existing = await cur.fetchone()
        if existing:
            new_ver = int(existing["version"]) + 1
            await db.execute(
                """
                UPDATE agent_skills
                SET trigger_hint = ?, instructions = ?, version = ?, enabled = 1, auto_evolved = ?, updated_at = ?
                WHERE id = ? AND uid = ?
                """,
                (
                    clean_hint or existing["trigger_hint"],
                    clean_inst,
                    new_ver,
                    int(auto_evolved),
                    now,
                    existing["id"],
                    uid,
                ),
            )
            sid = existing["id"]
            await db.execute(
                "INSERT INTO skill_revisions(skill_id, version, instructions, change_note, created_at) VALUES (?, ?, ?, ?, ?)",
                (sid, new_ver, clean_inst, (change_note or "迭代更新")[:160], now),
            )
        else:
            cur2 = await db.execute(
                """
                INSERT INTO agent_skills(uid, name, trigger_hint, instructions, version, enabled, auto_evolved, created_at, updated_at)
                VALUES (?, ?, ?, ?, 1, 1, ?, ?, ?)
                """,
                (uid, clean_name, clean_hint, clean_inst, int(auto_evolved), now, now),
            )
            sid = cur2.lastrowid
            await db.execute(
                "INSERT INTO skill_revisions(skill_id, version, instructions, change_note, created_at) VALUES (?, 1, ?, ?, ?)",
                (sid, clean_inst, (change_note or "初始创建")[:160], now),
            )
        await db.commit()
        cur3 = await db.execute("SELECT * FROM agent_skills WHERE id = ?", (sid,))
        return dict(await cur3.fetchone())


async def rollback_skill(uid: int, skill_id: int, target_version: int | None = None) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM agent_skills WHERE id = ? AND uid = ?", (skill_id, uid))
        skill = await cur.fetchone()
        if not skill:
            raise ValueError("技能不存在")
        if target_version is None:
            cur2 = await db.execute(
                "SELECT * FROM skill_revisions WHERE skill_id = ? AND version < ? ORDER BY version DESC LIMIT 1",
                (skill_id, skill["version"]),
            )
        else:
            cur2 = await db.execute(
                "SELECT * FROM skill_revisions WHERE skill_id = ? AND version = ?",
                (skill_id, target_version),
            )
        rev = await cur2.fetchone()
        if not rev:
            raise ValueError("没有可回滚的历史版本")
        now = int(time.time())
        new_ver = int(skill["version"]) + 1
        await db.execute(
            "UPDATE agent_skills SET instructions = ?, version = ?, updated_at = ? WHERE id = ? AND uid = ?",
            (rev["instructions"], new_ver, now, skill_id, uid),
        )
        await db.execute(
            "INSERT INTO skill_revisions(skill_id, version, instructions, change_note, created_at) VALUES (?, ?, ?, ?, ?)",
            (skill_id, new_ver, rev["instructions"], f"回滚至 v{rev['version']}", now),
        )
        await db.commit()
        cur3 = await db.execute("SELECT * FROM agent_skills WHERE id = ?", (skill_id,))
        return dict(await cur3.fetchone())


async def toggle_skill(uid: int, skill_id: int, enabled: bool) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute(
            "UPDATE agent_skills SET enabled = ?, updated_at = ? WHERE id = ? AND uid = ?",
            (int(enabled), int(time.time()), skill_id, uid),
        )
        await db.commit()
        if cur.rowcount == 0:
            return None
        cur2 = await db.execute("SELECT * FROM agent_skills WHERE id = ?", (skill_id,))
        return dict(await cur2.fetchone())


async def delete_skill(uid: int, skill_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute("DELETE FROM agent_skills WHERE id = ? AND uid = ?", (skill_id, uid))
        await db.commit()
        return cur.rowcount > 0


async def select_relevant_skills(uid: int, query_text: str, limit: int = 3) -> list[dict[str, Any]]:
    """按对话内容与触发词语义重合度，动态挂载最相关的个人技能 SOP。"""
    skills = await list_skills(uid, only_enabled=True)
    if not skills:
        return []
    q_tokens = set(rag.tokenize_for_fts(query_text).split())
    scored: list[tuple[int, dict[str, Any]]] = []
    for s in skills:
        hint = (s.get("trigger_hint") or "").strip()
        if hint in ("*", "全局", "all", "always"):
            scored.append((100, s))
            continue
        s_tokens = set(rag.tokenize_for_fts(f"{s['name']} {hint}").split())
        overlap = len(q_tokens & s_tokens)
        if overlap > 0:
            scored.append((overlap, s))
    scored.sort(key=lambda x: (-x[0], -x[1]["use_count"]))
    chosen = [s for _, s in scored[:limit]]
    if chosen:
        now = int(time.time())
        async with get_db() as db:
            for s in chosen:
                await db.execute(
                    "UPDATE agent_skills SET use_count = use_count + 1, last_used_at = ? WHERE id = ?",
                    (now, s["id"]),
                )
            await db.commit()
    return chosen


def format_skills_for_prompt(skills: list[dict[str, Any]]) -> str:
    if not skills:
        return ""
    blocks = []
    for s in skills:
        blocks.append(f"#### 技能《{s['name']}》(v{s['version']})\n{s['instructions']}")
    return "\n\n### 本轮已激活的个人专属技能 SOP（请严格遵循）\n" + "\n\n".join(blocks)


# ---------------------------------------------------------------------------
# 2. 反思错题本与能力缺口（Reflexion）
# ---------------------------------------------------------------------------
async def record_reflection(
    uid: int,
    source_type: str,
    trigger_summary: str,
    lesson: str,
    root_cause: str = "",
    capability_gap: str = "",
    applied_skill_id: int | None = None,
) -> dict[str, Any]:
    clean_lesson = lesson.strip()[:500]
    if not clean_lesson:
        raise ValueError("反思教训不能为空")
    st = source_type if source_type in ("tool_error", "user_undo", "user_correction", "nightly") else "tool_error"
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id FROM agent_reflections WHERE uid = ? AND lesson = ? AND status = 'active'",
            (uid, clean_lesson),
        )
        dup = await cur.fetchone()
        if dup:
            cur2 = await db.execute("SELECT * FROM agent_reflections WHERE id = ?", (dup["id"],))
            return dict(await cur2.fetchone())

        cur3 = await db.execute(
            """
            INSERT INTO agent_reflections(uid, source_type, trigger_summary, root_cause, lesson, capability_gap, applied_skill_id, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (
                uid,
                st,
                trigger_summary.strip()[:240],
                root_cause.strip()[:300],
                clean_lesson,
                capability_gap.strip()[:240],
                applied_skill_id,
                now,
            ),
        )
        rid = cur3.lastrowid
        await db.commit()
        cur4 = await db.execute("SELECT * FROM agent_reflections WHERE id = ?", (rid,))
        return dict(await cur4.fetchone())


async def list_reflections(uid: int, status: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    async with get_db() as db:
        if status in ("active", "applied", "dismissed"):
            cur = await db.execute(
                "SELECT * FROM agent_reflections WHERE uid = ? AND status = ? ORDER BY created_at DESC LIMIT ?",
                (uid, status, limit),
            )
        else:
            cur = await db.execute(
                "SELECT * FROM agent_reflections WHERE uid = ? ORDER BY created_at DESC LIMIT ?",
                (uid, limit),
            )
        return [dict(r) for r in await cur.fetchall()]


async def update_reflection_status(uid: int, reflection_id: int, status: str) -> bool:
    if status not in ("active", "applied", "dismissed"):
        raise ValueError("状态无效")
    async with get_db() as db:
        cur = await db.execute(
            "UPDATE agent_reflections SET status = ? WHERE id = ? AND uid = ?",
            (status, reflection_id, uid),
        )
        await db.commit()
        return cur.rowcount > 0


async def format_reflections_for_prompt(uid: int, limit: int = 6) -> str:
    items = await list_reflections(uid, status="active", limit=limit)
    if not items:
        return ""
    lines = [f"- {r['lesson']}" for r in items]
    return "\n\n### 近期自我反思与避坑准则（务必避免重犯）\n" + "\n".join(lines)


async def reflect_on_turn(
    uid: int,
    user_text: str,
    assistant_text: str,
    tool_trace: list[dict[str, Any]],
    llm_router: Any,
) -> dict[str, Any] | None:
    """当一轮对话中出现工具失败或用户明显纠正/质疑时，自动触发后台反思并沉淀教训或更新技能。"""
    failed_tools = [t for t in tool_trace if not t.get("ok", True)]
    is_correction = bool(CORRECTION_RE.search(user_text or ""))
    if not failed_tools and not is_correction:
        return None
    if not await llm_router.has_chat_model():
        if failed_tools:
            return await record_reflection(
                uid=uid,
                source_type="tool_error",
                trigger_summary=f"工具 {failed_tools[0]['name']} 执行异常",
                root_cause=str(failed_tools[0].get("summary") or "")[:200],
                lesson=f"调用 {failed_tools[0]['name']} 失败时应检查参数或改用替代工具。",
            )
        return None

    source_type = "tool_error" if failed_tools else "user_correction"
    trace_str = json.dumps(tool_trace, ensure_ascii=False)[:1200]
    prompt = [
        {
            "role": "system",
            "content": (
                "你是智能体的元认知反思引擎。请分析本轮交互中出现的工具报错、质量缺陷或用户纠正，提炼一条可复用的改进规则。"
                "如果用户明确提出了长期工作流/排版/偏好规范，还可以附带一条待写入/更新的技能 SOP。"
                "只返回 JSON：{\"worthy\": true|false, \"root_cause\": \"简明根因\", \"lesson\": \"下次如何做得更好(100字内)\", "
                "\"capability_gap\": \"是否缺少某类工具/数据源(没有则留空)\", "
                "\"skill\": null 或 {\"name\": \"技能名\", \"trigger_hint\": \"触发词或全局\", \"instructions\": \"精炼执行步骤\"}}。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"触发类型：{source_type}\n"
                f"用户输入：{user_text[:600]}\n"
                f"工具轨迹：{trace_str}\n"
                f"助手回复：{assistant_text[:800]}"
            ),
        },
    ]
    try:
        res = await llm_router.complete_json(prompt, tier="fast", timeout=25.0)
        if not isinstance(res, dict) or not res.get("worthy"):
            return None
        skill_id = None
        skill_obj = res.get("skill")
        if isinstance(skill_obj, dict) and skill_obj.get("name") and skill_obj.get("instructions"):
            saved_skill = await upsert_skill(
                uid=uid,
                name=str(skill_obj["name"]),
                trigger_hint=str(skill_obj.get("trigger_hint") or "全局"),
                instructions=str(skill_obj["instructions"]),
                auto_evolved=True,
                change_note=f"来自反思自动进化：{str(res.get('lesson') or '')[:60]}",
            )
            skill_id = saved_skill["id"]
        return await record_reflection(
            uid=uid,
            source_type=source_type,
            trigger_summary=user_text[:120],
            root_cause=str(res.get("root_cause") or ""),
            lesson=str(res.get("lesson") or ""),
            capability_gap=str(res.get("capability_gap") or ""),
            applied_skill_id=skill_id,
        )
    except Exception:
        return None


async def reflect_on_undo(uid: int, action_summary: str, tool_name: str) -> dict[str, Any]:
    """用户点击撤销 L1 动作时，立刻记录一次隐式负反馈。"""
    return await record_reflection(
        uid=uid,
        source_type="user_undo",
        trigger_summary=f"用户撤销了：{action_summary[:120]}",
        root_cause=f"自动调用 {tool_name} 的时机或内容不符合用户预期",
        lesson=f"调用 {tool_name} 前先核对用户是否真的要求落库，参数不确定时先简明确认。",
    )


# ---------------------------------------------------------------------------
# 3. 睡眠期自主整理与进化任务（Nightly / Manual Self-Evolution）
# ---------------------------------------------------------------------------
async def list_evolution_runs(uid: int, limit: int = 12) -> list[dict[str, Any]]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM evolution_runs WHERE uid = ? ORDER BY created_at DESC LIMIT ?",
            (uid, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


async def run_self_evolution(
    uid: int,
    llm_router: Any,
    run_type: str = "manual",
) -> dict[str, Any]:
    """执行一次完整的自我整理与进化：记忆去重提纯 + 反思升级技能 + 能力缺口审计。"""
    since = int(time.time()) - 7 * 86400
    async with get_db() as db:
        cur_m = await db.execute(
            "SELECT role, content, tool_trace FROM chat_messages WHERE uid = ? AND created_at >= ? ORDER BY id DESC LIMIT 30",
            (uid, since),
        )
        recent_msgs = list(reversed([dict(r) for r in await cur_m.fetchall()]))
    mems = await memory.list_memories(uid, limit=50)
    skills = await list_skills(uid)
    reflections = await list_reflections(uid, status="active", limit=20)

    memories_merged = 0
    skills_updated = 0
    gaps: list[str] = [r["capability_gap"] for r in reflections if r.get("capability_gap")]
    summary = ""

    if await llm_router.has_chat_model() and (recent_msgs or reflections or len(mems) >= 3):
        mem_txt = "\n".join(f"#{m['id']} [{m['kind']}] {m['content']}" for m in mems)
        ref_txt = "\n".join(f"#{r['id']} [{r['source_type']}] {r['lesson']} (缺口:{r['capability_gap'] or '无'})" for r in reflections)
        skill_txt = "\n".join(f"《{s['name']}》v{s['version']}({s['trigger_hint']}): {s['instructions'][:200]}" for s in skills)
        conv_txt = "\n".join(f"{m['role']}: {m['content'][:220]}" for m in recent_msgs[-16:])

        prompt = [
            {
                "role": "system",
                "content": (
                    "你是个人智能体的「睡眠期自我进化引擎」。请审视近期对话、长期记忆、现有技能和反思错题本，输出可落地的自我优化方案。\n"
                    "只返回 JSON 对象：\n"
                    "{\n"
                    "  \"summary\": \"本次自我进化总结（120字内）\",\n"
                    "  \"delete_memory_ids\": [确认完全重复或过时、需清理的旧记忆ID数组],\n"
                    "  \"add_memories\": [{\"kind\": \"preference|fact|goal|principle\", \"content\": \"合并提纯后的新记忆\"}],\n"
                    "  \"upsert_skills\": [{\"name\": \"技能名\", \"trigger_hint\": \"触发场景关键词或全局\", \"instructions\": \"清晰可执行SOP\", \"change_note\": \"进化原因\"}],\n"
                    "  \"mark_applied_reflection_ids\": [已被吸收到技能中的反思ID数组],\n"
                    "  \"capability_gaps\": [\"发现的系统级能力缺口说明\"]\n"
                    "}\n"
                    "宁缺毋滥，没有必要修改时返回空数组，不要删除仍有价值的记忆。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"现有长期记忆：\n{mem_txt or '无'}\n\n"
                    f"现有技能库：\n{skill_txt or '无'}\n\n"
                    f"待吸收反思：\n{ref_txt or '无'}\n\n"
                    f"近7天对话节选：\n{conv_txt or '无'}"
                ),
            },
        ]
        try:
            plan = await llm_router.complete_json(prompt, tier="strong", timeout=45.0)
            if isinstance(plan, dict):
                summary = str(plan.get("summary") or "").strip()[:500]
                for mid in plan.get("delete_memory_ids") or []:
                    if isinstance(mid, int):
                        if await memory.delete_memory(uid, mid):
                            memories_merged += 1
                for nm in (plan.get("add_memories") or [])[:4]:
                    if isinstance(nm, dict) and nm.get("content"):
                        await memory.add_memory(uid, str(nm["content"]), kind=str(nm.get("kind") or "fact"))
                        memories_merged += 1
                for sk in (plan.get("upsert_skills") or [])[:3]:
                    if isinstance(sk, dict) and sk.get("name") and sk.get("instructions"):
                        await upsert_skill(
                            uid=uid,
                            name=str(sk["name"]),
                            trigger_hint=str(sk.get("trigger_hint") or "全局"),
                            instructions=str(sk["instructions"]),
                            auto_evolved=True,
                            change_note=str(sk.get("change_note") or "睡眠期自动进化"),
                        )
                        skills_updated += 1
                for rid in plan.get("mark_applied_reflection_ids") or []:
                    if isinstance(rid, int):
                        await update_reflection_status(uid, rid, "applied")
                for g in plan.get("capability_gaps") or []:
                    gs = str(g).strip()
                    if gs and gs not in gaps:
                        gaps.append(gs)
        except Exception as exc:
            summary = f"自我进化模型分析跳过（{exc}），已完成基础巡检。"

    if not summary:
        summary = f"巡检了 {len(mems)} 条记忆、{len(skills)} 项技能与 {len(reflections)} 条反思，当前运行状态良好。"

    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO evolution_runs(uid, run_type, summary, memories_merged, skills_updated, gaps_found, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (uid, run_type, summary, memories_merged, skills_updated, len(gaps), now),
        )
        run_id = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT * FROM evolution_runs WHERE id = ?", (run_id,))
        record = dict(await cur2.fetchone())

    record["capability_gaps"] = gaps[:6]
    return record
