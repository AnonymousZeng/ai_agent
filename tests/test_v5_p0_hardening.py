"""V5 P0 提智与稳定性回归测试：动态工具路由、前缀缓存稳定、custom_goal 执行器、僵死任务自愈、飞书富文本与 Token 统计。"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import httpx
import pytest

from app import autonomous, db
from app.agent import build_system_prompt, run_agent_turn
from app.channels import feishu
from app.db import get_db
from app.llm import ModelRouter
from app.main import app
from app.tools import TOOL_DOMAINS, openai_tool_schemas, select_domains_for_text


@pytest.fixture
async def authed_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        res = await c.post("/api/auth/setup", json={"name": "友根", "password": "password12345"})
        assert res.status_code == 200
        yield c


def test_dynamic_tool_routing_and_schema_reduction():
    all_schemas = openai_tool_schemas(None)
    all_chars = len(json.dumps(all_schemas, ensure_ascii=False))

    invest_domains = select_domains_for_text("帮我看看三花智控 002050 今天行情和公告")
    assert "invest" in invest_domains
    assert "health" not in invest_domains
    invest_schemas = openai_tool_schemas(invest_domains)
    invest_chars = len(json.dumps(invest_schemas, ensure_ascii=False))
    assert len(invest_schemas) < len(all_schemas) * 0.5
    assert invest_chars < all_chars * 0.5
    invest_names = {s["function"]["name"] for s in invest_schemas}
    assert {"get_stock_quotes", "get_stock_news_and_announcements", "enable_tool_domains"}.issubset(invest_names)

    # 验证短追问能继承上一轮上下文所属域
    followup_domains = select_domains_for_text(
        "那再帮我做个 Excel 表格导出",
        recent_history=[{"role": "user", "content": "帮我看看果果最近的疫苗安排"}],
    )
    assert "office" in followup_domains
    assert "health" in followup_domains


def test_system_prompt_prefix_cache_stable():
    p1 = build_system_prompt("友根", "- 偏好简洁", "")
    # 不再在系统提示词开头包含 HH:MM 分钟级时间戳，防止每分钟击穿前缀缓存
    assert not re.search(r"\b\d{2}:\d{2}\b", p1)
    assert "enable_tool_domains" in p1


async def test_enable_tool_domains_mid_turn_and_files_persisted(authed_client: httpx.AsyncClient):
    """验证模型在单轮内调用 enable_tool_domains 动态解锁领域，并验证 chat_messages.files 持久化。"""

    class _DynamicRouter(ModelRouter):
        def __init__(self):
            self.step = 0
            self.seen_tool_counts: list[int] = []

        async def has_chat_model(self) -> bool:
            return True

        async def stream_chat(self, messages, tools=None, tier="strong", timeout=90.0, temperature=0.5):
            self.step += 1
            self.seen_tool_counts.append(len(tools or []))
            if self.step == 1:
                yield {
                    "type": "assistant_turn",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_unlock",
                            "type": "function",
                            "function": {"name": "enable_tool_domains", "arguments": json.dumps({"domains": ["office"]})},
                        }
                    ],
                }
            elif self.step == 2:
                tool_names = {t["function"]["name"] for t in (tools or [])}
                assert "generate_xlsx" in tool_names
                yield {
                    "type": "assistant_turn",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_xlsx",
                            "type": "function",
                            "function": {
                                "name": "generate_xlsx",
                                "arguments": json.dumps(
                                    {
                                        "title": "动态解锁测试表",
                                        "sheets": [{"name": "清单", "headers": ["项", "值"], "rows": [["A", 10]]}],
                                    }
                                ),
                            },
                        }
                    ],
                }
            else:
                yield {"type": "delta", "text": "表格已生成。"}
                yield {"type": "assistant_turn", "content": "表格已生成。", "tool_calls": []}

        async def complete_json(self, messages, tier="fast", timeout=35.0):
            return {"memories": []}

    sid = (await authed_client.post("/api/chat/sessions", json={"title": "路由测试"})).json()["session"]["id"]
    router = _DynamicRouter()
    events = []
    # 故意发不含 office 关键词的泛化请求，验证运行时动态解锁
    async for ev in run_agent_turn(1, "友根", sid, "帮我整理一下刚才的数据", router):
        events.append(ev)
    assert router.seen_tool_counts[0] == len(TOOL_DOMAINS["core"])  # 初始仅挂载 core 工具
    assert router.seen_tool_counts[1] > router.seen_tool_counts[0]  # 解锁 office 后工具增加
    done = [e for e in events if e["type"] == "done"][-1]
    assert len(done["files"]) == 1

    # 验证刷新会话消息后 files 字段依然持久化返回
    msgs = (await authed_client.get(f"/api/chat/sessions/{sid}/messages")).json()["messages"]
    assert msgs[-1]["role"] == "assistant"
    assert len(msgs[-1]["files"]) == 1
    assert msgs[-1]["files"][0]["file_type"] == "xlsx"


async def test_custom_goal_uses_agent_and_task_recovery(authed_client: httpx.AsyncClient):
    """验证 custom_goal 后台任务走完整 Agent 工具链，以及重启时僵死 running 任务自愈。"""

    class _GoalRouter(ModelRouter):
        async def has_chat_model(self) -> bool:
            return True

        async def stream_chat(self, messages, tools=None, tier="strong", timeout=90.0, temperature=0.5):
            tool_names = {t["function"]["name"] for t in (tools or [])}
            assert "get_due_study_cards" in tool_names
            yield {"type": "delta", "text": "下周投资学习计划：每天复习 2 张核心卡片并复盘持仓假设。"}
            yield {
                "type": "assistant_turn",
                "content": "下周投资学习计划：每天复习 2 张核心卡片并复盘持仓假设。",
                "tool_calls": [],
            }

        async def complete_json(self, messages, tier="fast", timeout=35.0):
            return {"memories": []}

    task = await autonomous.start_background_task(
        uid=1,
        task_type="custom_goal",
        title="每周日推送下周投资学习计划",
        goal="结合我的学习目标和投资持仓，生成下周学习安排",
        llm_router=_GoalRouter(),
        notify_feishu=False,
        run_inline=True,
    )
    assert task["status"] == "completed"
    assert "下周投资学习计划" in task["result_markdown"]
    assert task["result_doc_id"] is not None

    # 模拟一条因服务重启卡在 running 的任务，验证启动自愈
    async with get_db() as db:
        now = int(time.time())
        await db.execute(
            """
            INSERT INTO agent_tasks(id, uid, task_type, title, goal, status, progress_pct, steps_json, created_at, started_at)
            VALUES ('task_stuck_test', 1, 'deep_research', '中断任务', 'goal', 'running', 40, '[]', ?, ?)
            """,
            (now, now),
        )
        await db.commit()
    recovered = await autonomous.recover_interrupted_tasks()
    assert recovered >= 1
    async with get_db() as db:
        cur = await db.execute("SELECT status, error FROM agent_tasks WHERE id = 'task_stuck_test'")
        row = await cur.fetchone()
        assert row["status"] == "failed"
        assert "重启" in row["error"]


async def test_feishu_post_extraction_and_usage_api(authed_client: httpx.AsyncClient):
    post_json = json.dumps(
        {
            "title": "研报摘要",
            "content": [
                [{"tag": "text", "text": "看看这篇文章 "}, {"tag": "a", "text": "原文", "href": "https://example.com/a"}]
            ],
        }
    )
    extracted = feishu.extract_feishu_post_text(post_json)
    assert "研报摘要" in extracted
    assert "https://example.com/a" in extracted

    # 写入两条 token_usage 验证统计接口
    router = ModelRouter()
    await router._record_usage(
        uid=1,
        tier="strong",
        model="deepseek-chat",
        usage={"prompt_tokens": 2000, "completion_tokens": 400, "prompt_cache_hit_tokens": 1500},
        tool_count=12,
    )
    await router._record_usage(
        uid=1,
        tier="strong",
        model="deepseek-chat",
        usage={"prompt_tokens": 1000, "completion_tokens": 200, "prompt_tokens_details": {"cached_tokens": 600}},
        tool_count=10,
    )

    resp = await authed_client.get("/api/settings/usage")
    assert resp.status_code == 200
    today = resp.json()["today"]
    assert today["calls"] == 2
    assert today["prompt_tokens"] == 3000
    assert today["completion_tokens"] == 600
    assert today["cache_hit_tokens"] == 2100
    assert today["cache_hit_rate"] == 70.0
    assert today["avg_tools"] == 11.0
