"""领域业务测试：知识沉淀 CRUD、健康记录与多周趋势洞察、模型分层配置接口。"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import httpx
import pytest

from app import db
from app.main import app


@pytest.fixture
async def authed_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        res = await c.post("/api/auth/setup", json={"name": "测试者", "password": "password12345"})
        assert res.status_code == 200
        yield c


async def test_knowledge_crud_and_search(authed_client: httpx.AsyncClient):
    created = await authed_client.post(
        "/api/knowledge/docs",
        json={
            "title": "Python 异步并发要点",
            "content": "FastAPI 结合 asyncio 与 aiosqlite 可以避免慢 I/O 阻塞事件循环。",
            "tags": "Python FastAPI",
        },
    )
    assert created.status_code == 200
    doc = created.json()["doc"]
    doc_id = doc["id"]
    assert doc["chunk_count"] >= 1

    # 更新文档并验证索引同步更新
    updated = await authed_client.put(
        f"/api/knowledge/docs/{doc_id}",
        json={"content": "升级后的正文：引入了混合检索与 RRF 融合排序算法。"},
    )
    assert updated.status_code == 200

    search = await authed_client.post("/api/knowledge/search", json={"query": "RRF 融合排序"})
    assert search.status_code == 200
    assert search.json()["hits"][0]["doc_id"] == doc_id

    # 删除文档后检索应为空
    assert (await authed_client.delete(f"/api/knowledge/docs/{doc_id}")).status_code == 200
    search2 = await authed_client.post("/api/knowledge/search", json={"query": "RRF 融合排序"})
    assert search2.json()["hits"] == []


async def test_health_crud_and_trend_insights(authed_client: httpx.AsyncClient):
    today = dt.date.today()
    # 模拟连续 3 天睡眠不足 6.5 小时，并验证习惯与次日精力洞察
    entries = [
        (today - dt.timedelta(days=5), 7.5, 4, ["跑步"], "状态好"),
        (today - dt.timedelta(days=4), 7.2, 5, ["跑步"], "跑步后次日精力满格"),
        (today - dt.timedelta(days=3), 7.0, 5, [], "没跑步"),
        (today - dt.timedelta(days=2), 5.8, 3, [], "熬夜了"),
        (today - dt.timedelta(days=1), 5.5, 2, [], "还是晚睡"),
        (today, 6.0, 2, [], "有点困"),
    ]
    created_ids = []
    for day, sleep, energy, habits, note in entries:
        r = await authed_client.post(
            "/api/health/logs",
            json={"day": day.isoformat(), "sleep_hours": sleep, "energy": energy, "habits": habits, "note": note},
        )
        assert r.status_code == 200
        created_ids.append(r.json()["log"]["id"])

    analytics = (await authed_client.get("/api/health/analytics?days=14")).json()
    assert analytics["recorded_days"] == 6
    assert analytics["avg_sleep_7d"] is not None
    assert any("连续 3 天" in ins for ins in analytics["insights"])
    assert any("连续 2 天精力偏低" in ins for ins in analytics["insights"])
    assert analytics["habit_counts"]["跑步"] == 2

    # 支持修改与删除
    upd = await authed_client.put(f"/api/health/logs/{created_ids[-1]}", json={"sleep_hours": 7.5, "energy": 4})
    assert upd.status_code == 200
    assert upd.json()["log"]["sleep_hours"] == 7.5
    assert (await authed_client.delete(f"/api/health/logs/{created_ids[-1]}")).status_code == 200


async def test_model_router_settings_and_key_masking(authed_client: httpx.AsyncClient):
    save = await authed_client.put(
        "/api/settings/models/strong",
        json={
            "provider": "DeepSeek",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": "sk-secret-demo-9999",
            "enabled": True,
        },
    )
    assert save.status_code == 200
    body = save.json()
    assert "sk-secret-demo-9999" not in save.text
    strong = next(p for p in body["profiles"] if p["tier"] == "strong")
    assert strong["has_key"] is True
    assert strong["model"] == "deepseek-chat"

    # 本地 Ollama 允许空 API Key + HTTP loopback
    ollama = await authed_client.put(
        "/api/settings/models/fast",
        json={
            "provider": "Ollama（本地）",
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "qwen2.5:7b",
            "api_key": "",
            "enabled": True,
        },
    )
    assert ollama.status_code == 200

    # 远程 HTTP 接口被拒绝
    bad = await authed_client.put(
        "/api/settings/models/fast",
        json={
            "provider": "自定义兼容接口",
            "base_url": "http://example.com/v1",
            "model": "m1",
            "api_key": "sk-123",
            "enabled": True,
        },
    )
    assert bad.status_code == 400
