"""原生 Tool Calling 工具注册表（V2 全场景 + 主动后台任务 + 联网搜索 + 飞书触达）与 L0/L1/L2 风险分级执行。"""
from __future__ import annotations

import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from app import artifacts, autonomous, evolution, market, memory, sandbox, search
from app.channels import feishu
from app.db import get_db
from app.domains import health, invest, knowledge, monitors, profiles, reminders, study


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    risk_level: str  # L0 (read), L1 (light write + undoable), L2 (confirm required)
    handler: Callable[[int, dict[str, Any], Any], Awaitable[dict[str, Any]]]

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


# --- 知识与联网工具 ---
async def _tool_search_knowledge(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    limit = max(1, min(8, int(args.get("limit") or 5)))
    source_type = args.get("source_type")
    hits = await knowledge.search_knowledge(
        uid=uid,
        query=query,
        limit=limit,
        source_type=source_type if source_type in ("note", "url", "markdown", "digest") else None,
        llm_router=ctx["llm_router"],
    )
    citations = [
        {
            "ref": h["ref"],
            "doc_id": h["doc_id"],
            "title": h["title"],
            "source_type": h["source_type"],
            "source_url": h["source_url"],
            "snippet": h["content"][:220],
            "match_modes": h["match_modes"],
        }
        for h in hits
    ]
    ctx["citations"].extend(citations)
    return {
        "summary": f"检索到 {len(hits)} 条相关知识片段",
        "data": {
            "count": len(hits),
            "results": [
                {
                    "ref": h["ref"],
                    "doc_id": h["doc_id"],
                    "title": h["title"],
                    "source_url": h["source_url"],
                    "tags": h["tags"],
                    "excerpt": h["content"],
                }
                for h in hits
            ],
        },
    }


async def _tool_web_search(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "").strip()
    count = max(1, min(8, int(args.get("count") or 5)))
    hits = await search.web_search(query, count=count)
    return {"summary": f"联网搜索「{query[:24]}」返回 {len(hits)} 条结果", "data": {"results": hits}}


async def _tool_get_stock_quotes(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    symbols = args.get("stocks") or []
    if isinstance(symbols, str):
        symbols = [s for s in symbols.replace("，", ",").split(",") if s.strip()]
    res = await market.get_stock_quotes(list(symbols))
    return {
        "summary": f"已获取 {len(res['quotes'])} 只股票的实时行情",
        "data": res,
    }


async def _tool_get_stock_news(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    stock = str(args.get("stock") or "").strip()
    res = await market.get_stock_news_and_announcements(
        stock,
        news_limit=max(1, min(8, int(args.get("news_limit") or 4))),
        ann_limit=max(1, min(8, int(args.get("ann_limit") or 4))),
    )
    if "error" in res:
        return {"summary": res["error"], "data": res}
    name = (res.get("quote") or {}).get("name") or stock
    return {
        "summary": f"已获取「{name}」实时行情、{len(res['news'])} 条新闻研报与 {len(res['announcements'])} 条官方公告",
        "data": res,
    }


async def _tool_get_document(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    doc = await knowledge.get_document(uid, int(args["doc_id"]))
    if not doc:
        return {"summary": "未找到该文档", "data": {"error": "文档不存在"}}
    return {
        "summary": f"已读取《{doc['title']}》",
        "data": {
            "id": doc["id"],
            "title": doc["title"],
            "source_url": doc["source_url"],
            "tags": doc["tags"],
            "summary": doc["summary"],
            "content": doc["raw_content"][:8000],
        },
    }


async def _tool_save_note(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    doc = await knowledge.ingest_document(
        uid=uid,
        title=str(args.get("title") or "").strip(),
        content=str(args.get("content") or "").strip(),
        source_type="note",
        tags=str(args.get("tags") or ""),
        llm_router=ctx["llm_router"],
    )
    return {
        "summary": f"已保存知识笔记《{doc['title']}》",
        "undo_payload": {"kind": "delete_document", "doc_id": doc["id"]},
        "data": {"id": doc["id"], "title": doc["title"], "tags": doc["tags"], "summary": doc["summary"]},
    }


async def _tool_ingest_url(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    doc = await knowledge.ingest_url(
        uid=uid,
        url=str(args.get("url") or "").strip(),
        tags=str(args.get("tags") or ""),
        title_override=str(args.get("title") or ""),
        llm_router=ctx["llm_router"],
    )
    return {
        "summary": f"已抓取并沉淀网页《{doc['title']}》（{doc['chunk_count']} 段索引）",
        "undo_payload": {"kind": "delete_document", "doc_id": doc["id"]},
        "data": {"id": doc["id"], "title": doc["title"], "source_url": doc["source_url"], "summary": doc["summary"]},
    }


async def _tool_delete_doc(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    deleted = await knowledge.delete_document(uid, int(args["doc_id"]))
    if not deleted:
        return {"summary": "文档不存在", "data": {"deleted": False}}
    return {"summary": f"已删除知识资料《{deleted['title']}》", "data": {"deleted": True, "id": deleted["id"]}}


# --- 主动智能引擎工具（后台深度调研 / 定时任务 / 信息雷达 / 飞书推送）---
async def _tool_start_deep_research(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    title = str(args.get("title") or args.get("goal") or "深度调研").strip()[:80]
    goal = str(args.get("goal") or title).strip()
    notify = bool(args.get("notify_feishu", True))
    task = await autonomous.start_background_task(
        uid=uid,
        task_type="deep_research",
        title=title,
        goal=goal,
        llm_router=ctx["llm_router"],
        notify_feishu=notify,
    )
    return {
        "summary": f"已启动后台深度调研任务《{title}》，完成后自动入库并推送飞书",
        "data": {"task_id": task["id"], "status": task["status"], "title": task["title"]},
    }


async def _tool_run_briefing(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    focus = str(args.get("focus") or "").strip()
    task = await autonomous.start_background_task(
        uid=uid,
        task_type="briefing",
        title="主动晨报与巡检",
        goal=focus or "生成今日主动晨报",
        llm_router=ctx["llm_router"],
        notify_feishu=bool(args.get("notify_feishu", True)),
    )
    return {"summary": "已在后台启动主动晨报巡检，完成后自动推送至消息中心与飞书", "data": {"task_id": task["id"]}}


async def _tool_create_scheduled_job(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    job = await autonomous.create_scheduled_job(
        uid=uid,
        name=str(args.get("name") or "定时主动任务"),
        job_type=str(args.get("job_type") or "briefing"),
        cron_expr=str(args.get("cron_expr") or "30 7 * * *"),
        prompt=str(args.get("prompt") or ""),
        notify_feishu=bool(args.get("notify_feishu", True)),
    )
    return {
        "summary": f"已创建定时任务「{job['name']}」（Cron: {job['cron_expr']}）",
        "undo_payload": {"kind": "delete_scheduled_job", "job_id": job["id"]},
        "data": job,
    }


async def _tool_add_watch_source(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    src = await autonomous.add_watch_source(
        uid=uid,
        kind=str(args.get("kind") or "keyword"),
        name=str(args.get("name") or ""),
        target=str(args.get("target") or ""),
        topic=str(args.get("topic") or "general"),
    )
    return {
        "summary": f"已订阅信息雷达「{src['name']}」",
        "undo_payload": {"kind": "delete_watch_source", "source_id": src["id"]},
        "data": src,
    }


async def _tool_send_feishu(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    title = str(args.get("title") or "合家 AI 提醒").strip()
    body = str(args.get("content") or "").strip()
    res = await feishu.send_feishu_card(uid, title, body, color=str(args.get("color") or "green"))
    if not res.get("sent"):
        return {"summary": "未推送飞书（尚未启用飞书 Webhook）", "data": res}
    return {"summary": f"已向飞书推送卡片《{title}》", "data": res}


# --- 健康与小朋友健康档案工具 ---
async def _tool_log_health(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    entry = await health.log_health(
        uid=uid,
        day=args.get("day"),
        sleep_hours=args.get("sleep_hours"),
        energy=args.get("energy"),
        mood=str(args.get("mood") or ""),
        habits=args.get("habits") if isinstance(args.get("habits"), list) else [],
        metrics=args.get("metrics") if isinstance(args.get("metrics"), dict) else {},
        note=str(args.get("note") or ""),
    )
    parts = [entry["day"]]
    if entry["sleep_hours"] is not None:
        parts.append(f"睡眠 {entry['sleep_hours']}h")
    if entry["energy"] is not None:
        parts.append(f"精力 {entry['energy']}/5")
    if entry["habits"]:
        parts.append("习惯：" + "、".join(entry["habits"]))
    return {
        "summary": "已记录健康状态：" + " · ".join(parts),
        "undo_payload": {"kind": "delete_health_log", "log_id": entry["id"]},
        "data": entry,
    }


async def _tool_health_trends(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    report = await health.health_analytics(uid=uid, days=int(args.get("days") or 14))
    return {"summary": f"已分析近 {report['days']} 天健康趋势（记录 {report['recorded_days']} 天）", "data": report}


async def _tool_upsert_health_profile(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    prof = await profiles.upsert_profile(
        uid=uid,
        name=str(args.get("name") or ""),
        relation=str(args.get("relation") or "child"),
        birth_date=str(args.get("birth_date") or ""),
        blood_type=str(args.get("blood_type") or ""),
        allergies=str(args.get("allergies") or ""),
        notes=str(args.get("notes") or ""),
    )
    return {"summary": f"已保存健康档案「{prof['name']}」", "data": prof}


async def _tool_log_health_event(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    profile_id = args.get("profile_id")
    profile_name = str(args.get("profile_name") or "").strip()
    if profile_id is None and profile_name:
        all_profs = await profiles.list_profiles(uid)
        matched = next((p for p in all_profs if profile_name in p["name"]), None)
        if matched:
            profile_id = matched["id"]
        else:
            created_p = await profiles.upsert_profile(uid, name=profile_name, relation="child")
            profile_id = created_p["id"]
    ev = await profiles.log_health_event(
        uid=uid,
        profile_id=int(profile_id) if profile_id is not None else None,
        kind=str(args.get("kind") or "checkup"),
        title=str(args.get("title") or ""),
        event_date=args.get("event_date"),
        next_due_date=str(args.get("next_due_date") or ""),
        metrics=args.get("metrics") if isinstance(args.get("metrics"), dict) else {},
        details=str(args.get("details") or ""),
    )
    return {
        "summary": f"已记录 {ev['profile_name']} 的健康事件《{ev['title']}》",
        "undo_payload": {"kind": "delete_health_event", "event_id": ev["id"]},
        "data": ev,
    }


async def _tool_list_health_events(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    profs = await profiles.list_profiles(uid)
    events = await profiles.list_health_events(uid, limit=25)
    upcoming = await profiles.upcoming_health_events(uid, within_days=30)
    return {
        "summary": f"读取了 {len(profs)} 份健康档案与 {len(events)} 条历史健康事件",
        "data": {"profiles": profs, "events": events, "upcoming": upcoming},
    }


# --- 学习陪练工具 ---
async def _tool_create_study_goal(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    goal = await study.create_goal(
        uid=uid,
        title=str(args.get("title") or ""),
        description=str(args.get("description") or ""),
        tags=str(args.get("tags") or ""),
    )
    return {"summary": f"已建立学习目标「{goal['title']}」", "data": goal}


async def _tool_generate_study_cards(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    cards = await study.generate_cards_from_doc(
        uid=uid,
        goal_id=int(args["goal_id"]),
        doc_id=int(args["doc_id"]),
        llm_router=ctx["llm_router"],
        count=int(args.get("count") or 3),
    )
    return {"summary": f"已从知识库资料自动生成 {len(cards)} 张学习陪练卡", "data": {"cards": cards}}


async def _tool_get_due_study(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    goals = await study.list_goals(uid)
    due = await study.get_due_cards(uid, limit=8)
    return {"summary": f"当前有 {len(due)} 张到期复习学习卡", "data": {"goals": goals, "due_cards": due}}


async def _tool_submit_study_answer(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    res = await study.submit_card_answer(
        uid=uid,
        card_id=int(args["card_id"]),
        user_answer=str(args.get("user_answer") or ""),
        llm_router=ctx["llm_router"],
    )
    return {"summary": f"学习卡判分完成：{res['score']} 分，下次复习 {res['next_interval_days']} 天后", "data": res}


# --- 投资研究与复盘工具 ---
async def _tool_create_invest_thesis(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    t = await invest.create_thesis(
        uid=uid,
        name=str(args.get("name") or ""),
        symbol=str(args.get("symbol") or ""),
        status=str(args.get("status") or "watching"),
        thesis=str(args.get("thesis") or ""),
        key_assumptions=str(args.get("key_assumptions") or ""),
        invalidation_conditions=str(args.get("invalidation_conditions") or ""),
        target_review_date=str(args.get("target_review_date") or ""),
        llm_router=ctx["llm_router"],
    )
    return {
        "summary": f"已建立投资档案「{t['name']}」并完成魔鬼代言人风险质询",
        "undo_payload": {"kind": "delete_invest_thesis", "thesis_id": t["id"]},
        "data": t,
    }


async def _tool_list_invest_theses(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    items = await invest.list_theses(uid, status=args.get("status"))
    upcoming = await invest.upcoming_invest_reviews(uid, within_days=14)
    return {"summary": f"读取了 {len(items)} 条投资研究档案", "data": {"theses": items, "upcoming_reviews": upcoming}}


async def _tool_add_invest_review(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    res = await invest.add_review(
        uid=uid,
        thesis_id=int(args["thesis_id"]),
        reality_check=str(args.get("reality_check") or ""),
        triggered_invalidation=bool(args.get("triggered_invalidation", False)),
        conclusion=str(args.get("conclusion") or ""),
        lesson_learned=str(args.get("lesson_learned") or ""),
        next_review_date=str(args.get("next_review_date") or ""),
        new_status=args.get("new_status"),
    )
    return {"summary": "已保存投资复盘记录" + ("（经验已沉淀至个人原则库）" if res["saved_principle"] else ""), "data": res}


# --- 长期记忆工具 ---
async def _tool_save_memory(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    item = await memory.add_memory(
        uid=uid,
        content=str(args.get("content") or ""),
        kind=str(args.get("kind") or "fact"),
        pinned=bool(args.get("pinned", False)),
        source_session_id=ctx.get("session_id"),
    )
    return {
        "summary": f"已记住长期信息：{item['content'][:48]}",
        "undo_payload": {"kind": "delete_memory", "memory_id": item["id"]},
        "data": item,
    }


async def _tool_list_memories(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    items = await memory.list_memories(uid=uid, kind=args.get("kind"), limit=30)
    return {"summary": f"读取了 {len(items)} 条个人长期记忆", "data": {"memories": items}}


async def _tool_delete_memory(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    deleted = await memory.delete_memory(uid, int(args["memory_id"]))
    if not deleted:
        return {"summary": "记忆不存在", "data": {"deleted": False}}
    return {"summary": f"已删除长期记忆：{deleted['content'][:40]}", "data": {"deleted": True}}


# --- V3 自我进化引擎与计算沙箱工具 ---
async def _tool_upsert_skill(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    sk = await evolution.upsert_skill(
        uid=uid,
        name=str(args.get("name") or ""),
        trigger_hint=str(args.get("trigger_hint") or "全局"),
        instructions=str(args.get("instructions") or ""),
        auto_evolved=True,
        change_note=str(args.get("change_note") or "对话沉淀技能"),
    )
    return {
        "summary": f"已沉淀/升级个人技能《{sk['name']}》(v{sk['version']})",
        "undo_payload": {"kind": "delete_skill", "skill_id": sk["id"]},
        "data": sk,
    }


async def _tool_list_skills(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    items = await evolution.list_skills(uid)
    return {"summary": f"当前掌握 {len(items)} 项个人专属技能 SOP", "data": {"skills": items}}


async def _tool_record_reflection(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    ref = await evolution.record_reflection(
        uid=uid,
        source_type="user_correction",
        trigger_summary=str(args.get("trigger_summary") or "主动反思"),
        root_cause=str(args.get("root_cause") or ""),
        lesson=str(args.get("lesson") or ""),
        capability_gap=str(args.get("capability_gap") or ""),
    )
    return {"summary": f"已记录自我反思教训：{ref['lesson'][:42]}", "data": ref}


async def _tool_run_python(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    res = await sandbox.run_python_analysis(
        code=str(args.get("code") or ""),
        data=args.get("data"),
        timeout=8.0,
    )
    if not res["ok"]:
        return {"summary": f"Python 计算执行出错：{res.get('error', '')[:80]}", "data": res}
    return {"summary": "已完成受控 Python 精确计算与数据分析", "data": res}


async def _tool_trigger_evolution(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    run = await evolution.run_self_evolution(uid, ctx["llm_router"], run_type="manual")
    return {
        "summary": f"自我进化整理完成：合并记忆 {run['memories_merged']} 条，升级技能 {run['skills_updated']} 项",
        "data": run,
    }


# --- V4 线上办公文档交付工具（PPT / Word / Excel）---
async def _tool_generate_ppt(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    file_info = await artifacts.create_ppt(
        uid=uid,
        title=str(args.get("title") or "演示文稿"),
        subtitle=str(args.get("subtitle") or ""),
        slides=args.get("slides") if isinstance(args.get("slides"), list) else [],
        theme=str(args.get("theme") or "business"),
        author=str(args.get("author") or ""),
        session_id=ctx.get("session_id"),
    )
    ctx.setdefault("files", []).append(file_info)
    return {
        "summary": f"已生成 PPT《{file_info['filename']}》（{file_info['summary']}）",
        "undo_payload": {"kind": "delete_file", "file_id": file_info["id"]},
        "file": file_info,
        "data": file_info,
    }


async def _tool_generate_docx(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    file_info = await artifacts.create_docx(
        uid=uid,
        title=str(args.get("title") or "汇报文档"),
        subtitle=str(args.get("subtitle") or ""),
        executive_summary=str(args.get("executive_summary") or ""),
        sections=args.get("sections") if isinstance(args.get("sections"), list) else None,
        markdown_body=str(args.get("markdown_body") or ""),
        author=str(args.get("author") or ""),
        session_id=ctx.get("session_id"),
    )
    ctx.setdefault("files", []).append(file_info)
    return {
        "summary": f"已生成 Word 文档《{file_info['filename']}》（{file_info['summary']}）",
        "undo_payload": {"kind": "delete_file", "file_id": file_info["id"]},
        "file": file_info,
        "data": file_info,
    }


async def _tool_generate_xlsx(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    file_info = await artifacts.create_xlsx(
        uid=uid,
        title=str(args.get("title") or "数据表格"),
        sheets=args.get("sheets") if isinstance(args.get("sheets"), list) else [],
        session_id=ctx.get("session_id"),
    )
    ctx.setdefault("files", []).append(file_info)
    return {
        "summary": f"已生成 Excel 表格《{file_info['filename']}》（{file_info['summary']}）",
        "undo_payload": {"kind": "delete_file", "file_id": file_info["id"]},
        "file": file_info,
        "data": file_info,
    }


async def _tool_list_files(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    files = await artifacts.list_files(uid, limit=20)
    return {"summary": f"共有 {len(files)} 份已生成的办公文件", "data": {"files": files}}


async def _tool_create_reminder(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    item = await reminders.create_reminder(
        uid=uid,
        title=str(args.get("title") or "").strip(),
        due_at=str(args.get("due_at") or "").strip(),
        note=str(args.get("note") or "").strip(),
        priority=str(args.get("priority") or "normal"),
        notify_feishu=bool(args.get("notify_feishu", True)),
    )
    return {
        "summary": f"已设提醒「{item['title']}」（{item['due_label']}）",
        "data": item,
        "undo_payload": {"kind": "delete_reminder", "reminder_id": item["id"]},
    }


async def _tool_list_reminders(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    status = str(args.get("status") or "pending")
    items = await reminders.list_reminders(uid, status=status, limit=30)
    return {"summary": f"共有 {len(items)} 条提醒/待办事项", "data": {"reminders": items}}


async def _tool_complete_reminder(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    rid = int(args["reminder_id"])
    done = bool(args.get("done", True))
    item = await reminders.toggle_reminder_status(uid, rid, done=done)
    if not item:
        return {"summary": "未找到该提醒事项", "data": {"error": "提醒不存在"}}
    return {
        "summary": f"已将「{item['title']}」标记为{'已完成' if done else '待办'}",
        "data": item,
    }


async def _tool_generate_html_report(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    info = await artifacts.create_html_report(
        uid=uid,
        title=str(args.get("title") or "可视化分析报告"),
        subtitle=str(args.get("subtitle") or ""),
        executive_summary=str(args.get("executive_summary") or ""),
        metrics=args.get("metrics") or [],
        sections=args.get("sections") or [],
        session_id=ctx.get("session_id"),
    )
    ctx.setdefault("files", []).append(info)
    return {
        "summary": f"已生成交互式 HTML 报告《{info['filename']}》（支持网页在线预览与筛选排序）",
        "data": info,
        "file": info,
        "undo_payload": {"kind": "delete_file", "file_id": info["id"]},
    }


async def _tool_run_multi_agent_project(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    title = str(args.get("title") or "").strip()[:80] or "多Agent协同项目"
    goal = str(args.get("goal") or title).strip()
    notify_feishu = bool(args.get("notify_feishu", True))
    task = await autonomous.start_background_task(
        uid=uid,
        task_type="multi_agent",
        title=title,
        goal=goal,
        llm_router=ctx["llm_router"],
        notify_feishu=notify_feishu,
    )
    return {
        "summary": f"已启动多 Agent 专家协同流水线「{title}」（规划→并行专家→独立质检→可视化交付）",
        "data": {"task_id": task["id"], "status": task["status"], "title": task["title"]},
    }


async def _tool_create_watch_rule(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    cond: dict[str, Any] = {}
    for k in ("pct_threshold", "price_above", "price_below", "keywords"):
        if args.get(k) not in (None, "", []):
            cond[k] = args[k]
    rule = await monitors.create_watch_rule(
        uid=uid,
        name=str(args.get("name") or "").strip(),
        rule_type=str(args.get("rule_type") or "stock_move"),
        target=str(args.get("target") or "").strip(),
        condition=cond,
        cooldown_minutes=int(args.get("cooldown_minutes") or 180),
        notify_feishu=bool(args.get("notify_feishu", True)),
    )
    return {
        "summary": f"已创建事件预警规则「{rule['name']}」({rule['rule_type']})",
        "data": rule,
        "undo_payload": {"kind": "delete_watch_rule", "rule_id": rule["id"]},
    }


async def _tool_list_watch_rules(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    rules = await monitors.list_watch_rules(uid)
    return {"summary": f"共有 {len(rules)} 条事件异动守望规则", "data": {"rules": rules}}


async def _tool_check_watch_rules_now(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    alerts = await monitors.evaluate_watch_rules(ctx.get("llm_router"), uid=uid, force=True)
    return {"summary": f"已完成即时巡检，触发 {len(alerts)} 条预警", "data": {"alerts": alerts}}


async def _tool_setup_autopilot(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    b_time = str(args.get("briefing_time") or "08:00").strip()
    res = await autonomous.setup_personal_autopilot(uid, briefing_time=b_time)
    return {"summary": res["summary"], "data": res}


async def _tool_enable_tool_domains(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    raw_domains = args.get("domains") or []
    if isinstance(raw_domains, str):
        raw_domains = [d.strip() for d in raw_domains.replace("，", ",").split(",") if d.strip()]
    valid = [d for d in raw_domains if d in TOOL_DOMAINS and d != "core"]
    active = ctx.setdefault("active_domains", set())
    active.update(valid)
    unlocked = []
    for dom in valid:
        for tname in TOOL_DOMAINS[dom]:
            spec = TOOL_REGISTRY.get(tname)
            if spec:
                unlocked.append({"name": tname, "description": spec.description[:90]})
    return {
        "summary": f"已加载工具域：{', '.join(valid) or '无新增'}（新增 {len(unlocked)} 个工具）",
        "data": {"enabled_domains": sorted(active), "unlocked_tools": unlocked},
    }


TOOL_REGISTRY: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in [
        ToolSpec(
            name="search_knowledge",
            description="在个人知识库中进行全文 + 语义混合检索，返回带 [1],[2] 引用编号的片段。",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                    "source_type": {"type": "string", "enum": ["note", "url", "markdown", "digest"]},
                },
                "required": ["query"],
            },
            risk_level="L0",
            handler=_tool_search_knowledge,
        ),
        ToolSpec(
            name="web_search",
            description="仅在需要实时外部新闻、近期政策变化或用户明确要求上网查询时使用。常规成熟知识（如国家免疫规划疫苗表、通用概念、基础医学/金融原理）和股票行情（请用 get_stock_quotes）禁止无脑调用此工具；单次搜索无有效结果时不要重复重试。",
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string"}, "count": {"type": "integer"}},
                "required": ["query"],
            },
            risk_level="L0",
            handler=_tool_web_search,
        ),
        ToolSpec(
            name="get_stock_quotes",
            description="批量查询 A 股 / 港股 / 美股实时股价、涨跌幅、成交额、PE/PB 和总市值。只要用户询问持仓或个股行情，务必优先调用此工具！",
            parameters={
                "type": "object",
                "properties": {
                    "stocks": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "股票名称或代码列表，例如 ['三花智控', '君正集团', '紫光股份', '000590', '北京文化']",
                    }
                },
                "required": ["stocks"],
            },
            risk_level="L0",
            handler=_tool_get_stock_quotes,
        ),
        ToolSpec(
            name="get_stock_news_and_announcements",
            description="查询单只 A 股 / 港股 / 美股的实时行情 + 最新券商研报/财经新闻 + 上市公司最新官方公告。",
            parameters={
                "type": "object",
                "properties": {
                    "stock": {"type": "string", "description": "股票名称或代码"},
                    "news_limit": {"type": "integer"},
                    "ann_limit": {"type": "integer"},
                },
                "required": ["stock"],
            },
            risk_level="L0",
            handler=_tool_get_stock_news,
        ),
        ToolSpec(
            name="get_document_detail",
            description="读取个人知识库中指定文档 ID 的完整正文。",
            parameters={"type": "object", "properties": {"doc_id": {"type": "integer"}}, "required": ["doc_id"]},
            risk_level="L0",
            handler=_tool_get_document,
        ),
        ToolSpec(
            name="save_knowledge_note",
            description="保存笔记、读书摘录或总结到个人知识库。",
            parameters={
                "type": "object",
                "properties": {"title": {"type": "string"}, "content": {"type": "string"}, "tags": {"type": "string"}},
                "required": ["title", "content"],
            },
            risk_level="L1",
            handler=_tool_save_note,
        ),
        ToolSpec(
            name="ingest_web_article",
            description="抓取公开网页正文并自动摘要建索引存入知识库。",
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string"}, "tags": {"type": "string"}, "title": {"type": "string"}},
                "required": ["url"],
            },
            risk_level="L1",
            handler=_tool_ingest_url,
        ),
        ToolSpec(
            name="delete_knowledge_doc",
            description="永久删除知识库文档（L2 高风险，需用户确认）。",
            parameters={"type": "object", "properties": {"doc_id": {"type": "integer"}, "reason": {"type": "string"}}, "required": ["doc_id"]},
            risk_level="L2",
            handler=_tool_delete_doc,
        ),
        ToolSpec(
            name="start_deep_research",
            description="在后台启动自主深度调研长任务：自动拆解子问题、多路联网搜集一手网页、结合用户个人/家庭档案写出带引用的可执行报告，完成后自动存入知识库并推送飞书。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "简短任务标题"},
                    "goal": {"type": "string", "description": "完整调研目标与具体要求"},
                    "notify_feishu": {"type": "boolean"},
                },
                "required": ["title", "goal"],
            },
            risk_level="L0",
            handler=_tool_start_deep_research,
        ),
        ToolSpec(
            name="run_proactive_briefing",
            description="立即在后台生成一份今日主动晨报（综合信息雷达、个人健康、小朋友复查提醒、学习到期抽考、投资复盘），完成后自动推送飞书。",
            parameters={"type": "object", "properties": {"focus": {"type": "string"}, "notify_feishu": {"type": "boolean"}}},
            risk_level="L0",
            handler=_tool_run_briefing,
        ),
        ToolSpec(
            name="create_scheduled_job",
            description="为用户创建一个长期自动运行的定时主动任务（例如每天早上 7:30 出晨报推飞书，或每周五定时调研某主题）。cron_expr 为标准 5 段表达式：分 时 日 月 周。",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "job_type": {"type": "string", "enum": ["briefing", "deep_research", "custom_goal"]},
                    "cron_expr": {"type": "string", "description": "例如 '30 7 * * *' 表示每天 07:30"},
                    "prompt": {"type": "string"},
                    "notify_feishu": {"type": "boolean"},
                },
                "required": ["name", "job_type", "cron_expr"],
            },
            risk_level="L1",
            handler=_tool_create_scheduled_job,
        ),
        ToolSpec(
            name="add_watch_source",
            description="向信息雷达添加一条持续关注的关键词或 RSS 订阅源，供每日晨报自动巡检筛选。",
            parameters={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["keyword", "rss"]},
                    "name": {"type": "string"},
                    "target": {"type": "string", "description": "关键词或 RSS 地址"},
                    "topic": {"type": "string"},
                },
                "required": ["kind", "name", "target"],
            },
            risk_level="L1",
            handler=_tool_add_watch_source,
        ),
        ToolSpec(
            name="send_feishu_notice",
            description="主动发送一条交互式 Markdown 卡片消息到用户已配置的飞书机器人。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                    "color": {"type": "string", "enum": ["green", "blue", "orange", "red"]},
                },
                "required": ["title", "content"],
            },
            risk_level="L0",
            handler=_tool_send_feishu,
        ),
        ToolSpec(
            name="log_health_entry",
            description="记录成人每日睡眠时长、精力(1-5)、情绪、习惯打卡与感受。",
            parameters={
                "type": "object",
                "properties": {
                    "day": {"type": "string"},
                    "sleep_hours": {"type": "number"},
                    "energy": {"type": "integer"},
                    "mood": {"type": "string"},
                    "habits": {"type": "array", "items": {"type": "string"}},
                    "note": {"type": "string"},
                },
            },
            risk_level="L1",
            handler=_tool_log_health,
        ),
        ToolSpec(
            name="get_health_trends",
            description="查询近 7/14/30 天成人睡眠、精力走势、习惯完成频次与规律洞察。",
            parameters={"type": "object", "properties": {"days": {"type": "integer"}}},
            risk_level="L0",
            handler=_tool_health_trends,
        ),
        ToolSpec(
            name="upsert_health_profile",
            description="创建或更新本人/小朋友/家人的基础健康档案（姓名、关系、出生日期、血型、过敏史、备注）。",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "relation": {"type": "string", "enum": ["self", "child", "partner", "parent", "other"]},
                    "birth_date": {"type": "string", "description": "YYYY-MM-DD"},
                    "blood_type": {"type": "string"},
                    "allergies": {"type": "string"},
                    "notes": {"type": "string"},
                },
                "required": ["name"],
            },
            risk_level="L1",
            handler=_tool_upsert_health_profile,
        ),
        ToolSpec(
            name="log_health_event",
            description="记录小朋友或本人的体检、疫苗接种、发烧生病、用药或身高体重生长事件，并可设置下次复查/接种日期（next_due_date）自动纳入主动提醒。",
            parameters={
                "type": "object",
                "properties": {
                    "profile_id": {"type": "integer"},
                    "profile_name": {"type": "string", "description": "成员名称，例如小朋友小名"},
                    "kind": {"type": "string", "enum": ["checkup", "vaccine", "illness", "medication", "growth"]},
                    "title": {"type": "string"},
                    "event_date": {"type": "string", "description": "YYYY-MM-DD"},
                    "next_due_date": {"type": "string", "description": "下次复查或接种日期 YYYY-MM-DD（可选）"},
                    "metrics": {"type": "object", "description": "关键数值，如 {'体温':'38.6℃','身高cm':108}"},
                    "details": {"type": "string"},
                },
                "required": ["kind", "title"],
            },
            risk_level="L1",
            handler=_tool_log_health_event,
        ),
        ToolSpec(
            name="list_health_profiles_and_events",
            description="查看家庭成员（含小朋友）健康档案、历史生病/用药/体检/疫苗事件以及未来 30 天临期复查安排。",
            parameters={"type": "object", "properties": {}},
            risk_level="L0",
            handler=_tool_list_health_events,
        ),
        ToolSpec(
            name="create_study_goal",
            description="建立一个新的个人学习目标。",
            parameters={
                "type": "object",
                "properties": {"title": {"type": "string"}, "description": {"type": "string"}, "tags": {"type": "string"}},
                "required": ["title"],
            },
            risk_level="L1",
            handler=_tool_create_study_goal,
        ),
        ToolSpec(
            name="generate_study_cards_from_doc",
            description="从知识库中指定文档自动提炼高质量主动回忆学习卡并加入间隔复习队列。",
            parameters={
                "type": "object",
                "properties": {"goal_id": {"type": "integer"}, "doc_id": {"type": "integer"}, "count": {"type": "integer"}},
                "required": ["goal_id", "doc_id"],
            },
            risk_level="L1",
            handler=_tool_generate_study_cards,
        ),
        ToolSpec(
            name="get_due_study_cards",
            description="查看学习目标与当前到期需要复习/抽考的学习卡。",
            parameters={"type": "object", "properties": {}},
            risk_level="L0",
            handler=_tool_get_due_study,
        ),
        ToolSpec(
            name="submit_study_answer",
            description="对某张学习卡提交用户的回答，进行 AI 语义判分、苏格拉底追问并自动安排下次复习间隔。",
            parameters={
                "type": "object",
                "properties": {"card_id": {"type": "integer"}, "user_answer": {"type": "string"}},
                "required": ["card_id", "user_answer"],
            },
            risk_level="L0",
            handler=_tool_submit_study_answer,
        ),
        ToolSpec(
            name="create_invest_thesis",
            description="创建一条投资标的/赛道研究档案，留存核心逻辑、关键假设、失效条件和预定复盘日，并自动生成魔鬼代言人风险质询。",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "symbol": {"type": "string"},
                    "status": {"type": "string", "enum": ["watching", "holding", "closed"]},
                    "thesis": {"type": "string"},
                    "key_assumptions": {"type": "string"},
                    "invalidation_conditions": {"type": "string"},
                    "target_review_date": {"type": "string", "description": "YYYY-MM-DD"},
                },
                "required": ["name", "thesis"],
            },
            risk_level="L1",
            handler=_tool_create_invest_thesis,
        ),
        ToolSpec(
            name="list_invest_theses",
            description="查看投资研究档案列表及临期复盘标的。",
            parameters={"type": "object", "properties": {"status": {"type": "string", "enum": ["watching", "holding", "closed"]}}},
            risk_level="L0",
            handler=_tool_list_invest_theses,
        ),
        ToolSpec(
            name="add_invest_review",
            description="对已有投资标的追加一次复盘对照，并把提炼的教训/原则自动沉淀到个人长期记忆。",
            parameters={
                "type": "object",
                "properties": {
                    "thesis_id": {"type": "integer"},
                    "reality_check": {"type": "string"},
                    "triggered_invalidation": {"type": "boolean"},
                    "conclusion": {"type": "string"},
                    "lesson_learned": {"type": "string"},
                    "next_review_date": {"type": "string"},
                    "new_status": {"type": "string", "enum": ["watching", "holding", "closed"]},
                },
                "required": ["thesis_id", "reality_check"],
            },
            risk_level="L1",
            handler=_tool_add_invest_review,
        ),
        ToolSpec(
            name="save_personal_memory",
            description="将用户的长期偏好、背景事实、目标或个人原则写入长期记忆。",
            parameters={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["preference", "fact", "goal", "principle"]},
                    "content": {"type": "string"},
                    "pinned": {"type": "boolean"},
                },
                "required": ["content"],
            },
            risk_level="L1",
            handler=_tool_save_memory,
        ),
        ToolSpec(
            name="list_personal_memories",
            description="查看已保存的长期个人记忆条目。",
            parameters={"type": "object", "properties": {"kind": {"type": "string", "enum": ["preference", "fact", "goal", "principle"]}}},
            risk_level="L0",
            handler=_tool_list_memories,
        ),
        ToolSpec(
            name="delete_personal_memory",
            description="删除指定长期记忆（L2 高风险，需用户确认）。",
            parameters={"type": "object", "properties": {"memory_id": {"type": "integer"}}, "required": ["memory_id"]},
            risk_level="L2",
            handler=_tool_delete_memory,
        ),
        ToolSpec(
            name="upsert_agent_skill",
            description="沉淀或升级一条可复用的个人专属技能 SOP（Playbook）。当用户教你某种固定工作流程、汇报格式、分析标准或纠正你的做法时，务必主动调用此工具将套路固化，下次自动复用。",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "简短技能名，如：持仓复盘SOP"},
                    "trigger_hint": {"type": "string", "description": "触发场景关键词（或填 '全局' 表示始终生效）"},
                    "instructions": {"type": "string", "description": "清晰可执行的步骤、工具组合与输出规范"},
                    "change_note": {"type": "string", "description": "本次升级原因"},
                },
                "required": ["name", "instructions"],
            },
            risk_level="L1",
            handler=_tool_upsert_skill,
        ),
        ToolSpec(
            name="list_agent_skills",
            description="查看当前已学会的所有个人专属技能 SOP 及版本号。",
            parameters={"type": "object", "properties": {}},
            risk_level="L0",
            handler=_tool_list_skills,
        ),
        ToolSpec(
            name="record_self_reflection",
            description="记录一条自我反思教训或发现的系统能力缺口，避免未来重复犯错。",
            parameters={
                "type": "object",
                "properties": {
                    "trigger_summary": {"type": "string"},
                    "root_cause": {"type": "string"},
                    "lesson": {"type": "string", "description": "下次如何改进的具体规则"},
                    "capability_gap": {"type": "string", "description": "若发现缺失的工具或数据源，在此说明"},
                },
                "required": ["lesson"],
            },
            risk_level="L0",
            handler=_tool_record_reflection,
        ),
        ToolSpec(
            name="run_python_analysis",
            description="在受控 Python 沙箱中执行定量计算与数据分析（支持 math/statistics/datetime/decimal/collections/json/re，可通过 data 传入数据并把结果赋给 result 变量或 print 输出）。凡涉及投资盈亏/仓位占比/复利/相关性统计/多组数字对比，必须用此工具精确计算而非心算！",
            parameters={
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "要执行的 Python 代码"},
                    "data": {"description": "可选传入脚本的 JSON 数据，脚本中直接用变量 data 读取"},
                },
                "required": ["code"],
            },
            risk_level="L0",
            handler=_tool_run_python,
        ),
        ToolSpec(
            name="trigger_self_evolution",
            description="立即执行一次完整的自我进化整理：合并冗余记忆、将反思升级为技能 SOP 并审计能力缺口。",
            parameters={"type": "object", "properties": {}},
            risk_level="L0",
            handler=_tool_trigger_evolution,
        ),
        ToolSpec(
            name="generate_ppt",
            description="生成一份精美的 16:9 专业 PPT 演示文稿 (.pptx) 并提供下载/飞书发送。当用户要求做 PPT、汇报幻灯片、复盘演示时调用。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "PPT 主标题"},
                    "subtitle": {"type": "string", "description": "副标题"},
                    "theme": {"type": "string", "enum": ["business", "forest", "minimal"], "description": "配色主题：business(商务深蓝)/forest(纸白墨绿)/minimal(极简白)"},
                    "author": {"type": "string"},
                    "slides": {
                        "type": "array",
                        "description": "内容页列表（封面自动生成，这里填正文各页）",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "layout": {"type": "string", "enum": ["bullets", "two_column", "table"]},
                                "metrics": {
                                    "type": "array",
                                    "items": {"type": "object", "properties": {"label": {"type": "string"}, "value": {"type": "string"}}},
                                },
                                "bullets": {"type": "array", "items": {"type": "string"}},
                                "left_title": {"type": "string"},
                                "left_bullets": {"type": "array", "items": {"type": "string"}},
                                "right_title": {"type": "string"},
                                "right_bullets": {"type": "array", "items": {"type": "string"}},
                                "table": {
                                    "type": "object",
                                    "properties": {
                                        "headers": {"type": "array", "items": {"type": "string"}},
                                        "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
                                    },
                                },
                                "chart": {
                                    "type": "object",
                                    "description": "可选：自动渲染高清中文数据图表并嵌入本页（左文右图或全幅图表）",
                                    "properties": {
                                        "type": {"type": "string", "enum": ["bar", "horizontal_bar", "line", "pie"]},
                                        "title": {"type": "string"},
                                        "unit": {"type": "string"},
                                        "labels": {"type": "array", "items": {"type": "string"}},
                                        "values": {"type": "array", "items": {"type": "number"}},
                                        "series": {"type": "array", "items": {"type": "object"}},
                                    },
                                },
                                "notes": {"type": "string", "description": "演讲者备注"},
                            },
                            "required": ["title"],
                        },
                    },
                },
                "required": ["title", "slides"],
            },
            risk_level="L1",
            handler=_tool_generate_ppt,
        ),
        ToolSpec(
            name="generate_docx",
            description="生成正式排版的 Word 汇报文档、周报、方案书或复盘报告 (.docx)。支持结构化章节（含正文、要点、表格、提示框）或直接传 Markdown 正文。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                    "executive_summary": {"type": "string", "description": "顶部绿色高亮核心摘要"},
                    "author": {"type": "string"},
                    "markdown_body": {"type": "string", "description": "可选：直接传入 Markdown 正文自动转 Word"},
                    "sections": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "heading": {"type": "string"},
                                "level": {"type": "integer"},
                                "paragraphs": {"type": "array", "items": {"type": "string"}},
                                "bullets": {"type": "array", "items": {"type": "string"}},
                                "callout": {"type": "string"},
                                "table": {
                                    "type": "object",
                                    "properties": {
                                        "headers": {"type": "array", "items": {"type": "string"}},
                                        "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
                                    },
                                },
                                "chart": {
                                    "type": "object",
                                    "description": "可选：嵌入高清中文图表（bar/horizontal_bar/line/pie）",
                                    "properties": {
                                        "type": {"type": "string", "enum": ["bar", "horizontal_bar", "line", "pie"]},
                                        "title": {"type": "string"},
                                        "unit": {"type": "string"},
                                        "labels": {"type": "array", "items": {"type": "string"}},
                                        "values": {"type": "array", "items": {"type": "number"}},
                                    },
                                },
                            },
                        },
                    },
                },
                "required": ["title"],
            },
            risk_level="L1",
            handler=_tool_generate_docx,
        ),
        ToolSpec(
            name="generate_xlsx",
            description="生成美观的多工作表 Excel 电子表格 (.xlsx)，自动配表头样式、筛选、冻结首行、中文列宽和原生 Excel 公式（如 =SUM(C2:C6)）。适用于持仓表、工作进度表、预算台账、统计分析表。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "sheets": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string", "description": "工作表名"},
                                "headers": {"type": "array", "items": {"type": "string"}},
                                "rows": {"type": "array", "items": {"type": "array"}},
                                "summary_row": {"type": "array", "description": "可选底部合计/汇总行（支持公式如 =SUM(B2:B6)）"},
                            },
                            "required": ["name", "headers", "rows"],
                        },
                    },
                },
                "required": ["title", "sheets"],
            },
            risk_level="L1",
            handler=_tool_generate_xlsx,
        ),
        ToolSpec(
            name="list_generated_files",
            description="查看已生成的 PPT、Word 和 Excel 办公文件清单及下载链接。",
            parameters={"type": "object", "properties": {}},
            risk_level="L0",
            handler=_tool_list_files,
        ),
        ToolSpec(
            name="create_reminder",
            description="创建一条一次性定时提醒或个人待办事项（例如“明天下午 3 点提醒我带果果打疫苗”、“周五前发周报”）。到期自动推送飞书与站内通知。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "提醒或待办内容"},
                    "due_at": {
                        "type": "string",
                        "description": "可选到期时间，格式 YYYY-MM-DD HH:MM（如 2026-12-01 15:00）；不填则存为无截止时间待办",
                    },
                    "note": {"type": "string", "description": "补充说明或准备工作"},
                    "priority": {"type": "string", "enum": ["low", "normal", "high"]},
                    "notify_feishu": {"type": "boolean", "description": "到期时是否推送飞书（默认 true）"},
                },
                "required": ["title"],
            },
            risk_level="L1",
            handler=_tool_create_reminder,
        ),
        ToolSpec(
            name="list_reminders",
            description="查看待办与一次性定时提醒列表（含已逾期和即将到期事项）。",
            parameters={
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["pending", "done", "all"]},
                },
            },
            risk_level="L0",
            handler=_tool_list_reminders,
        ),
        ToolSpec(
            name="complete_reminder",
            description="将指定提醒/待办事项标记为已完成（或重新打开）。",
            parameters={
                "type": "object",
                "properties": {
                    "reminder_id": {"type": "integer"},
                    "done": {"type": "boolean"},
                },
                "required": ["reminder_id"],
            },
            risk_level="L0",
            handler=_tool_complete_reminder,
        ),
        ToolSpec(
            name="generate_html_report",
            description="生成可在线预览与离线打开的交互式可视化 HTML 报告/看板 (.html)，支持 KPI 指标卡、高清中文图表与可筛选排序的数据表。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                    "executive_summary": {"type": "string"},
                    "metrics": {
                        "type": "array",
                        "items": {"type": "object", "properties": {"label": {"type": "string"}, "value": {"type": "string"}, "delta": {"type": "string"}}},
                    },
                    "sections": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "heading": {"type": "string"},
                                "paragraphs": {"type": "array", "items": {"type": "string"}},
                                "bullets": {"type": "array", "items": {"type": "string"}},
                                "chart": {"type": "object", "description": "bar/horizontal_bar/line/pie 图表规范"},
                                "table": {"type": "object", "description": "{headers, rows} 交互表格"},
                            },
                        },
                    },
                },
                "required": ["title", "sections"],
            },
            risk_level="L1",
            handler=_tool_generate_html_report,
        ),
        ToolSpec(
            name="run_multi_agent_project",
            description="启动多 Agent 专家协同流水线处理复杂研究或重型交付项目：规划师拆解与立验收标准 → 多专家并行调研与定量分析 → 独立质检员打分与自动补漏 → 输出带图表的完整报告/PPT/HTML看板并推送飞书。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "项目标题"},
                    "goal": {"type": "string", "description": "完整目标描述（可明确指定最终需要 PPT / Word / HTML 看板或 Excel）"},
                    "notify_feishu": {"type": "boolean"},
                },
                "required": ["title", "goal"],
            },
            risk_level="L0",
            handler=_tool_run_multi_agent_project,
        ),
        ToolSpec(
            name="create_watch_rule",
            description="创建事件/异动驱动的实时监控预警规则：stock_move(盘中股价涨跌超阈值或突破/跌破目标价秒推飞书)、stock_announcement(上市公司新官方公告实时监控)、rss_keyword(RSS源关键词实时捕捉)。",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "规则名称，如“持仓异动±5%预警”"},
                    "rule_type": {"type": "string", "enum": ["stock_move", "stock_announcement", "rss_keyword"]},
                    "target": {"type": "string", "description": "股票代码/名称（多个用逗号分隔，或填 PORTFOLIO 自动监控全部持仓），或 RSS 链接"},
                    "pct_threshold": {"type": "number", "description": "涨跌幅绝对值阈值（如 5 表示 ±5%）"},
                    "price_above": {"type": "number", "description": "价格突破上限预警"},
                    "price_below": {"type": "number", "description": "价格跌破下限预警"},
                    "keywords": {"type": "array", "items": {"type": "string"}, "description": "公告或 RSS 关键词过滤列表（留空则监控全部新条目）"},
                    "cooldown_minutes": {"type": "integer", "description": "防刷屏冷却分钟数（默认 180）"},
                    "notify_feishu": {"type": "boolean"},
                },
                "required": ["name", "rule_type", "target"],
            },
            risk_level="L1",
            handler=_tool_create_watch_rule,
        ),
        ToolSpec(
            name="list_watch_rules",
            description="查看已配置的事件/异动实时监控预警规则列表。",
            parameters={"type": "object", "properties": {}},
            risk_level="L0",
            handler=_tool_list_watch_rules,
        ),
        ToolSpec(
            name="check_watch_rules_now",
            description="立即执行一次全部已启用事件/异动监控规则的巡检并返回触发结果。",
            parameters={"type": "object", "properties": {}},
            risk_level="L0",
            handler=_tool_check_watch_rules_now,
        ),
        ToolSpec(
            name="setup_personal_autopilot",
            description="一键开启个人主动守望套装：自动创建每日主动晨报定时任务（推飞书）与每周日深夜自动自我进化任务（自动去重）。当用户同意开启日常守望或说“帮我一键配好每日晨报”时调用。",
            parameters={
                "type": "object",
                "properties": {
                    "briefing_time": {"type": "string", "description": "每日晨报时间，格式 HH:MM（默认 08:00）"},
                },
            },
            risk_level="L0",
            handler=_tool_setup_autopilot,
        ),
        ToolSpec(
            name="enable_tool_domains",
            description="按需解锁更多专业领域工具组。如果当前可见工具缺少你需要的能力，调用此工具立即加载对应域：invest(股票行情/公告/持仓复盘)、health(睡眠/家人与小朋友健康疫苗体检)、study(学习目标/复习卡/抽考)、office(生成PPT/Word/Excel)、knowledge(笔记保存/网页抓取/文档删改)、proactive(每日晨报/信息雷达/发飞书)、evolution(记忆管理/技能列表/反思进化)。",
            parameters={
                "type": "object",
                "properties": {
                    "domains": {
                        "type": "array",
                        "items": {
                            "type": "string",
                            "enum": ["invest", "health", "study", "office", "knowledge", "proactive", "evolution"],
                        },
                        "description": "要加载的一个或多个领域名称",
                    }
                },
                "required": ["domains"],
            },
            risk_level="L0",
            handler=_tool_enable_tool_domains,
        ),
    ]
}

