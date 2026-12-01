"""外部通道路由：飞书推送配置、一键测试卡片及飞书双向事件回调。"""
from __future__ import annotations

import asyncio
import datetime as dt
import hmac
import json
import logging
import re
import time
from collections import deque
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import artifacts, ingest
from app.agent import run_agent_turn
from app.auth import get_current_user
from app.channels import feishu
from app.db import get_db
from app.llm import llm_router
from app.tools import cancel_action, confirm_action, undo_action

router = APIRouter(prefix="/api/channels", tags=["channels"])
logger = logging.getLogger("hejia.feishu")
_SEEN_IDS: deque[str] = deque(maxlen=256)
_MENTION_RE = re.compile(r"@_user_\d+\s*")
_NEW_SESSION_RE = re.compile(r"^(?:/new|/reset|新对话|开启新对话|清空上下文)$", re.I)
FEISHU_IDLE_SPLIT_SEC = 7200  # 飞书超过 2 小时无对话或跨自然日自动开新会话


async def _resolve_feishu_session(uid: int, force_new: bool = False) -> tuple[int, bool]:
    """按静默 2 小时 / 跨自然日自动切分飞书会话，避免不同话题长期堆在同一上下文消耗 Token。"""
    now = int(time.time())
    today = dt.date.fromtimestamp(now)
    label = "飞书 · " + dt.datetime.fromtimestamp(now).strftime("%m-%d %H:%M")

    async with get_db() as db:
        if not force_new:
            cur = await db.execute(
                "SELECT id, updated_at FROM chat_sessions WHERE uid = ? AND title LIKE '飞书%' ORDER BY updated_at DESC, id DESC LIMIT 1",
                (uid,),
            )
            row = await cur.fetchone()
            if row:
                last_ts = int(row["updated_at"] or 0)
                if dt.date.fromtimestamp(last_ts) == today and (now - last_ts) <= FEISHU_IDLE_SPLIT_SEC:
                    return row["id"], False

        cur2 = await db.execute(
            "INSERT INTO chat_sessions(uid, title, summary, created_at, updated_at) VALUES (?, ?, '', ?, ?)",
            (uid, label, now, now),
        )
        sid = cur2.lastrowid
        await db.commit()
    return sid, True


class FeishuConfigPayload(BaseModel):
    enabled: bool = True
    webhook_url: str = Field(default="", max_length=512)
    webhook_secret: str = Field(default="", max_length=256)
    app_id: str = Field(default="", max_length=128)
    app_secret: str = Field(default="", max_length=256)
    verification_token: str = Field(default="", max_length=256)


@router.get("/feishu")
async def get_feishu_route(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"feishu": await feishu.get_feishu_config(user["id"], include_secrets=False)}


