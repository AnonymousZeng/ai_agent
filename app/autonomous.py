"""主动智能引擎：后台异步深度调研（Deep Research）、信息雷达、每日晨报、站内/飞书触达与零依赖 Cron 心跳调度。"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import secrets
import time
from typing import Any

from app import evolution, market, memory, rag, search
from app.channels import feishu
from app.db import get_db
from app.domains import health, invest, knowledge, monitors, profiles, reminders, study
from app.llm import ModelRouter

logger = logging.getLogger("hejia.autonomous")
_RUNNING_TASKS: dict[str, asyncio.Task] = {}


async def recover_interrupted_tasks() -> int:
    """服务启动时自愈：将因容器重启而中断的 running 后台任务标记为 failed，避免界面永久卡在执行中。"""
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            UPDATE agent_tasks
            SET status = 'failed',
                error = '服务重启导致后台任务中断，请重新发起',
                finished_at = ?
            WHERE status = 'running'
            """,
            (now,),
        )
        await db.commit()
        count = cur.rowcount or 0
    if count:
        logger.warning("Recovered %d interrupted running task(s) on startup", count)
    return count


# ---------------------------------------------------------------------------
# 零依赖标准 5 段 Cron 表达式解析（分 时 日 月 周，按服务器本地时区计算）
# ---------------------------------------------------------------------------
def _parse_cron_field(field: str, lo: int, hi: int) -> set[int]:
    values: set[int] = set()
    for part in field.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            base, step_s = part.split("/", 1)
            step = max(1, int(step_s))
        else:
            base = part
        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            a, b = base.split("-", 1)
            start, end = int(a), int(b)
        else:
            val = int(base)
            start = end = val
        for v in range(max(lo, start), min(hi, end) + 1, step):
            values.add(v)
    if not values:
        raise ValueError(f"无效的 Cron 字段：{field}")
    return values


def validate_cron(expr: str) -> str:
    parts = (expr or "").strip().split()
    if len(parts) != 5:
        raise ValueError("Cron 表达式需为 5 段：分 时 日 月 周（例如 30 7 * * * 表示每天 07:30）")
    _parse_cron_field(parts[0], 0, 59)
    _parse_cron_field(parts[1], 0, 23)
    _parse_cron_field(parts[2], 1, 31)
    _parse_cron_field(parts[3], 1, 12)
    _parse_cron_field(parts[4], 0, 7)
    return " ".join(parts)


def compute_next_run(expr: str, after_ts: int | None = None) -> int:
    parts = validate_cron(expr).split()
    mins = _parse_cron_field(parts[0], 0, 59)
    hours = _parse_cron_field(parts[1], 0, 23)
    doms = _parse_cron_field(parts[2], 1, 31)
    months = _parse_cron_field(parts[3], 1, 12)
    dows = _parse_cron_field(parts[4], 0, 7)
    if 7 in dows:
        dows.add(0)

    base = dt.datetime.fromtimestamp(after_ts or int(time.time()))
    candidate = (base + dt.timedelta(minutes=1)).replace(second=0, microsecond=0)
    limit = candidate + dt.timedelta(days=366)
    while candidate < limit:
        if candidate.month not in months:
            nxt_month = candidate.month + 1
            nxt_year = candidate.year + (1 if nxt_month > 12 else 0)
            candidate = candidate.replace(year=nxt_year, month=((nxt_month - 1) % 12) + 1, day=1, hour=0, minute=0)
            continue
        cron_dow = (candidate.weekday() + 1) % 7  # Sunday=0, Monday=1 ... Saturday=6
        if candidate.day not in doms or cron_dow not in dows:
            candidate = (candidate + dt.timedelta(days=1)).replace(hour=0, minute=0)
            continue
        if candidate.hour not in hours:
            candidate = (candidate + dt.timedelta(hours=1)).replace(minute=0)
            continue
        if candidate.minute in mins:
            return int(candidate.timestamp())
        candidate += dt.timedelta(minutes=1)
    return int((base + dt.timedelta(days=1)).timestamp())


# ---------------------------------------------------------------------------
# 站内主动消息中心 + 自动飞书推送
# ---------------------------------------------------------------------------
async def create_notification(
    uid: int,
    title: str,
    body: str,
    kind: str = "briefing",
    link_tab: str = "proactive",
    push_feishu: bool = True,
    feishu_color: str = "green",
) -> dict[str, Any]:
    pushed = 0
    if push_feishu:
        try:
            res = await feishu.send_feishu_card(uid, title, body, color=feishu_color)
            pushed = 1 if res.get("sent") else 0
        except Exception:
            pushed = 0

    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO notifications(uid, kind, title, body, link_tab, read, pushed_feishu, created_at)
            VALUES (?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (uid, kind, title[:120], body[:6000], link_tab, pushed, now),
        )
        nid = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT * FROM notifications WHERE id = ?", (nid,))
        return dict(await cur2.fetchone())


