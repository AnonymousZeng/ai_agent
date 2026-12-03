"""混合检索引擎（SQLite FTS5 + 向量余弦相似度 + RRF 融合）与安全网页抓取。"""
from __future__ import annotations

import ipaddress
import math
import re
import socket
import struct
import unicodedata
from typing import Any
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

from app.db import get_db

CJK_RE = re.compile(r"[\u3400-\u9fff]+")
LATIN_RE = re.compile(r"[a-z0-9_+#.-]+")


def tokenize_for_fts(text: str) -> str:
    """将中英文混合文本切分为适配 SQLite unicode61 的检索词流（保留英文词 + 中文二元切片）。"""
    norm = unicodedata.normalize("NFKC", text or "").casefold()
    tokens: list[str] = []
    tokens.extend(LATIN_RE.findall(norm))
    for seg in CJK_RE.findall(norm):
        if len(seg) == 1:
            tokens.append(seg)
        else:
            for i in range(len(seg) - 1):
                tokens.append(seg[i : i + 2])
            if len(seg) <= 4:
                tokens.append(seg)
    return " ".join(tokens)


def build_fts_query(query: str) -> str:
    tokens = list(dict.fromkeys(tokenize_for_fts(query).split()))
    if not tokens:
        return ""
    safe = ['"' + t.replace('"', "") + '"' for t in tokens[:24] if t.strip('"')]
    return " OR ".join(safe)


def chunk_text(text: str, max_chars: int = 600, overlap: int = 100) -> list[str]:
    """按段落优先切分长文本，保持上下文语义连贯。"""
    cleaned = re.sub(r"\r\n?", "\n", (text or "").strip())
    if not cleaned:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", cleaned) if p.strip()]
    chunks: list[str] = []
    buf = ""

    def flush_long(block: str) -> None:
        step = max(120, max_chars - overlap)
        for i in range(0, len(block), step):
            piece = block[i : i + max_chars].strip()
            if piece:
                chunks.append(piece)

    for para in paragraphs:
        if len(para) > max_chars:
            if buf:
                chunks.append(buf.strip())
                buf = ""
            flush_long(para)
            continue
        if buf and len(buf) + len(para) + 2 > max_chars:
            chunks.append(buf.strip())
            tail = buf[-overlap:].strip() if overlap > 0 else ""
            buf = (tail + "\n\n" + para).strip() if tail else para
        else:
            buf = (buf + "\n\n" + para).strip() if buf else para
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


def pack_vector(vec: list[float] | None) -> bytes | None:
    if not vec:
        return None
    norm = math.sqrt(math.fsum(x * x for x in vec))
    if norm <= 0:
        return None
    normalized = [x / norm for x in vec]
    return struct.pack(f"<{len(normalized)}f", *normalized)


def unpack_vector(blob: bytes | None) -> tuple[float, ...] | None:
    if not blob or len(blob) % 4 != 0:
        return None
    count = len(blob) // 4
    return struct.unpack(f"<{count}f", blob)