@router.put("/feishu")
async def save_feishu_route(
    payload: FeishuConfigPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        cfg = await feishu.save_feishu_config(
            uid=user["id"],
            enabled=payload.enabled,
            webhook_url=payload.webhook_url,
            webhook_secret=payload.webhook_secret,
            app_id=payload.app_id,
            app_secret=payload.app_secret,
            verification_token=payload.verification_token,
        )
        return {"feishu": cfg}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/feishu/test")
async def test_feishu_route(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        res = await feishu.send_feishu_card(
            uid=user["id"],
            title="合家 AI · 飞书通道测试成功",
            markdown_body="你好！飞书主动推送通道已打通。\n\n后续每日晨报、后台深度调研报告、小朋友复查提醒和到期学习抽考，都会第一时间推送到这里。",
            color="green",
            force=True,
        )
        if not res.get("sent"):
            raise HTTPException(status_code=400, detail=res.get("reason") or "未配置 Webhook 地址")
        return {"ok": True}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


async def _handle_feishu_card_action(
    uid: int,
    action_val: dict[str, Any],
    is_v2: bool,
) -> dict[str, Any]:
    """处理飞书交互卡片按钮点击（L2 确认/取消 与 L1 撤销），原地刷新卡片并返回原生 Toast 提示。"""
    op = str(action_val.get("op") or "").strip()
    action_id = str(action_val.get("action_id") or "").strip()
    raw_msg_id = action_val.get("msg_id")
    chat_msg_id = int(raw_msg_id) if raw_msg_id is not None and str(raw_msg_id).isdigit() else None

    toast_type = "success"
    toast_msg = "操作已更新"
    if not action_id or op not in ("confirm", "cancel", "undo"):
        toast_type = "error"
        toast_msg = "无效的卡片操作参数"
    else:
        try:
            if op == "confirm":
                res = await confirm_action(uid, action_id, llm_router)
                toast_msg = f"已确认执行：{res.get('summary') or ''}"[:120]
            elif op == "cancel":
                await cancel_action(uid, action_id)
                toast_type = "info"
                toast_msg = "已取消该高风险操作"
            elif op == "undo":
                res = await undo_action(uid, action_id)
                toast_msg = str(res.get("summary") or "已撤销")[:120]
        except Exception as exc:
            toast_type = "error"
            toast_msg = f"操作未完成：{exc}"[:120]

    # 尽量加载原始对话消息与该消息下所有动作的最新状态，保持卡片正文完整不丢失
    card_body = toast_msg
    refreshed_actions: list[dict[str, Any]] = []
    async with get_db() as db:
        if chat_msg_id is not None:
            cur = await db.execute(
                "SELECT content, actions FROM chat_messages WHERE id = ? AND uid = ?",
                (chat_msg_id, uid),
            )
            msg_row = await cur.fetchone()
            if msg_row:
                card_body = msg_row["content"] or card_body
                acts = json.loads(msg_row["actions"] or "[]")
                act_ids = [a.get("id") for a in acts if a.get("id")]
                status_map: dict[str, dict[str, Any]] = {}
                if act_ids:
                    placeholders = ",".join("?" for _ in act_ids)
                    cur2 = await db.execute(
                        f"SELECT id, status, summary FROM pending_actions WHERE uid = ? AND id IN ({placeholders})",
                        (uid, *act_ids),
                    )
                    status_map = {r["id"]: dict(r) for r in await cur2.fetchall()}
                for a in acts:
                    aid = a.get("id")
                    if aid in status_map:
                        a["status"] = status_map[aid]["status"]
                        a["summary"] = status_map[aid]["summary"]
                    refreshed_actions.append(a)
        elif action_id:
            cur3 = await db.execute(
                "SELECT id, tool_name, risk_level, status, summary FROM pending_actions WHERE id = ? AND uid = ?",
                (action_id, uid),
            )
            p_row = await cur3.fetchone()
            if p_row:
                refreshed_actions = [dict(p_row)]

    updated_card = feishu.build_feishu_card(
        "合家 AI",
        card_body,
        color="green",
        footer="合家 AI · 飞书双向助理",
        actions=refreshed_actions,
        chat_msg_id=chat_msg_id,
    )
    if is_v2:
        return {
            "toast": {"type": toast_type, "content": toast_msg},
            "card": {"type": "raw", "data": updated_card},
        }
    return updated_card


@router.post("/feishu/card")
@router.post("/feishu/webhook")
async def feishu_event_callback(request: Request) -> dict[str, Any]:
    """飞书自建应用统一回调入口：支持 URL 校验、双向消息对话及 L1/L2 交互卡片回调（v2.0 与 v1.0）。"""
    body = await request.json()
    if body.get("type") == "url_verification" and body.get("challenge"):
        return {"challenge": body["challenge"]}

    header = body.get("header") or {}
    event_type = header.get("event_type", "")
    token = header.get("token") or body.get("token") or ""
    is_v2_card = event_type == "card.action.trigger"
    is_v1_card = (not event_type) and isinstance(body.get("action"), dict)
    if not (event_type == "im.message.receive_v1" or is_v2_card or is_v1_card):
        return {"ok": True}

    async with get_db() as db:
        cur = await db.execute("SELECT id, name FROM users WHERE role = 'owner' ORDER BY id ASC LIMIT 1")
        owner = await cur.fetchone()
    if not owner:
        return {"ok": True}

    uid, uname = owner["id"], owner["name"]
    cfg = await feishu.get_feishu_config(uid, include_secrets=True)
    expected_token = cfg.get("verification_token") or ""
    if not expected_token or not hmac.compare_digest(token, expected_token):
        logger.warning("Feishu webhook 403: verification_token_set=%s", bool(expected_token))
        raise HTTPException(status_code=403, detail="Feishu verification token mismatch")

    if is_v2_card:
        val = ((body.get("event") or {}).get("action") or {}).get("value") or {}
        if isinstance(val, str):
            try:
                val = json.loads(val)
            except ValueError:
                val = {}
        return await _handle_feishu_card_action(uid, val if isinstance(val, dict) else {}, is_v2=True)

    if is_v1_card:
        val = (body.get("action") or {}).get("value") or {}
        if isinstance(val, str):
            try:
                val = json.loads(val)
            except ValueError:
                val = {}
        return await _handle_feishu_card_action(uid, val if isinstance(val, dict) else {}, is_v2=False)

    msg = (body.get("event") or {}).get("message") or {}
    message_id = msg.get("message_id", "")
    dedup_key = header.get("event_id") or message_id
    if dedup_key:
        if dedup_key in _SEEN_IDS:
            return {"ok": True, "duplicate": True}
        _SEEN_IDS.append(dedup_key)

    msg_type = msg.get("message_type") or ""
    raw_content = msg.get("content") or "{}"

    async def _reply_text(
        reply_body: str,
        actions: list[dict[str, Any]] | None = None,
        chat_msg_id: int | None = None,
    ) -> None:
        replied = False
        if message_id:
            try:
                replied = await feishu.reply_feishu_message(
                    uid, message_id, reply_body, actions=actions, chat_msg_id=chat_msg_id
                )
            except Exception as exc:
                logger.error("Feishu reply_feishu_message failed: %s", exc)
                replied = False
        if not replied:
            await feishu.send_feishu_card(uid, "合家 AI 回复", reply_body, color="green")

    if msg_type == "text":
        try:
            raw_text = json.loads(raw_content).get("text", "")
            text = _MENTION_RE.sub("", raw_text).strip()
        except ValueError:
            text = ""
    elif msg_type == "post":
        text = _MENTION_RE.sub("", feishu.extract_feishu_post_text(raw_content)).strip()
    elif msg_type in ("file", "image"):
        try:
            media_meta = json.loads(raw_content)
        except ValueError:
            media_meta = {}
        file_key = media_meta.get("image_key") if msg_type == "image" else media_meta.get("file_key")
        file_name = media_meta.get("file_name") or ("feishu_image.jpg" if msg_type == "image" else "feishu_attachment")
        if not file_key or not message_id:
            return {"ok": True}

        async def _handle_feishu_media():
            try:
                asyncio.create_task(feishu.add_feishu_reaction(uid, message_id, "THINKING"))
                raw_bytes, ctype = await feishu.download_feishu_message_resource(uid, message_id, file_key, resource_type=msg_type)
                parsed = await ingest.parse_and_ingest_attachment(
                    uid=uid,
                    filename=file_name,
                    raw_bytes=raw_bytes,
                    llm_router=llm_router,
                    mime_type=ctype,
                    save_to_knowledge=True,
                )
                if not parsed.get("ok"):
                    await _reply_text(parsed.get("message") or "附件暂无法解析。")
                    return
                sid, _created = await _resolve_feishu_session(uid, force_new=False)
                doc_note = f"（已自动存入知识库文档 #{parsed['doc_id']}）" if parsed.get("doc_id") else ""
                media_prompt = (
                    f"我刚通过飞书发给你一份{'图片' if msg_type == 'image' else '文件'}《{parsed['filename']}》{doc_note}。\n"
                    "请先提炼最核心的 3~5 条要点（含关键数字、日期、风险或异常项），再告诉我你可以帮我怎么进一步处理"
                    "（例如存入健康档案、生成学习卡片、写进投资档案或整理成 PPT/Word/Excel）。\n\n"
                    f"### 提取内容\n{parsed['extracted_text'][:7000]}"
                )
                final_reply = ""
                turn_actions: list[dict[str, Any]] = []
                chat_msg_id: int | None = None
                async for ev in run_agent_turn(uid, uname, sid, media_prompt, llm_router, tier="strong", max_recent=6):
                    if ev.get("type") == "done":
                        final_reply = ev.get("content") or ""
                        turn_actions = ev.get("actions") or []
                        chat_msg_id = ev.get("message_id")
                if final_reply:
                    await _reply_text(final_reply, actions=turn_actions, chat_msg_id=chat_msg_id)
            except Exception as exc:
                logger.warning("Feishu media handling failed (%s): %s", file_name, exc)
                try:
                    await _reply_text(f"处理附件《{file_name}》时遇到问题：{str(exc)[:220]}")
                except Exception:
                    pass

        asyncio.create_task(_handle_feishu_media())
        return {"ok": True}
    elif msg_type == "audio":
        try:
            audio_meta = json.loads(raw_content)
        except ValueError:
            audio_meta = {}
        file_key = audio_meta.get("file_key")
        if not file_key or not message_id:
            return {"ok": True}

        async def _handle_feishu_audio():
            try:
                asyncio.create_task(feishu.add_feishu_reaction(uid, message_id, "THINKING"))
                raw_bytes, ctype = await feishu.download_feishu_message_resource(
                    uid, message_id, file_key, resource_type="file"
                )
                recognized = ""
                asr_errors: list[str] = []
                if await llm_router.has_audio_model():
                    try:
                        recognized = await llm_router.transcribe_audio(raw_bytes, filename="feishu_voice.ogg", mime_type=ctype)
                    except Exception as exc:
                        asr_errors.append(str(exc))
                if not recognized:
                    try:
                        recognized = await feishu.recognize_feishu_speech(uid, raw_bytes)
                    except Exception as exc:
                        asr_errors.append(str(exc))
                if not recognized:
                    err_hint = asr_errors[-1][:140] if asr_errors else "尚未开启语音识别"
                    await _reply_text(
                        "已收到你的语音，但暂时还无法转文字。\n\n"
                        "**两种 1 分钟开启方式（任选其一）**：\n"
                        "1. **零成本（推荐）**：在飞书开放平台给「个人助手」应用开通 `语音识别 (speech_to_text)` 权限并发布版本即可；\n"
                        "2. **模型转写**：在网页「设置 → 语音转文字（Audio）」填入免费/兼容模型（如硅基流动 `FunAudioLLM/SenseVoiceSmall`）。\n\n"
                        f"（本次诊断：{err_hint}）"
                    )
                    return

                sid, _created = await _resolve_feishu_session(uid, force_new=False)
                final_reply = ""
                created_files: list[dict[str, Any]] = []
                turn_actions: list[dict[str, Any]] = []
                chat_msg_id: int | None = None
                async for ev in run_agent_turn(uid, uname, sid, recognized, llm_router, tier="strong", max_recent=8):
                    if ev.get("type") == "done":
                        final_reply = ev.get("content") or ""
                        created_files = ev.get("files") or []
                        turn_actions = ev.get("actions") or []
                        chat_msg_id = ev.get("message_id")
                body_out = f"> 🎤 语音识别：{recognized}\n\n{final_reply or '已处理完成。'}"
                await _reply_text(body_out, actions=turn_actions, chat_msg_id=chat_msg_id)
                if created_files and message_id:
                    for f_item in created_files[:3]:
                        rec = await artifacts.get_file_record(uid, f_item["id"])
                        if rec:
                            try:
                                await feishu.reply_feishu_file(uid, message_id, rec["file_path"], rec["filename"], rec["file_type"])
                            except Exception:
                                pass
            except Exception as exc:
                logger.warning("Feishu audio handling failed: %s", exc)
                try:
                    await _reply_text(f"处理语音消息时遇到问题：{str(exc)[:200]}")
                except Exception:
                    pass

        asyncio.create_task(_handle_feishu_audio())
        return {"ok": True}
    else:
        # 对视频等暂未接入的媒体类型给出友好说明，不再静默吞掉
        type_label = {"media": "视频", "sticker": "表情包"}.get(
            msg_type, f"「{msg_type or '未知类型'}」消息"
        )
        if msg_type != "sticker":
            async def _reply_unsupported():
                try:
                    await _reply_text(
                        f"已收到你发的{type_label}，目前支持**文字、语音、富文本、网页链接、PDF/Word/Excel/PPT 文件以及图片**。"
                    )
                except Exception as exc:
                    logger.warning("Feishu unsupported-type reply failed: %s", exc)

            asyncio.create_task(_reply_unsupported())
        return {"ok": True}

    if not text:
        return {"ok": True}

    async def _handle_feishu_turn():
        try:
            # 快捷指令：/new 或 新对话 立即开启干净上下文（零模型 Token 消耗）
            if _NEW_SESSION_RE.match(text):
                await _resolve_feishu_session(uid, force_new=True)
                await _reply_text("已开启全新对话窗口（短期上下文已清空；你的长期记忆、家人健康档案、知识库与技能 SOP 全部保留）。")
                return

            # 立刻点亮“思考中”表情回应，避免多步工具执行期间用户干等
            if message_id:
                asyncio.create_task(feishu.add_feishu_reaction(uid, message_id, "THINKING"))

            sid, _created = await _resolve_feishu_session(uid, force_new=False)
            final_reply = ""
            created_files: list[dict[str, Any]] = []
            turn_actions: list[dict[str, Any]] = []
            chat_msg_id: int | None = None
            async for ev in run_agent_turn(uid, uname, sid, text, llm_router, tier="strong", max_recent=8):
                if ev.get("type") == "done":
                    final_reply = ev.get("content") or ""
                    created_files = ev.get("files") or []
                    turn_actions = ev.get("actions") or []
                    chat_msg_id = ev.get("message_id")
            if final_reply:
                await _reply_text(final_reply, actions=turn_actions, chat_msg_id=chat_msg_id)
            # 若本轮生成了 PPT / Word / Excel 文件，直接上传并作为文件附件发到飞书聊天窗口
            if created_files and message_id:
                for f_item in created_files[:3]:
                    rec = await artifacts.get_file_record(uid, f_item["id"])
                    if not rec:
                        continue
                    try:
                        await feishu.reply_feishu_file(uid, message_id, rec["file_path"], rec["filename"], rec["file_type"])
                    except Exception as exc:
                        logger.warning("Feishu file reply failed (%s): %s", rec["filename"], exc)
                        await _reply_text(f"文件《{rec['filename']}》已生成并保存到你的网页端「文件」面板，可登录网页一键下载。（飞书直传提示：{exc}）")
        except Exception as exc:
            logger.exception("Feishu background turn failed: %s", exc)
            try:
                await _reply_text(f"刚才处理这条消息时遇到了一点异常：{str(exc)[:180]}\n\n你可以稍后重试，或发送 `/new` 开启新对话。")
            except Exception:
                pass

    asyncio.create_task(_handle_feishu_turn())
    return {"ok": True}