TOOL_DOMAINS: dict[str, tuple[str, ...]] = {
    "core": (
        "search_knowledge",
        "web_search",
        "save_personal_memory",
        "run_python_analysis",
        "start_deep_research",
        "run_multi_agent_project",
        "create_scheduled_job",
        "create_reminder",
        "upsert_agent_skill",
        "enable_tool_domains",
    ),
    "invest": (
        "get_stock_quotes",
        "get_stock_news_and_announcements",
        "create_invest_thesis",
        "list_invest_theses",
        "add_invest_review",
        "create_watch_rule",
    ),
    "health": (
        "log_health_entry",
        "get_health_trends",
        "upsert_health_profile",
        "log_health_event",
        "list_health_profiles_and_events",
    ),
    "study": (
        "create_study_goal",
        "generate_study_cards_from_doc",
        "get_due_study_cards",
        "submit_study_answer",
    ),
    "office": (
        "generate_ppt",
        "generate_docx",
        "generate_xlsx",
        "generate_html_report",
        "list_generated_files",
    ),
    "knowledge": (
        "get_document_detail",
        "save_knowledge_note",
        "ingest_web_article",
        "delete_knowledge_doc",
    ),
    "proactive": (
        "run_proactive_briefing",
        "add_watch_source",
        "send_feishu_notice",
        "list_reminders",
        "complete_reminder",
        "create_watch_rule",
        "list_watch_rules",
        "check_watch_rules_now",
        "setup_personal_autopilot",
    ),
    "evolution": (
        "list_personal_memories",
        "delete_personal_memory",
        "list_agent_skills",
        "record_self_reflection",
        "trigger_self_evolution",
    ),
}

