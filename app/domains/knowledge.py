"""知识沉淀领域：多源入库（笔记 / Markdown / 网页 URL）、自动摘要标签、混合语义检索与管理。"""
from __future__ import annotations

import time
from typing import Any

from app.db import get_db
from app.rag import chunk_text, fetch_url_content, hybrid_search, pack_vector, tokenize_for_fts


async def _auto_enrich(title: str, content: str, tags: str, llm_router: Any | None) -> tuple[str, str]:
    """若配置了 fast 模型，自动提炼简洁摘要与关键词标签。"""
    if llm_router is None or not await llm_router.has_chat_model():
        fallback_summary = content.strip().replace("\n", " ")[:180]
        return fallback_summary, tags
    prompt = [
        {
            "role": "system",
            "content": (
                "为个人知识库资料生成中文摘要和标签。只返回 JSON 对象："
                "{\"summary\": \"120字以内核心观点摘要\", \"tags\": \"3到6个空格分隔的中文或英文关键词\"}。"
            ),
        },
        {
            "role": "user",
            "content": f"标题：{title}\n已有标签：{tags or '无'}\n正文节选：\n{content[:3500]}",
        },
    ]
    try:
        data = await llm_router.complete_json(prompt, tier="fast", timeout=20.0)
        summary = str(data.get("summary") or "").strip()[:320]
        ai_tags = str(data.get("tags") or "").strip()[:160]
        merged_tags = tags.strip() or ai_tags
        if not summary:
            summary = content.strip().replace("\n", " ")[:180]
        return summary, merged_tags
    except Exception:
        return content.strip().replace("\n", " ")[:180], tags


async def _index_chunks(
    db: Any,
    doc_id: int,
    uid: int,
    title: str,
    tags: str,
    content: str,
    llm_router: Any | None,
) -> int:
    chunks = chunk_text(content)
    if not chunks:
        chunks = [title]
    vectors: list[list[float]] | None = None
    embed_model = ""
    if llm_router is not None:
        vectors, embed_model = await llm_router.embed([f"{title}\n{c}" for c in chunks])

    await db.execute("DELETE FROM doc_chunks WHERE doc_id = ? AND uid = ?", (doc_id, uid))
    for idx, chunk in enumerate(chunks):
        prefix = f"{title} {tags} " if idx == 0 else f"{title} "
        tokenized = tokenize_for_fts(prefix + chunk)
        vec_blob = pack_vector(vectors[idx]) if vectors and idx < len(vectors) else None
        await db.execute(
            """
            INSERT INTO doc_chunks(doc_id, uid, chunk_index, content, tokenized, embedding, embedding_model)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (doc_id, uid, idx, chunk, tokenized, vec_blob, embed_model if vec_blob else ""),
        )
    return len(chunks)


async def ingest_document(
    uid: int,
    title: str,
    content: str,
    source_type: str = "note",
    source_url: str = "",
    tags: str = "",
    summary: str = "",
    llm_router: Any | None = None,
) -> dict[str, Any]:
    clean_title = title.strip()[:120]
    clean_content = content.strip()[:40000]
    if not clean_title or not clean_content:
        raise ValueError("标题和正文均不能为空")
    if source_type not in ("note", "url", "markdown", "digest"):
        source_type = "note"

    clean_tags = tags.strip()[:160]
    if not summary.strip():
        summary, clean_tags = await _auto_enrich(clean_title, clean_content, clean_tags, llm_router)
    else:
        summary = summary.strip()[:400]

    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO documents(uid, title, source_type, source_url, raw_content, summary, tags, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (uid, clean_title, source_type, source_url.strip()[:512], clean_content, summary, clean_tags, now, now),
        )
        doc_id = cur.lastrowid
        chunk_count = await _index_chunks(db, doc_id, uid, clean_title, clean_tags, clean_content, llm_router)
        await db.commit()
        cur2 = await db.execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
        doc = dict(await cur2.fetchone())
    doc["chunk_count"] = chunk_count
    return doc


async def ingest_url(
    uid: int,
    url: str,
    tags: str = "",
    title_override: str = "",
    llm_router: Any | None = None,
) -> dict[str, Any]:
    fetched_title, body = await fetch_url_content(url)
    return await ingest_document(
        uid=uid,
        title=title_override.strip() or fetched_title,
        content=body,
        source_type="url",
        source_url=url.strip(),
        tags=tags,
        llm_router=llm_router,
    )


async def list_documents(uid: int, limit: int = 50, source_type: str | None = None) -> list[dict[str, Any]]:
    async with get_db() as db:
        if source_type:
            cur = await db.execute(
                """
                SELECT id, title, source_type, source_url, summary, tags, created_at, updated_at,
                       LENGTH(raw_content) AS content_length
                FROM documents WHERE uid = ? AND source_type = ?
                ORDER BY updated_at DESC, id DESC LIMIT ?
                """,
                (uid, source_type, limit),
            )
        else:
            cur = await db.execute(
                """
                SELECT id, title, source_type, source_url, summary, tags, created_at, updated_at,
                       LENGTH(raw_content) AS content_length
                FROM documents WHERE uid = ?
                ORDER BY updated_at DESC, id DESC LIMIT ?
                """,
                (uid, limit),
            )
        return [dict(r) for r in await cur.fetchall()]


async def get_document(uid: int, doc_id: int) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM documents WHERE id = ? AND uid = ?", (doc_id, uid))
        row = await cur.fetchone()
    return dict(row) if row else None


async def update_document(
    uid: int,
    doc_id: int,
    title: str | None = None,
    content: str | None = None,
    tags: str | None = None,
    summary: str | None = None,
    llm_router: Any | None = None,
) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM documents WHERE id = ? AND uid = ?", (doc_id, uid))
        existing = await cur.fetchone()
        if not existing:
            return None
        new_title = title.strip()[:120] if title is not None else existing["title"]
        new_content = content.strip()[:40000] if content is not None else existing["raw_content"]
        new_tags = tags.strip()[:160] if tags is not None else existing["tags"]
        new_summary = summary.strip()[:400] if summary is not None else existing["summary"]
        if not new_title or not new_content:
            raise ValueError("标题和正文均不能为空")
        now = int(time.time())
        await db.execute(
            """
            UPDATE documents SET title = ?, raw_content = ?, tags = ?, summary = ?, updated_at = ?
            WHERE id = ? AND uid = ?
            """,
            (new_title, new_content, new_tags, new_summary, now, doc_id, uid),
        )
        await _index_chunks(db, doc_id, uid, new_title, new_tags, new_content, llm_router)
        await db.commit()
        cur2 = await db.execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
        return dict(await cur2.fetchone())


async def delete_document(uid: int, doc_id: int) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM documents WHERE id = ? AND uid = ?", (doc_id, uid))
        existing = await cur.fetchone()
        if not existing:
            return None
        await db.execute("DELETE FROM documents WHERE id = ? AND uid = ?", (doc_id, uid))
        await db.commit()
        return dict(existing)


async def search_knowledge(
    uid: int,
    query: str,
    limit: int = 6,
    source_type: str | None = None,
    llm_router: Any | None = None,
) -> list[dict[str, Any]]:
    q_vec = None
    if llm_router is not None and query.strip():
        vecs, _ = await llm_router.embed([query.strip()])
        if vecs:
            q_vec = vecs[0]
    hits = await hybrid_search(uid=uid, query=query, query_embedding=q_vec, limit=limit, source_type=source_type)
    for idx, hit in enumerate(hits, start=1):
        hit["ref"] = idx
    return hits
