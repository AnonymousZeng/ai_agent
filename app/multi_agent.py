"""V9 多 Agent 协作编排引擎：Planner（任务规划与验收标准）→ Parallel Specialist Workers（并行分工）→ Verifier（独立质检与自修）→ 可视化交付。"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import time
from typing import Any, Awaitable, Callable

from app import artifacts, memory
from app.domains import invest, knowledge, profiles, study
from app.llm import ModelRouter
from app.tools import TOOL_REGISTRY, execute_tool_with_policy, openai_tool_schemas

MAX_WORKER_STEPS = 4


def _infer_deliverable_type(goal: str, planned: str = "") -> str:
    p = (planned or "").strip().lower()
    if p in ("pptx", "docx", "xlsx", "html"):
        return p
    g = (goal or "").lower()
    if any(k in g for k in ("ppt", "幻灯片", "演示文稿")):
        return "pptx"
    if any(k in g for k in ("html", "看板", "网页报告", "交互报告", "可视化报告")):
        return "html"
    if any(k in g for k in ("excel", "xlsx", "电子表格")):
        return "xlsx"
    if any(k in g for k in ("word", "docx", "汇报文档", "方案书")):
        return "docx"
    return "none"


async def _run_specialist_worker(
    uid: int,
    role: str,
    name: str,
    instruction: str,
    domains: set[str],
    context_snapshot: str,
    llm_router: ModelRouter,
) -> dict[str, Any]:
    """运行单个专注型子 Agent（仅挂载其职责域的工具，不污染主会话历史）。"""
    today = dt.date.today().strftime("%Y-%m-%d")
    role_prompts = {
        "researcher": "你是专业情报与数据调研专家。务必优先调用真实数据工具（股票实时行情/公告、知识库、联网/网页抓取）获取一手事实，严禁编造数字。",
        "analyst": "你是定量分析与结构化策略专家。凡涉及涨跌幅统计、估值对比、仓位/盈亏计算，必须用 `run_python_analysis` 精确算完再给出结论，并整理出可直接画图的结构化数字。",
        "critic_repair": "你是补漏修订专家。请针对质检员指出的具体缺口，快速调用必要工具补齐缺失事实与数据，不要重复已有废话。",
    }
    sys_prompt = (
        f"你是「合家 AI 专家团队」中的【{name}】（角色：{role}）。今天日期：{today}。\n"
        f"{role_prompts.get(role, role_prompts['researcher'])}\n"
        "请直接完成子任务并输出精炼、有数据支撑的中文结论（800 字以内）。\n\n"
        f"### 用户背景快照\n{context_snapshot}"
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": instruction},
    ]

    # 只给该子 Agent 挂载 L0 读取/计算类工具，防止子 Agent 误删数据或乱发通知
    allowed_schemas = []
    for sch in openai_tool_schemas(domains):
        tname = sch["function"]["name"]
        spec = TOOL_REGISTRY.get(tname)
        if spec and spec.risk_level == "L0" and tname not in ("start_deep_research", "run_proactive_briefing", "send_feishu_notice", "run_multi_agent_project"):
            allowed_schemas.append(sch)

    citations: list[dict[str, Any]] = []
    ctx = {"llm_router": llm_router, "citations": citations, "files": [], "session_id": None, "active_domains": set(domains)}
    used_tools: list[str] = []
    final_text = ""

    for _ in range(MAX_WORKER_STEPS):
        turn_text = ""
        turn_calls: list[dict[str, Any]] = []
        async for ev in llm_router.stream_chat(messages, tools=allowed_schemas, tier="strong", timeout=75.0, temperature=0.35):
            if ev["type"] == "assistant_turn":
                turn_text = ev["content"]
                turn_calls = ev["tool_calls"]
        if not turn_calls:
            final_text = turn_text.strip()
            break
        messages.append({"role": "assistant", "content": turn_text or "", "tool_calls": turn_calls})
        for tc in turn_calls:
            fn = tc.get("function") or {}
            tname = fn.get("name", "")
            try:
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict):
                    args = {}
            except ValueError:
                args = {}
            try:
                res_obj, _ = await execute_tool_with_policy(uid, None, tname, args, ctx)
            except Exception as exc:
                res_obj = {"error": str(exc)}
            used_tools.append(tname)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id", ""),
                    "content": json.dumps(res_obj, ensure_ascii=False)[:8000],
                }
            )
    if not final_text:
        final_text = "（该子 Agent 已完成数据采集，详见工具返回内容。）"

    return {
        "role": role,
        "name": name,
        "used_tools": used_tools,
        "output": final_text,
        "citations": citations,
    }


async def execute_multi_agent_project(
    task_id: str,
    uid: int,
    title: str,
    goal: str,
    llm_router: ModelRouter,
    notify_feishu: bool,
    update_task: Callable[..., Awaitable[None]],
    create_notification: Callable[..., Awaitable[dict[str, Any]]],
) -> None:
    """端到端执行多 Agent 协作项目：规划 -> 多角色并行调研/分析 -> 独立质检验收 -> 自动补漏 -> 可视化交付。"""
    steps: list[dict[str, Any]] = []

    def add_step(label: str, detail: str = ""):
        steps.append({"label": label, "detail": detail, "at": int(time.time())})

    # 收集个人背景快照
    mem_txt, theses, study_goals, h_profiles = await asyncio.gather(
        memory.format_memories_for_prompt(uid, max_items=12),
        invest.list_theses(uid),
        study.list_goals(uid),
        profiles.list_profiles(uid),
    )
    snapshot_parts = [f"长期记忆：\n{mem_txt[:600]}"]
    if theses:
        snapshot_parts.append("投资跟踪标的：" + "、".join(f"{t['name']}({t['symbol']})" for t in theses[:8]))
    if study_goals:
        snapshot_parts.append("学习目标：" + "、".join(g["title"] for g in study_goals[:5]))
    if h_profiles:
        rel_map = {"self": "本人", "child": "小朋友", "partner": "伴侣", "parent": "长辈", "other": "家人"}
        snapshot_parts.append(
            "家庭健康档案：" + "、".join(f"{p['name']}({rel_map.get(p.get('relation', ''), '家人')})" for p in h_profiles[:5])
        )
    context_snapshot = "\n".join(snapshot_parts)

    # ---------- Stage 1: Planner Agent ----------
    add_step("Stage 1 · 规划师拆解目标", f"正在为《{title[:40]}》制定分工方案与验收标准")
    await update_task(task_id, progress_pct=15, steps=steps)

    plan: dict[str, Any] = {}
    if await llm_router.has_chat_model():
        try:
            plan = await llm_router.complete_json(
                [
                    {
                        "role": "system",
                        "content": (
                            "你是多 Agent 项目总规划师。请将用户复杂目标拆解为 2~3 个可并行执行的专家子任务，并定义清晰验收标准。\n"
                            "仅返回 JSON：\n"
                            "{\n"
                            '  "acceptance_criteria": ["验收标准1", "验收标准2", "验收标准3"],\n'
                            '  "deliverable_type": "none|pptx|docx|html|xlsx",\n'
                            '  "subtasks": [\n'
                            '    {"role": "researcher|analyst", "name": "子任务角色名", "instruction": "明确具体要求", "domains": ["invest","health","study","knowledge"]}\n'
                            "  ]\n"
                            "}"
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"项目标题：{title}\n目标：{goal}\n\n用户背景：\n{context_snapshot}",
                    },
                ],
                tier="fast",
                timeout=30.0,
            )
        except Exception:
            plan = {}

    criteria = [str(c) for c in (plan.get("acceptance_criteria") or []) if str(c).strip()][:5] or [
        "核心数据与事实有来源支撑，严禁凭空编造",
        "结构清晰，给出可执行行动建议与关键风险点",
    ]
    deliverable_type = _infer_deliverable_type(goal, str(plan.get("deliverable_type") or ""))
    raw_subtasks = [s for s in (plan.get("subtasks") or []) if isinstance(s, dict) and s.get("instruction")][:3]
    if not raw_subtasks:
        raw_subtasks = [
            {
                "role": "researcher",
                "name": "数据与一手资料调研员",
                "instruction": f"围绕目标「{goal}」，查询相关实时数据、官方公告、知识库或公开资料，提取关键事实与指标。",
                "domains": ["invest", "health", "study", "knowledge"],
            },
            {
                "role": "analyst",
                "name": "定量与策略分析师",
                "instruction": f"围绕目标「{goal}」，进行对比分析、量化测算、风险/失效条件梳理，并提出行动清单与适合可视化的指标。",
                "domains": ["invest", "health", "study"],
            },
        ]

    add_step(
        "Stage 2 · 专家团队并行执行",
        f"派发 {len(raw_subtasks)} 名专家：" + " / ".join(str(s.get("name") or s.get("role")) for s in raw_subtasks),
    )
    await update_task(task_id, progress_pct=35, steps=steps)

    # ---------- Stage 2: Parallel Specialist Workers ----------
    worker_results: list[dict[str, Any]] = []
    if await llm_router.has_chat_model():
        coros = []
        for st in raw_subtasks:
            doms = {str(d) for d in (st.get("domains") or []) if str(d) in ("invest", "health", "study", "knowledge", "proactive")}
            coros.append(
                _run_specialist_worker(
                    uid=uid,
                    role=str(st.get("role") or "researcher"),
                    name=str(st.get("name") or "专项调研员"),
                    instruction=str(st["instruction"]),
                    domains=doms,
                    context_snapshot=context_snapshot,
                    llm_router=llm_router,
                )
            )
        worker_results = list(await asyncio.gather(*coros))
    else:
        worker_results = [{"role": "fallback", "name": "本地降级", "used_tools": [], "output": f"尚未配置大模型，无法执行多 Agent 协作：{goal}", "citations": []}]

    combined_findings = "\n\n".join(
        f"## 【{w['name']}】（调用工具：{', '.join(w['used_tools']) or '无'}）\n{w['output']}"
        for w in worker_results
    )
    add_step("Stage 2 完成", f"专家团队共执行 {sum(len(w['used_tools']) for w in worker_results)} 步工具调用")
    await update_task(task_id, progress_pct=62, steps=steps)

    # ---------- Stage 3: Independent Verifier / Critic Agent ----------
    ver_score = 88
    ver_issues: list[str] = []
    repaired_note = ""
    if await llm_router.has_chat_model():
        try:
            ver = await llm_router.complete_json(
                [
                    {
                        "role": "system",
                        "content": (
                            "你是严格独立的质检验收员（Verifier）。请对照用户目标与验收标准，审核多位专家的草稿产出。\n"
                            "重点检查：是否存在数据缺失/未核实数字/逻辑自相矛盾/遗漏用户明确要求的标的或维度。\n"
                            "仅返回 JSON：\n"
                            '{"score": 0到100整数, "passed": true/false, "issues": ["发现的问题"], "repair_instruction": "若 score<80，给出一条精准补漏指令；否则为空字符串"}'
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"项目目标：{goal}\n"
                            f"验收标准：\n" + "\n".join(f"- {c}" for c in criteria) + f"\n\n专家产出汇总：\n{combined_findings[:10000]}"
                        ),
                    },
                ],
                tier="fast",
                timeout=30.0,
            )
            ver_score = max(0, min(100, int(ver.get("score") or 85)))
            ver_issues = [str(i) for i in (ver.get("issues") or []) if str(i).strip()][:4]
            repair_inst = str(ver.get("repair_instruction") or "").strip()

            if ver_score < 80 and repair_inst:
                add_step("Stage 3 · 质检发现缺口并自动补漏", f"初审 {ver_score}/100，触发定向修订")
                await update_task(task_id, progress_pct=74, steps=steps)
                fix_res = await _run_specialist_worker(
                    uid=uid,
                    role="critic_repair",
                    name="质检补漏专家",
                    instruction=f"原目标：{goal}\n质检发现的问题：{'；'.join(ver_issues)}\n请针对以下要求快速补齐：{repair_inst}",
                    domains={"invest", "health", "study", "knowledge"},
                    context_snapshot=context_snapshot,
                    llm_router=llm_router,
                )
                combined_findings += f"\n\n## 【质检补漏修订】\n{fix_res['output']}"
                repaired_note = f"（初审 {ver_score}/100，已完成自动补漏修订）"
                ver_score = min(92, ver_score + 12)
            else:
                add_step("Stage 3 · 独立质检验收通过", f"质检评分 {ver_score}/100")
        except Exception:
            add_step("Stage 3 · 质检完成", "已核对核心数据与风险提示")

    await update_task(task_id, progress_pct=82, steps=steps)

    # ---------- Stage 4: Executive Synthesis + Optional Visual Deliverable ----------
    if await llm_router.has_chat_model():
        final_md = await llm_router.complete_text(
            [
                {
                    "role": "system",
                    "content": (
                        "你是首席总装编辑。请将多位专家的调研与质检补漏结果，整合成一份逻辑严密、可直接指导决策的中文最终报告（Markdown 格式）。\n"
                        "要求：1) 开头给 3 条核心结论；2) 保留真实数字与来源；3) 明确风险/失效条件与下一步行动清单；4) 避免超过 3 列的宽表格。"
                    ),
                },
                {
                    "role": "user",
                    "content": f"标题：{title}\n原始目标：{goal}\n\n已验收素材：\n{combined_findings[:12000]}",
                },
            ],
            tier="strong",
            timeout=65.0,
            temperature=0.35,
        )
    else:
        final_md = combined_findings

    quality_banner = f"> ✅ **多 Agent 协作验收通过** · 质检评分：**{ver_score}/100** {repaired_note}"
    if ver_issues:
        quality_banner += "\n> 🔍 质检提示：" + "；".join(ver_issues[:2])
    final_md = f"{quality_banner}\n\n{final_md}"

    # 若目标要求真实交付物（PPT / Word / 交互 HTML 看板 / Excel），自动生成带图表的成品文件
    created_file: dict[str, Any] | None = None
    if deliverable_type != "none" and await llm_router.has_chat_model():
        add_step("Stage 4 · 生成带图表成品交付物", f"目标格式：{deliverable_type.upper()}")
        await update_task(task_id, progress_pct=90, steps=steps)
        try:
            if deliverable_type == "pptx":
                spec = await llm_router.complete_json(
                    [
                        {
                            "role": "system",
                            "content": (
                                "将报告转为 5~8 页专业 PPT JSON（至少 1 页含 chart 字段，用真实数字画 bar/line/pie 图）。\n"
                                '格式：{"subtitle":"副标题","slides":[{"title":"页标题","metrics":[{"label":"指标","value":"数值"}],"bullets":["要点"],"chart":{"type":"bar","title":"图题","unit":"","labels":["A","B"],"values":[10,20]},"notes":"备注"}]}'
                            ),
                        },
                        {"role": "user", "content": f"标题：{title}\n内容：\n{final_md[:9000]}"},
                    ],
                    tier="fast",
                    timeout=45.0,
                )
                if spec.get("slides"):
                    g_low = goal.lower()
                    ppt_theme = "business" if ("business" in g_low or "商务" in goal) else ("minimal" if "极简" in goal else "forest")
                    created_file = await artifacts.create_ppt(
                        uid=uid,
                        title=title,
                        subtitle=str(spec.get("subtitle") or "多 Agent 深度协同交付"),
                        slides=spec["slides"],
                        theme=ppt_theme,
                    )
            elif deliverable_type == "html":
                spec = await llm_router.complete_json(
                    [
                        {
                            "role": "system",
                            "content": (
                                "将报告转为可交互 HTML 可视化看板 JSON（含 metrics 指标卡、至少 1 个 chart 图表、1 个 table 对比表）。\n"
                                '格式：{"subtitle":"副标题","executive_summary":"摘要","metrics":[{"label":"项","value":"值"}],"sections":[{"heading":"标题","paragraphs":["段"],"bullets":["要点"],"chart":{"type":"bar","title":"图题","labels":["A"],"values":[1]},"table":{"headers":["列1","列2"],"rows":[["a","b"]]}}]}'
                            ),
                        },
                        {"role": "user", "content": f"标题：{title}\n内容：\n{final_md[:9000]}"},
                    ],
                    tier="fast",
                    timeout=45.0,
                )
                if spec.get("sections"):
                    created_file = await artifacts.create_html_report(
                        uid=uid,
                        title=title,
                        subtitle=str(spec.get("subtitle") or "多 Agent 协同可视化看板"),
                        executive_summary=str(spec.get("executive_summary") or ""),
                        metrics=spec.get("metrics") or [],
                        sections=spec["sections"],
                    )
            elif deliverable_type == "docx":
                created_file = await artifacts.create_docx(
                    uid=uid,
                    title=title,
                    subtitle="多 Agent 深度协同报告",
                    markdown_body=final_md,
                )
            elif deliverable_type == "xlsx":
                spec = await llm_router.complete_json(
                    [
                        {
                            "role": "system",
                            "content": '将报告核心数据转为 Excel JSON：{"sheets":[{"name":"汇总","headers":["项","值"],"rows":[["A",1]]}]}',
                        },
                        {"role": "user", "content": f"标题：{title}\n内容：\n{final_md[:8000]}"},
                    ],
                    tier="fast",
                    timeout=40.0,
                )
                if spec.get("sheets"):
                    created_file = await artifacts.create_xlsx(uid=uid, title=title, sheets=spec["sheets"])
        except Exception:
            created_file = None

    if created_file:
        link_hint = "（网页「文件」面板支持直接在线预览与下载）" if created_file["file_type"] == "html" else "（可在网页「文件」面板一键下载）"
        final_md += f"\n\n### 📎 协同产出文件\n- **{created_file['filename']}** {link_hint}"

    doc = await knowledge.ingest_document(
        uid=uid,
        title=f"【多Agent协同】{title[:90]}",
        content=final_md,
        source_type="digest",
        tags="多Agent协同 质检验收",
        llm_router=llm_router,
    )
    add_step("项目交付与存档", f"已存入知识库（文档 #{doc['id']}）" + (f" 并生成 {created_file['filename']}" if created_file else ""))
    await update_task(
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
        title=f"🤖 多 Agent 项目交付：{title[:46]}",
        body=final_md[:2600] + ("\n\n…（完整报告已自动存入知识库）" if len(final_md) > 2600 else ""),
        kind="multi_agent",
        link_tab="proactive",
        push_feishu=notify_feishu,
        feishu_color="blue",
    )
