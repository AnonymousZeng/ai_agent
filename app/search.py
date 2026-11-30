"""联网搜索（博查 / Tavily / 免 Key 公开检索兜底）与 RSS/Atom 订阅抓取。"""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote_plus

import httpx
from bs4 import BeautifulSoup

from app.config import protect_secret, unprotect_secret
from app.db import get_db
from app.rag import _is_safe_public_url

SEARCH_PROVIDERS = {
    "free": {"name": "免 Key 公开搜索兜底（Bing/DuckDuckGo + RSS）", "base_url": ""},
    "bocha": {"name": "博查 Web Search（国内中文推荐）", "base_url": "https://api.bochaai.com/v1/web-search"},
    "tavily": {"name": "Tavily Search API", "base_url": "https://api.tavily.com/search"},
}


async def get_search_config() -> dict[str, Any]:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM search_settings WHERE id = 1")
        row = await cur.fetchone()
    if not row:
        return {"provider": "free", "base_url": "", "has_key": False, "enabled": True, "api_key": ""}
    d = dict(row)
    return {
        "provider": d["provider"],
        "base_url": d["base_url"],
        "has_key": bool(d["secret"]),
        "enabled": bool(d["enabled"]),
        "api_key": unprotect_secret(d["secret"]) if d["secret"] else "",
    }


async def save_search_config(provider: str, api_key: str = "", base_url: str = "", enabled: bool = True) -> dict[str, Any]:
    if provider not in SEARCH_PROVIDERS:
        raise ValueError("不支持的搜索引擎类型")
    clean_url = base_url.strip() or SEARCH_PROVIDERS[provider]["base_url"]
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute("SELECT provider, secret FROM search_settings WHERE id = 1")
        old = await cur.fetchone()
        if api_key.strip():
            stored = protect_secret(api_key.strip())
        elif old and old["provider"] == provider and old["secret"]:
            stored = old["secret"]
        elif provider == "free":
            stored = ""
        else:
            raise ValueError("请填写对应的搜索 API Key")
        await db.execute(
            """
            INSERT INTO search_settings(id, provider, base_url, secret, enabled, updated_at)
            VALUES (1, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                provider = excluded.provider,
                base_url = excluded.base_url,
                secret = excluded.secret,
                enabled = excluded.enabled,
                updated_at = excluded.updated_at
            """,
            (provider, clean_url, stored, int(enabled), now),
        )
        await db.commit()
    cfg = await get_search_config()
    cfg.pop("api_key", None)
    return cfg


async def _search_bocha(query: str, api_key: str, base_url: str, count: int) -> list[dict[str, str]]:
    async with httpx.AsyncClient(timeout=18.0) as client:
        resp = await client.post(
            base_url or SEARCH_PROVIDERS["bocha"]["base_url"],
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"query": query, "summary": True, "count": count},
        )
        resp.raise_for_status()
        data = resp.json()
    pages = (data.get("data") or {}).get("webPages", {}).get("value") or []
    return [
        {
            "title": str(p.get("name") or "")[:140],
            "url": str(p.get("url") or ""),
            "snippet": str(p.get("summary") or p.get("snippet") or "")[:400],
            "source": "bocha",
        }
        for p in pages[:count]
        if p.get("url")
    ]


async def _search_tavily(query: str, api_key: str, base_url: str, count: int) -> list[dict[str, str]]:
    async with httpx.AsyncClient(timeout=18.0) as client:
        resp = await client.post(
            base_url or SEARCH_PROVIDERS["tavily"]["base_url"],
            json={"api_key": api_key, "query": query, "max_results": count, "search_depth": "basic"},
        )
        resp.raise_for_status()
        data = resp.json()
    return [
        {
            "title": str(r.get("title") or "")[:140],
            "url": str(r.get("url") or ""),
            "snippet": str(r.get("content") or "")[:400],
            "source": "tavily",
        }
        for r in (data.get("results") or [])[:count]
        if r.get("url")
    ]


