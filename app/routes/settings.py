"""多模型分层路由配置与连通性测试路由。"""
from __future__ import annotations

import datetime as dt
import time
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import search
from app.auth import check_rate_limit, get_current_user
from app.config import MODEL_TIERS, PROVIDER_PRESETS, protect_secret
from app.db import get_db
from app.llm import LLMError, llm_router

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SearchSettingsPayload(BaseModel):
    provider: str = Field(default="free")
    api_key: str = Field(default="", max_length=2048)
    base_url: str = Field(default="", max_length=256)
    enabled: bool = True


@router.get("/search")
async def get_search_settings(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    cfg = await search.get_search_config()
    cfg.pop("api_key", None)
    return {"search": cfg, "providers": search.SEARCH_PROVIDERS}


@router.put("/search")
async def save_search_settings(
    payload: SearchSettingsPayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if user["role"] != "owner":
        raise HTTPException(status_code=403, detail="仅管理员可配置搜索引擎")
    try:
        cfg = await search.save_search_config(payload.provider, payload.api_key, payload.base_url, payload.enabled)
        return {"search": cfg, "providers": search.SEARCH_PROVIDERS}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ModelProfilePayload(BaseModel):
    provider: str = Field(min_length=1, max_length=60)
    base_url: str = Field(default="", max_length=256)
    model: str = Field(min_length=1, max_length=120)
    api_key: str = Field(default="", max_length=2048)
    enabled: bool = True


def _validate_base_url(provider: str, base_url: str) -> str:
    url = base_url.strip() or PROVIDER_PRESETS.get(provider, {}).get("base_url", "")
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(status_code=400, detail="请填写有效的 HTTP/HTTPS 模型接口地址")
    if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise HTTPException(status_code=400, detail="远程模型接口必须使用 HTTPS（本机 Ollama 允许 HTTP）")
    return url.rstrip("/")


@router.get("/models")
async def get_model_settings(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT tier, provider, base_url, model, secret != '' AS has_key, enabled, updated_at FROM model_profiles"
        )
        rows = {r["tier"]: dict(r) for r in await cur.fetchall()}
    profiles = []
    for tier in MODEL_TIERS:
        if tier in rows:
            item = rows[tier]
            item["has_key"] = bool(item["has_key"])
            item["enabled"] = bool(item["enabled"])
            profiles.append(item)
        else:
            profiles.append(
                {
                    "tier": tier,
                    "provider": "DeepSeek",
                    "base_url": PROVIDER_PRESETS["DeepSeek"]["base_url"],
                    "model": "",
                    "has_key": False,
                    "enabled": False,
                    "updated_at": 0,
                }
            )
    return {"profiles": profiles, "presets": PROVIDER_PRESETS}


@router.put("/models/{tier}")
async def save_model_tier(
    tier: str,
    payload: ModelProfilePayload,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if tier not in MODEL_TIERS:
        raise HTTPException(status_code=400, detail="不支持的模型档位")
    if user["role"] != "owner":
        raise HTTPException(status_code=403, detail="仅管理员可配置模型")

    base_url = _validate_base_url(payload.provider, payload.base_url)
    model = payload.model.strip()
    raw_key = payload.api_key.strip()
    is_local = urlsplit(base_url).hostname in ("127.0.0.1", "localhost", "::1")

    async with get_db() as db:
        cur = await db.execute("SELECT provider, base_url, secret FROM model_profiles WHERE tier = ?", (tier,))
        old = await cur.fetchone()
        if raw_key:
            if not all(32 < ord(c) < 127 for c in raw_key):
                raise HTTPException(status_code=400, detail="API Key 包含非法字符")
            stored_secret = protect_secret(raw_key)
        elif old and old["base_url"] == base_url and old["secret"]:
            stored_secret = old["secret"]
        elif is_local:
            stored_secret = ""
        else:
            raise HTTPException(status_code=400, detail="请填写该模型接口的 API Key")

        now = int(time.time())
        await db.execute(
            """
            INSERT INTO model_profiles(tier, provider, base_url, model, secret, enabled, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(tier) DO UPDATE SET
                provider = excluded.provider,
                base_url = excluded.base_url,
                model = excluded.model,
                secret = excluded.secret,
                enabled = excluded.enabled,
                updated_at = excluded.updated_at
            """,
            (tier, payload.provider.strip(), base_url, model, stored_secret, int(payload.enabled), now),
        )
        await db.commit()
    return await get_model_settings(user)


@router.delete("/models/{tier}")
async def delete_model_tier(
    tier: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if tier not in MODEL_TIERS:
        raise HTTPException(status_code=400, detail="不支持的模型档位")
    if user["role"] != "owner":
        raise HTTPException(status_code=403, detail="仅管理员可配置模型")
    async with get_db() as db:
        await db.execute("DELETE FROM model_profiles WHERE tier = ?", (tier,))
        await db.commit()
    return await get_model_settings(user)


@router.post("/models/{tier}/test")
async def test_model_tier(
    tier: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if tier not in MODEL_TIERS:
        raise HTTPException(status_code=400, detail="不支持的模型档位")
    check_rate_limit("model_test", str(user["id"]), 20, 3600)
    try:
        return await llm_router.test_tier(tier)
    except LLMError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/usage")
async def get_usage_stats(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """查询今日、近 7 天及累计 Token 消耗、前缀缓存命中率与动态工具路由均值。"""
    now = int(time.time())
    today_start = int(dt.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    week_start = now - 7 * 86400

    async def _agg(since_ts: int) -> dict[str, Any]:
        async with get_db() as db:
            cur = await db.execute(
                """
                SELECT COUNT(*) AS calls,
                       COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                       COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                       COALESCE(SUM(cache_hit_tokens), 0) AS cache_hit_tokens,
                       COALESCE(AVG(CASE WHEN tool_count > 0 THEN tool_count END), 0) AS avg_tools
                FROM token_usage
                WHERE (uid = ? OR uid IS NULL) AND created_at >= ?
                """,
                (user["id"], since_ts),
            )
            r = dict(await cur.fetchone())
        pt = int(r["prompt_tokens"] or 0)
        hits = int(r["cache_hit_tokens"] or 0)
        return {
            "calls": int(r["calls"] or 0),
            "prompt_tokens": pt,
            "completion_tokens": int(r["completion_tokens"] or 0),
            "cache_hit_tokens": hits,
            "cache_hit_rate": round((hits / pt) * 100, 1) if pt > 0 else 0.0,
            "avg_tools": round(float(r["avg_tools"] or 0), 1),
        }

    return {
        "today": await _agg(today_start),
        "last_7d": await _agg(week_start),
        "total": await _agg(0),
    }