def dot_similarity(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    if len(a) != len(b):
        return 0.0
    return math.fsum(x * y for x, y in zip(a, b))


async def hybrid_search(
    uid: int,
    query: str,
    query_embedding: list[float] | None = None,
    limit: int = 6,
    source_type: str | None = None,
) -> list[dict[str, Any]]:
    """执行 FTS5 全文 + 向量余弦相似度混合检索，并通过 RRF 融合排序。"""
    fts_expr = build_fts_query(query)
    rrf_k = 60.0
    scores: dict[int, float] = {}
    meta: dict[int, dict[str, Any]] = {}

    async with get_db() as db:
        if fts_expr:
            sql = """
                SELECT c.id, c.doc_id, c.chunk_index, c.content,
                       d.title, d.source_type, d.source_url, d.tags, d.summary,
                       bm25(doc_chunks_fts) AS rank_score
                FROM doc_chunks_fts
                JOIN doc_chunks c ON c.id = doc_chunks_fts.rowid
                JOIN documents d ON d.id = c.doc_id
                WHERE c.uid = ? AND doc_chunks_fts MATCH ?
            """
            params: list[Any] = [uid, fts_expr]
            if source_type:
                sql += " AND d.source_type = ?"
                params.append(source_type)
            sql += " ORDER BY rank_score LIMIT 24"
            cur = await db.execute(sql, params)
            rows = await cur.fetchall()
            for rank, row in enumerate(rows, start=1):
                cid = row["id"]
                scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
                meta[cid] = {
                    "chunk_id": cid,
                    "doc_id": row["doc_id"],
                    "chunk_index": row["chunk_index"],
                    "content": row["content"],
                    "title": row["title"],
                    "source_type": row["source_type"],
                    "source_url": row["source_url"],
                    "tags": row["tags"],
                    "summary": row["summary"],
                    "match_modes": ["fts"],
                }

        q_blob = pack_vector(query_embedding)
        q_vec = unpack_vector(q_blob) if q_blob else None
        if q_vec:
            sql = """
                SELECT c.id, c.doc_id, c.chunk_index, c.content, c.embedding,
                       d.title, d.source_type, d.source_url, d.tags, d.summary
                FROM doc_chunks c
                JOIN documents d ON d.id = c.doc_id
                WHERE c.uid = ? AND c.embedding IS NOT NULL
            """
            params = [uid]
            if source_type:
                sql += " AND d.source_type = ?"
                params.append(source_type)
            cur = await db.execute(sql, params)
            vec_hits: list[tuple[float, Any]] = []
            async for row in cur:
                vec = unpack_vector(row["embedding"])
                if not vec or len(vec) != len(q_vec):
                    continue
                sim = dot_similarity(q_vec, vec)
                if sim > 0.22:
                    vec_hits.append((sim, row))
            vec_hits.sort(key=lambda x: -x[0])
            for rank, (sim, row) in enumerate(vec_hits[:24], start=1):
                cid = row["id"]
                scores[cid] = scores.get(cid, 0.0) + 1.2 / (rrf_k + rank)
                if cid in meta:
                    meta[cid]["match_modes"].append("vector")
                    meta[cid]["vector_score"] = round(sim, 4)
                else:
                    meta[cid] = {
                        "chunk_id": cid,
                        "doc_id": row["doc_id"],
                        "chunk_index": row["chunk_index"],
                        "content": row["content"],
                        "title": row["title"],
                        "source_type": row["source_type"],
                        "source_url": row["source_url"],
                        "tags": row["tags"],
                        "summary": row["summary"],
                        "match_modes": ["vector"],
                        "vector_score": round(sim, 4),
                    }

    ranked_ids = sorted(scores, key=lambda cid: -scores[cid])
    results: list[dict[str, Any]] = []
    seen_docs: dict[int, int] = {}
    for cid in ranked_ids:
        item = meta[cid]
        # 同一篇文档最多召回 2 个片段，避免长文霸屏
        if seen_docs.get(item["doc_id"], 0) >= 2:
            continue
        seen_docs[item["doc_id"]] = seen_docs.get(item["doc_id"], 0) + 1
        item["score"] = round(scores[cid], 5)
        results.append(item)
        if len(results) >= limit:
            break
    return results


def _is_safe_public_url(url: str) -> str:
    parsed = urlsplit(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("仅支持有效的 HTTP/HTTPS 网页地址")
    if parsed.username or parsed.password:
        raise ValueError("不支持包含凭据的 URL")
    host = parsed.hostname.lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise ValueError("不允许抓取本机或内网地址")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError(f"无法解析域名：{host}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError("不允许抓取私有或保留 IP 地址")
    return url.strip()


_JS_SHELL_MARKERS = (
    "__next_data__",
    "__initial_state__",
    "enable javascript",
    "please turn javascript on",
    "请开启javascript",
    "请启用javascript",
    'id="app"',
    'id="root"',
    "window.__nuxt__",
)


def _extract_embedded_json_text(html: str) -> str:
    """从 SPA 常见内嵌状态（如 __NEXT_DATA__）中兜底提取较长中文/英文正文段落。"""
    m = re.search(r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', html, re.S | re.I)
    if not m:
        return ""
    raw = m.group(1)[:300000]
    pieces = re.findall(r'"(?:content|body|text|summary|description|articleBody)"\s*:\s*"([^"]{40,4000})"', raw)
    if not pieces:
        return ""
    cleaned: list[str] = []
    for p in pieces[:25]:
        s = p.replace("\\n", "\n").replace('\\"', '"').strip()
        if s and s not in cleaned:
            cleaned.append(s)
    return "\n\n".join(cleaned)


def _is_js_rendered_shell(html: str, extracted_body: str) -> bool:
    if len(extracted_body) >= 360:
        return False
    low = html[:30000].lower()
    return any(mk in low for mk in _JS_SHELL_MARKERS) or len(extracted_body) < 120


async def _fetch_dynamic_rendered(url: str, timeout: float = 20.0) -> tuple[str, str] | None:
    """动态 JS 网页渲染兜底：优先调用本机可选 Playwright，无浏览器时走轻量 JS 渲染读取器（SSRF 已前置校验）。"""
    # 1. 可选本地无头 Playwright（若环境安装了 playwright）
    try:
        from playwright.async_api import async_playwright  # type: ignore

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
            try:
                page = await browser.new_page()
                await page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "media", "font") else r.continue_())
                await page.goto(url, wait_until="networkidle", timeout=int(timeout * 1000))
                rendered_html = await page.content()
                title, body = extract_html_article(rendered_html, url)
                if len(body) >= 120:
                    return title, body
            finally:
                await browser.close()
    except Exception:
        pass

    # 2. 零内存开销动态渲染读取兜底（r.jina.ai 支持完整 JS 渲染并返回干净 Markdown）
    try:
        reader_url = f"https://r.jina.ai/{url}"
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            resp = await client.get(
                reader_url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; HejiaPersonalAssistant/1.0)", "X-Return-Format": "markdown"},
            )
            if resp.status_code == 200:
                md = resp.text[:40000].strip()
                title = url[:80]
                m_title = re.search(r"^Title:\s*(.+)$", md, re.M)
                if m_title:
                    title = m_title.group(1).strip()[:120]
                idx = md.find("Markdown Content:")
                body = md[idx + len("Markdown Content:") :].strip() if idx != -1 else md
                if len(body) >= 120:
                    return title, body[:30000]
    except Exception:
        pass
    return None


def extract_html_article(html: str, fallback_url: str = "") -> tuple[str, str]:
    """从 HTML 提取干净标题与正文（兼容公众号 #js_content 与 Next.js 内嵌状态）。"""
    embedded_json = _extract_embedded_json_text(html)
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "nav", "footer", "aside", "form"]):
        tag.decompose()

    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    wx_title = soup.find(id="activity-name")
    if wx_title and wx_title.get_text(strip=True):
        title = wx_title.get_text(" ", strip=True)
    else:
        h1 = soup.find("h1")
        if h1 and h1.get_text(strip=True) and (not title or len(h1.get_text(strip=True)) <= 80):
            title = h1.get_text(" ", strip=True)
    if not title:
        title = fallback_url[:80] or "未命名网页资料"

    container = soup.find(id="js_content") or soup.find("article") or soup.find("main") or soup.body or soup
    lines: list[str] = []
    for elem in container.find_all(["h1", "h2", "h3", "h4", "p", "li", "blockquote", "pre"]):
        text = elem.get_text(" ", strip=True)
        if not text:
            continue
        if elem.name in ("h1", "h2", "h3", "h4"):
            lines.append(f"## {text}")
        elif elem.name == "li":
            lines.append(f"- {text}")
        else:
            lines.append(text)

    body = "\n\n".join(dict.fromkeys(lines))
    if len(body) < 80:
        body = re.sub(r"\s{3,}", "\n\n", container.get_text("\n", strip=True))
    if len(embedded_json) > len(body) + 120:
        body = embedded_json
    return title[:120], body[:30000].strip()


