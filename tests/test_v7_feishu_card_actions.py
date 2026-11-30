"""V7 飞书交互卡片 L2 确认 / L1 撤销回调测试（覆盖 v2.0 card.action.trigger 与 v1.0 兼容格式）。"""
from __future__ import annotations

import json
from pathlib import Path
import time

import httpx
import pytest

from app import auth, db
from app.channels import feishu
from app.domains import knowledge, reminders
from app.llm import ModelRouter
from app.main import app
from app.tools import execute_tool_with_policy


@pytest.fixture
async def authed_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    auth._LIMITS.clear()
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        res = await c.post("/api/auth/setup", json={"name": "友根", "password": "password12345"})
        assert res.status_code == 200
        # 保存飞书 Verification Token
        save = await c.put(
            "/api/channels/feishu",
            json={"enabled": True, "verification_token": "tok_secret_12345"},
        )
        assert save.status_code == 200
        yield c


def test_build_feishu_card_contains_l1_and_l2_buttons():
    card = feishu.build_feishu_card(
        "合家 AI",
        "已为你安排提醒，同时需要你确认删除旧笔记。",
        actions=[
            {"id": "act_l1", "risk_level": "L1", "status": "applied", "summary": "已设提醒「喝水」"},
            {"id": "act_l2", "risk_level": "L2", "status": "pending", "summary": "请求确认执行：delete_knowledge_doc"},
        ],
        chat_msg_id=42,
    )
    action_blocks = [el for el in card["elements"] if el.get("tag") == "action"]
    assert len(action_blocks) == 1
    btns = action_blocks[0]["actions"]
    ops = [b["value"]["op"] for b in btns]
    assert ops == ["undo", "confirm", "cancel"]
    assert all(b["value"]["msg_id"] == 42 for b in btns)


async def test_feishu_card_v2_l1_undo_and_l2_confirm_cancel(authed_client: httpx.AsyncClient):
    ctx = {"llm_router": ModelRouter(), "citations": [], "files": []}
    sess_id = (await authed_client.post("/api/chat/sessions", json={"title": "飞书测试"})).json()["session"]["id"]

    # 1. 创建一个 L1 提醒 + 两条知识库文档用于 L2 确认与取消
    _, act_l1 = await execute_tool_with_policy(
        uid=1,
        session_id=sess_id,
        name="create_reminder",
        arguments={"title": "飞书撤销测试提醒", "due_at": "2026-12-06 09:00", "notify_feishu": False},
        ctx=ctx,
    )
    doc_del = await knowledge.ingest_document(1, "待确认删除文档", "正文内容用于测试飞书 L2 确认按钮删除。")
    doc_keep = await knowledge.ingest_document(1, "待取消删除文档", "正文内容用于测试飞书 L2 取消按钮保留。")
    _, act_l2_confirm = await execute_tool_with_policy(
        uid=1,
        session_id=sess_id,
        name="delete_knowledge_doc",
        arguments={"doc_id": doc_del["id"]},
        ctx=ctx,
    )
    _, act_l2_cancel = await execute_tool_with_policy(
        uid=1,
        session_id=sess_id,
        name="delete_knowledge_doc",
        arguments={"doc_id": doc_keep["id"]},
        ctx=ctx,
    )

    # 持久化为一条带 actions 的助手消息（模拟飞书回复入库）
    async with db.get_db() as conn:
        cur = await conn.execute(
            """
            INSERT INTO chat_messages(session_id, uid, role, content, actions, created_at)
            VALUES (?, 1, 'assistant', ?, ?, ?)
            """,
            (sess_id, "这是原始飞书回复正文。", json.dumps([act_l1, act_l2_confirm, act_l2_cancel], ensure_ascii=False), int(time.time())),
        )
        msg_id = cur.lastrowid
        await conn.commit()

    # 2. 错误 token 必须返回 403
    bad = await authed_client.post(
        "/api/channels/feishu/webhook",
        json={
            "header": {"event_type": "card.action.trigger", "token": "wrong_tok"},
            "event": {"action": {"value": {"op": "undo", "action_id": act_l1["id"], "msg_id": msg_id}}},
        },
    )
    assert bad.status_code == 403

    # 3. 飞书 v2.0 点击 L1 撤销
    r_undo = await authed_client.post(
        "/api/channels/feishu/webhook",
        json={
            "header": {"event_type": "card.action.trigger", "token": "tok_secret_12345"},
            "event": {"action": {"value": {"op": "undo", "action_id": act_l1["id"], "msg_id": msg_id}}},
        },
    )
    assert r_undo.status_code == 200
    body_undo = r_undo.json()
    assert body_undo["toast"]["type"] == "success"
    assert "已撤销" in body_undo["toast"]["content"]
    # 卡片正文完整保留，且撤销按钮已变为状态文字（仅剩 L2 按钮）
    card_str = json.dumps(body_undo["card"]["data"], ensure_ascii=False)
    assert "这是原始飞书回复正文。" in card_str
    assert "已撤销" in card_str
    assert all(r["title"] != "飞书撤销测试提醒" for r in await reminders.list_reminders(1, status="all"))

    # 4. 飞书 v2.0 点击 L2 确认执行 -> 文档被真正删除
    r_conf = await authed_client.post(
        "/api/channels/feishu/webhook",
        json={
            "header": {"event_type": "card.action.trigger", "token": "tok_secret_12345"},
            "event": {"action": {"value": {"op": "confirm", "action_id": act_l2_confirm["id"], "msg_id": msg_id}}},
        },
    )
    assert r_conf.status_code == 200
    assert r_conf.json()["toast"]["type"] == "success"
    assert await knowledge.get_document(1, doc_del["id"]) is None

    # 5. 飞书 v1.0 兼容入口 (/api/channels/feishu/card) 点击 L2 取消 -> 文档保留
    r_cancel = await authed_client.post(
        "/api/channels/feishu/card",
        json={
            "token": "tok_secret_12345",
            "action": {"value": {"op": "cancel", "action_id": act_l2_cancel["id"], "msg_id": msg_id}},
        },
    )
    assert r_cancel.status_code == 200
    v1_card = r_cancel.json()
    assert "elements" in v1_card
    assert "已取消" in json.dumps(v1_card, ensure_ascii=False)
    assert await knowledge.get_document(1, doc_keep["id"]) is not None