async def list_notifications(uid: int, limit: int = 30) -> tuple[list[dict[str, Any]], int]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM notifications WHERE uid = ? ORDER BY created_at DESC, id DESC LIMIT ?",
            (uid, limit),
        )
        items = [dict(r) for r in await cur.fetchall()]
        cur2 = await db.execute("SELECT COUNT(*) FROM notifications WHERE uid = ? AND read = 0", (uid,))
        unread = (await cur2.fetchone())[0]
    return items, unread


async def mark_notifications_read(uid: int, notification_id: int | None = None) -> None:
    async with get_db() as db:
        if notification_id is not None:
            await db.execute("UPDATE notifications SET read = 1 WHERE id = ? AND uid = ?", (notification_id, uid))
        else:
            await db.execute("UPDATE notifications SET read = 1 WHERE uid = ?", (uid,))
        await db.commit()


# ---------------------------------------------------------------------------
# 后台异步任务管理（Deep Research / 晨报 / 自定义自主目标）
# ---------------------------------------------------------------------------
def _decode_task(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["steps"] = json.loads(d.pop("steps_json", "[]") or "[]")
    return d


async def list_tasks(uid: int, limit: int = 20) -> list[dict[str, Any]]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM agent_tasks WHERE uid = ? ORDER BY created_at DESC LIMIT ?",
            (uid, limit),
        )
        return [_decode_task(r) for r in await cur.fetchall()]


async def get_task(uid: int, task_id: str) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM agent_tasks WHERE id = ? AND uid = ?", (task_id, uid))
        row = await cur.fetchone()
    return _decode_task(row) if row else None


async def _update_task(
    task_id: str,
    status: str | None = None,
    progress_pct: int | None = None,
    steps: list[dict[str, Any]] | None = None,
    result_markdown: str | None = None,
    result_doc_id: int | None = None,
    error: str | None = None,
    finished: bool = False,
) -> None:
    fields = []
    params: list[Any] = []
    if status is not None:
        fields.append("status = ?")
        params.append(status)
    if progress_pct is not None:
        fields.append("progress_pct = ?")
        params.append(progress_pct)
    if steps is not None:
        fields.append("steps_json = ?")
        params.append(json.dumps(steps, ensure_ascii=False))
    if result_markdown is not None:
        fields.append("result_markdown = ?")
        params.append(result_markdown)
    if result_doc_id is not None:
        fields.append("result_doc_id = ?")
        params.append(result_doc_id)
    if error is not None:
        fields.append("error = ?")
        params.append(error[:500])
    if finished:
        fields.append("finished_at = ?")
        params.append(int(time.time()))
    if not fields:
        return
    params.append(task_id)
    async with get_db() as db:
        await db.execute(f"UPDATE agent_tasks SET {', '.join(fields)} WHERE id = ?", params)
        await db.commit()


