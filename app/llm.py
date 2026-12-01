"""多模型异步路由器（strong / fast / vision / embedding），支持流式 SSE 与原生 Tool Calling。"""
from __future__ import annotations

import base64
from contextvars import ContextVar
import json
import re
import time
from typing import Any, AsyncIterator

import httpx

from app.config import unprotect_secret
from app.db import get_db

FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)
_USAGE_UID: ContextVar[int | None] = ContextVar("hejia_usage_uid", default=None)


def set_usage_uid(uid: int | None):
    return _USAGE_UID.set(uid)


def reset_usage_uid(token) -> None:
    _USAGE_UID.reset(token)


def parse_json_object(raw: str) -> dict[str, Any]:
    """容错解析模型输出的 JSON（兼容 Markdown 代码围栏与前后说明文字）。"""
    text = FENCE_RE.sub("", (raw or "").strip()).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("模型返回的 JSON 格式无效")


class LLMError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class ModelRouter:
    """按能力分层（strong / fast / vision / embedding）动态路由 OpenAI 兼容模型。"""

    FALLBACK_ORDER = {
        "strong": ("strong", "fast"),
        "fast": ("fast", "strong"),
        "vision": ("vision", "strong", "fast"),
        "embedding": ("embedding",),
        "audio": ("audio",),
    }

    async def load_profiles(self) -> dict[str, dict[str, Any]]:
        async with get_db() as db:
            cur = await db.execute("SELECT * FROM model_profiles WHERE enabled = 1")
            rows = await cur.fetchall()
        profiles: dict[str, dict[str, Any]] = {}
        for r in rows:
            d = dict(r)
            if not d["base_url"] or not d["model"]:
                continue
            d["api_key"] = unprotect_secret(d["secret"])
            profiles[d["tier"]] = d
        return profiles

    async def resolve(self, tier: str = "strong") -> dict[str, Any] | None:
        profiles = await self.load_profiles()
        for candidate in self.FALLBACK_ORDER.get(tier, (tier,)):
            if candidate in profiles:
                return profiles[candidate]
        return None

    async def has_chat_model(self) -> bool:
        return (await self.resolve("strong")) is not None

    async def has_vision_model(self) -> bool:
        profiles = await self.load_profiles()
        return "vision" in profiles

    async def has_audio_model(self) -> bool:
        profiles = await self.load_profiles()
        return "audio" in profiles

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        filename: str = "voice.ogg",
        mime_type: str = "audio/ogg",
        timeout: float = 40.0,
    ) -> str:
        """调用 OpenAI 兼容 /audio/transcriptions 接口将语音转为中文文本（支持硅基流动 SenseVoiceSmall / Whisper / Groq）。"""
        profiles = await self.load_profiles()
        profile = profiles.get("audio")
        if not profile:
            raise LLMError("尚未配置语音转文字（audio）模型档位", 400)
        headers: dict[str, str] = {}
        if profile.get("api_key"):
            headers["Authorization"] = f"Bearer {profile['api_key']}"
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                resp = await client.post(
                    self._endpoint(profile, "/audio/transcriptions"),
                    headers=headers,
                    data={"model": profile["model"], "language": "zh"},
                    files={"file": (filename, audio_bytes, mime_type or "audio/ogg")},
                )
            if resp.status_code >= 400:
                detail = resp.text[:240].strip()
                raise LLMError(f"语音转写接口返回 HTTP {resp.status_code}：{detail}", 502)
            data = resp.json()
            text = (data.get("text") or "").strip()
            if not text:
                raise LLMError("语音中未识别到清晰文字内容", 422)
            return text
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError("语音转写超时，请稍后重试", 504) from exc
        except Exception as exc:
            raise LLMError(f"语音转写失败：{exc}", 502) from exc

    async def analyze_image(
        self,
        image_bytes: bytes,
        mime_type: str = "image/jpeg",
        prompt: str = "请精准识别图片中的全部文字、表格、关键指标、日期和结论，结构化整理为清晰的中文内容。",
        timeout: float = 50.0,
        uid: int | None = None,
    ) -> str:
        """调用已配置的视觉多模态模型（vision 档位）解析图片内容（如化验单、体检报告、通知截图）。"""
        profiles = await self.load_profiles()
        profile = profiles.get("vision")
        if not profile:
            raise LLMError("尚未配置视觉多模态（vision）模型档位", 400)
        b64 = base64.b64encode(image_bytes).decode("ascii")
        safe_mime = mime_type if mime_type.startswith("image/") else "image/jpeg"
        payload = {
            "model": profile["model"],
            "temperature": 0.2,
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{safe_mime};base64,{b64}"}},
                    ],
                }
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                resp = await client.post(
                    self._endpoint(profile, "/chat/completions"),
                    headers=self._headers(profile),
                    json=payload,
                )
            if resp.status_code >= 400:
                detail = resp.text[:240].strip()
                raise LLMError(f"视觉模型返回 HTTP {resp.status_code}：{detail}", 502)
            data = resp.json()
            await self._record_usage(uid, "vision", profile["model"], data.get("usage"), tool_count=0)
            content = data["choices"][0]["message"].get("content") or ""
            if not isinstance(content, str) or not content.strip():
                raise LLMError("视觉模型未返回有效识别内容", 502)
            return content.strip()
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError("视觉识别超时，请稍后重试", 504) from exc
        except Exception as exc:
            raise LLMError(f"视觉模型调用失败：{exc}", 502) from exc

    def _headers(self, profile: dict[str, Any]) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if profile.get("api_key"):
            headers["Authorization"] = f"Bearer {profile['api_key']}"
        return headers

    def _endpoint(self, profile: dict[str, Any], suffix: str) -> str:
        return profile["base_url"].rstrip("/") + suffix

    @staticmethod
    def _extract_cache_hits(usage: dict[str, Any]) -> int:
        if not isinstance(usage, dict):
            return 0
        if usage.get("prompt_cache_hit_tokens") is not None:
            return int(usage.get("prompt_cache_hit_tokens") or 0)
        details = usage.get("prompt_tokens_details") or {}
        if isinstance(details, dict) and details.get("cached_tokens") is not None:
            return int(details.get("cached_tokens") or 0)
        return 0

    async def _record_usage(
        self,
        uid: int | None,
        tier: str,
        model: str,
        usage: dict[str, Any] | None,
        tool_count: int = 0,
    ) -> None:
        if not isinstance(usage, dict):
            return
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        if pt <= 0 and ct <= 0:
            return
        hits = self._extract_cache_hits(usage)
        eff_uid = uid if uid is not None else _USAGE_UID.get()
        try:
            async with get_db() as db:
                await db.execute(
                    """
                    INSERT INTO token_usage(uid, tier, model, prompt_tokens, completion_tokens, cache_hit_tokens, tool_count, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (eff_uid, tier, model[:120], pt, ct, hits, max(0, int(tool_count)), int(time.time())),
                )
                await db.commit()
        except Exception:
            pass

    async def complete_text(
        self,
        messages: list[dict[str, Any]],
        tier: str = "fast",
        timeout: float = 35.0,
        temperature: float = 0.4,
        uid: int | None = None,
    ) -> str:
        profile = await self.resolve(tier)
        if not profile:
            raise LLMError("尚未配置可用大模型，请先在设置中配置模型接口", 400)
        payload = {
            "model": profile["model"],
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                resp = await client.post(
                    self._endpoint(profile, "/chat/completions"),
                    headers=self._headers(profile),
                    json=payload,
                )
            if resp.status_code >= 400:
                detail = resp.text[:240].strip()
                raise LLMError(f"模型接口返回 HTTP {resp.status_code}：{detail or '请检查模型名称与密钥'}", 502)
            data = resp.json()
            await self._record_usage(uid, tier, profile["model"], data.get("usage"), tool_count=0)
            content = data["choices"][0]["message"].get("content") or ""
            if not isinstance(content, str) or not content.strip():
                raise LLMError("模型未返回有效文本内容", 502)
            return content.strip()
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError("模型响应超时，请稍后重试", 504) from exc
        except Exception as exc:
            raise LLMError(f"模型连接失败：{exc}", 502) from exc

    async def complete_json(
        self,
        messages: list[dict[str, Any]],
        tier: str = "fast",
        timeout: float = 35.0,
    ) -> dict[str, Any]:
        raw = await self.complete_text(messages, tier=tier, timeout=timeout, temperature=0.2)
        try:
            return parse_json_object(raw)
        except ValueError as exc:
            raise LLMError("模型输出未能解析为合法 JSON", 422) from exc

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tier: str = "strong",
        timeout: float = 90.0,
        temperature: float = 0.5,
        uid: int | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """流式调用聊天模型，支持增量文本、原生 Tool Calling 片段重组与 Token/缓存统计。"""
        profile = await self.resolve(tier)
        if not profile:
            raise LLMError("尚未配置可用大模型，请先在设置中配置模型接口", 400)

        payload: dict[str, Any] = {
            "model": profile["model"],
            "messages": messages,
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        content_parts: list[str] = []
        tool_accum: dict[int, dict[str, Any]] = {}
        final_usage: dict[str, Any] | None = None

        async def _consume(req_payload: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
            nonlocal final_usage
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                async with client.stream(
                    "POST",
                    self._endpoint(profile, "/chat/completions"),
                    headers=self._headers(profile),
                    json=req_payload,
                ) as resp:
                    if resp.status_code >= 400:
                        raw_err = (await resp.aread()).decode("utf-8", errors="replace")[:240]
                        if resp.status_code == 400 and "stream_options" in req_payload and "stream_options" in raw_err.lower():
                            fallback_payload = dict(req_payload)
                            fallback_payload.pop("stream_options", None)
                            async for ev in _consume(fallback_payload):
                                yield ev
                            return
                        raise LLMError(f"模型接口返回 HTTP {resp.status_code}：{raw_err}", 502)
                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except ValueError:
                            continue
                        if isinstance(chunk.get("usage"), dict):
                            final_usage = chunk["usage"]
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        text = delta.get("content")
                        if text:
                            content_parts.append(text)
                            yield {"type": "delta", "text": text}
                        for tc in delta.get("tool_calls") or []:
                            idx = int(tc.get("index", 0))
                            slot = tool_accum.setdefault(
                                idx,
                                {
                                    "id": tc.get("id") or f"call_{idx}",
                                    "type": "function",
                                    "function": {"name": "", "arguments": ""},
                                },
                            )
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["function"]["name"] += fn["name"]
                            if fn.get("arguments"):
                                slot["function"]["arguments"] += fn["arguments"]

        try:
            async for ev in _consume(payload):
                yield ev
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError("流式生成超时，请稍后重试", 504) from exc
        except Exception as exc:
            raise LLMError(f"模型流式连接失败：{exc}", 502) from exc

        await self._record_usage(uid, tier, profile["model"], final_usage, tool_count=len(tools or []))
        ordered_calls = [tool_accum[i] for i in sorted(tool_accum)]
        yield {
            "type": "assistant_turn",
            "content": "".join(content_parts),
            "tool_calls": ordered_calls,
            "usage": final_usage,
        }

    async def embed(self, texts: list[str], timeout: float = 25.0) -> tuple[list[list[float]] | None, str]:
        """批量生成文本向量；未配置或调用失败时优雅降级返回 None。"""
        profile = await self.resolve("embedding")
        if not profile or not texts:
            return None, ""
        payload = {"model": profile["model"], "input": [t[:4000] for t in texts]}
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                resp = await client.post(
                    self._endpoint(profile, "/embeddings"),
                    headers=self._headers(profile),
                    json=payload,
                )
            if resp.status_code >= 400:
                return None, ""
            data = resp.json()
            items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
            vectors = [item["embedding"] for item in items if isinstance(item.get("embedding"), list)]
            if len(vectors) != len(texts):
                return None, ""
            return vectors, profile["model"]
        except Exception:
            return None, ""

    async def test_tier(self, tier: str) -> dict[str, Any]:
        profile = await self.resolve(tier)
        if not profile or profile["tier"] != tier:
            raise LLMError(f"尚未配置 {tier} 模型档位", 400)
        if tier == "embedding":
            vecs, model_name = await self.embed(["连接测试"])
            if not vecs:
                raise LLMError("向量模型测试失败，请检查模型名称与接口地址", 502)
            return {"ok": True, "tier": tier, "model": model_name, "dims": len(vecs[0])}
        reply = await self.complete_text(
            [{"role": "user", "content": "请只回复：OK"}],
            tier=tier,
            timeout=20.0,
        )
        return {"ok": True, "tier": tier, "model": profile["model"], "reply": reply[:60]}


llm_router = ModelRouter()
