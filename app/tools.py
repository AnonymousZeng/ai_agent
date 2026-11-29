"""原生 Tool Calling 工具注册表、L0/L1/L2 风险分级执行与撤销/确认引擎。"""
from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from app import memory
from app.db import get_db
from app.domains import health, knowledge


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


async def _tool_get_document(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    doc_id = int(args["doc_id"])
    doc = await knowledge.get_document(uid, doc_id)
    if not doc:
        return {"summary": f"未找到文档 #{doc_id}", "data": {"error": "文档不存在"}}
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
    url = str(args.get("url") or "").strip()
    doc = await knowledge.ingest_url(
        uid=uid,
        url=url,
        tags=str(args.get("tags") or ""),
        title_override=str(args.get("title") or ""),
        llm_router=ctx["llm_router"],
    )
    return {
        "summary": f"已抓取并沉淀网页《{doc['title']}》（{doc['chunk_count']} 段索引）",
        "undo_payload": {"kind": "delete_document", "doc_id": doc["id"]},
        "data": {
            "id": doc["id"],
            "title": doc["title"],
            "source_url": doc["source_url"],
            "summary": doc["summary"],
            "tags": doc["tags"],
            "chunk_count": doc["chunk_count"],
        },
    }


async def _tool_delete_doc(uid: int, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    doc_id = int(args["doc_id"])
    deleted = await knowledge.delete_document(uid, doc_id)
    if not deleted:
        return {"summary": f"文档 #{doc_id} 不存在", "data": {"deleted": False}}
    return {"summary": f"已删除知识资料《{deleted['title']}》", "data": {"deleted": True, "id": doc_id}}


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
    days = int(args.get("days") or 14)
    report = await health.health_analytics(uid=uid, days=days)
    return {
        "summary": f"已分析近 {report['days']} 天健康趋势（记录 {report['recorded_days']} 天）",
        "data": report,
    }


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
    mid = int(args["memory_id"])
    deleted = await memory.delete_memory(uid, mid)
    if not deleted:
        return {"summary": f"记忆 #{mid} 不存在", "data": {"deleted": False}}
    return {"summary": f"已删除长期记忆：{deleted['content'][:40]}", "data": {"deleted": True, "id": mid}}


TOOL_REGISTRY: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in [
        ToolSpec(
            name="search_knowledge",
            description="在用户的个人知识库中进行全文 + 语义混合检索，返回带引用编号 [1],[2]... 的相关片段。凡是涉及用户收藏过的文章、笔记、读书摘录或历史观点，应主动调用。",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索问题或关键词"},
                    "limit": {"type": "integer", "description": "返回片段数，默认 5，最大 8"},
                    "source_type": {"type": "string", "enum": ["note", "url", "markdown", "digest"]},
                },
                "required": ["query"],
            },
            risk_level="L0",
            handler=_tool_search_knowledge,
        ),
        ToolSpec(
            name="get_document_detail",
            description="根据文档 ID 读取个人知识库中某篇资料的完整正文与摘要。",
            parameters={
                "type": "object",
                "properties": {"doc_id": {"type": "integer"}},
                "required": ["doc_id"],
            },
            risk_level="L0",
            handler=_tool_get_document,
        ),
        ToolSpec(
            name="save_knowledge_note",
            description="把用户的想法、读书摘录、整理后的结论或长文本保存到个人知识库并建立混合检索索引。",
            parameters={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "清晰简明的资料标题"},
                    "content": {"type": "string", "description": "完整正文内容"},
                    "tags": {"type": "string", "description": "空格分隔的关键词标签（可选）"},
                },
                "required": ["title", "content"],
            },
            risk_level="L1",
            handler=_tool_save_note,
        ),
        ToolSpec(
            name="ingest_web_article",
            description="抓取公开 HTTP/HTTPS 网页正文，自动生成摘要与标签并存入个人知识库。",
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "要抓取的公开网页链接"},
                    "tags": {"type": "string", "description": "可选标签"},
                    "title": {"type": "string", "description": "可选自定义标题"},
                },
                "required": ["url"],
            },
            risk_level="L1",
            handler=_tool_ingest_url,
        ),
        ToolSpec(
            name="delete_knowledge_doc",
            description="永久删除个人知识库中的指定文档。高风险操作，需用户确认后执行。",
            parameters={
                "type": "object",
                "properties": {
                    "doc_id": {"type": "integer"},
                    "reason": {"type": "string", "description": "删除原因说明"},
                },
                "required": ["doc_id"],
            },
            risk_level="L2",
            handler=_tool_delete_doc,
        ),
        ToolSpec(
            name="log_health_entry",
            description="记录用户的健康状态、睡眠时长、精力评分(1-5)、情绪、完成的习惯打卡及备注。当用户在对话中提到睡了多久、精力如何、运动/习惯打卡时主动调用。",
            parameters={
                "type": "object",
                "properties": {
                    "day": {"type": "string", "description": "日期 YYYY-MM-DD，不填默认为今天"},
                    "sleep_hours": {"type": "number", "description": "睡眠小时数，0-24"},
                    "energy": {"type": "integer", "description": "精力评分，1-5 整数"},
                    "mood": {"type": "string", "description": "简短情绪关键词"},
                    "habits": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "当日完成的习惯，例如 ['跑步', '阅读', '早睡']",
                    },
                    "note": {"type": "string", "description": "补充感受或身体观察"},
                },
            },
            risk_level="L1",
            handler=_tool_log_health,
        ),
        ToolSpec(
            name="get_health_trends",
            description="分析用户近 7/14/30 天的睡眠均值、精力走势、习惯完成情况与规律洞察。",
            parameters={
                "type": "object",
                "properties": {
                    "days": {"type": "integer", "description": "统计天数，默认 14，范围 7-90"},
                },
            },
            risk_level="L0",
            handler=_tool_health_trends,
        ),
        ToolSpec(
            name="save_personal_memory",
            description="当用户明确要求记住某个偏好、背景事实、阶段目标或个人原则时，将其写入长期记忆。",
            parameters={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["preference", "fact", "goal", "principle"]},
                    "content": {"type": "string", "description": "清晰简明的一句话记忆"},
                    "pinned": {"type": "boolean", "description": "是否置顶"},
                },
                "required": ["content"],
            },
            risk_level="L1",
            handler=_tool_save_memory,
        ),
        ToolSpec(
            name="list_personal_memories",
            description="查看已保存的长期个人记忆条目。",
            parameters={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["preference", "fact", "goal", "principle"]},
                },
            },
            risk_level="L0",
            handler=_tool_list_memories,
        ),
        ToolSpec(
            name="delete_personal_memory",
            description="删除一条指定的长期个人记忆。高风险操作，需用户确认后执行。",
            parameters={
                "type": "object",
                "properties": {"memory_id": {"type": "integer"}},
                "required": ["memory_id"],
            },
            risk_level="L2",
            handler=_tool_delete_memory,
        ),
    ]
}


