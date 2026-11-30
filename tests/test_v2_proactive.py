"""V2 主动智能与全场景测试：Cron 调度、Deep Research、晨报、小朋友健康档案、学习陪练、投资复盘与飞书通道。"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app import autonomous, db, market, search
from app.channels import feishu
from app.llm import llm_router
from app.main import app


def test_tencent_quote_parser_and_aliases():
    assert market._normalize_code_guess("古汉医药") == "sz000590"
    assert market._normalize_code_guess("君正股份") == "sh601216"
    assert market._normalize_code_guess("002050") == "sz002050"
    sample = 'v_sz002050="51~三花智控~002050~35.05~33.48~33.50~537354~312612~224666~' + "~".join(["0"] * 21) + '~20261130104542~1.57~4.69~35.20~33.40~0~0~185000~1.45~38.2~0~0~0~0~1200.5~1310.8~6.4";'
    parsed = market.parse_tencent_quote_line(sample)
    assert parsed is not None
    assert parsed["name"] == "三花智控"
    assert parsed["price"] == 35.05
    assert parsed["change_pct"] == 4.69
    assert parsed["turnover_yi"] == 18.5


@pytest.fixture
async def authed_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        res = await c.post("/api/auth/setup", json={"name": "阿明", "password": "password12345"})
        assert res.status_code == 200
        yield c


def test_cron_parser_and_rss_xml():
    assert autonomous.validate_cron("30 7 * * *") == "30 7 * * *"
    nxt = autonomous.compute_next_run("30 7 * * *", after_ts=int(time.time()))
    assert nxt > int(time.time())
    with pytest.raises(ValueError):
        autonomous.validate_cron("invalid cron")

    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>测试源</title>
      <item><title>AI Agent 自主调度突破</title><link>https://example.com/a1</link><description>&lt;p&gt;深度解析&lt;/p&gt;</description></item>
    </channel></rss>"""
    items = search.parse_feed_xml(rss_xml)
    assert len(items) == 1
    assert items[0]["title"] == "AI Agent 自主调度突破"
    assert items[0]["snippet"] == "深度解析"


async def test_child_health_profile_events_and_upcoming(authed_client: httpx.AsyncClient):
    # 默认本人档案自动存在
    profs = (await authed_client.get("/api/health/profiles")).json()["profiles"]
    assert len(profs) == 1 and profs[0]["relation"] == "self"

    # 新建小朋友健康档案
    kid = (
        await authed_client.post(
            "/api/health/profiles",
            json={
                "name": "乐乐",
                "relation": "child",
                "birth_date": "2021-05-10",
                "blood_type": "O型",
                "allergies": "无已知过敏",
                "notes": "常用北京儿童医院",
            },
        )
    ).json()["profile"]
    assert kid["name"] == "乐乐"

    # 记录体检与 5 天后复查日期
    due_day = (dt.date.today() + dt.timedelta(days=5)).isoformat()
    ev = (
        await authed_client.post(
            "/api/health/events",
            json={
                "profile_id": kid["id"],
                "kind": "checkup",
                "title": "五岁视力与生长体检",
                "next_due_date": due_day,
                "metrics": {"身高cm": 112, "体重kg": 19.2},
                "details": "远视储备良好，按时户外活动",
            },
        )
    ).json()["event"]
    assert ev["profile_name"] == "乐乐"

    events_res = (await authed_client.get(f"/api/health/events?profile_id={kid['id']}")).json()
    assert len(events_res["events"]) == 1
    assert any(u["id"] == ev["id"] for u in events_res["upcoming"])


async def test_study_tutor_doc_to_cards_and_sm2(authed_client: httpx.AsyncClient):
    doc = (
        await authed_client.post(
            "/api/knowledge/docs",
            json={
                "title": "安全边际原理",
                "content": "安全边际是指内在价值高于市场价格的缓冲带，用来吸收估算误差与黑天鹅冲击。",
                "tags": "投资 学习",
            },
        )
    ).json()["doc"]
    goal = (await authed_client.post("/api/study/goals", json={"title": "价值投资基础"})).json()["goal"]

    fake_cards = {
        "cards": [
            {
                "prompt": "什么是投资中的安全边际？为什么需要它？",
                "reference_answer": "内在价值高于买入价的缓冲，用来抵御估值误差和不确定风险。",
                "explanation": "格雷厄姆核心原则。",
            }
        ]
    }
    with (
        patch("app.llm.ModelRouter.has_chat_model", return_value=True),
        patch("app.llm.ModelRouter.complete_json", side_effect=[fake_cards, {"score": 92, "rating": 4, "feedback": "理解准确！", "follow_up": "安全边际越大越好吗？"}]),
    ):
        gen = await authed_client.post("/api/study/cards/generate", json={"goal_id": goal["id"], "doc_id": doc["id"], "count": 1})
        assert gen.status_code == 200
        card = gen.json()["cards"][0]

        ans = await authed_client.post(
            f"/api/study/cards/{card['id']}/answer",
            json={"user_answer": "就是买入价格远低于内在价值留出缓冲，防止判断失误"},
        )
        assert ans.status_code == 200
        graded = ans.json()
        assert graded["score"] == 92
        assert graded["next_interval_days"] == 5.0
        assert graded["follow_up"]

    # 已答完后今日到期队列应为空
    ov = (await authed_client.get("/api/study/overview")).json()
    assert ov["due_cards"] == []


