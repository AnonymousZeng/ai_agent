"""飞书通道：交互卡片主动推送（Webhook + 可选签名）与自建应用事件回调双向对话。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets
import shutil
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


_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def format_markdown_for_feishu(markdown_body: str) -> str:
    """将标准 GFM 转为飞书卡片原生美观排版（自动把不支持的 |---| 表格转为结构化条目块，美化标题）。"""
    lines = (markdown_body or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    in_code = False

    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            in_code = not in_code
            out.append(line)
            i += 1
            continue
        if in_code:
            out.append(line)
            i += 1
            continue

        # 检测 Markdown 表格（表头行 + |---| 分隔行）
        if (
            "|" in line
            and i + 1 < len(lines)
            and _TABLE_SEP_RE.match(lines[i + 1])
        ):
            headers = _split_table_row(line)
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_split_table_row(lines[i]))
                i += 1
            if rows:
                for row in rows:
                    cells = [c for c in row]
                    if len(headers) >= 2 and len(cells) >= 2:
                        lead = f"**{cells[0]} · {cells[1]}**" if cells[0] and cells[1] else f"**{cells[0] or cells[1]}**"
                        rest_parts = []
                        for col_idx in range(2, len(cells)):
                            val = cells[col_idx].strip()
                            if not val:
                                continue
                            h = headers[col_idx] if col_idx < len(headers) else ""
                            rest_parts.append(f"{h}：{val}" if h else val)
                        if rest_parts:
                            out.append(f"• {lead}\n  " + "；".join(rest_parts))
                        else:
                            out.append(f"• {lead}")
                    else:
                        out.append("• " + " · ".join(c for c in cells if c))
                out.append("")
            continue

        # 美化 # / ## / ### 标题（飞书旧版卡片 markdown 不解析 ###）
        hm = re.match(r"^\s*#{1,4}\s+(.+)$", line)
        if hm:
            title_txt = hm.group(1).strip().strip("*")
            out.append(f"\n**▌ {title_txt}**")
            i += 1
            continue

        out.append(line)
        i += 1

    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def _build_action_elements(
    actions: list[dict[str, Any]] | None,
    chat_msg_id: int | None = None,
) -> list[dict[str, Any]]:
    """为飞书交互卡片生成 L2 确认/取消 与 L1 撤销按钮及最新状态回显。"""
    if not actions:
        return []
    elements: list[dict[str, Any]] = []
    status_lines: list[str] = []
    buttons: list[dict[str, Any]] = []

    for a in actions[:4]:
        aid = str(a.get("id") or "").strip()
        risk = a.get("risk_level") or ""
        status = a.get("status") or ""
        summary = str(a.get("summary") or "").strip()
        if not aid:
            continue

        base_val: dict[str, Any] = {"action_id": aid}
        if chat_msg_id is not None:
            base_val["msg_id"] = int(chat_msg_id)

        if risk == "L2" and status == "pending":
            status_lines.append(f"⚠️ **待你确认**：{summary}")
            buttons.append(
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "✅ 确认执行"},
                    "type": "primary",
                    "value": {**base_val, "op": "confirm"},
                }
            )
            buttons.append(
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": "取消"},
                    "type": "default",
                    "value": {**base_val, "op": "cancel"},
                }
            )
        elif risk == "L1" and status == "applied":
            label_s = summary[:16] + ("…" if len(summary) > 16 else "")
            status_lines.append(f"📝 **已自动执行**：{summary}")
            buttons.append(
                {
                    "tag": "button",
                    "text": {"tag": "plain_text", "content": f"↩ 撤销：{label_s}"},
                    "type": "default",
                    "value": {**base_val, "op": "undo"},
                }
            )
        elif status == "confirmed":
            status_lines.append(f"✅ **已确认执行**：{summary}")
        elif status == "undone":
            status_lines.append(f"↩️ **已撤销**：{summary}")
        elif status == "cancelled":
            status_lines.append(f"🚫 **已取消**：{summary}")

    if status_lines:
        elements.append({"tag": "hr"})
        elements.append({"tag": "markdown", "content": "\n".join(status_lines)})
    if buttons:
        elements.append({"tag": "action", "actions": buttons})
    return elements


def build_feishu_card(
    title: str,
    markdown_body: str,
    color: str = "green",
    footer: str = "合家 AI · 主动智能助手",
    actions: list[dict[str, Any]] | None = None,
    chat_msg_id: int | None = None,
) -> dict[str, Any]:
    formatted = format_markdown_for_feishu(markdown_body)
    elements: list[dict[str, Any]] = [
        {"tag": "markdown", "content": formatted[:3800]},
    ]
    elements.extend(_build_action_elements(actions, chat_msg_id=chat_msg_id))
    elements.extend(
        [
            {"tag": "hr"},
            {"tag": "note", "elements": [{"tag": "plain_text", "content": footer}]},
        ]
    )
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": title[:100]},
            "template": color if color in ("green", "blue", "orange", "red", "wathet", "turquoise") else "green",
        },
        "elements": elements,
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


async def reply_feishu_message(
    uid: int,
    message_id: str,
    text: str,
    actions: list[dict[str, Any]] | None = None,
    chat_msg_id: int | None = None,
) -> bool:
    """使用飞书自建应用 API 回复单聊/群聊消息（支持交互式 Markdown 卡片与 L1/L2 快捷按钮）。"""
    cfg = await get_feishu_config(uid, include_secrets=True)
    if not cfg.get("app_id") or not cfg.get("app_secret"):
        return False
    token = await _get_tenant_access_token(cfg["app_id"], cfg["app_secret"])
    card = build_feishu_card(
        "合家 AI",
        text,
        color="green",
        footer="合家 AI · 飞书双向助理",
        actions=actions,
        chat_msg_id=chat_msg_id,
    )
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


async def add_feishu_reaction(uid: int, message_id: str, emoji_type: str = "THINKING") -> bool:
    """收到用户飞书消息后立即加一个“思考中”表情回应（秒级反馈，不污染聊天记录；缺权限时静默跳过）。"""
    if not message_id:
        return False
    cfg = await get_feishu_config(uid, include_secrets=True)
    if not cfg.get("app_id") or not cfg.get("app_secret"):
        return False
    try:
        token = await _get_tenant_access_token(cfg["app_id"], cfg["app_secret"])
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.post(
                f"{FEISHU_API}/im/v1/messages/{message_id}/reactions",
                headers={"Authorization": f"Bearer {token}"},
                json={"reaction_type": {"emoji_type": emoji_type}},
            )
            if resp.status_code >= 400:
                return False
            data = resp.json()
            return data.get("code", 0) == 0
    except Exception:
        return False


def extract_feishu_post_text(content_json: str) -> str:
    """从飞书富文本（post）消息中提取纯文本与链接，避免富文本粘贴被忽略。"""
    try:
        parsed = json.loads(content_json or "{}")
    except ValueError:
        return ""
    # 兼容直接包含 title/content 或嵌套在 zh_cn/en_us 下的格式
    post_obj = parsed
    if "content" not in parsed:
        for lang in ("zh_cn", "en_us", "ja_jp"):
            if isinstance(parsed.get(lang), dict):
                post_obj = parsed[lang]
                break
    parts: list[str] = []
    title = (post_obj.get("title") or "").strip()
    if title:
        parts.append(title)
    for row in post_obj.get("content") or []:
        if not isinstance(row, list):
            continue
        line_parts: list[str] = []
        for elem in row:
            if not isinstance(elem, dict):
                continue
            tag = elem.get("tag")
            if tag == "text" and elem.get("text"):
                line_parts.append(str(elem["text"]))
            elif tag == "a":
                t = str(elem.get("text") or "").strip()
                href = str(elem.get("href") or "").strip()
                line_parts.append(f"{t} ({href})" if t and href else (href or t))
        if line_parts:
            parts.append("".join(line_parts).strip())
    return "\n".join(p for p in parts if p).strip()


async def download_feishu_message_resource(
    uid: int,
    message_id: str,
    file_key: str,
    resource_type: str = "file",
) -> tuple[bytes, str]:
    """从飞书下载用户在对话中发送的图片或文件附件（需应用具备 im:resource 权限）。"""
    cfg = await get_feishu_config(uid, include_secrets=True)
    if not cfg.get("app_id") or not cfg.get("app_secret"):
        raise RuntimeError("未配置飞书自建应用 App ID / App Secret")
    token = await _get_tenant_access_token(cfg["app_id"], cfg["app_secret"])
    r_type = "image" if resource_type == "image" else "file"
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(
            f"{FEISHU_API}/im/v1/messages/{message_id}/resources/{file_key}",
            params={"type": r_type},
            headers={"Authorization": f"Bearer {token}"},
        )
        if resp.status_code >= 400:
            err_txt = resp.text[:200]
            raise RuntimeError(f"飞书附件下载失败（HTTP {resp.status_code}，请确认应用已开通读取消息资源权限）：{err_txt}")
        ctype = resp.headers.get("content-type", "application/octet-stream").split(";")[0].strip()
        return resp.content, ctype


async def recognize_feishu_speech(uid: int, audio_bytes: bytes) -> str:
    """使用飞书原生免费语音识别 API（speech_to_text/v1/speech/file_recognize）将语音转为中文。
    需容器内存在 ffmpeg（将飞书 opus 转为 16kHz 单声道 PCM）且飞书应用开通 speech_to_text 权限。
    """
    cfg = await get_feishu_config(uid, include_secrets=True)
    if not cfg.get("app_id") or not cfg.get("app_secret"):
        raise RuntimeError("未配置飞书自建应用凭证")
    if not shutil.which("ffmpeg"):
        raise RuntimeError("运行环境缺少 ffmpeg，无法转码飞书语音")

    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        "pipe:0",
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    pcm_bytes, stderr_bytes = await asyncio.wait_for(proc.communicate(input=audio_bytes), timeout=20.0)
    if proc.returncode != 0 or not pcm_bytes:
        err = stderr_bytes.decode("utf-8", errors="replace")[:160]
        raise RuntimeError(f"语音转码失败：{err or '音频内容为空'}")

    token = await _get_tenant_access_token(cfg["app_id"], cfg["app_secret"])
    payload = {
        "speech": {"speech": base64.b64encode(pcm_bytes).decode("ascii")},
        "config": {
            "file_id": secrets.token_hex(8),
            "format": "pcm",
            "engine_type": "16k_auto",
        },
    }
    async with httpx.AsyncClient(timeout=25.0) as client:
        resp = await client.post(
            f"{FEISHU_API}/speech_to_text/v1/speech/file_recognize",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"飞书语音识别接口返回 HTTP {resp.status_code}：{resp.text[:160]}")
        data = resp.json()
        if data.get("code", 0) != 0:
            raise RuntimeError(f"飞书语音识别失败（code={data.get('code')}）：{data.get('msg')}")
        text = ((data.get("data") or {}).get("recognition_text") or "").strip()
        if not text:
            raise RuntimeError("未从语音中识别出清晰文字")
        return text


async def reply_feishu_file(uid: int, message_id: str, file_path: str, filename: str, file_type: str = "stream") -> bool:
    """上传生成的 PPT/Word/Excel 文件到飞书，并直接作为文件附件回复到用户对话窗口。"""
    cfg = await get_feishu_config(uid, include_secrets=True)
    if not cfg.get("app_id") or not cfg.get("app_secret"):
        return False
    token = await _get_tenant_access_token(cfg["app_id"], cfg["app_secret"])
    feishu_type = {"pptx": "ppt", "docx": "doc", "xlsx": "xls", "pdf": "pdf"}.get(file_type, "stream")
    with open(file_path, "rb") as f:
        raw_bytes = f.read()

    async with httpx.AsyncClient(timeout=30.0) as client:
        up = await client.post(
            f"{FEISHU_API}/im/v1/files",
            headers={"Authorization": f"Bearer {token}"},
            data={"file_type": feishu_type, "file_name": filename[:120]},
            files={"file": (filename[:120], raw_bytes, "application/octet-stream")},
        )
        up.raise_for_status()
        up_data = up.json()
        if up_data.get("code", 0) != 0:
            raise RuntimeError(f"飞书文件上传失败（code={up_data.get('code')}）：{up_data.get('msg')}")
        file_key = (up_data.get("data") or {}).get("file_key")
        if not file_key:
            raise RuntimeError("飞书未返回 file_key")

        rep = await client.post(
            f"{FEISHU_API}/im/v1/messages/{message_id}/reply",
            headers={"Authorization": f"Bearer {token}"},
            json={"msg_type": "file", "content": json.dumps({"file_key": file_key}, ensure_ascii=False)},
        )
        rep.raise_for_status()
        rep_data = rep.json()
        if rep_data.get("code", 0) != 0:
            raise RuntimeError(f"飞书发送文件消息失败（code={rep_data.get('code')}）：{rep_data.get('msg')}")
    return True