_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "invest": (
        "股", "持仓", "行情", "涨跌", "股价", "公告", "财报", "研报", "估值", "复盘",
        "投资", "基金", "etf", "买入", "卖出", "止损", "仓位", "大盘", "a股", "港股", "美股",
        "标的", "市盈率", "pe", "pb", "分红", "三花", "君正", "紫光", "古汉", "北京文化",
    ),
    "health": (
        "健康", "睡眠", "睡了", "失眠", "精力", "情绪", "习惯", "打卡", "运动", "体重", "身高",
        "体检", "疫苗", "发烧", "生病", "用药", "吃药", "医院", "过敏", "复查", "儿保", "血型",
        "感冒", "咳嗽", "宝宝", "小朋友", "孩子", "娃", "果果", "家人", "档案",
    ),
    "study": (
        "学习", "复习", "抽考", "卡片", "测验", "考考我", "考试", "背诵", "记忆卡", "学习目标",
        "学习计划", "课程", "练习", "判分", "出题", "题目",
    ),
    "office": (
        "ppt", "pptx", "幻灯片", "演示文稿", "word", "docx", "汇报", "周报", "月报", "方案书",
        "报告文件", "excel", "xlsx", "表格", "电子表格", "生成文件", "导出", "下载文件", "做成文件",
        "做份", "做个表", "写份报告", "写个方案", "html", "看板", "图表", "画图", "可视化",
    ),
    "knowledge": (
        "知识库", "笔记", "摘录", "文档", "资料", "收藏", "抓取", "链接", "文章", "删掉文档",
        "删除文档", "http://", "https://",
    ),
    "proactive": (
        "晨报", "简报", "雷达", "订阅", "rss", "追踪", "关注源", "推送", "发飞书", "飞书群",
        "通知我", "巡检", "日报", "提醒", "待办", "日程", "todo", "闹钟", "完成了", "已完成", "截止",
        "守望", "一键开启", "自动进化", "配好", "异动", "预警", "监控", "阈值", "暴涨", "暴跌", "新公告",
    ),
    "evolution": (
        "记忆", "忘了", "删记忆", "删除记忆", "技能", "sop", "进化", "反思", "错题", "规范",
        "自我整理", "以后记得", "以后不要", "能力缺口", "工作流",
    ),
}