def openai_tool_schemas() -> list[dict[str, Any]]:
    return [spec.to_openai_schema() for spec in TOOL_REGISTRY.values()]


async def execute_tool_with_policy(
    uid: int,
    session_id: int | None,
    name: str,
    arguments: dict[str, Any],
    ctx: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """按 L0/L1/L2 风险分级执行工具，返回 (工具结果给模型, 前端动作卡或 None)。"""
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
            "message": "该操作属于高风险变更，已生成确认卡片等待用户在界面点击确认，请向用户简要说明并提醒确认。",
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
        return {"ok": True, "summary": res["summary"], "data": res["data"]}, action_card

    return {"ok": True, "summary": res["summary"], "data": res["data"]}, None


async def confirm_action(uid: int, action_id: str, llm_router: Any) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM pending_actions WHERE id = ? AND uid = ?",
            (action_id, uid),
        )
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
        cur = await db.execute(
            "SELECT * FROM pending_actions WHERE id = ? AND uid = ?",
            (action_id, uid),
        )
        row = await cur.fetchone()
        if not row:
            raise ValueError("操作不存在")
        await db.execute(
            "UPDATE pending_actions SET status = 'cancelled' WHERE id = ? AND uid = ? AND status = 'pending'",
            (action_id, uid),
        )
        await db.commit()
    return {"id": action_id, "status": "cancelled"}


async def undo_action(uid: int, action_id: str) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM pending_actions WHERE id = ? AND uid = ?",
            (action_id, uid),
        )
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
    elif kind == "delete_memory":
        await memory.delete_memory(uid, int(undo["memory_id"]))
    else:
        raise ValueError("该操作不支持自动撤销")

    async with get_db() as db:
        await db.execute(
            "UPDATE pending_actions SET status = 'undone' WHERE id = ? AND uid = ?",
            (action_id, uid),
        )
        await db.commit()
    return {"id": action_id, "status": "undone", "summary": "已撤销：" + row["summary"]}