async def _search_free_fallback(query: str, count: int) -> list[dict[str, str]]:
    """免 Key 公开检索兜底：优先 Bing 中文搜索页，失败回退 DuckDuckGo HTML。"""
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    results: list[dict[str, str]] = []
    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        # 1. Bing 国内可直连
        try:
            resp = await client.get(f"https://cn.bing.com/search?q={quote_plus(query)}", headers=headers)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                for li in soup.select("li.b_algo"):
                    a = li.select_one("h2 a")
                    if not a or not a.get("href", "").startswith(("http://", "https://")):
                        continue
                    href = a["href"]
                    title_txt = a.get_text(" ", strip=True)[:140]
                    # 过滤低质单字/百科释义词条
                    if "baike.baidu.com" in href and len(title_txt) <= 8:
                        continue
                    if "zdic.net" in href or "dict.baidu.com" in href:
                        continue
                    snippet_el = li.select_one(".b_caption p") or li.select_one("p")
                    results.append(
                        {
                            "title": title_txt,
                            "url": href,
                            "snippet": (snippet_el.get_text(" ", strip=True) if snippet_el else "")[:360],
                            "source": "bing",
                        }
                    )
                    if len(results) >= count:
                        return results
        except Exception:
            pass

        # 2. DuckDuckGo HTML 兜底
        try:
            resp = await client.post("https://html.duckduckgo.com/html/", data={"q": query}, headers=headers)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")
                for div in soup.select(".result"):
                    a = div.select_one(".result__a")
                    if not a or not a.get("href", "").startswith(("http://", "https://")):
                        continue
                    sn = div.select_one(".result__snippet")
                    results.append(
                        {
                            "title": a.get_text(" ", strip=True)[:140],
                            "url": a["href"],
                            "snippet": (sn.get_text(" ", strip=True) if sn else "")[:360],
                            "source": "duckduckgo",
                        }
                    )
                    if len(results) >= count:
                        return results
        except Exception:
            pass
    return results


async def web_search(query: str, count: int = 5) -> list[dict[str, str]]:
    clean = query.strip()
    if not clean:
        return []
    count = max(1, min(10, int(count)))
    cfg = await get_search_config()
    if cfg["enabled"] and cfg["provider"] == "bocha" and cfg["api_key"]:
        try:
            return await _search_bocha(clean, cfg["api_key"], cfg["base_url"], count)
        except Exception:
            pass
    elif cfg["enabled"] and cfg["provider"] == "tavily" and cfg["api_key"]:
        try:
            return await _search_tavily(clean, cfg["api_key"], cfg["base_url"], count)
        except Exception:
            pass
    return await _search_free_fallback(clean, count)


def parse_feed_xml(xml_text: str, limit: int = 10) -> list[dict[str, str]]:
    """零依赖解析 RSS 2.0 与 Atom 订阅源。"""
    root = ET.fromstring(xml_text.strip())
    items: list[dict[str, str]] = []

    def _strip_html(raw: str) -> str:
        return re.sub(r"\s+", " ", BeautifulSoup(raw or "", "html.parser").get_text(" ", strip=True))

    # RSS 2.0
    for item in root.findall(".//item")[:limit]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = _strip_html(item.findtext("description") or "")
        pub = (item.findtext("pubDate") or "").strip()
        if title:
            items.append({"title": title[:160], "url": link, "snippet": desc[:360], "published": pub})

    if items:
        return items

    # Atom
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for entry in (root.findall("a:entry", ns) or root.findall("entry"))[:limit]:
        title = (entry.findtext("a:title", default="", namespaces=ns) or entry.findtext("title") or "").strip()
        link_el = entry.find("a:link", ns)
        if link_el is None:
            link_el = entry.find("link")
        link = (link_el.get("href", "") if link_el is not None else "").strip()
        summary = _strip_html(
            entry.findtext("a:summary", default="", namespaces=ns)
            or entry.findtext("a:content", default="", namespaces=ns)
            or entry.findtext("summary")
            or ""
        )
        pub = (entry.findtext("a:updated", default="", namespaces=ns) or entry.findtext("updated") or "").strip()
        if title:
            items.append({"title": title[:160], "url": link, "snippet": summary[:360], "published": pub})
    return items


async def fetch_rss_feed(url: str, limit: int = 8) -> list[dict[str, str]]:
    safe_url = _is_safe_public_url(url)
    async with httpx.AsyncClient(timeout=14.0, follow_redirects=True) as client:
        resp = await client.get(safe_url, headers={"User-Agent": "HejiaPersonalAssistant/2.0"})
        resp.raise_for_status()
    return parse_feed_xml(resp.text, limit=limit)
