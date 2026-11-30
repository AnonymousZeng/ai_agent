"""多模态附件解析引擎（网页上传 & 飞书附件统一入口）：PDF / Word / Excel / PPT / 文本 / 图片视觉识别。"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
import openpyxl
from pptx import Presentation
from pypdf import PdfReader

from app.domains import knowledge
from app.llm import LLMError, ModelRouter

MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15MB
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
TEXT_EXTS = {".txt", ".md", ".markdown", ".csv", ".json", ".log", ".yml", ".yaml"}
DOC_EXTS = {".pdf", ".docx", ".xlsx", ".pptx"}

MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}


def _extract_pdf(raw: bytes) -> str:
    reader = PdfReader(BytesIO(raw))
    parts: list[str] = []
    for idx, page in enumerate(reader.pages[:50], 1):
        txt = (page.extract_text() or "").strip()
        if txt:
            parts.append(f"--- 第 {idx} 页 ---\n{txt}")
    return "\n\n".join(parts)


def _extract_docx(raw: bytes) -> str:
    doc = DocxDocument(BytesIO(raw))
    parts: list[str] = []
    for p in doc.paragraphs:
        t = p.text.strip()
        if t:
            parts.append(t)
    for t_idx, table in enumerate(list(doc.tables)[:15], 1):
        rows_md: list[str] = []
        for row in list(table.rows)[:80]:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                rows_md.append(" | ".join(cells))
        if rows_md:
            parts.append(f"\n[表格 {t_idx}]\n" + "\n".join(rows_md))
    return "\n\n".join(parts)


def _extract_xlsx(raw: bytes) -> str:
    wb = openpyxl.load_workbook(BytesIO(raw), data_only=True, read_only=True)
    parts: list[str] = []
    try:
        for sheet_name in wb.sheetnames[:10]:
            ws = wb[sheet_name]
            lines: list[str] = []
            for r_idx, row in enumerate(ws.iter_rows(values_only=True), 1):
                if r_idx > 180:
                    lines.append("…（后续行已省略）")
                    break
                vals = ["" if v is None else str(v).strip() for v in row[:20]]
                if any(vals):
                    lines.append(" | ".join(vals))
            if lines:
                parts.append(f"### 工作表：{sheet_name}\n" + "\n".join(lines))
    finally:
        wb.close()
    return "\n\n".join(parts)


def _extract_pptx(raw: bytes) -> str:
    prs = Presentation(BytesIO(raw))
    parts: list[str] = []
    for idx, slide in enumerate(list(prs.slides)[:60], 1):
        lines: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t:
                    lines.append(t)
            if shape.has_table:
                for row in list(shape.table.rows)[:40]:
                    vals = [c.text.strip().replace("\n", " ") for c in row.cells]
                    if any(vals):
                        lines.append(" | ".join(vals))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            nt = slide.notes_slide.notes_text_frame.text.strip()
            if nt:
                lines.append(f"[备注] {nt}")
        if lines:
            parts.append(f"### 第 {idx} 页\n" + "\n".join(lines))
    return "\n\n".join(parts)


def _extract_plain_text(raw: bytes) -> str:
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


async def parse_and_ingest_attachment(
    uid: int,
    filename: str,
    raw_bytes: bytes,
    llm_router: ModelRouter,
    mime_type: str = "",
    user_hint: str = "",
    save_to_knowledge: bool = True,
) -> dict[str, Any]:
    """统一解析上传文件或图片，自动沉淀长内容到知识库并返回可供 Agent 消费的上下文。"""
    clean_name = Path(filename or "attachment").name[:120]
    if not raw_bytes:
        raise ValueError("上传的文件为空")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError("单个附件不能超过 15 MB")

    ext = Path(clean_name).suffix.lower()
    if not ext and mime_type.startswith("image/"):
        ext = "." + mime_type.split("/", 1)[1].split(";")[0].lower()
        if ext == ".jpeg":
            ext = ".jpg"

    kind = "document"
    extracted = ""
    needs_vision_setup = False

    if ext in IMAGE_EXTS or mime_type.startswith("image/"):
        kind = "image"
        if not await llm_router.has_vision_model():
            needs_vision_setup = True
            return {
                "ok": False,
                "kind": "image",
                "filename": clean_name,
                "size_bytes": len(raw_bytes),
                "extracted_text": "",
                "doc_id": None,
                "needs_vision_setup": True,
                "message": (
                    f"已收到图片《{clean_name}》，但尚未配置「视觉多模态（Vision）」模型档位。"
                    "在网页端「设置 → 视觉多模态（Vision）」填入支持识图的模型（如阿里云百炼 `qwen-vl-max`、Gemini 或 GPT-4o）后，"
                    "即可自动识别化验单、体检报告、通知截图并直接入库。"
                ),
            }
        vision_prompt = (
            "请完整、准确地识别并提取这张图片中的所有关键信息（包括标题、日期、数值指标、表格、异常标记与正文要点），"
            "以清晰的中文 Markdown 结构化输出；不要遗漏数字和单位。"
        )
        if user_hint:
            vision_prompt += f"\n用户补充问题：{user_hint[:300]}"
        try:
            extracted = await llm_router.analyze_image(
                raw_bytes,
                mime_type=mime_type or MIME_BY_EXT.get(ext, "image/jpeg"),
                prompt=vision_prompt,
                uid=uid,
            )
        except LLMError as exc:
            raise ValueError(f"图片识别失败：{exc}") from exc
    elif ext == ".pdf":
        extracted = _extract_pdf(raw_bytes)
        if not extracted.strip():
            raise ValueError("该 PDF 未检测到可选中文本（可能是纯扫描图片版 PDF，建议截图后配合视觉模型识别）")
    elif ext == ".docx":
        extracted = _extract_docx(raw_bytes)
    elif ext == ".xlsx":
        extracted = _extract_xlsx(raw_bytes)
    elif ext == ".pptx":
        extracted = _extract_pptx(raw_bytes)
    elif ext in TEXT_EXTS:
        extracted = _extract_plain_text(raw_bytes)
    else:
        raise ValueError(f"暂不支持该文件格式（{ext or '未知'}），目前支持 PDF、Word(.docx)、Excel(.xlsx)、PPT(.pptx)、TXT/MD/CSV 及常见图片")

    extracted = extracted.strip()
    if not extracted:
        raise ValueError(f"文件《{clean_name}》未提取到有效文本内容")

    doc_id = None
    summary = extracted[:240].replace("\n", " ")
    if save_to_knowledge and len(extracted) >= 40:
        tag_type = "图片识别" if kind == "image" else f"附件 {ext.lstrip('.').upper()}"
        doc = await knowledge.ingest_document(
            uid=uid,
            title=f"【{'识图' if kind == 'image' else '附件'}】{clean_name}",
            content=extracted[:80000],
            source_type="note",
            tags=f"上传资料 {tag_type}",
            llm_router=llm_router,
        )
        doc_id = doc["id"]
        summary = doc.get("summary") or summary

    return {
        "ok": True,
        "kind": kind,
        "filename": clean_name,
        "size_bytes": len(raw_bytes),
        "char_count": len(extracted),
        "extracted_text": extracted[:12000],
        "preview": extracted[:600],
        "doc_id": doc_id,
        "summary": summary,
        "needs_vision_setup": needs_vision_setup,
    }
