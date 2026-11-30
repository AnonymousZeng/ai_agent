"""A 股 / 港股 / 美股实时行情、最新研报资讯与上市公司官方公告（免 Key 直连腾讯财经与东方财富公开接口）。"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any
from urllib.parse import quote

import httpx

# 常见曾用名/口语简称映射，避免老名字查不到
STOCK_ALIASES: dict[str, str] = {
    "古汉医药": "000590",  # 启迪药业（原古汉集团/古汉医药）
    "君正股份": "601216",  # 君正集团（601216）
}

CODE_RE = re.compile(r"^(?:(sh|sz|hk|us|bj))?(\d{5,6}|[A-Za-z]{1,6})$", re.I)


def _normalize_code_guess(raw: str) -> str | None:
    s = raw.strip()
    if s in STOCK_ALIASES:
        s = STOCK_ALIASES[s]
    m = CODE_RE.match(s)
    if not m:
        return None
    prefix, code = m.group(1), m.group(2)
    if prefix:
        return prefix.lower() + (code.upper() if prefix.lower() == "us" else code)
    if code.isdigit():
        if len(code) == 6:
            if code.startswith(("6", "9")):
                return "sh" + code
            if code.startswith(("4", "8")):
                return "bj" + code
            return "sz" + code
        if len(code) == 5:
            return "hk" + code
    return None


async def resolve_stock(query: str) -> dict[str, str] | None:
    """将股票名称或代码解析为标准腾讯财经代码（如 sz002050 / sh601216 / hk00700）。"""
    clean = (query or "").strip()
    if not clean:
        return None
    if clean in STOCK_ALIASES:
        clean = STOCK_ALIASES[clean]

    guessed = _normalize_code_guess(clean)
    if guessed:
        raw_code = guessed[2:]
        return {"symbol": guessed, "code": raw_code, "market": guessed[:2], "name": clean}

    url = f"https://smartbox.gtimg.cn/s3/?v=2&q={quote(clean)}&t=all"
    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        text = resp.text

    m = re.search(r'v_hint="([^"]*)"', text)
    if not m or not m.group(1) or m.group(1) == "N":
        return None

    candidates = []
    for entry in m.group(1).split("^"):
        parts = entry.split("~")
        if len(parts) < 5:
            continue
        market, code, raw_name, _py, kind = parts[0].lower(), parts[1], parts[2], parts[3], parts[4]
        if market not in ("sh", "sz", "bj", "hk", "us"):
            continue
        try:
            name = raw_name.encode("utf-8").decode("unicode_escape")
        except Exception:
            name = raw_name
        # A 股优先排在前面
        priority = 0 if (market in ("sh", "sz", "bj") and "GP" in kind) else 1 if market == "hk" else 2
        candidates.append((priority, {"symbol": f"{market}{code}", "code": code, "market": market, "name": name}))

    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    return candidates[0][1]


def parse_tencent_quote_line(line: str) -> dict[str, Any] | None:
    """解析腾讯财经单行行情串 v_sz002050="..."。"""
    m = re.search(r'v_([a-z0-9A-Z]+)="([^"]*)"', line)
    if not m or not m.group(2):
        return None
    symbol = m.group(1)
    f = m.group(2).split("~")
    if len(f) < 46:
        return None

    def _flt(idx: int) -> float | None:
        try:
            return round(float(f[idx]), 2) if f[idx] else None
        except (ValueError, IndexError):
            return None

    # 成交额在 f[37]（万元），换算为亿元
    turnover_wan = _flt(37)
    turnover_yi = round(turnover_wan / 10000, 2) if turnover_wan is not None else None
    ts_raw = f[30] if len(f) > 30 else ""
    updated = (
        f"{ts_raw[:4]}-{ts_raw[4:6]}-{ts_raw[6:8]} {ts_raw[8:10]}:{ts_raw[10:12]}:{ts_raw[12:14]}"
        if len(ts_raw) >= 14
        else ts_raw
    )
    return {
        "symbol": symbol,
        "code": f[2],
        "name": f[1],
        "price": _flt(3),
        "prev_close": _flt(4),
        "open": _flt(5),
        "change": _flt(31),
        "change_pct": _flt(32),
        "high": _flt(33),
        "low": _flt(34),
        "turnover_yi": turnover_yi,
        "turnover_rate_pct": _flt(38),
        "pe_ttm": _flt(39),
        "float_mkt_cap_yi": _flt(44),
        "total_mkt_cap_yi": _flt(45),
        "pb": _flt(46) if len(f) > 46 else None,
        "updated_at": updated,
    }


async def get_stock_quotes(queries: list[str]) -> dict[str, Any]:
    """批量查询多只股票的实时行情。"""
    clean_queries = [str(q).strip() for q in queries if str(q).strip()][:12]
    if not clean_queries:
        return {"quotes": [], "unresolved": []}

    resolved_list = await asyncio.gather(*(resolve_stock(q) for q in clean_queries), return_exceptions=True)
    symbol_map: dict[str, str] = {}
    unresolved: list[str] = []
    for q, res in zip(clean_queries, resolved_list):
        if isinstance(res, dict) and res.get("symbol"):
            symbol_map[res["symbol"]] = q
        else:
            unresolved.append(q)

    if not symbol_map:
        return {"quotes": [], "unresolved": unresolved}

    url = "https://qt.gtimg.cn/q=" + ",".join(symbol_map.keys())
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        text = resp.content.decode("gbk", errors="replace")

    quotes = []
    for line in text.splitlines():
        parsed = parse_tencent_quote_line(line)
        if parsed:
            parsed["query"] = symbol_map.get(parsed["symbol"], parsed["name"])
            quotes.append(parsed)
    return {"quotes": quotes, "unresolved": unresolved}


async def get_stock_news_and_announcements(query: str, news_limit: int = 4, ann_limit: int = 4) -> dict[str, Any]:
    """查询单只股票的实时行情 + 最新券商研报/财经资讯 + 最新上市公司官方公告。"""
    resolved = await resolve_stock(query)
    if not resolved:
        return {"error": f"未能识别股票「{query}」，请提供更准确的股票名称或 6 位股票代码"}

    symbol = resolved["symbol"]
    code = resolved["code"]
    market = resolved["market"]

    async def _fetch_quote():
        res = await get_stock_quotes([symbol])
        return res["quotes"][0] if res["quotes"] else None

    async def _fetch_qq_news():
        url = f"https://proxy.finance.qq.com/ifzqgtimg/appstock/news/info/search?symbol={symbol}&type=1&n={news_limit}&page=1"
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            data = resp.json()
        rows = (data.get("data") or {}).get("data") or []
        return [
            {
                "title": str(r.get("title") or "")[:140],
                "time": str(r.get("time") or ""),
                "source": str(r.get("src") or "腾讯财经"),
                "url": str(r.get("url") or ""),
            }
            for r in rows[:news_limit]
            if r.get("title")
        ]

    async def _fetch_eastmoney_ann():
        if market not in ("sh", "sz", "bj"):
            return []
        url = (
            "https://np-anotice-stock.eastmoney.com/api/security/ann"
            f"?sr=-1&page_size={ann_limit}&page_index=1&ann_type=A&stock_list={code}"
        )
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            data = resp.json()
        rows = (data.get("data") or {}).get("list") or []
        out = []
        for r in rows[:ann_limit]:
            art_code = r.get("art_code", "")
            cols = r.get("columns") or []
            col_name = cols[0].get("column_name", "公告") if cols else "公告"
            out.append(
                {
                    "title": str(r.get("title") or "")[:160],
                    "type": col_name,
                    "time": str(r.get("display_time") or r.get("notice_date") or "")[:19],
                    "url": f"https://data.eastmoney.com/notices/detail/{code}/{art_code}.html" if art_code else "",
                }
            )
        return out

    quote_res, news_res, ann_res = await asyncio.gather(
        _fetch_quote(), _fetch_qq_news(), _fetch_eastmoney_ann(), return_exceptions=True
    )
    return {
        "resolved": resolved,
        "quote": quote_res if isinstance(quote_res, dict) else None,
        "news": news_res if isinstance(news_res, list) else [],
        "announcements": ann_res if isinstance(ann_res, list) else [],
    }