async def fetch_url_content(url: str, timeout: float = 15.0) -> tuple[str, str]:
    """安全抓取公开网页并提取标题与正文（静态直抓失败或遇到 JS 渲染壳页时自动切动态渲染抓取）。"""
    safe_url = _is_safe_public_url(url)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,text/plain,text/markdown;q=0.9",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            current = safe_url
            for _ in range(4):
                resp = await client.get(current, headers=headers)
                if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                    next_url = str(resp.url.join(resp.headers["location"]))
                    current = _is_safe_public_url(next_url)
                    continue
                if resp.status_code in (403, 429, 503):
                    dyn = await _fetch_dynamic_rendered(current, timeout=20.0)
                    if dyn:
                        return dyn
                resp.raise_for_status()
                ctype = resp.headers.get("content-type", "").lower()
                raw = resp.content[:1_500_000].decode(resp.encoding or "utf-8", errors="replace")
                if "html" in ctype or "<html" in raw[:500].lower():
                    title, body = extract_html_article(raw, current)
                    if _is_js_rendered_shell(raw, body):
                        dyn = await _fetch_dynamic_rendered(current, timeout=20.0)
                        if dyn and len(dyn[1]) > len(body):
                            return dyn
                    return title, body
                first_line = next((ln.strip("# ").strip() for ln in raw.splitlines() if ln.strip()), current[:80])
                return first_line[:120], raw[:30000].strip()
    except ValueError:
        raise
    except Exception:
        dyn = await _fetch_dynamic_rendered(safe_url, timeout=20.0)
        if dyn:
            return dyn
        raise
    raise ValueError("网页重定向次数过多")
