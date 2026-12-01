"""V8 用户体验升级测试：一键开启主动守望幂等性、audio 模型档位、飞书语音回调转写与系统提示词自动建档指令。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app import auth, db
from app.agent import build_system_prompt
from app.main import app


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


async def test_one_click_autopilot_idempotent_and_audio_tier(authed_client: httpx.AsyncClient):
    # 1. 首次一键开启自动守望：创建每日 08:00 晨报 + 每周日自动进化
    r1 = await authed_client.post("/api/proactive/autopilot", json={"briefing_time": "08:00"})
    assert r1.status_code == 200
    ap1 = r1.json()["autopilot"]
    assert len(ap1["created"]) == 2
    assert ap1["already_active"] is False

    # 2. 二次调用幂等，不重复创建
    r2 = await authed_client.post("/api/proactive/autopilot", json={"briefing_time": "08:00"})
    assert r2.status_code == 200
    ap2 = r2.json()["autopilot"]
    assert len(ap2["created"]) == 0
    assert ap2["already_active"] is True

    # 3. 模型设置接口包含新增的 audio 档位
    models = (await authed_client.get("/api/settings/models")).json()["profiles"]
    tiers = [m["tier"] for m in models]
    assert "audio" in tiers

    # 4. 系统提示词包含自动建档与一键守望引导
    sp = build_system_prompt("友根", "", "")
    assert "零填表建档" in sp
    assert "setup_personal_autopilot" in sp


async def test_feishu_audio_message_transcription_and_reply(authed_client: httpx.AsyncClient):
    await authed_client.put(
        "/api/channels/feishu",
        json={"enabled": True, "verification_token": "tok_audio_test"},
    )

    replied_texts: list[str] = []

    async def fake_reply(uid, message_id, text, actions=None, chat_msg_id=None):
        replied_texts.append(text)
        return True

    async def fake_turn(*args, **kwargs):
        yield {"type": "done", "message_id": 1, "content": "已设好 4 小时后给果果量体温的提醒。", "actions": [], "files": []}

    with (
        patch("app.channels.feishu.add_feishu_reaction", new=AsyncMock(return_value=True)),
        patch("app.channels.feishu.download_feishu_message_resource", new=AsyncMock(return_value=(b"fake_ogg", "audio/ogg"))),
        patch("app.llm.ModelRouter.has_audio_model", new=AsyncMock(return_value=False)),
        patch("app.channels.feishu.recognize_feishu_speech", new=AsyncMock(return_value="果果刚才发烧38.2度吃了美林，4小时后提醒我量体温")),
        patch("app.routes.channels.run_agent_turn", new=fake_turn),
        patch("app.channels.feishu.reply_feishu_message", new=fake_reply),
    ):
        resp = await authed_client.post(
            "/api/channels/feishu/webhook",
            json={
                "header": {"event_type": "im.message.receive_v1", "event_id": "evt_audio_1", "token": "tok_audio_test"},
                "event": {
                    "message": {
                        "message_id": "om_audio_1",
                        "message_type": "audio",
                        "content": json.dumps({"file_key": "file_k_123", "duration": 4200}),
                    }
                },
            },
        )
        assert resp.status_code == 200
        await asyncio.sleep(0.08)

    assert len(replied_texts) == 1
    assert "🎤 语音识别：果果刚才发烧38.2度吃了美林" in replied_texts[0]
    assert "量体温" in replied_texts[0]
