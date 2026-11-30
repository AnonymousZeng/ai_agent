"""V3 自我进化引擎、安全计算沙箱与飞书 Markdown 表格排版测试。"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app import db, evolution, memory, sandbox
from app.channels import feishu
from app.llm import llm_router
from app.main import app


@pytest.fixture
async def authed_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        res = await c.post("/api/auth/setup", json={"name": "阿明", "password": "password12345"})
        assert res.status_code == 200
        yield c


def test_feishu_markdown_table_formatter():
    raw = (
        "## 学习计划\n\n"
        "|周次|学什么|具体动作|\n"
        "|---|---|---|\n"
        "|第1周|股票是什么|搞懂股东权利与分红|\n"
        "|第2周|市场怎么运作|学习交易机制|\n"
    )
    formatted = feishu.format_markdown_for_feishu(raw)
    assert "|---" not in formatted
    assert "**▌ 学习计划**" in formatted
    assert "**第1周 · 股票是什么**" in formatted
    assert "具体动作：搞懂股东权利与分红" in formatted


async def test_python_sandbox_calculation_and_security():
    res = await sandbox.run_python_analysis(
        code="import statistics\nvals = [x['pct'] for x in data]\nresult = {'avg': round(statistics.mean(vals), 2), 'max': max(vals)}",
        data=[{"name": "三花", "pct": 5.94}, {"name": "君正", "pct": -0.83}, {"name": "紫光", "pct": 4.67}],
    )
    assert res["ok"] is True
    assert res["result"] == {"avg": 3.26, "max": 5.94}

    for bad_code in [
        "import os\nos.system('id')",
        "open('/etc/passwd').read()",
        "().__class__.__bases__",
    ]:
        with pytest.raises(ValueError):
            await sandbox.run_python_analysis(bad_code)


async def test_skill_versioning_rollback_and_dynamic_matching(authed_client: httpx.AsyncClient):
    s1 = (
        await authed_client.post(
            "/api/evolution/skills",
            json={
                "name": "持仓复盘SOP",
                "trigger_hint": "股票 持仓 行情 复盘",
                "instructions": "第1版：先拉实时行情再给结论。",
            },
        )
    ).json()["skill"]
    assert s1["version"] == 1

    # 同名更新自动升为 v2
    s2 = (
        await authed_client.post(
            "/api/evolution/skills",
            json={
                "name": "持仓复盘SOP",
                "trigger_hint": "股票 持仓 行情 复盘",
                "instructions": "第2版：按涨跌幅排序，只展开异动超 3% 的标的。",
                "change_note": "聚焦异动",
            },
        )
    ).json()["skill"]
    assert s2["version"] == 2

    # 匹配相关技能并累计使用次数
    async with db.get_db() as conn:
        uid = (await (await conn.execute("SELECT id FROM users LIMIT 1")).fetchone())[0]
    matched = await evolution.select_relevant_skills(uid, "看看我持仓的股票行情")
    assert len(matched) == 1 and matched[0]["id"] == s1["id"]

    # 回滚到 v1（生成 v3）
    rb = (await authed_client.post(f"/api/evolution/skills/{s1['id']}/rollback", json={})).json()["skill"]
    assert rb["version"] == 3
    assert "第1版" in rb["instructions"]


async def test_self_evolution_merges_memory_and_evolves_skill(authed_client: httpx.AsyncClient):
    m1 = (await authed_client.post("/api/memory", json={"kind": "preference", "content": "喜欢简洁排版"})).json()["memory"]
    m2 = (await authed_client.post("/api/memory", json={"kind": "preference", "content": "不要输出乱码表格"})).json()["memory"]
    async with db.get_db() as conn:
        uid = (await (await conn.execute("SELECT id FROM users LIMIT 1")).fetchone())[0]
    ref = await evolution.record_reflection(
        uid=uid,
        source_type="user_correction",
        trigger_summary="排版太乱",
        lesson="飞书回复中优先用条目块而不是宽表格",
        capability_gap="缺少图片化验单识别模型",
    )

    fake_plan = {
        "summary": "合并了 2 条排版偏好记忆，并沉淀为全局飞书排版技能。",
        "delete_memory_ids": [m1["id"], m2["id"]],
        "add_memories": [{"kind": "preference", "content": "回复偏好简洁结构化条目，避免宽表格"}],
        "upsert_skills": [
            {
                "name": "飞书清晰排版规范",
                "trigger_hint": "全局",
                "instructions": "输出分节标题与短条目，不输出超过3列的宽表格。",
                "change_note": "吸收排版反思",
            }
        ],
        "mark_applied_reflection_ids": [ref["id"]],
        "capability_gaps": ["缺少视觉模型解析体检化验单"],
    }
    with (
        patch("app.llm.ModelRouter.has_chat_model", return_value=True),
        patch("app.llm.ModelRouter.complete_json", return_value=fake_plan),
    ):
        res = await authed_client.post("/api/evolution/run")
    assert res.status_code == 200
    run = res.json()["run"]
    assert run["memories_merged"] == 3
    assert run["skills_updated"] == 1
    assert run["gaps_found"] >= 1

    ov = (await authed_client.get("/api/evolution/overview")).json()
    assert any(s["name"] == "飞书清晰排版规范" for s in ov["skills"])
    assert any(r["id"] == ref["id"] and r["status"] == "applied" for r in ov["reflections"])
    assert len(ov["runs"]) == 1


async def test_context_truncation_and_feishu_session_split(authed_client: httpx.AsyncClient):
    from app.routes.channels import _resolve_feishu_session

    async with db.get_db() as conn:
        uid = (await (await conn.execute("SELECT id FROM users LIMIT 1")).fetchone())[0]

    # 1. 验证飞书会话在 2 小时内复用、超过 2 小时自动开新会话
    sid1, created1 = await _resolve_feishu_session(uid)
    assert created1 is True
    sid2, created2 = await _resolve_feishu_session(uid)
    assert sid2 == sid1 and created2 is False

    # 模拟 3 小时前活跃 -> 自动切新会话
    async with db.get_db() as conn:
        await conn.execute("UPDATE chat_sessions SET updated_at = updated_at - 10800 WHERE id = ?", (sid1,))
        await conn.commit()
    sid3, created3 = await _resolve_feishu_session(uid)
    assert created3 is True and sid3 != sid1

    # 2. 验证历史超长回复被截断，而当前最新消息完整保留
    long_old = "A" * 2500
    long_cur = "B" * 1800
    async with db.get_db() as conn:
        await conn.execute(
            "INSERT INTO chat_messages(session_id, uid, role, content, created_at) VALUES (?, ?, 'assistant', ?, 1)",
            (sid3, uid, long_old),
        )
        await conn.execute(
            "INSERT INTO chat_messages(session_id, uid, role, content, created_at) VALUES (?, ?, 'user', ?, 2)",
            (sid3, uid, long_cur),
        )
        await conn.commit()
    _, msgs = await memory.get_session_context(uid, sid3, max_recent=8, max_history_chars=500)
    assert len(msgs) == 2
    assert len(msgs[0]["content"]) < 600 and "已自动压缩" in msgs[0]["content"]
    assert msgs[1]["content"] == long_cur
