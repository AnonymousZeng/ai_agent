"""飞书通道：交互卡片主动推送（Webhook + 可选签名）与自建应用事件回调双向对话。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import protect_secret, unprotect_secret
from app.db import get_db

FEISHU_API = "https://open.feishu.cn/open-apis"


async def get_feishu_config(uid: int, include_secrets: bool = False) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM channel_configs WHERE uid = ? AND channel_type = 'feishu'",
            (uid,),
        )
        row = await cur.fetchone()
    if not row:
        return {
            "enabled": False,
            "webhook_url": "",
            "has_webhook_secret": False,
            "app_id": "",
            "has_app_secret": False,
            "has_verification_token": False,
        }
    cfg = json.loads(row["config_json"] or "{}")
    out: dict[str, Any] = {
        "enabled": bool(row["enabled"]),
        "webhook_url": cfg.get("webhook_url", ""),
        "has_webhook_secret": bool(cfg.get("webhook_secret")),
        "app_id": cfg.get("app_id", ""),
        "has_app_secret": bool(cfg.get("app_secret")),
        "has_verification_token": bool(cfg.get("verification_token")),
    }
    if include_secrets:
        out["webhook_secret"] = unprotect_secret(cfg.get("webhook_secret", ""))
        out["app_secret"] = unprotect_secret(cfg.get("app_secret", ""))
        out["verification_token"] = unprotect_secret(cfg.get("verification_token", ""))
    return out


async def save_feishu_config(
    uid: int,
    enabled: bool,
    webhook_url: str = "",
    webhook_secret: str = "",
    app_id: str = "",
    app_secret: str = "",
    verification_token: str = "",
) -> dict[str, Any]:
    url = webhook_url.strip()
    if url:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or not (
            parsed.hostname.endswith("feishu.cn") or parsed.hostname.endswith("larksuite.com")
        ):
            raise ValueError("飞书 Webhook 地址必须为飞书/Lark 官方 HTTPS 链接")

    old = await get_feishu_config(uid, include_secrets=True)
    merged = {
        "webhook_url": url,
        "webhook_secret": protect_secret(webhook_secret.strip())
        if webhook_secret.strip()
        else (protect_secret(old.get("webhook_secret", "")) if old.get("webhook_secret") else ""),
        "app_id": app_id.strip(),
        "app_secret": protect_secret(app_secret.strip())
        if app_secret.strip()
        else (protect_secret(old.get("app_secret", "")) if old.get("app_secret") else ""),
        "verification_token": protect_secret(verification_token.strip())
        if verification_token.strip()
        else (protect_secret(old.get("verification_token", "")) if old.get("verification_token") else ""),
    }
    now = int(time.time())
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO channel_configs(uid, channel_type, name, config_json, enabled, updated_at)
            VALUES (?, 'feishu', '飞书机器人', ?, ?, ?)
            ON CONFLICT(uid, channel_type) DO UPDATE SET
                config_json = excluded.config_json,
                enabled = excluded.enabled,
                updated_at = excluded.updated_at
            """,
            (uid, json.dumps(merged, ensure_ascii=False), int(enabled), now),
        )
        await db.commit()
    return await get_feishu_config(uid, include_secrets=False)


def _feishu_sign(secret: str, timestamp: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}".encode("utf-8")
    digest = hmac.new(string_to_sign, digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def build_feishu_card(title: str, markdown_body: str, color: str = "green", footer: str = "合家 AI · 主动智能助手") -> dict[str, Any]:
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": title[:100]},
            "template": color if color in ("green", "blue", "orange", "red", "wathet", "turquoise") else "green",
        },
        "elements": [
            {"tag": "markdown", "content": markdown_body[:3800]},
            {"tag": "hr"},
            {"tag": "note", "elements": [{"tag": "plain_text", "content": footer}]},
        ],
    }


async def send_feishu_card(
    uid: int,
    title: str,
    markdown_body: str,
    color: str = "green",
    force: bool = False,
) -> dict[str, Any]:
    """通过飞书自定义机器人 Webhook 推送交互式 Markdown 卡片。"""
    cfg = await get_feishu_config(uid, include_secrets=True)
    if (not cfg["enabled"] and not force) or not cfg["webhook_url"]:
        return {"sent": False, "reason": "未启用飞书 Webhook 推送"}

    payload: dict[str, Any] = {
        "msg_type": "interactive",
        "card": build_feishu_card(title, markdown_body, color=color),
    }
    if cfg.get("webhook_secret"):
        ts = str(int(time.time()))
        payload["timestamp"] = ts
        payload["sign"] = _feishu_sign(cfg["webhook_secret"], ts)

    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.post(cfg["webhook_url"], json=payload)
        resp.raise_for_status()
        data = resp.json()
    code = data.get("code", data.get("StatusCode", 0))
    if code not in (0, None):
        raise RuntimeError(f"飞书返回错误（code={code}）：{data.get('msg') or data.get('StatusMessage')}")
    return {"sent": True, "response": data}


async def _get_tenant_access_token(app_id: str, app_secret: str) -> str:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{FEISHU_API}/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id, "app_secret": app_secret},
        )
        resp.raise_for_status()
        data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"获取飞书令牌失败：{data.get('msg')}")
    return data["tenant_access_token"]


async def reply_feishu_message(uid: int, message_id: str, text: str) -> bool:
    """使用飞书自建应用 API 回复单聊/群聊消息（支持交互式 Markdown 卡片）。"""
    cfg = await get_feishu_config(uid, include_secrets=True)
    if not cfg.get("app_id") or not cfg.get("app_secret"):
        return False
    token = await _get_tenant_access_token(cfg["app_id"], cfg["app_secret"])
    card = build_feishu_card("合家 AI", text, color="green", footer="合家 AI · 飞书双向助理")
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.post(
            f"{FEISHU_API}/im/v1/messages/{message_id}/reply",
            headers={"Authorization": f"Bearer {token}"},
            json={"msg_type": "interactive", "content": json.dumps(card, ensure_ascii=False)},
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("code", 0) != 0:
            raise RuntimeError(f"飞书回复失败（code={data.get('code')}）：{data.get('msg')}")
    return True