_STOCK_CODE_RE = re.compile(r"\b(?:00|30|60|68)\d{4}\b")


def select_domains_for_text(user_text: str, recent_history: list[dict[str, Any]] | None = None) -> set[str]:
    """根据当前问题与近两轮对话上下文，按意图动态选择需要挂载的工具领域包。"""
    chunks = [user_text or ""]
    if recent_history:
        for msg in recent_history[-3:]:
            content = msg.get("content")
            if isinstance(content, str) and content:
                chunks.append(content[:280])
    combined = "\n".join(chunks).lower()

    selected: set[str] = set()
    for dom, keywords in _DOMAIN_KEYWORDS.items():
        if any(kw in combined for kw in keywords):
            selected.add(dom)
    if _STOCK_CODE_RE.search(combined):
        selected.add("invest")
    return selected


def openai_tool_schemas(domains: set[str] | None = None) -> list[dict[str, Any]]:
    """按固定确定性顺序返回工具 Schema（支持按领域动态裁剪以节省 Token 并保持前缀缓存稳定）。"""
    if domains is None:
        return [spec.to_openai_schema() for spec in TOOL_REGISTRY.values()]
    allowed: set[str] = set(TOOL_DOMAINS["core"])
    for dom in domains:
        allowed.update(TOOL_DOMAINS.get(dom, ()))
    return [spec.to_openai_schema() for name, spec in TOOL_REGISTRY.items() if name in allowed]


