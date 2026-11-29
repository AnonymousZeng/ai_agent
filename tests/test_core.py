"""核心底座测试：认证安全、密钥加密、畸形 Cookie 防护、混合 RAG 与 SSRF 防护。"""
from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app import config, db, rag
from app.domains import knowledge
from app.llm import parse_json_object
from app.main import app


@pytest.fixture
async def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    monkeypatch.setenv("HEJIA_HTTPS", "0")
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def test_healthz_and_static_pwa_headers(client: httpx.AsyncClient):
    hz = await client.get("/healthz")
    assert hz.status_code == 200
    assert hz.json() == {"ok": True}
    assert hz.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in hz.headers["content-security-policy"]

    for asset in ("/", "/style.css", "/manifest.webmanifest", "/js/main.js", "/js/chat.js", "/js/workspace.js"):
        res = await client.get(asset)
        assert res.status_code == 200, asset


async def test_auth_lifecycle_and_malformed_cookie(client: httpx.AsyncClient):
    r0 = await client.get("/api/auth/status")
    assert r0.status_code == 200
    assert r0.json()["initialized"] is False

    # 畸形 Cookie 不得触发 500
    bad_cookie = await client.get("/api/auth/status", headers={"Cookie": "hj_ai=bad; ; =broken; \x01"})
    assert bad_cookie.status_code == 200
    assert bad_cookie.json()["user"] is None

    # 初始化唯一 owner
    r1 = await client.post("/api/auth/setup", json={"name": "阿明", "password": "strong-password-123"})
    assert r1.status_code == 200
    assert r1.json()["user"]["name"] == "阿明"

    # 重复 setup 被拒绝
    r_dup = await client.post("/api/auth/setup", json={"name": "别人", "password": "another-password-1"})
    assert r_dup.status_code == 409

    # 改密并验证旧密码失效
    r_pw = await client.post(
        "/api/auth/password",
        json={"old_password": "strong-password-123", "new_password": "new-password-456"},
    )
    assert r_pw.status_code == 200
    await client.post("/api/auth/logout")
    assert (await client.post("/api/auth/login", json={"name": "阿明", "password": "strong-password-123"})).status_code == 403
    assert (await client.post("/api/auth/login", json={"name": "阿明", "password": "new-password-456"})).status_code == 200


def test_secret_protection_and_json_fence_parser(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HEJIA_MASTER_KEY", "test-master-key-for-encryption-999")
    protected = config.protect_secret("sk-live-1234567890")
    assert protected.startswith("enc1:")
    assert "sk-live" not in protected
    assert config.unprotect_secret(protected) == "sk-live-1234567890"

    # 兼容 Markdown 代码围栏与前后文字
    assert parse_json_object('```json\n{"ok": true, "n": 2}\n```') == {"ok": True, "n": 2}
    assert parse_json_object('结果如下：{"summary": "核心结论"} 完毕') == {"summary": "核心结论"}


def test_html_extraction_and_ssrf_guard():
    html = """
    <html><head><title>网页标题</title></head>
    <body>
      <nav>导航忽略</nav>
      <article><h1>深度研究笔记</h1><p>第一段讨论自由现金流与安全边际。</p><p>第二段分析护城河与竞争格局。</p></article>
      <script>alert(1)</script>
    </body></html>
    """
    title, body = rag.extract_html_article(html)
    assert title == "深度研究笔记"
    assert "自由现金流" in body
    assert "导航忽略" not in body
    assert "alert" not in body

    with pytest.raises(ValueError):
        rag._is_safe_public_url("http://127.0.0.1:8769/healthz")
    with pytest.raises(ValueError):
        rag._is_safe_public_url("http://localhost/admin")


async def test_hybrid_search_fts_and_vector_rrf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    async with db.get_db() as conn:
        cur = await conn.execute(
            "INSERT INTO users(name, salt, passwd, role, created_at) VALUES ('u1', '00', '00', 'owner', 1)"
        )
        uid = cur.lastrowid
        await conn.commit()

    class FakeEmbedRouter:
        async def has_chat_model(self):
            return False

        async def embed(self, texts):
            vecs = []
            for t in texts:
                if "腰" in t or "拉伸" in t or "久坐" in t:
                    vecs.append([0.95, 0.05, 0.0])
                else:
                    vecs.append([0.05, 0.95, 0.0])
            return vecs, "fake-embed-v1"

    router = FakeEmbedRouter()
    await knowledge.ingest_document(
        uid=uid,
        title="办公室久坐核心拉伸方案",
        content="每天傍晚做 10 分钟猫牛式和髋屈肌拉伸，能显著缓解下背部紧绷。",
        tags="健康 拉伸",
        llm_router=router,
    )
    await knowledge.ingest_document(
        uid=uid,
        title="价值投资护城河清单",
        content="重点评估网络效应、转换成本与资本回报率。",
        tags="投资",
        llm_router=router,
    )

    # 即使用“腰痛怎么办”这种字面几乎不重合的语义问题，也能通过向量召回“久坐核心拉伸”
    hits = await knowledge.search_knowledge(uid, "最近腰痛怎么办", limit=3, llm_router=router)
    assert hits
    assert hits[0]["title"] == "办公室久坐核心拉伸方案"
    assert "vector" in hits[0]["match_modes"]

    # 纯 FTS5 关键词也能准确命中投资笔记
    hits2 = await knowledge.search_knowledge(uid, "护城河 转换成本", limit=3, llm_router=None)
    assert hits2
    assert hits2[0]["title"] == "价值投资护城河清单"
    assert "fts" in hits2[0]["match_modes"]
