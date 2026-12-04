"""V10 家庭共享空间与 Android App 后端 API 回归测试（重点验证邀请码登录、严格隐私隔离 403 与家庭协作闭环）。"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app import auth, db
from app.domains import profiles
from app.main import app


@pytest.fixture
async def owner_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    auth._LIMITS.clear()
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        res = await c.post("/api/auth/setup", json={"name": "爸爸", "password": "password12345"})
        assert res.status_code == 200
        yield c


async def test_family_invite_strict_privacy_isolation_and_shared_space(owner_client: httpx.AsyncClient):
    # 1. 管理员建宝宝档案 + 个人投资档案，并生成家庭邀请码
    await profiles.upsert_profile(1, name="果果", relation="child", birth_date="2026-04-20", allergies="暂未发现")
    inv_res = await owner_client.post("/api/family/invites", json={"label": "妈妈", "ttl_hours": 24})
    assert inv_res.status_code == 200
    code = inv_res.json()["invite"]["code"]
    assert code.startswith("HJ-")

    # 2. 妈妈用邀请码注册英文账号 + 密码（校验非英文账号被拒，注册后支持英文账号后续登录）
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as app_client:
        bad_res = await app_client.post(
            "/api/family/join",
            json={"code": code, "username": "妈妈123", "name": "妈妈", "password": "mompassword123"},
        )
        assert bad_res.status_code == 400

        join_res = await app_client.post(
            "/api/family/join",
            json={"code": code, "username": "mama", "name": "妈妈", "password": "mompassword123"},
        )
        assert join_res.status_code == 200
        token = join_res.json()["token"]
        assert join_res.json()["user"]["role"] == "member"
        assert join_res.json()["user"]["username"] == "mama"
        hdrs = {"Authorization": f"Bearer {token}"}

        # 用英文账号 + 密码后续登录（大小写不敏感）
        login_res = await app_client.post(
            "/api/family/login",
            json={"username": "MAMA", "password": "mompassword123"},
        )
        assert login_res.status_code == 200
        assert login_res.json()["user"]["username"] == "mama"
        assert login_res.json()["user"]["name"] == "妈妈"

        # 3. 严格隐私隔离验证：member 账号访问管理员任何私密接口都必须返回 403 Forbidden
        for private_path in (
            "/api/invest/theses",
            "/api/files",
            "/api/knowledge/docs",
            "/api/memory",
            "/api/study/overview",
            "/api/proactive/overview",
            "/api/settings/models",
            "/api/channels/feishu",
            "/api/chat/sessions",
            "/api/family/members",
        ):
            r_priv = await app_client.get(private_path, headers=hdrs)
            assert r_priv.status_code == 403, f"Expected 403 on {private_path}, got {r_priv.status_code}"

        # 4. 家庭共享首页可见果果档案与自动计算的月龄
        home = (await app_client.get("/api/family/home", headers=hdrs)).json()
        assert home["user"]["name"] == "妈妈"
        assert any(p["name"] == "果果" and p["age_label"] for p in home["profiles"])
        baby_id = next(p["id"] for p in home["profiles"] if p["name"] == "果果")

        # 5. 妈妈添家庭待办、菜篮子与果果体温记录（含 4 小时后自动复测提醒）
        t_res = await app_client.post("/api/family/todos", json={"title": "给果果补维生素D3"}, headers=hdrs)
        assert t_res.status_code == 200
        todo_id = t_res.json()["todo"]["id"]
        assert (await app_client.put(f"/api/family/todos/{todo_id}/toggle", json={"done": True}, headers=hdrs)).status_code == 200

        g_res = await app_client.post("/api/family/groceries", json={"name": "有机核桃油"}, headers=hdrs)
        assert g_res.status_code == 200
        gid = g_res.json()["grocery"]["id"]
        assert (await app_client.put(f"/api/family/groceries/{gid}/toggle", json={"bought": True}, headers=hdrs)).status_code == 200

        ev_res = await app_client.post(
            "/api/family/health/events",
            json={"profile_id": baby_id, "kind": "illness", "title": "腋温 37.6°C", "auto_remind_hours": 4},
            headers=hdrs,
        )
        assert ev_res.status_code == 200

        # 6. 隔离的家庭 AI「小家」对话（验证工具写入菜篮子）
        async def fake_stream(self, messages, tools=None, tier="strong", timeout=60.0, temperature=0.5):
            if not any(m.get("role") == "tool" for m in messages):
                # 确认绝对不暴露管理员的股票/文件工具
                tnames = {t["function"]["name"] for t in (tools or [])}
                assert "get_stock_quotes" not in tnames
                assert "generate_ppt" not in tnames
                yield {
                    "type": "assistant_turn",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "fc_1",
                            "type": "function",
                            "function": {"name": "add_family_grocery", "arguments": json.dumps({"items": ["鲜牛奶", "蓝莓"]})},
                        }
                    ],
                }
            else:
                yield {"type": "assistant_turn", "content": "已把鲜牛奶和蓝莓加入家庭菜篮子啦！", "tool_calls": []}

        with (
            patch("app.llm.ModelRouter.has_chat_model", return_value=True),
            patch("app.llm.ModelRouter.stream_chat", new=fake_stream),
        ):
            c_res = await app_client.post("/api/family/chat", json={"message": "帮我记一下缺鲜牛奶和蓝莓"}, headers=hdrs)
            assert c_res.status_code == 200
            assert "鲜牛奶" in c_res.json()["reply"]

        home2 = (await app_client.get("/api/family/home", headers=hdrs)).json()
        assert any(g["name"] == "鲜牛奶" for g in home2["groceries"])
        assert any("复测" in t["title"] for t in home2["todos"])

        # 7. 管理员移除家庭成员 -> Token 立即失效 (401)
        member_id = join_res.json()["user"]["id"]
        assert (await owner_client.delete(f"/api/family/members/{member_id}")).status_code == 200
        assert (await app_client.get("/api/family/home", headers=hdrs)).status_code == 401
