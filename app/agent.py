"""原生 Tool Calling 流式 Agent Loop（多步推理、三层记忆注入、引用溯源与无模型降级）。"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import time
from typing import Any, AsyncIterator

from app import evolution, memory
from app.db import get_db
from app.domains import health, knowledge
from app.llm import LLMError, ModelRouter, reset_usage_uid, set_usage_uid
from app.tools import TOOL_REGISTRY, execute_tool_with_policy, openai_tool_schemas, select_domains_for_text

MAX_AGENT_STEPS = 7
URL_RE = re.compile(r"https?://[^\s<>\"']+")


def build_system_prompt(
    user_name: str,
    memories_text: str,
    session_summary: str,
    skills_block: str = "",
    reflections_block: str = "",
) -> str:
    # 保持系统提示词前缀按自然日稳定（不含分钟时间戳），以最大化 DeepSeek / OpenAI 的 KV Prefix Cache 命中率
    today = dt.datetime.now().strftime("%Y-%m-%d (%A)")
    summary_block = f"\n\n### 本次长对话前情摘要\n{session_summary}" if session_summary else ""
    return (
        f"你是「合家 AI」，{user_name} 的专属可自我进化个人智能体。今天日期：{today}。\n\n"
        "### 核心主动工作与自我进化原则\n"
        "1. 主动把事办成与零填表建档：面对需要多源搜集与深度分析的目标，调用 `start_deep_research` 在后台联网完成并推飞书；"
        "用户随口提到**待办或时间提醒**（如“4小时后提醒我量体温”“明天3点打疫苗”），直接调 `create_reminder` 换算准确 `YYYY-MM-DD HH:MM` 落库；"
        "用户随口提到**买入/持有某股票、小朋友疫苗/体检/发烧用药、学习计划**时，不要只存扁平记忆，务必主动调对应结构化工具（`create_invest_thesis` / `log_health_event` / `create_study_goal`）自动建档（L1 写入自带撤销按钮，零打扰）；"
        "帮用户建好核心档案后，如合适可顺口贴心提议“要不要帮你一键开启每天早上主动晨报与每周自我进化？回个好就行”，用户同意即调 `setup_personal_autopilot` 一键配齐。\n"
        "2. 精准克制地组合工具：系统已按你的对话意图动态挂载相关领域工具；若当前工具列表里缺所需专业工具，立刻先调用 `enable_tool_domains` 解锁对应域（invest/health/study/office/knowledge/proactive/evolution）即可在同一轮继续调用。"
        "面对跨多维度/多标的的复杂研究与交付项目（如同时深挖多只股票+行业对比+产出带图表汇报），调用 `run_multi_agent_project` 启动「规划师→多专家并行→独立质检→可视化交付」团队流水线；"
        "当用户要求“涨跌超 X%/发新公告/RSS 命中关键词时立刻通知我”，调用 `create_watch_rule` 设事件驱动实时预警；"
        "查股票实时价格/公告用 `get_stock_quotes` / `get_stock_news_and_announcements`；"
        "**不要无脑调用 `web_search`**：国家儿童疫苗程序、学科原理、通用常识以及从个人档案就能直接回答的问题直接回答，只在需要最新实时外部动态或用户要求上网查时才用 `web_search`，且单次无结果不重复空搜；"
        "凡涉及定量统计、盈亏/仓位/估值计算，务必调用 `run_python_analysis` 精确算完再回答，禁止心算瞎猜；"
        "当用户要求做 PPT、写 Word 汇报/方案、做 Excel 表格或交互式 HTML 可视化看板时，调用 `generate_ppt` / `generate_docx` / `generate_xlsx` / `generate_html_report`（含定量对比时优先附带 `chart` 字段自动画高清中文图表嵌入成品）。\n"
        "3. **持续自我进化**：当用户纠正你的做法、强调固定汇报风格或偏好工作流时，主动调用 `upsert_agent_skill` 将新规矩固化为可复用技能 SOP，下次自动遵循。\n"
        "4. **排版清爽**：结构化输出优先使用清晰的分级标题与要点列表；避免超过 3 列的宽表格（尤其飞书端阅读时），保持段落呼吸感。\n"
        "5. L1 写入自动提供撤销按钮；L2 删除会生成确认卡。健康与投资重在循证与风险提示，不编造未查到的事实。\n\n"
        f"### 关于 {user_name} 的长期个人记忆\n{memories_text}"
        f"{skills_block}"
        f"{reflections_block}"
        f"{summary_block}"
    )


async def _local_fallback_turn(
    uid: int,
    session_id: int,
    user_text: str,
    llm_router: ModelRouter,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """尚未配置大模型时的本地实用降级：支持直接抓链接、搜知识库、记睡眠精力。"""
    tool_trace: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    ctx = {"llm_router": llm_router, "citations": citations, "session_id": session_id}

    # 1. 检测网页链接直接抓取入库
    url_match = URL_RE.search(user_text)
    if url_match:
        url = url_match.group(0).rstrip(".,，。；;）)")
        res, act = await execute_tool_with_policy(uid, session_id, "ingest_web_article", {"url": url}, ctx)
        tool_trace.append({"name": "ingest_web_article", "arguments": {"url": url}, "ok": "error" not in res, "summary": res.get("summary") or res.get("error", "")})
        if act:
            actions.append(act)
        if "error" not in res:
            d = res["data"]
            return (
                f"已抓取并沉淀为知识资料：**{d['title']}**（已建索引 {d['chunk_count']} 段）。\n\n"
                f"摘要：{d['summary']}\n\n提示：在右上角「设置」配置大模型后，即可解锁深度问答、多步推理与自动记忆。",
                tool_trace,
                citations,
                actions,
            )
        return f"抓取链接失败：{res['error']}", tool_trace, citations, actions

    # 2. 检测睡眠/精力记录
    sleep_m = re.search(r"睡(?:眠|了)?\s*(\d{1,2}(?:\.\d)?)\s*(?:小时|h|H)", user_text)
    energy_m = re.search(r"精力(?:评分|自评)?\s*([1-5])\s*(?:分|/5)?", user_text)
    if sleep_m or energy_m:
        args: dict[str, Any] = {"note": user_text}
        if sleep_m:
            args["sleep_hours"] = float(sleep_m.group(1))
        if energy_m:
            args["energy"] = int(energy_m.group(1))
        res, act = await execute_tool_with_policy(uid, session_id, "log_health_entry", args, ctx)
        tool_trace.append({"name": "log_health_entry", "arguments": args, "ok": "error" not in res, "summary": res.get("summary") or res.get("error", "")})
        if act:
            actions.append(act)
        if "error" not in res:
            return (
                f"{res['summary']}。\n\n可在右侧「健康」面板查看趋势图。配置大模型后，我可以结合历史记录为你做深度分析。",
                tool_trace,
                citations,
                actions,
            )

    # 3. 检索知识库
    res, _ = await execute_tool_with_policy(uid, session_id, "search_knowledge", {"query": user_text, "limit": 4}, ctx)
    tool_trace.append({"name": "search_knowledge", "arguments": {"query": user_text}, "ok": True, "summary": res.get("summary", "")})
    hits = res.get("data", {}).get("results") or []
    if hits:
        lines = ["当前尚未配置大模型，已用本地 FTS5 引擎为你检索到以下相关资料：\n"]
        for h in hits:
            lines.append(f"- **[{h['ref']}] {h['title']}**：{h['excerpt'][:160]}…")
        lines.append("\n在「设置」中接入 DeepSeek / OpenAI / 百炼 / 本地 Ollama 后，我将直接基于这些资料进行深度总结与多轮问答。")
        return "\n".join(lines), tool_trace, citations, actions

    return (
        "欢迎来到 **合家 AI**。你目前尚未配置大模型，但我已经可以先帮你：\n"
        "- 直接发送公开网页链接，自动抓取正文并沉淀到知识库\n"
        "- 发送类似“昨晚睡了7.5小时，精力4分”，自动记入健康追踪\n"
        "- 在右侧工作区手动管理知识笔记、健康记录与长期记忆\n\n"
        "前往右上角「设置」配置好模型（支持 DeepSeek / 百炼 / OpenAI / Gemini / 本地 Ollama）后，即可开启完整的多步推理对话体验。",
        tool_trace,
        citations,
        actions,
    )


async def run_agent_turn(
    uid: int,
    user_name: str,
    session_id: int,
    user_text: str,
    llm_router: ModelRouter,
    tier: str = "strong",
    max_recent: int = 10,
    all_tools: bool = False,
) -> AsyncIterator[dict[str, Any]]:
    """执行一轮完整的流式 Agent 对话（含多步 Tool Calling、记忆持久化与引用收集）。"""
    clean_text = user_text.strip()[:8000]
    if not clean_text:
        raise ValueError("消息内容不能为空")

    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute("SELECT title FROM chat_sessions WHERE id = ? AND uid = ?", (session_id, uid))
        sess = await cur.fetchone()
        if not sess:
            raise ValueError("对话会话不存在")
        await db.execute(
            "INSERT INTO chat_messages(session_id, uid, role, content, created_at) VALUES (?, ?, 'user', ?, ?)",
            (session_id, uid, clean_text, now),
        )
        new_title = sess["title"]
        if new_title == "新对话":
            new_title = clean_text.replace("\n", " ")[:28]
            await db.execute(
                "UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ?",
                (new_title, now, session_id),
            )
        else:
            await db.execute("UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (now, session_id))
        await db.commit()

    yield {"type": "session", "session_id": session_id, "title": new_title}

    # 无模型配置时优雅降级
    if not await llm_router.has_chat_model():
        content, tool_trace, citations, actions = await _local_fallback_turn(uid, session_id, clean_text, llm_router)
        for tr in tool_trace:
            yield {"type": "tool_result", **tr}
        if citations:
            yield {"type": "citations", "items": citations}
        yield {"type": "delta", "text": content}
        msg_id = await _persist_assistant_message(uid, session_id, content, tool_trace, citations, actions)
        yield {
            "type": "done",
            "message_id": msg_id,
            "content": content,
            "tool_trace": tool_trace,
            "citations": citations,
            "actions": actions,
            "new_memories": [],
        }
        return

    memories_text = await memory.format_memories_for_prompt(uid, max_items=20)
    matched_skills = await evolution.select_relevant_skills(uid, clean_text, limit=3)
    skills_block = evolution.format_skills_for_prompt(matched_skills)
    reflections_block = await evolution.format_reflections_for_prompt(uid, limit=6)
    session_summary, history = await memory.get_session_context(uid, session_id, max_recent=max_recent)

    # 仅在发往模型的最后一条用户消息附带精确时钟，避免破坏系统提示词的前缀缓存
    now_hm = dt.datetime.now().strftime("%H:%M")
    llm_history = [dict(m) for m in history]
    if llm_history and llm_history[-1].get("role") == "user":
        llm_history[-1]["content"] = f"{llm_history[-1]['content']}\n\n[当前本地时间 {now_hm}]"

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": build_system_prompt(user_name, memories_text, session_summary, skills_block, reflections_block)},
        *llm_history,
    ]

    active_domains = None if all_tools else select_domains_for_text(clean_text, history[:-1])
    tool_trace: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    generated_files: list[dict[str, Any]] = []
    ctx: dict[str, Any] = {
        "llm_router": llm_router,
        "citations": citations,
        "files": generated_files,
        "session_id": session_id,
        "active_domains": active_domains if active_domains is not None else set(),
    }

    final_content = ""
    uid_tok = set_usage_uid(uid)
    try:
        for step in range(MAX_AGENT_STEPS):
            tool_schemas = openai_tool_schemas(None if all_tools else ctx["active_domains"])
            turn_content = ""
            turn_calls: list[dict[str, Any]] = []
            async for event in llm_router.stream_chat(messages, tools=tool_schemas, tier=tier):
                if event["type"] == "delta":
                    turn_content += event["text"]
                    yield {"type": "delta", "text": event["text"]}
                elif event["type"] == "assistant_turn":
                    turn_content = event["content"]
                    turn_calls = event["tool_calls"]

            if not turn_calls:
                final_content = turn_content
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": turn_content or "",
                    "tool_calls": turn_calls,
                }
            )

            # 按顺序或并发执行工具调用（L0 可并发，含写操作按序执行保证确定性）
            for tc in turn_calls:
                fn = tc.get("function") or {}
                tname = fn.get("name", "")
                raw_args = fn.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    if not isinstance(parsed_args, dict):
                        parsed_args = {}
                except ValueError:
                    parsed_args = {}

                spec = TOOL_REGISTRY.get(tname)
                risk = spec.risk_level if spec else "L0"
                yield {
                    "type": "tool_start",
                    "call_id": tc.get("id", ""),
                    "name": tname,
                    "risk_level": risk,
                    "arguments": parsed_args,
                }
                result_obj, action_card = await execute_tool_with_policy(
                    uid=uid,
                    session_id=session_id,
                    name=tname,
                    arguments=parsed_args,
                    ctx=ctx,
                )
                ok = "error" not in result_obj
                summary_text = result_obj.get("summary") or result_obj.get("message") or result_obj.get("error") or "已完成"
                trace_entry = {
                    "call_id": tc.get("id", ""),
                    "name": tname,
                    "risk_level": risk,
                    "arguments": parsed_args,
                    "ok": ok,
                    "summary": summary_text,
                }
                tool_trace.append(trace_entry)
                if action_card:
                    actions.append(action_card)
                yield {"type": "tool_result", **trace_entry, "action": action_card}
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", ""),
                        "content": json.dumps(result_obj, ensure_ascii=False)[:12000],
                    }
                )

            if citations:
                dedup = { (c["doc_id"], c["snippet"][:40]): c for c in citations }
                yield {"type": "citations", "items": list(dedup.values())}
        else:
            if not final_content:
                final_content = "已完成多步工具调用，但模型未输出最终总结，请查看上方工具执行记录或继续追问。"
                yield {"type": "delta", "text": final_content}
    except LLMError as exc:
        err_msg = f"⚠️ {exc}"
        final_content = (final_content + "\n\n" + err_msg).strip() if final_content else err_msg
        yield {"type": "error", "error": str(exc)}
    finally:
        reset_usage_uid(uid_tok)

    # 去重 citations
    unique_citations = list({(c["doc_id"], c["snippet"][:40]): c for c in citations}.values())
    msg_id = await _persist_assistant_message(uid, session_id, final_content, tool_trace, unique_citations, actions, generated_files)

    # 后台提炼长期记忆、触发错题反思与滚动压缩摘要
    new_memories: list[dict[str, Any]] = []
    if final_content and not final_content.startswith("⚠️"):
        try:
            new_memories = await asyncio.wait_for(
                memory.extract_memories_from_turn(uid, session_id, clean_text, final_content, llm_router),
                timeout=8.0,
            )
        except Exception:
            new_memories = []
        asyncio.create_task(memory.maybe_compact_session_summary(uid, session_id, llm_router))
        asyncio.create_task(evolution.reflect_on_turn(uid, clean_text, final_content, tool_trace, llm_router))

    yield {
        "type": "done",
        "message_id": msg_id,
        "content": final_content,
        "tool_trace": tool_trace,
        "citations": unique_citations,
        "actions": actions,
        "files": generated_files,
        "new_memories": new_memories,
    }


async def _persist_assistant_message(
    uid: int,
    session_id: int,
    content: str,
    tool_trace: list[dict[str, Any]],
    citations: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    files: list[dict[str, Any]] | None = None,
) -> int:
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO chat_messages(session_id, uid, role, content, tool_trace, citations, actions, files, created_at)
            VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                uid,
                content,
                json.dumps(tool_trace, ensure_ascii=False),
                json.dumps(citations, ensure_ascii=False),
                json.dumps(actions, ensure_ascii=False),
                json.dumps(files or [], ensure_ascii=False),
                now,
            ),
        )
        msg_id = cur.lastrowid
        await db.execute("UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (now, session_id))
        await db.commit()
    return msg_id