async def test_invest_thesis_devil_advocate_and_principle_memory(authed_client: httpx.AsyncClient):
    with (
        patch("app.llm.ModelRouter.has_chat_model", return_value=True),
        patch("app.llm.ModelRouter.complete_text", return_value="1. 增长放缓风险 2. 竞争格局变化 3. 估值透支"),
    ):
        created = await authed_client.post(
            "/api/invest/theses",
            json={
                "name": "示例科技",
                "symbol": "DEMO",
                "status": "holding",
                "thesis": "具备强网络效应和高自由现金流。",
                "key_assumptions": "核心用户留存保持稳定",
                "invalidation_conditions": "连续两季核心收入下滑超 10%",
                "target_review_date": (dt.date.today() + dt.timedelta(days=3)).isoformat(),
            },
        )
    assert created.status_code == 200
    t = created.json()["thesis"]
    assert "增长放缓" in t["devil_advocate"]

    rev = await authed_client.post(
        f"/api/invest/theses/{t['id']}/reviews",
        json={
            "reality_check": "本季现金流稳健，未触发失效条件。",
            "triggered_invalidation": False,
            "conclusion": "继续持有",
            "lesson_learned": "坚持跟踪自由现金流而非短期股价波动",
        },
    )
    assert rev.status_code == 200
    assert rev.json()["saved_principle"] is True

    # 复盘原则已自动沉淀进长期记忆
    mems = (await authed_client.get("/api/memory?kind=principle")).json()["memories"]
    assert any("自由现金流" in m["content"] for m in mems)


async def test_deep_research_briefing_cron_and_feishu(authed_client: httpx.AsyncClient):
    # 配置飞书 Webhook 与自定义校验
    fs = await authed_client.put(
        "/api/channels/feishu",
        json={
            "enabled": True,
            "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/test-demo-hook",
            "webhook_secret": "demo-secret",
            "verification_token": "verify-123",
        },
    )
    assert fs.status_code == 200
    assert fs.json()["feishu"]["has_webhook_secret"] is True

    # 飞书 URL 握手验证
    chal = await authed_client.post(
        "/api/channels/feishu/webhook",
        json={"type": "url_verification", "challenge": "hello-feishu-challenge"},
    )
    assert chal.status_code == 200
    assert chal.json() == {"challenge": "hello-feishu-challenge"}

    # 添加关键词雷达和定时任务
    w = await authed_client.post("/api/proactive/watch", json={"kind": "keyword", "name": "儿童护眼", "target": "儿童近视防控 权威指南"})
    assert w.status_code == 200
    job = await authed_client.post(
        "/api/proactive/jobs",
        json={"name": "每日晨报", "job_type": "briefing", "cron_expr": "30 7 * * *", "notify_feishu": True},
    )
    assert job.status_code == 200

    # 内联测试 Deep Research 完整闭环（联网搜索 + 读网页 + 写报告 + 入库 + 推飞书）
    async with db.get_db() as conn:
        uid = (await (await conn.execute("SELECT id FROM users LIMIT 1")).fetchone())[0]

    with (
        patch("app.llm.ModelRouter.has_chat_model", return_value=True),
        patch("app.llm.ModelRouter.complete_json", return_value={"queries": ["儿童护眼 户外活动"]}),
        patch("app.llm.ModelRouter.complete_text", return_value="## 核心结论\n每天户外活动 2 小时 [1]。"),
        patch("app.search.web_search", return_value=[{"title": "权威护眼指南", "url": "https://example.com/eye", "snippet": "户外光照有益"}]),
        patch("app.rag.fetch_url_content", return_value=("权威护眼指南", "每日白天户外活动 2 小时可显著降低近视发生率。")),
        patch("app.channels.feishu.send_feishu_card", new_callable=AsyncMock, return_value={"sent": True}) as mock_feishu,
    ):
        task = await autonomous.start_background_task(
            uid=uid,
            task_type="deep_research",
            title="儿童护眼调研",
            goal="调研 5 岁儿童护眼权威指南",
            llm_router=llm_router,
            notify_feishu=True,
            run_inline=True,
        )
        assert task["status"] == "completed"
        assert task["progress_pct"] == 100
        assert task["result_doc_id"] is not None
        assert mock_feishu.await_count >= 1

        # 再测每日晨报闭环
        brief = await autonomous.start_background_task(
            uid=uid,
            task_type="briefing",
            title="今日晨报",
            goal="生成今日晨报",
            llm_router=llm_router,
            notify_feishu=True,
            run_inline=True,
        )
        assert brief["status"] == "completed"
        assert brief["result_doc_id"] is not None

    ov = (await authed_client.get("/api/proactive/overview")).json()
    assert ov["unread_count"] >= 2
    assert len(ov["tasks"]) >= 2