async def execute_tool_with_policy(
    uid: int,
    session_id: int | None,
    name: str,
    arguments: dict[str, Any],
    ctx: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    spec = TOOL_REGISTRY.get(name)
    if not spec:
        return {"error": f"未知工具：{name}"}, None

    now = int(time.time())
    if spec.risk_level == "L2":
        action_id = "act_" + secrets.token_urlsafe(10)
        summary = f"请求确认执行：{name}({json.dumps(arguments, ensure_ascii=False)[:120]})"
        async with get_db() as db:
            await db.execute(
                """
                INSERT INTO pending_actions(id, uid, session_id, tool_name, arguments, summary, risk_level, status, undo_payload, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'L2', 'pending', '{}', ?)
                """,
                (action_id, uid, session_id, name, json.dumps(arguments, ensure_ascii=False), summary, now),
            )
            await db.commit()
        action_card = {
            "id": action_id,
            "tool_name": name,
            "risk_level": "L2",
            "status": "pending",
            "summary": summary,
            "arguments": arguments,
        }
        return {
            "pending_confirmation": True,
            "action_id": action_id,
            "message": "该操作属于高风险变更，已生成确认卡片等待用户在界面点击确认。",
        }, action_card

    try:
        res = await spec.handler(uid, arguments, ctx)
    except Exception as exc:
        return {"error": str(exc)}, None

    if spec.risk_level == "L1" and res.get("undo_payload"):
        action_id = "act_" + secrets.token_urlsafe(10)
        async with get_db() as db:
            await db.execute(
                """
                INSERT INTO pending_actions(id, uid, session_id, tool_name, arguments, summary, risk_level, status, undo_payload, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'L1', 'applied', ?, ?)
                """,
                (
                    action_id,
                    uid,
                    session_id,
                    name,
                    json.dumps(arguments, ensure_ascii=False),
                    res["summary"],
                    json.dumps(res["undo_payload"], ensure_ascii=False),
                    now,
                ),
            )
            await db.commit()
        action_card = {
            "id": action_id,
            "tool_name": name,
            "risk_level": "L1",
            "status": "applied",
            "summary": res["summary"],
        }
        if res.get("file"):
            action_card["file"] = res["file"]
        return {"ok": True, "summary": res["summary"], "data": res["data"]}, action_card

    return {"ok": True, "summary": res["summary"], "data": res["data"]}, None


async def confirm_action(uid: int, action_id: str, llm_router: Any) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM pending_actions WHERE id = ? AND uid = ?", (action_id, uid))
        row = await cur.fetchone()
        if not row:
            raise ValueError("待确认操作不存在")
        if row["status"] != "pending":
            return dict(row)
        spec = TOOL_REGISTRY.get(row["tool_name"])
        if not spec:
            raise ValueError("对应工具不存在")
        args = json.loads(row["arguments"] or "{}")

    ctx = {"llm_router": llm_router, "citations": [], "session_id": row["session_id"]}
    result = await spec.handler(uid, args, ctx)
    async with get_db() as db:
        await db.execute(
            "UPDATE pending_actions SET status = 'confirmed', summary = ? WHERE id = ? AND uid = ?",
            (result["summary"], action_id, uid),
        )
        await db.commit()
    return {"id": action_id, "status": "confirmed", "summary": result["summary"], "data": result["data"]}


async def cancel_action(uid: int, action_id: str) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM pending_actions WHERE id = ? AND uid = ?", (action_id, uid))
        if not await cur.fetchone():
            raise ValueError("操作不存在")
        await db.execute(
            "UPDATE pending_actions SET status = 'cancelled' WHERE id = ? AND uid = ? AND status = 'pending'",
            (action_id, uid),
        )
        await db.commit()
    return {"id": action_id, "status": "cancelled"}


async def undo_action(uid: int, action_id: str) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM pending_actions WHERE id = ? AND uid = ?", (action_id, uid))
        row = await cur.fetchone()
        if not row:
            raise ValueError("操作记录不存在")
        if row["status"] != "applied":
            raise ValueError("当前操作不可撤销或已撤销")
        undo = json.loads(row["undo_payload"] or "{}")

    kind = undo.get("kind")
    if kind == "delete_document":
        await knowledge.delete_document(uid, int(undo["doc_id"]))
    elif kind == "delete_health_log":
        await health.delete_health_log(uid, int(undo["log_id"]))
    elif kind == "delete_health_event":
        await profiles.delete_health_event(uid, int(undo["event_id"]))
    elif kind == "delete_memory":
        await memory.delete_memory(uid, int(undo["memory_id"]))
    elif kind == "delete_scheduled_job":
        await autonomous.delete_scheduled_job(uid, int(undo["job_id"]))
    elif kind == "delete_watch_source":
        await autonomous.delete_watch_source(uid, int(undo["source_id"]))
    elif kind == "delete_invest_thesis":
        await invest.delete_thesis(uid, int(undo["thesis_id"]))
    elif kind == "delete_skill":
        await evolution.delete_skill(uid, int(undo["skill_id"]))
    elif kind == "delete_file":
        await artifacts.delete_file(uid, str(undo["file_id"]))
    elif kind == "delete_reminder":
        await reminders.delete_reminder(uid, int(undo["reminder_id"]))
    elif kind == "delete_watch_rule":
        await monitors.delete_watch_rule(uid, int(undo["rule_id"]))
    else:
        raise ValueError("该操作不支持自动撤销")

    async with get_db() as db:
        await db.execute("UPDATE pending_actions SET status = 'undone' WHERE id = ? AND uid = ?", (action_id, uid))
        await db.commit()
    try:
        await evolution.reflect_on_undo(uid, row["summary"], row["tool_name"])
    except Exception:
        pass
    return {"id": action_id, "status": "undone", "summary": "已撤销：" + row["summary"]}