async def start_background_task(
    uid: int,
    task_type: str,
    title: str,
    goal: str,
    llm_router: ModelRouter,
    notify_feishu: bool = True,
    run_inline: bool = False,
) -> dict[str, Any]:
    task_id = "task_" + secrets.token_urlsafe(8)
    now = int(time.time())
    t_type = (
        task_type
        if task_type in ("deep_research", "briefing", "custom_goal", "self_evolution", "multi_agent")
        else "deep_research"
    )
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO agent_tasks(id, uid, task_type, title, goal, status, progress_pct, steps_json, notify_feishu, created_at, started_at)
            VALUES (?, ?, ?, ?, ?, 'running', 5, '[]', ?, ?, ?)
            """,
            (task_id, uid, t_type, title.strip()[:100], goal.strip()[:2000], int(notify_feishu), now, now),
        )
        await db.commit()

    async def _runner():
        try:
            if t_type == "briefing":
                await _execute_briefing(task_id, uid, goal, llm_router, notify_feishu)
            elif t_type == "self_evolution":
                run = await evolution.run_self_evolution(uid, llm_router, run_type="scheduled")
                body = (
                    f"{run['summary']}\n\n"
                    f"- 记忆提纯/合并：{run['memories_merged']} 条\n"
                    f"- 技能 SOP 进化：{run['skills_updated']} 项\n"
                    f"- 能力缺口发现：{run['gaps_found']} 项"
                )
                if run.get("capability_gaps"):
                    body += "\n\n**待补齐能力缺口**\n" + "\n".join(f"- {g}" for g in run["capability_gaps"])
                await _update_task(
                    task_id,
                    status="completed",
                    progress_pct=100,
                    steps=[{"label": "睡眠期自我进化完成", "detail": run["summary"], "at": int(time.time())}],
                    result_markdown=body,
                    finished=True,
                )
                if notify_feishu or run["skills_updated"] > 0 or run["gaps_found"] > 0:
                    await create_notification(
                        uid, "合家 AI · 自我进化报告", body, kind="evolution", link_tab="evolution", push_feishu=notify_feishu, feishu_color="turquoise"
                    )
            elif t_type == "custom_goal":
                await _execute_custom_goal(task_id, uid, title, goal, llm_router, notify_feishu)
            elif t_type == "multi_agent":
                from app import multi_agent

                await multi_agent.execute_multi_agent_project(
                    task_id=task_id,
                    uid=uid,
                    title=title,
                    goal=goal,
                    llm_router=llm_router,
                    notify_feishu=notify_feishu,
                    update_task=_update_task,
                    create_notification=create_notification,
                )
            else:
                await _execute_deep_research(task_id, uid, title, goal, llm_router, notify_feishu)
        except Exception as exc:
            await _update_task(task_id, status="failed", error=str(exc), finished=True)
            await create_notification(
                uid,
                f"后台任务失败：{title[:40]}",
                f"执行目标：{goal[:200]}\n\n失败原因：{exc}",
                kind="alert",
                push_feishu=notify_feishu,
                feishu_color="red",
            )
        finally:
            _RUNNING_TASKS.pop(task_id, None)

    if run_inline:
        await _runner()
    else:
        bg = asyncio.create_task(_runner())
        _RUNNING_TASKS[task_id] = bg

    return await get_task(uid, task_id)


async def _execute_custom_goal(
    task_id: str,
    uid: int,
    title: str,
    goal: str,
    llm_router: ModelRouter,
    notify_feishu: bool,
) -> None:
    """自主执行用户自定义的定时/后台目标（完整调用个人 Agent 工具链：学习、持仓、健康、知识库与办公交付）。"""
    from app.agent import run_agent_turn

    steps: list[dict[str, Any]] = []

    def add_step(label: str, detail: str = ""):
        steps.append({"label": label, "detail": detail, "at": int(time.time())})

    async with get_db() as db:
        cur = await db.execute("SELECT name FROM users WHERE id = ?", (uid,))
        u_row = await cur.fetchone()
        uname = u_row["name"] if u_row else "主人"
        now = int(time.time())
        sess_title = f"定时执行 · {title[:22]}"
        cur2 = await db.execute(
            "INSERT INTO chat_sessions(uid, title, summary, created_at, updated_at) VALUES (?, ?, '', ?, ?)",
            (uid, sess_title, now, now),
        )
        sid = cur2.lastrowid
        await db.commit()

    add_step("启动个人智能体执行器", f"目标：{title}")
    await _update_task(task_id, progress_pct=20, steps=steps)

    agent_prompt = (
        f"现在正在自动执行我预先设定的定时目标任务：**{title}**。\n"
        f"具体要求：{goal}\n\n"
        "请你直接主动调用相关工具（如查看我的学习目标与到期卡片、投资持仓与最新实时行情/公告、健康与家人档案、知识库或长期记忆等），"
        "整合成一份结构清晰、可直接落地的最终交付内容；不要反问我，直接输出完整结论与行动清单。"
    )

    final_md = ""
    used_tools: list[str] = []
    created_files: list[dict[str, Any]] = []
    async for ev in run_agent_turn(uid, uname, sid, agent_prompt, llm_router, tier="strong", max_recent=4):
        if ev.get("type") == "tool_result":
            tname = ev.get("name", "")
            used_tools.append(tname)
            add_step(f"调用工具 {tname}", str(ev.get("summary") or "")[:120])
            await _update_task(task_id, progress_pct=min(80, 25 + len(used_tools) * 12), steps=steps)
        elif ev.get("type") == "done":
            final_md = ev.get("content") or ""
            created_files = ev.get("files") or []

    if not final_md:
        final_md = f"定时任务《{title}》已执行，但模型未返回有效内容，请检查模型配置。"
    if created_files:
        file_lines = "\n".join(f"- 📎 {f.get('filename')}（可在网页端「文件」面板下载）" for f in created_files)
        final_md = f"{final_md}\n\n### 本次自动生成的交付文件\n{file_lines}"

    doc = await knowledge.ingest_document(
        uid=uid,
        title=f"【定时交付】{title[:90]}",
        content=final_md,
        source_type="digest",
        tags="定时任务 自动交付",
        llm_router=llm_router,
    )
    add_step("完成交付并存档推送", f"共调用 {len(used_tools)} 步工具，已存至知识库（文档 #{doc['id']}）")
    await _update_task(
        task_id,
        status="completed",
        progress_pct=100,
        steps=steps,
        result_markdown=final_md,
        result_doc_id=doc["id"],
        finished=True,
    )
    await create_notification(
        uid=uid,
        title=f"合家 AI · {title[:50]}",
        body=final_md[:2600] + ("\n\n…（完整内容已自动存入知识库）" if len(final_md) > 2600 else ""),
        kind="custom_goal",
        link_tab="proactive",
        push_feishu=notify_feishu,
        feishu_color="blue",
    )


async def _execute_deep_research(
    task_id: str,
    uid: int,
    title: str,
    goal: str,
    llm_router: ModelRouter,
    notify_feishu: bool,
) -> None:
    steps: list[dict[str, Any]] = []

    def add_step(label: str, detail: str = ""):
        steps.append({"label": label, "detail": detail, "at": int(time.time())})

    # Step 1: 读取个人背景 + 规划检索子问题
    memories_txt = await memory.format_memories_for_prompt(uid, max_items=15)
    profs = await profiles.list_profiles(uid)
    prof_summary = "；".join(
        f"{p['name']}({profiles.RELATION_LABELS.get(p['relation'], p['relation'])}, 生日:{p['birth_date'] or '未填'}, 过敏:{p['allergies'] or '无'})"
        for p in profs
    )
    queries = [goal[:80]]
    if await llm_router.has_chat_model():
        try:
            plan_obj = await llm_router.complete_json(
                [
                    {
                        "role": "system",
                        "content": (
                            "你是深度调研规划师。请将用户的调研目标拆解为 3 个互补的精准网络搜索词（中文为主，必要时附英文专业词）。"
                            "只返回 JSON：{\"queries\": [\"检索词1\", \"检索词2\", \"检索词3\"]}。"
                        ),
                    },
                    {"role": "user", "content": f"调研目标：{goal}\n个人背景：{prof_summary}\n记忆：{memories_txt[:600]}"},
                ],
                tier="fast",
                timeout=25.0,
            )
            q_list = plan_obj.get("queries")
            if isinstance(q_list, list) and q_list:
                queries = [str(q).strip()[:80] for q in q_list if str(q).strip()][:3]
        except Exception:
            pass

    add_step("拆解调研计划", "搜索方向：" + " / ".join(queries))
    await _update_task(task_id, progress_pct=20, steps=steps)

    # Step 2: 并发联网搜索 + 检索个人已有知识库
    search_tasks = [search.web_search(q, count=4) for q in queries]
    kb_task = knowledge.search_knowledge(uid, goal, limit=4, llm_router=llm_router)
    gathered = await asyncio.gather(*search_tasks, kb_task, return_exceptions=True)

    web_hits: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for res in gathered[:-1]:
        if isinstance(res, list):
            for item in res:
                u = item.get("url", "")
                if u and u not in seen_urls:
                    seen_urls.add(u)
                    web_hits.append(item)
    kb_hits = gathered[-1] if isinstance(gathered[-1], list) else []

    add_step("全网与知识库检索", f"找到 {len(web_hits)} 条外部线索、{len(kb_hits)} 条个人已有笔记")
    await _update_task(task_id, progress_pct=48, steps=steps)

    # Step 3: 并发深读前 3 篇高相关一手网页
    articles: list[dict[str, str]] = []
    top_candidates = web_hits[:4]
    if top_candidates:
        fetch_results = await asyncio.gather(
            *(rag.fetch_url_content(item["url"], timeout=12.0) for item in top_candidates),
            return_exceptions=True,
        )
        for item, fetched in zip(top_candidates, fetch_results):
            if isinstance(fetched, tuple):
                art_title, art_body = fetched
                articles.append(
                    {
                        "title": art_title or item["title"],
                        "url": item["url"],
                        "excerpt": art_body[:2600],
                    }
                )
            else:
                articles.append({"title": item["title"], "url": item["url"], "excerpt": item.get("snippet", "")})

    add_step("深度阅读一手网页", f"完成 {len(articles)} 篇网页正文与摘要提取")
    await _update_task(task_id, progress_pct=74, steps=steps)

    # Step 4: 综合撰写带引用的可执行报告
    sources_md = []
    for idx, art in enumerate(articles, start=1):
        sources_md.append(f"[{idx}] 标题：{art['title']}\n链接：{art['url']}\n内容节选：{art['excerpt']}")
    kb_md = "\n".join(f"- 《{h['title']}》：{h['content'][:280]}" for h in kb_hits) or "（无直接相关旧笔记）"

    if await llm_router.has_chat_model():
        report = await llm_router.complete_text(
            [
                {
                    "role": "system",
                    "content": (
                        "你是资深个人研究助理。请严格基于提供的一手资料和用户个人背景，输出一份高信息密度的中文深度调研报告（Markdown 格式）。\n"
                        "要求：\n"
                        "1. 先给「核心结论（3条以内）」；\n"
                        "2. 再按主题拆解关键证据、数据或权威建议，并用 [1]、[2] 标明来源；\n"
                        "3. 结合用户的家庭/个人档案与已有笔记，给出「可落地的行动清单」；\n"
                        "4. 末尾列出「参考来源」链接清单；不编造未出现的数据；医疗/投资保持审慎提示。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"调研目标：{goal}\n\n"
                        f"家庭与个人档案：{prof_summary}\n"
                        f"长期记忆：\n{memories_txt[:800]}\n\n"
                        f"个人已有相关笔记：\n{kb_md}\n\n"
                        f"本次检索到的一手资料：\n" + ("\n\n".join(sources_md) if sources_md else "（外部联网未返回结果，请基于通用权威知识给出调研框架并标明待核实项）")
                    ),
                },
            ],
            tier="strong",
            timeout=90.0,
            temperature=0.35,
        )
    else:
        lines = [f"# {title}\n", f"**调研目标**：{goal}\n", "## 外部检索线索\n"]
        for idx, art in enumerate(articles, start=1):
            lines.append(f"- [{idx}] **{art['title']}** ({art['url']})\n  {art['excerpt'][:220]}…")
        if kb_hits:
            lines.append("\n## 个人已有相关笔记\n" + kb_md)
        report = "\n".join(lines)

    # Step 5: 自动存入知识库 + 站内消息 + 推送飞书
    doc = await knowledge.ingest_document(
        uid=uid,
        title=f"【深度调研】{title[:90]}",
        content=report,
        source_type="digest",
        tags="深度调研 自动产出",
        llm_router=llm_router,
    )
    add_step("报告沉淀与推送", f"已自动存入知识库（文档 #{doc['id']}）")
    await _update_task(
        task_id,
        status="completed",
        progress_pct=100,
        steps=steps,
        result_markdown=report,
        result_doc_id=doc["id"],
        finished=True,
    )
    await create_notification(
        uid=uid,
        title=f"深度调研完成：{title[:50]}",
        body=report[:2200] + ("\n\n…（完整报告已自动存入知识库）" if len(report) > 2200 else ""),
        kind="research",
        link_tab="proactive",
        push_feishu=notify_feishu,
        feishu_color="blue",
    )


async def _execute_briefing(
    task_id: str,
    uid: int,
    custom_focus: str,
    llm_router: ModelRouter,
    notify_feishu: bool,
) -> None:
    steps: list[dict[str, Any]] = []

    def add_step(label: str, detail: str = ""):
        steps.append({"label": label, "detail": detail, "at": int(time.time())})

    # 1. 拉取信息雷达（RSS + 关键词搜索）
    sources = await list_watch_sources(uid, only_enabled=True)
    radar_items: list[dict[str, str]] = []
    if sources:
        async def _pull(src: dict[str, Any]) -> list[dict[str, str]]:
            try:
                if src["kind"] == "rss":
                    rows = await search.fetch_rss_feed(src["target"], limit=4)
                else:
                    rows = await search.web_search(src["target"], count=3)
                for r in rows:
                    r["watch_name"] = src["name"]
                return rows
            except Exception:
                return []

        pulled = await asyncio.gather(*(_pull(s) for s in sources[:8]))
        seen_t: set[str] = set()
        for group in pulled:
            for item in group:
                key = item.get("title", "").strip().lower()
                if key and key not in seen_t:
                    seen_t.add(key)
                    radar_items.append(item)

        now = int(time.time())
        async with get_db() as db:
            for s in sources[:8]:
                await db.execute("UPDATE watch_sources SET last_fetched_at = ? WHERE id = ?", (now, s["id"]))
            await db.commit()

    add_step("巡检信息雷达", f"扫描 {len(sources)} 个关注源，获取 {len(radar_items)} 条最新动态")
    await _update_task(task_id, progress_pct=35, steps=steps)

    # 2. 巡检个人 5 大守望信号（待办提醒/健康/儿童档案/学习到期/投资复盘 + 持仓实时行情）
    health_rep, upcoming_ev, due_cards, due_invest, active_theses, memories_txt, upcoming_rems = await asyncio.gather(
        health.health_analytics(uid, days=7),
        profiles.upcoming_health_events(uid, within_days=14),
        study.get_due_cards(uid, limit=5),
        invest.upcoming_invest_reviews(uid, within_days=7),
        invest.list_theses(uid),
        memory.format_memories_for_prompt(uid, max_items=15),
        reminders.upcoming_reminders(uid, within_hours=72),
    )

    quote_lines: list[str] = []
    tracked = [t for t in active_theses if t.get("status") != "closed"][:8]
    if tracked:
        try:
            q_res = await market.get_stock_quotes([t["symbol"] or t["name"] for t in tracked])
            for q in q_res.get("quotes", []):
                sign = "+" if (q.get("change_pct") or 0) > 0 else ""
                quote_lines.append(
                    f"- {q['name']}({q['code']})：现价 {q['price']}（{sign}{q['change_pct']}%），成交额 {q['turnover_yi']}亿，PE {q['pe_ttm']}"
                )
        except Exception:
            pass

    add_step(
        "扫描个人守望信号",
        f"到期学习卡 {len(due_cards)} 张 · 临期健康/儿童事件 {len(upcoming_ev)} 项 · 临期投资复盘 {len(due_invest)} 项 · 实时行情 {len(quote_lines)} 只",
    )
    await _update_task(task_id, progress_pct=68, steps=steps)

    today_str = dt.date.today().strftime("%Y-%m-%d")
    radar_block = "\n".join(
        f"- [{r.get('watch_name', '')}] {r['title']} ({r.get('url', '')})：{r.get('snippet', '')[:160]}"
        for r in radar_items[:12]
    ) or "（尚未配置信息雷达源，可在「主动」面板添加 RSS 或关注关键词）"

    study_block = "\n".join(
        f"- [{c['goal_title']}] 题目：{c['prompt']}" for c in due_cards[:3]
    ) or "（今日无到期复习卡片）"

    health_block = (
        f"近7天记录 {health_rep['recorded_days']} 天，平均睡眠 {health_rep['avg_sleep_7d']}h，平均精力 {health_rep['avg_energy_7d']}/5。"
        + " ".join(health_rep["insights"])
    )
    child_block = "\n".join(
        f"- {e['profile_name']} · {profiles.EVENT_KIND_LABELS.get(e['kind'], e['kind'])}《{e['title']}》计划日期：{e['next_due_date']}"
        for e in upcoming_ev
    ) or "（未来 14 天无临期体检/疫苗/复查安排）"

    invest_parts = []
    if quote_lines:
        invest_parts.append("实时行情：\n" + "\n".join(quote_lines))
    if due_invest:
        invest_parts.append(
            "临期复盘：\n"
            + "\n".join(
                f"- {t['name']}({t['symbol']}) 预定复盘日：{t['target_review_date']}，失效条件：{t['invalidation_conditions'][:120]}"
                for t in due_invest
            )
        )
    invest_block = "\n".join(invest_parts) or "（暂无跟踪标的或临期投资复盘）"
    reminder_block = "\n".join(
        f"- [{'已逾期' if r.get('overdue') else r['due_label']}] {r['title']}" + (f"（{r['note'][:60]}）" if r.get("note") else "")
        for r in upcoming_rems
    ) or "（未来 72 小时无临期待办提醒）"

    if await llm_router.has_chat_model():
        briefing_md = await llm_router.complete_text(
            [
                {
                    "role": "system",
                    "content": (
                        "你是用户的个人首席助理。请将提供的信息雷达与个人状态，合成一份 30 秒即可读完的中文「每日主动晨报」（Markdown 格式）。\n"
                        "结构清晰精炼：\n"
                        "1. **今日外部雷达精选**（若有内容，结合用户长期记忆挑最重要的 3~5 条，每条附一句话“为什么与你有关”和链接）；\n"
                        "2. **待办日程与家人健康守望**（近期待办提醒 + 成人精力/睡眠提醒 + 小朋友临期体检/疫苗/复查提醒）；\n"
                        "3. **学习 1 分钟抽考**（若有到期卡片，直接挑 1 道亮出题目邀请作答）；\n"
                        "4. **投资复盘提醒**（若有临期标的或相关新闻，简明点出）；\n"
                        "5. **今日 1 条行动建议**。禁止编造未提供的事实。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"日期：{today_str}\n额外关注：{custom_focus or '无'}\n"
                        f"长期记忆：\n{memories_txt[:600]}\n\n"
                        f"待办与定时提醒（72小时内）：\n{reminder_block}\n\n"
                        f"信息雷达素材：\n{radar_block}\n\n"
                        f"个人健康：{health_block}\n\n"
                        f"家人/小朋友临期健康事件：\n{child_block}\n\n"
                        f"到期学习卡：\n{study_block}\n\n"
                        f"临期投资复盘：\n{invest_block}"
                    ),
                },
            ],
            tier="fast",
            timeout=45.0,
            temperature=0.35,
        )
    else:
        briefing_md = (
            f"### 每日晨报 · {today_str}\n\n"
            f"**待办与提醒**\n{reminder_block}\n\n"
            f"**健康状态**\n{health_block}\n\n"
            f"**家人与小朋友健康提醒**\n{child_block}\n\n"
            f"**到期学习抽考**\n{study_block}\n\n"
            f"**临期投资复盘**\n{invest_block}\n\n"
            f"**信息雷达**\n{radar_block}"
        )

    doc = await knowledge.ingest_document(
        uid=uid,
        title=f"每日主动晨报 · {today_str}",
        content=briefing_md,
        source_type="digest",
        tags="每日晨报 主动简报",
        llm_router=llm_router,
    )
    add_step("生成晨报并推送", f"已存档至知识库（文档 #{doc['id']}）并写入消息中心")
    await _update_task(
        task_id,
        status="completed",
        progress_pct=100,
        steps=steps,
        result_markdown=briefing_md,
        result_doc_id=doc["id"],
        finished=True,
    )
    await create_notification(
        uid=uid,
        title=f"合家 AI 每日晨报 · {today_str}",
        body=briefing_md,
        kind="briefing",
        link_tab="proactive",
        push_feishu=notify_feishu,
        feishu_color="green",
    )


# ---------------------------------------------------------------------------
# 信息雷达源 & 可编程定时任务 CRUD
# ---------------------------------------------------------------------------
async def list_watch_sources(uid: int, only_enabled: bool = False) -> list[dict[str, Any]]:
    async with get_db() as db:
        sql = "SELECT * FROM watch_sources WHERE uid = ?"
        if only_enabled:
            sql += " AND enabled = 1"
        sql += " ORDER BY id DESC"
        cur = await db.execute(sql, (uid,))
        return [dict(r) for r in await cur.fetchall()]


async def add_watch_source(uid: int, kind: str, name: str, target: str, topic: str = "general") -> dict[str, Any]:
    k = kind if kind in ("rss", "keyword") else "keyword"
    clean_name = name.strip()[:60]
    clean_target = target.strip()[:400]
    if not clean_name or not clean_target:
        raise ValueError("名称和订阅目标均不能为空")
    if k == "rss":
        rag._is_safe_public_url(clean_target)
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO watch_sources(uid, kind, name, target, topic, enabled, created_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (uid, k, clean_name, clean_target, topic.strip()[:40] or "general", now),
        )
        sid = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT * FROM watch_sources WHERE id = ?", (sid,))
        return dict(await cur2.fetchone())


async def delete_watch_source(uid: int, source_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute("DELETE FROM watch_sources WHERE id = ? AND uid = ?", (source_id, uid))
        await db.commit()
        return cur.rowcount > 0


async def list_scheduled_jobs(uid: int) -> list[dict[str, Any]]:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM scheduled_jobs WHERE uid = ? ORDER BY id DESC", (uid,))
        return [dict(r) for r in await cur.fetchall()]


async def create_scheduled_job(
    uid: int,
    name: str,
    job_type: str,
    cron_expr: str,
    prompt: str = "",
    notify_feishu: bool = True,
) -> dict[str, Any]:
    clean_name = name.strip()[:80]
    if not clean_name:
        raise ValueError("定时任务名称不能为空")
    j_type = job_type if job_type in ("briefing", "deep_research", "custom_goal", "self_evolution") else "briefing"
    valid_cron = validate_cron(cron_expr)
    now = int(time.time())
    next_run = compute_next_run(valid_cron, after_ts=now)
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO scheduled_jobs(uid, name, job_type, cron_expr, prompt, enabled, notify_feishu, next_run_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
            """,
            (uid, clean_name, j_type, valid_cron, prompt.strip()[:1200], int(notify_feishu), next_run, now, now),
        )
        jid = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT * FROM scheduled_jobs WHERE id = ?", (jid,))
        return dict(await cur2.fetchone())


