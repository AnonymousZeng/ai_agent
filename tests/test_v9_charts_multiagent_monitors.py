"""V9 三大核心能力回归测试：高清中文图表嵌入 PPT/Word & 交互 HTML 看板、动态 JS 网页抓取、多 Agent 规划-并行-质检闭环、事件异动实时预警。"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

from docx import Document
import httpx
from pptx import Presentation
import pytest

from app import artifacts, auth, autonomous, charts, db, rag
from app.domains import monitors
from app.llm import ModelRouter
from app.main import app
from app.tools import execute_tool_with_policy, undo_action


@pytest.fixture
async def authed_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    auth._LIMITS.clear()
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        res = await c.post("/api/auth/setup", json={"name": "友根", "password": "password12345"})
        assert res.status_code == 200
        yield c


async def test_charts_ppt_docx_and_interactive_html_preview(authed_client: httpx.AsyncClient):
    # 1. 四类中文图表渲染
    for ctype in ("bar", "horizontal_bar", "line", "pie"):
        png = charts.render_chart_bytes(
            {"type": ctype, "title": f"测试图表-{ctype}", "unit": "%", "labels": ["三花智控", "紫光股份", "君正集团"], "values": [5.2, 2.8, 1.5]}
        )
        assert png[:8] == b"\x89PNG\r\n\x1a\n"
        assert len(png) > 4000

    # 2. 带图 PPT (.pptx)
    ppt_info = await artifacts.create_ppt(
        uid=1,
        title="持仓可视化复盘",
        slides=[
            {
                "title": "持仓涨跌幅对比",
                "bullets": ["三花智控领涨 +5.2%", "科技制造主线强势"],
                "chart": {"type": "bar", "title": "今日涨跌幅", "unit": "%", "labels": ["三花", "紫光"], "values": [5.2, 2.8]},
            },
            {
                "title": "仓位结构占比",
                "chart": {"type": "pie", "title": "仓位分布", "labels": ["三花", "紫光", "君正"], "values": [40, 35, 25]},
            },
        ],
    )
    prs = Presentation(artifacts.artifacts_dir() / f"{ppt_info['id']}.pptx")
    assert len(prs.slides) == 3
    # 第 2、3 页均包含嵌入的图片 shape（MSO_SHAPE_TYPE.PICTURE == 13）
    assert any(sh.shape_type == 13 for sh in prs.slides[1].shapes)
    assert any(sh.shape_type == 13 for sh in prs.slides[2].shapes)

    # 3. 带图 Word (.docx)
    doc_info = await artifacts.create_docx(
        uid=1,
        title="月度复盘报告",
        sections=[
            {
                "heading": "核心走势",
                "paragraphs": ["本月组合整体表现稳健。"],
                "chart": {"type": "line", "title": "净值曲线", "labels": ["W1", "W2", "W3"], "values": [1.0, 1.04, 1.08]},
            }
        ],
    )
    wdoc = Document(artifacts.artifacts_dir() / f"{doc_info['id']}.docx")
    assert len(wdoc.inline_shapes) == 1

    # 4. 交互式 HTML 报告 + 在线预览路由
    html_info = await artifacts.create_html_report(
        uid=1,
        title="持仓交互看板",
        executive_summary="整体估值合理，关注业绩兑现。",
        metrics=[{"label": "持仓数", "value": "5 只", "delta": "分散配置"}],
        sections=[
            {
                "heading": "涨跌可视化与明细",
                "chart": {"type": "horizontal_bar", "title": "涨跌幅", "unit": "%", "labels": ["三花", "紫光"], "values": [5.2, 2.8]},
                "table": {"headers": ["标的", "涨跌幅"], "rows": [["三花智控", "+5.2%"], ["紫光股份", "+2.8%"]]},
            }
        ],
    )
    assert html_info["preview_url"].endswith("/preview")
    pv = await authed_client.get(html_info["preview_url"])
    assert pv.status_code == 200
    assert "data:image/png;base64," in pv.text
    assert "tbl-filter" in pv.text
    assert "script-src 'unsafe-inline'" in pv.headers.get("content-security-policy", "")


def test_dynamic_js_html_extraction():
    # 公众号 DOM 提取
    wx_html = '<html><head><title>x</title></head><body><h1 id="activity-name">深度研报标题</h1><div id="js_content"><p>第一段详细分析内容，涵盖核心财务指标与行业逻辑。</p><p>第二段给出明确的风险提示和结论。</p></div></body></html>'
    t, b = rag.extract_html_article(wx_html)
    assert t == "深度研报标题"
    assert "核心财务指标" in b

    # SPA 空壳检测
    spa_shell = '<html><body><div id="root"></div><script>window.__NEXT_DATA__={}</script></body></html>'
    _, empty_body = rag.extract_html_article(spa_shell)
    assert rag._is_js_rendered_shell(spa_shell, empty_body) is True


async def test_multi_agent_plan_parallel_verify_and_repair(authed_client: httpx.AsyncClient):
    """验证多 Agent 流水线：规划 -> 并行专家 -> 质检打 72 分触发自动补漏 -> 生成带图 HTML 看板。"""

    class _MultiAgentMockRouter(ModelRouter):
        def __init__(self):
            self.json_calls = 0

        async def has_chat_model(self) -> bool:
            return True

        async def complete_json(self, messages, tier="fast", timeout=35.0):
            self.json_calls += 1
            if self.json_calls == 1:  # Planner
                return {
                    "acceptance_criteria": ["必须包含真实估值数据", "必须列出核心风险"],
                    "deliverable_type": "html",
                    "subtasks": [
                        {"role": "researcher", "name": "情报调研员", "instruction": "查持仓动态", "domains": ["invest"]},
                        {"role": "analyst", "name": "定量分析师", "instruction": "对比核心指标", "domains": ["invest"]},
                    ],
                }
            if self.json_calls == 2:  # Verifier -> 72分触发自动补漏
                return {
                    "score": 72,
                    "passed": False,
                    "issues": ["缺少行业龙头估值对比"],
                    "repair_instruction": "补充行业龙头 PE 均值对比",
                }
            # Deliverable HTML spec
            return {
                "subtitle": "多 Agent 质检交付",
                "executive_summary": "双专家调研并通过独立质检补漏。",
                "metrics": [{"label": "质检评分", "value": "84/100"}],
                "sections": [
                    {
                        "heading": "估值对比",
                        "bullets": ["核心标的估值处于历史中位"],
                        "chart": {"type": "bar", "title": "PE对比", "labels": ["三花", "行业均值"], "values": [28, 32]},
                    }
                ],
            }

        async def stream_chat(self, messages, tools=None, tier="strong", timeout=90.0, temperature=0.5):
            # 模拟模型一次性并发返回 5 个 tool_calls，验证不会截断导致 HTTP 400 tool_call_id 缺失
            has_tool_reply = any(m.get("role") == "tool" for m in messages)
            if not has_tool_reply:
                five_calls = [
                    {
                        "id": f"call_batch_{i}",
                        "type": "function",
                        "function": {"name": "list_invest_theses", "arguments": "{}"},
                    }
                    for i in range(5)
                ]
                yield {"type": "assistant_turn", "content": "", "tool_calls": five_calls}
            else:
                tool_ids = [m.get("tool_call_id") for m in messages if m.get("role") == "tool"]
                assert len(tool_ids) == 5
                yield {"type": "assistant_turn", "content": "专家完成子任务调研：三花智控 PE 约 28 倍，行业均值 32 倍。", "tool_calls": []}

        async def complete_text(self, messages, tier="fast", timeout=35.0, temperature=0.4, uid=None):
            return "### 核心结论\n1. 核心标的估值具备性价比。\n2. 已通过独立质检补齐行业龙头对比。"

    task = await autonomous.start_background_task(
        uid=1,
        task_type="multi_agent",
        title="持仓深度对比看板",
        goal="帮我深度对比持仓股票估值并生成交互 HTML 看板",
        llm_router=_MultiAgentMockRouter(),
        notify_feishu=False,
        run_inline=True,
    )
    assert task["status"] == "completed"
    assert "自动补漏修订" in task["result_markdown"]
    assert task["result_doc_id"] is not None
    files = await artifacts.list_files(1)
    assert any(f["file_type"] == "html" for f in files)


async def test_event_driven_watch_rules_and_alerts(authed_client: httpx.AsyncClient):
    # 1. 创建股价异动规则 + L1 工具撤销验证
    r_create = await authed_client.post(
        "/api/proactive/watch-rules",
        json={
            "name": "三花盘中异动±5%",
            "rule_type": "stock_move",
            "target": "002050",
            "condition": {"pct_threshold": 5.0},
            "cooldown_minutes": 60,
            "notify_feishu": False,
        },
    )
    assert r_create.status_code == 200
    rule_id = r_create.json()["rule"]["id"]

    with patch(
        "app.market.get_stock_quotes",
        new=AsyncMock(
            return_value={
                "quotes": [{"name": "三花智控", "code": "002050", "price": 28.5, "change_pct": 6.25}],
                "unresolved": [],
            }
        ),
    ):
        chk = await authed_client.post("/api/proactive/watch-rules/check-now")
        assert chk.status_code == 200
        alerts = chk.json()["alerts"]
        assert len(alerts) == 1
        assert "三花智控" in alerts[0]["body"]

    # 2. 新公告监控：首次建立基线不刷屏，二次出现新业绩公告立刻预警
    await monitors.create_watch_rule(
        uid=1,
        name="三花业绩公告监控",
        rule_type="stock_announcement",
        target="002050",
        condition={"keywords": ["业绩", "预告"]},
        notify_feishu=False,
    )
    ann_seed = {"quote": {"name": "三花智控"}, "announcements": [{"title": "日常董事会决议", "date": "2026-12-01", "url": ""}]}
    ann_new = {
        "quote": {"name": "三花智控"},
        "announcements": [
            {"title": "2026年度业绩预告（预增35%）", "date": "2026-12-03", "url": "https://example.com/a1"},
            {"title": "日常董事会决议", "date": "2026-12-01", "url": ""},
        ],
    }
    # 停用第一条股价规则避免干扰
    await monitors.toggle_watch_rule(1, rule_id, False)
    with patch("app.market.get_stock_news_and_announcements", new=AsyncMock(return_value=ann_seed)):
        a0 = await monitors.evaluate_watch_rules(uid=1, force=False)
        assert a0 == []  # 首次种子建立基线，绝不误报旧公告
    with patch("app.market.get_stock_news_and_announcements", new=AsyncMock(return_value=ann_new)):
        a1 = await monitors.evaluate_watch_rules(uid=1, force=True)
        assert len(a1) == 1
        assert "业绩预告" in a1[0]["body"]

    # 3. L1 工具创建规则并一键撤销
    res, act = await execute_tool_with_policy(
        uid=1,
        session_id=None,
        name="create_watch_rule",
        arguments={"name": "临时监控", "rule_type": "stock_move", "target": "601216", "pct_threshold": 4, "notify_feishu": False},
        ctx={"llm_router": ModelRouter(), "citations": [], "files": []},
    )
    assert res["ok"] is True
    assert act and act["risk_level"] == "L1"
    undone = await undo_action(1, act["id"])
    assert undone["status"] == "undone"
    assert all(r["name"] != "临时监控" for r in await monitors.list_watch_rules(1))
