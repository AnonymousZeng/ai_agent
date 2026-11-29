"""原生 Tool Calling 流式 Agent 测试：多步工具编排、L1 撤销、L2 确认、引用溯源与自动记忆。"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app import db
from app.main import app


def parse_sse_events(raw_text: str) -> list[dict]:
    events = []
    for block in raw_text.split("\n\n"):
        lines = [ln[5:].strip() for ln in block.splitlines() if ln.startswith("data:")]
        if lines:
            events.append(json.loads("\n".join(lines)))
    return events


@pytest.fixture
async def authed_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        await c.post("/api/auth/setup", json={"name": "阿明", "password": "password12345"})
        yield c


async def test_offline_fallback_logs_health_and_supports_l1_undo(authed_client: httpx.AsyncClient):
    sess = (await authed_client.post("/api/chat/sessions", json={"title": "新对话"})).json()["session"]
    resp = await authed_client.post(
        f"/api/chat/sessions/{sess['id']}/stream",
        json={"content": "昨晚睡了7.5小时，精力4分，状态还不错"},
    )
    assert resp.status_code == 200
    events = parse_sse_events(resp.text)
    done = next(e for e in events if e["type"] == "done")
    assert len(done["actions"]) == 1
    action = done["actions"][0]
    assert action["risk_level"] == "L1"
    assert action["status"] == "applied"

    # 健康记录已入库
    logs = (await authed_client.get("/api/health/logs")).json()["logs"]
    assert len(logs) == 1
    assert logs[0]["sleep_hours"] == 7.5

    # 一键撤销 L1 操作
    undo = await authed_client.post(f"/api/chat/actions/{action['id']}/undo")
    assert undo.status_code == 200
    assert undo.json()["status"] == "undone"
    assert (await authed_client.get("/api/health/logs")).json()["logs"] == []


async def test_multi_step_tool_calling_citations_l2_confirm_and_memory(authed_client: httpx.AsyncClient):
    # 先存一篇资料用于检索与 L2 删除测试
    doc = (
        await authed_client.post(
            "/api/knowledge/docs",
            json={
                "title": "复盘方法论笔记",
                "content": "每次决策必须写明失效条件，三个月后对照事实复盘。",
                "tags": "复盘 决策",
            },
        )
    ).json()["doc"]
    sess = (await authed_client.post("/api/chat/sessions", json={"title": "深度问答"})).json()["session"]

    call_step = {"n": 0}

    async def fake_stream_chat(self, messages, tools=None, tier="strong", timeout=90.0, temperature=0.5):
        call_step["n"] += 1
        if call_step["n"] == 1:
            # 第一步：同时发起 L0 知识检索 + L2 删除文档请求
            yield {
                "type": "assistant_turn",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "search_knowledge", "arguments": json.dumps({"query": "失效条件 复盘"})},
                    },
                    {
                        "id": "call_2",
                        "type": "function",
                        "function": {
                            "name": "delete_knowledge_doc",
                            "arguments": json.dumps({"doc_id": doc["id"], "reason": "用户请求清理旧稿"}),
                        },
                    },
                ],
            }
        else:
            # 第二步：拿到工具结果后流式输出带引用的最终回复
            yield {"type": "delta", "text": "根据你的笔记 [1]，每次决策需写明失效条件。"}
            yield {"type": "delta", "text": "删除操作需要你点击下方确认按钮。"}
            yield {
                "type": "assistant_turn",
                "content": "根据你的笔记 [1]，每次决策需写明失效条件。删除操作需要你点击下方确认按钮。",
                "tool_calls": [],
            }

    async def fake_complete_json(self, messages, tier="fast", timeout=35.0):
        return {"memories": [{"kind": "principle", "content": "重大决策前必须写明失效条件"}]}

    with (
        patch("app.llm.ModelRouter.has_chat_model", return_value=True),
        patch("app.llm.ModelRouter.stream_chat", new=fake_stream_chat),
        patch("app.llm.ModelRouter.complete_json", new=fake_complete_json),
    ):
        resp = await authed_client.post(
            f"/api/chat/sessions/{sess['id']}/stream",
            json={"content": "帮我查一下我的复盘原则，顺便把那篇旧笔记删掉"},
        )

    assert resp.status_code == 200
    events = parse_sse_events(resp.text)
    done = next(e for e in events if e["type"] == "done")
    assert "[1]" in done["content"]
    assert len(done["citations"]) == 1
    assert done["citations"][0]["doc_id"] == doc["id"]
    assert len(done["new_memories"]) == 1
    assert done["new_memories"][0]["kind"] == "principle"

    # L2 删除在用户确认前不得执行
    l2_action = next(a for a in done["actions"] if a["risk_level"] == "L2")
    assert l2_action["status"] == "pending"
    assert (await authed_client.get(f"/api/knowledge/docs/{doc['id']}")).status_code == 200

    # 用户点击确认后真正删除
    confirmed = await authed_client.post(f"/api/chat/actions/{l2_action['id']}/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "confirmed"
    assert (await authed_client.get(f"/api/knowledge/docs/{doc['id']}")).status_code == 404

    # 长期记忆已自动落库
    mems = (await authed_client.get("/api/memory")).json()["memories"]
    assert any("失效条件" in m["content"] for m in mems)