async def toggle_scheduled_job(uid: int, job_id: int, enabled: bool) -> dict[str, Any] | None:
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM scheduled_jobs WHERE id = ? AND uid = ?", (job_id, uid))
        row = await cur.fetchone()
        if not row:
            return None
        next_run = compute_next_run(row["cron_expr"], after_ts=now) if enabled else row["next_run_at"]
        await db.execute(
            "UPDATE scheduled_jobs SET enabled = ?, next_run_at = ?, updated_at = ? WHERE id = ? AND uid = ?",
            (int(enabled), next_run, now, job_id, uid),
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM scheduled_jobs WHERE id = ?", (job_id,))
        return dict(await cur2.fetchone())


async def delete_scheduled_job(uid: int, job_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute("DELETE FROM scheduled_jobs WHERE id = ? AND uid = ?", (job_id, uid))
        await db.commit()
        return cur.rowcount > 0


async def setup_personal_autopilot(uid: int, briefing_time: str = "08:00") -> dict[str, Any]:
    """懒人一键开启个人主动守望：自动配置每日晨报（推飞书）与每周日深夜自动自我进化（幂等去重）。"""
    hour, minute = 8, 0
    parts = (briefing_time or "08:00").strip().split(":")
    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
        hour = max(0, min(23, int(parts[0])))
        minute = max(0, min(59, int(parts[1])))

    existing = await list_scheduled_jobs(uid)
    has_briefing = any(j["job_type"] == "briefing" and j["enabled"] for j in existing)
    has_evo = any(j["job_type"] == "self_evolution" and j["enabled"] for j in existing)

    created: list[dict[str, Any]] = []
    if not has_briefing:
        created.append(
            await create_scheduled_job(
                uid=uid,
                name=f"每日主动晨报（{hour:02d}:{minute:02d}）",
                job_type="briefing",
                cron_expr=f"{minute} {hour} * * *",
                prompt="汇总今日待办提醒、家人与小朋友临期健康安排、到期学习抽考、持仓实时行情与信息雷达精选",
                notify_feishu=True,
            )
        )
    if not has_evo:
        created.append(
            await create_scheduled_job(
                uid=uid,
                name="每周日深夜自动自我进化",
                job_type="self_evolution",
                cron_expr="0 23 * * 0",
                prompt="定期巩固长期记忆、将反思错题升级为可复用技能 SOP 并审计能力缺口",
                notify_feishu=False,
            )
        )

    if created:
        names = "、".join(j["name"] for j in created)
        summary = f"已一键开启主动守望：{names}"
    else:
        summary = "每日主动晨报与每周自动自我进化均已处于开启状态，无需重复配置。"
    return {"created": created, "already_active": not bool(created), "summary": summary}


async def run_due_scheduled_jobs(llm_router: ModelRouter, now_ts: int | None = None) -> int:
    """扫描所有到期的定时主动任务并派发执行（防止重复触发）。"""
    now = now_ts or int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM scheduled_jobs WHERE enabled = 1 AND next_run_at > 0 AND next_run_at <= ?",
            (now,),
        )
        due_jobs = [dict(r) for r in await cur.fetchall()]

    fired = 0
    for job in due_jobs:
        next_run = compute_next_run(job["cron_expr"], after_ts=now)
        async with get_db() as db:
            cur = await db.execute(
                """
                UPDATE scheduled_jobs
                SET last_run_at = ?, next_run_at = ?, last_status = 'triggered', updated_at = ?
                WHERE id = ? AND next_run_at <= ?
                """,
                (now, next_run, now, job["id"], now),
            )
            await db.commit()
            if cur.rowcount == 0:
                continue
        await start_background_task(
            uid=job["uid"],
            task_type=job["job_type"],
            title=job["name"],
            goal=job["prompt"] or job["name"],
            llm_router=llm_router,
            notify_feishu=bool(job["notify_feishu"]),
        )
        fired += 1
    return fired


async def proactive_heartbeat_loop(llm_router: ModelRouter, stop_event: asyncio.Event) -> None:
    """常驻主动心跳协程：每 30 秒检查定时任务、到期一次性提醒与事件/异动守望规则。"""
    while not stop_event.is_set():
        try:
            await run_due_scheduled_jobs(llm_router)
            await reminders.fire_due_reminders()
            await monitors.evaluate_watch_rules(llm_router, force=False)
        except Exception:
            logger.exception("proactive heartbeat loop tick failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=30.0)
        except asyncio.TimeoutError:
            continue
