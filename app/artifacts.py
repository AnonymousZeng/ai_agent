"""线上办公文档交付引擎：支持生成精美 PPT (.pptx)、Word 汇报文档 (.docx) 与多表 Excel (.xlsx)。"""
from __future__ import annotations

import datetime as dt
import html as html_lib
import re
import secrets
import time
from pathlib import Path
from typing import Any

from app import charts
from app.config import get_data_dir
from app.db import get_db

PPT_THEMES: dict[str, dict[str, tuple[int, int, int]]] = {
    "business": {
        "primary": (22, 50, 79),      # 商务深蓝
        "accent": (200, 155, 60),     # 暖金点缀
        "bg": (248, 250, 252),        # 浅灰白底
        "card": (255, 255, 255),
        "ink": (30, 41, 59),
        "muted": (100, 116, 139),
        "table_alt": (241, 245, 249),
    },
    "forest": {
        "primary": (35, 87, 69),      # 合家墨绿
        "accent": (150, 188, 108),    # 柔芽绿
        "bg": (246, 244, 239),        # 纸白底
        "card": (255, 253, 248),
        "ink": (31, 58, 50),
        "muted": (95, 111, 103),
        "table_alt": (238, 242, 234),
    },
    "minimal": {
        "primary": (34, 37, 42),      # 极简炭灰
        "accent": (59, 130, 246),     # 科技蓝
        "bg": (255, 255, 255),
        "card": (248, 250, 252),
        "ink": (24, 24, 27),
        "muted": (113, 113, 122),
        "table_alt": (244, 244, 245),
    },
}

SAFE_NAME_RE = re.compile(r'[\\/:*?"<>|\r\n]+')


def artifacts_dir() -> Path:
    d = get_data_dir() / "artifacts"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


def _safe_filename(title: str, ext: str) -> str:
    clean = SAFE_NAME_RE.sub("_", (title or "文档").strip())[:60].strip("._ ") or "文档"
    return f"{clean}.{ext}"


def _display_width(text: str) -> float:
    w = 0.0
    for ch in str(text or ""):
        w += 2.1 if ord(ch) > 127 else 1.05
    return w


async def _register_file(
    uid: int,
    file_type: str,
    title: str,
    filename: str,
    path: Path,
    summary: str,
    session_id: int | None = None,
) -> dict[str, Any]:
    file_id = path.stem
    size = path.stat().st_size if path.exists() else 0
    now = int(time.time())
    async with get_db() as db:
        await db.execute(
            """
            INSERT INTO generated_files(id, uid, file_type, title, filename, file_path, size_bytes, summary, session_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (file_id, uid, file_type, title[:120], filename[:140], str(path), size, summary[:400], session_id, now),
        )
        await db.commit()
    out = {
        "id": file_id,
        "file_type": file_type,
        "title": title[:120],
        "filename": filename[:140],
        "size_bytes": size,
        "summary": summary[:400],
        "download_url": f"/api/files/{file_id}/download",
        "created_at": now,
    }
    if file_type == "html":
        out["preview_url"] = f"/api/files/{file_id}/preview"
    return out


async def list_files(uid: int, limit: int = 30) -> list[dict[str, Any]]:
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT id, file_type, title, filename, size_bytes, summary, session_id, created_at
            FROM generated_files WHERE uid = ?
            ORDER BY created_at DESC LIMIT ?
            """,
            (uid, limit),
        )
        rows = []
        for r in await cur.fetchall():
            d = dict(r)
            d["download_url"] = f"/api/files/{d['id']}/download"
            if d["file_type"] == "html":
                d["preview_url"] = f"/api/files/{d['id']}/preview"
            rows.append(d)
    return rows


async def get_file_record(uid: int, file_id: str) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM generated_files WHERE id = ? AND uid = ?", (file_id, uid))
        row = await cur.fetchone()
    return dict(row) if row else None


async def delete_file(uid: int, file_id: str) -> bool:
    rec = await get_file_record(uid, file_id)
    if not rec:
        return False
    p = Path(rec["file_path"])
    if p.exists():
        try:
            p.unlink()
        except OSError:
            pass
    async with get_db() as db:
        await db.execute("DELETE FROM generated_files WHERE id = ? AND uid = ?", (file_id, uid))
        await db.commit()
    return True


# ---------------------------------------------------------------------------
# 1. 生成精美 16:9 演示文稿 (.pptx)
# ---------------------------------------------------------------------------
async def create_ppt(
    uid: int,
    title: str,
    slides: list[dict[str, Any]],
    subtitle: str = "",
    theme: str = "business",
    author: str = "",
    session_id: int | None = None,
) -> dict[str, Any]:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    clean_title = (title or "").strip()[:100]
    if not clean_title or not slides:
        raise ValueError("PPT 标题与页面内容均不能为空")

    pal = PPT_THEMES.get(theme, PPT_THEMES["business"])
    c_primary = RGBColor(*pal["primary"])
    c_accent = RGBColor(*pal["accent"])
    c_bg = RGBColor(*pal["bg"])
    c_card = RGBColor(*pal["card"])
    c_ink = RGBColor(*pal["ink"])
    c_muted = RGBColor(*pal["muted"])
    c_alt = RGBColor(*pal["table_alt"])
    c_white = RGBColor(255, 255, 255)
    font_name = "Microsoft YaHei"

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    def _set_bg(slide, color):
        bg = slide.background
        fill = bg.fill
        fill.solid()
        fill.fore_color.rgb = color

    def _style_run(run, size, color, bold=False):
        run.font.name = font_name
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = color

    # --- 封面页 ---
    cover = prs.slides.add_slide(blank)
    _set_bg(cover, c_primary)
    # 左侧装饰金/绿竖条
    bar = cover.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.85), Inches(1.8), Inches(0.14), Inches(3.2))
    bar.fill.solid()
    bar.fill.fore_color.rgb = c_accent
    bar.line.fill.background()

    tb = cover.shapes.add_textbox(Inches(1.25), Inches(1.85), Inches(10.8), Inches(2.2))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    _style_run(p.add_run(), 40, c_white, bold=True)
    p.runs[0].text = clean_title
    if subtitle:
        p2 = tf.add_paragraph()
        p2.space_before = Pt(16)
        r2 = p2.add_run()
        r2.text = subtitle.strip()[:160]
        _style_run(r2, 20, RGBColor(220, 228, 236))

    meta_tb = cover.shapes.add_textbox(Inches(1.25), Inches(5.8), Inches(10.5), Inches(0.6))
    mp = meta_tb.text_frame.paragraphs[0]
    mr = mp.add_run()
    today_str = dt.date.today().strftime("%Y年%m月%d日")
    mr.text = f"{author.strip() + '  ·  ' if author.strip() else ''}{today_str}  ·  由合家 AI 辅助生成"
    _style_run(mr, 14, RGBColor(190, 205, 220))

    # --- 内容页 ---
    total_pages = len(slides[:25]) + 1
    for idx, s in enumerate(slides[:25], start=2):
        slide = prs.slides.add_slide(blank)
        _set_bg(slide, c_bg)

        # 顶部标题区 + 细色条
        top_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.12))
        top_bar.fill.solid()
        top_bar.fill.fore_color.rgb = c_primary
        top_bar.line.fill.background()

        s_title = str(s.get("title") or f"第 {idx - 1} 部分").strip()[:80]
        htb = slide.shapes.add_textbox(Inches(0.75), Inches(0.4), Inches(11.8), Inches(0.85))
        hp = htb.text_frame.paragraphs[0]
        hr = hp.add_run()
        hr.text = s_title
        _style_run(hr, 26, c_primary, bold=True)

        divider = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.75), Inches(1.22), Inches(1.2), Inches(0.05))
        divider.fill.solid()
        divider.fill.fore_color.rgb = c_accent
        divider.line.fill.background()

        content_top = 1.48

        # 可选顶部 KPI 指标卡（metrics: [{"label": "...", "value": "..."}]）
        metrics = s.get("metrics") if isinstance(s.get("metrics"), list) else []
        if metrics:
            m_items = [m for m in metrics[:4] if isinstance(m, dict)]
            if m_items:
                gap = 0.25
                card_w = (11.83 - gap * (len(m_items) - 1)) / len(m_items)
                for mi, m in enumerate(m_items):
                    left = 0.75 + mi * (card_w + gap)
                    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(content_top), Inches(card_w), Inches(1.25))
                    box.fill.solid()
                    box.fill.fore_color.rgb = c_card
                    box.line.color.rgb = RGBColor(215, 222, 228)
                    mtf = box.text_frame
                    mtf.word_wrap = True
                    mtf.margin_left = Inches(0.18)
                    mtf.margin_top = Inches(0.14)
                    p_lbl = mtf.paragraphs[0]
                    rl = p_lbl.add_run()
                    rl.text = str(m.get("label") or "")[:30]
                    _style_run(rl, 12, c_muted)
                    p_val = mtf.add_paragraph()
                    p_val.space_before = Pt(4)
                    rv = p_val.add_run()
                    rv.text = str(m.get("value") or "")[:24]
                    _style_run(rv, 24, c_primary, bold=True)
                content_top += 1.52

        layout = str(s.get("layout") or "bullets").lower()
        tbl = s.get("table") if isinstance(s.get("table"), dict) else None
        chart_spec = s.get("chart") if isinstance(s.get("chart"), dict) else None
        temp_chart_path: Path | None = None

        if chart_spec:
            try:
                bullets_c = s.get("bullets") or []
                if isinstance(bullets_c, str):
                    bullets_c = [ln.strip() for ln in bullets_c.splitlines() if ln.strip()]
                avail_h = max(2.6, 6.72 - content_top)
                if bullets_c:
                    temp_chart_path = charts.render_chart_file(chart_spec, width=6.2, height=4.1, dpi=180)
                    # 左文右图双栏
                    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.75), Inches(content_top), Inches(5.35), Inches(avail_h))
                    card.fill.solid()
                    card.fill.fore_color.rgb = c_card
                    card.line.color.rgb = RGBColor(218, 224, 228)
                    btf = card.text_frame
                    btf.word_wrap = True
                    btf.margin_left = Inches(0.28)
                    btf.margin_right = Inches(0.24)
                    btf.margin_top = Inches(0.22)
                    for bi, b in enumerate(bullets_c[:7]):
                        bp = btf.paragraphs[0] if bi == 0 else btf.add_paragraph()
                        bp.space_before = Pt(0 if bi == 0 else 10)
                        bp.line_spacing = 1.2
                        br = bp.add_run()
                        br.text = f"▪  {str(b).strip()}"
                        _style_run(br, 14.5, c_ink)
                    slide.shapes.add_picture(str(temp_chart_path), Inches(6.3), Inches(content_top), width=Inches(6.28), height=Inches(min(avail_h, 4.4)))
                else:
                    temp_chart_path = charts.render_chart_file(chart_spec, width=9.4, height=4.4, dpi=180)
                    slide.shapes.add_picture(str(temp_chart_path), Inches(1.15), Inches(content_top), width=Inches(11.0), height=Inches(min(avail_h, 5.1)))
            except Exception:
                chart_spec = None
            finally:
                if temp_chart_path and temp_chart_path.exists():
                    try:
                        temp_chart_path.unlink()
                    except OSError:
                        pass

        if chart_spec:
            pass
        elif tbl and tbl.get("headers") and tbl.get("rows"):
            headers = [str(h) for h in tbl["headers"][:6]]
            rows_data = [[str(c) for c in r[: len(headers)]] for r in tbl["rows"][:8]]
            n_rows = len(rows_data) + 1
            n_cols = len(headers)
            table_h = min(5.1 - (content_top - 1.48), 0.52 * n_rows + 0.15)
            shape = slide.shapes.add_table(n_rows, n_cols, Inches(0.75), Inches(content_top), Inches(11.83), Inches(max(1.6, table_h)))
            table = shape.table
            for ci, h in enumerate(headers):
                cell = table.cell(0, ci)
                cell.fill.solid()
                cell.fill.fore_color.rgb = c_primary
                p = cell.text_frame.paragraphs[0]
                p.alignment = PP_ALIGN.LEFT
                r = p.add_run()
                r.text = h
                _style_run(r, 14, c_white, bold=True)
            for ri, row in enumerate(rows_data, start=1):
                for ci in range(n_cols):
                    cell = table.cell(ri, ci)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = c_alt if ri % 2 == 0 else c_card
                    p = cell.text_frame.paragraphs[0]
                    r = p.add_run()
                    r.text = row[ci] if ci < len(row) else ""
                    _style_run(r, 13, c_ink)

        elif layout == "two_column" and (s.get("left_bullets") or s.get("right_bullets")):
            for col_i, (ct_key, cb_key) in enumerate([("left_title", "left_bullets"), ("right_title", "right_bullets")]):
                left = 0.75 + col_i * 6.08
                box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(content_top), Inches(5.75), Inches(6.7 - content_top))
                box.fill.solid()
                box.fill.fore_color.rgb = c_card
                box.line.color.rgb = RGBColor(215, 222, 228)
                ctf = box.text_frame
                ctf.word_wrap = True
                ctf.margin_left = Inches(0.28)
                ctf.margin_right = Inches(0.24)
                ctf.margin_top = Inches(0.22)
                cp0 = ctf.paragraphs[0]
                cr0 = cp0.add_run()
                cr0.text = str(s.get(ct_key) or ("要点 A" if col_i == 0 else "要点 B"))
                _style_run(cr0, 18, c_primary, bold=True)
                for b in (s.get(cb_key) or [])[:7]:
                    bp = ctf.add_paragraph()
                    bp.space_before = Pt(10)
                    br = bp.add_run()
                    br.text = f"•  {str(b).strip()}"
                    _style_run(br, 15, c_ink)
        else:
            # 标准卡片要点布局
            bullets = s.get("bullets") or []
            if isinstance(bullets, str):
                bullets = [ln.strip() for ln in bullets.splitlines() if ln.strip()]
            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.75), Inches(content_top), Inches(11.83), Inches(6.72 - content_top))
            card.fill.solid()
            card.fill.fore_color.rgb = c_card
            card.line.color.rgb = RGBColor(218, 224, 228)
            btf = card.text_frame
            btf.word_wrap = True
            btf.margin_left = Inches(0.38)
            btf.margin_right = Inches(0.38)
            btf.margin_top = Inches(0.28)
            for bi, b in enumerate(bullets[:8]):
                bp = btf.paragraphs[0] if bi == 0 else btf.add_paragraph()
                bp.space_before = Pt(0 if bi == 0 else 12)
                bp.line_spacing = 1.25
                br = bp.add_run()
                br.text = f"▪  {str(b).strip()}"
                _style_run(br, 17 if len(bullets) <= 5 else 15, c_ink)

        # 页脚与页码
        ftb = slide.shapes.add_textbox(Inches(0.75), Inches(6.95), Inches(11.83), Inches(0.35))
        fp = ftb.text_frame.paragraphs[0]
        fr = fp.add_run()
        fr.text = f"{clean_title}    |    {idx} / {total_pages}"
        _style_run(fr, 11, c_muted)

        # 演讲者备注
        if s.get("notes"):
            notes_tf = slide.notes_slide.notes_text_frame
            notes_tf.text = str(s["notes"])[:1500]

    file_id = "ppt_" + secrets.token_urlsafe(8)
    filename = _safe_filename(clean_title, "pptx")
    out_path = artifacts_dir() / f"{file_id}.pptx"
    prs.save(str(out_path))
    return await _register_file(
        uid=uid,
        file_type="pptx",
        title=clean_title,
        filename=filename,
        path=out_path,
        summary=f"共 {total_pages} 页演示文稿（主题：{theme}）",
        session_id=session_id,
    )


# ---------------------------------------------------------------------------
# 2. 生成正式 Word 汇报/方案文档 (.docx)
# ---------------------------------------------------------------------------
def _set_cell_shading(cell, hex_color: str) -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _markdown_to_sections(md: str) -> list[dict[str, Any]]:
    """将 Markdown 长报告转为 Word 章节结构（支持标题、列表、表格与段落）。"""
    sections: list[dict[str, Any]] = []
    cur: dict[str, Any] = {"heading": "", "level": 1, "paragraphs": [], "bullets": [], "table": None}
    lines = (md or "").replace("\r\n", "\n").split("\n")
    sep_re = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")
    i = 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            i += 1
            continue
        hm = re.match(r"^(#{1,3})\s+(.+)$", s)
        if hm:
            if cur["heading"] or cur["paragraphs"] or cur["bullets"] or cur["table"]:
                sections.append(cur)
            cur = {"heading": hm.group(2).strip(), "level": len(hm.group(1)), "paragraphs": [], "bullets": [], "table": None}
            i += 1
            continue
        if "|" in ln and i + 1 < len(lines) and sep_re.match(lines[i + 1]):
            headers = [c.strip() for c in ln.strip().strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            cur["table"] = {"headers": headers, "rows": rows}
            continue
        if re.match(r"^[-*•]\s+", s):
            cur["bullets"].append(re.sub(r"^[-*•]\s+", "", s))
            i += 1
            continue
        cur["paragraphs"].append(s.replace("**", ""))
        i += 1
    if cur["heading"] or cur["paragraphs"] or cur["bullets"] or cur["table"]:
        sections.append(cur)
    return sections


async def create_docx(
    uid: int,
    title: str,
    sections: list[dict[str, Any]] | None = None,
    subtitle: str = "",
    executive_summary: str = "",
    markdown_body: str = "",
    author: str = "",
    session_id: int | None = None,
) -> dict[str, Any]:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    clean_title = (title or "").strip()[:100]
    parsed_sections = sections if sections else _markdown_to_sections(markdown_body)
    if not clean_title or (not parsed_sections and not executive_summary):
        raise ValueError("文档标题和正文内容均不能为空")

    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.85)
        sec.bottom_margin = Inches(0.85)
        sec.left_margin = Inches(0.95)
        sec.right_margin = Inches(0.95)

    normal = doc.styles["Normal"]
    normal.font.name = "Microsoft YaHei"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(31, 58, 50)

    # 标题块
    tp = doc.add_paragraph()
    tr = tp.add_run(clean_title)
    tr.bold = True
    tr.font.size = Pt(22)
    tr.font.color.rgb = RGBColor(35, 87, 69)
    tr.font.name = "Microsoft YaHei"
    tr._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")

    if subtitle:
        sp = doc.add_paragraph()
        sr = sp.add_run(subtitle.strip())
        sr.font.size = Pt(12)
        sr.font.color.rgb = RGBColor(95, 111, 103)

    mp = doc.add_paragraph()
    today_str = dt.date.today().strftime("%Y-%m-%d")
    mr = mp.add_run(f"{'汇报人：' + author.strip() + '   |   ' if author.strip() else ''}日期：{today_str}")
    mr.font.size = Pt(9.5)
    mr.font.color.rgb = RGBColor(120, 132, 126)

    if executive_summary.strip():
        box_tbl = doc.add_table(rows=1, cols=1)
        box_tbl.autofit = True
        cell = box_tbl.cell(0, 0)
        _set_cell_shading(cell, "EDF3E5")
        cp = cell.paragraphs[0]
        r_lbl = cp.add_run("核心摘要：")
        r_lbl.bold = True
        r_lbl.font.color.rgb = RGBColor(35, 87, 69)
        cp.add_run(executive_summary.strip())
        doc.add_paragraph()

    for sec_obj in parsed_sections[:40]:
        if not isinstance(sec_obj, dict):
            continue
        heading = str(sec_obj.get("heading") or "").strip()
        lvl = max(1, min(3, int(sec_obj.get("level") or 1)))
        if heading:
            h = doc.add_heading(heading, level=lvl)
            for run in h.runs:
                run.font.name = "Microsoft YaHei"
                run._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
                run.font.color.rgb = RGBColor(35, 87, 69)

        for para in sec_obj.get("paragraphs") or []:
            if str(para).strip():
                p = doc.add_paragraph(str(para).strip())
                p.paragraph_format.space_after = Pt(6)
                p.paragraph_format.line_spacing = 1.35

        for b in sec_obj.get("bullets") or []:
            if str(b).strip():
                bp = doc.add_paragraph(str(b).strip(), style="List Bullet")
                bp.paragraph_format.space_after = Pt(4)

        callout = str(sec_obj.get("callout") or "").strip()
        if callout:
            ct = doc.add_table(rows=1, cols=1)
            c = ct.cell(0, 0)
            _set_cell_shading(c, "F6F4EF")
            c.paragraphs[0].add_run(callout)
            doc.add_paragraph()

        tbl = sec_obj.get("table")
        if isinstance(tbl, dict) and tbl.get("headers") and tbl.get("rows"):
            headers = [str(x) for x in tbl["headers"]]
            rows_data = tbl["rows"]
            wt = doc.add_table(rows=len(rows_data) + 1, cols=len(headers))
            wt.style = "Table Grid"
            for ci, h_txt in enumerate(headers):
                cell = wt.cell(0, ci)
                _set_cell_shading(cell, "235745")
                p = cell.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                r = p.add_run(h_txt)
                r.bold = True
                r.font.size = Pt(9.5)
                r.font.color.rgb = RGBColor(255, 255, 255)
            for ri, row in enumerate(rows_data, start=1):
                for ci in range(len(headers)):
                    cell = wt.cell(ri, ci)
                    if ri % 2 == 0:
                        _set_cell_shading(cell, "F7F8F5")
                    val = str(row[ci]) if ci < len(row) else ""
                    r = cell.paragraphs[0].add_run(val)
                    r.font.size = Pt(9.5)
            doc.add_paragraph()

        chart_spec = sec_obj.get("chart")
        if isinstance(chart_spec, dict):
            tmp_c: Path | None = None
            try:
                tmp_c = charts.render_chart_file(chart_spec, width=7.2, height=4.0, dpi=180)
                cp = doc.add_paragraph()
                cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cp.add_run().add_picture(str(tmp_c), width=Inches(5.9))
                if chart_spec.get("title"):
                    cap = doc.add_paragraph()
                    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    cr = cap.add_run(f"图：{str(chart_spec['title'])[:60]}")
                    cr.font.size = Pt(9)
                    cr.font.color.rgb = RGBColor(95, 111, 103)
            except Exception:
                pass
            finally:
                if tmp_c and tmp_c.exists():
                    try:
                        tmp_c.unlink()
                    except OSError:
                        pass

    file_id = "doc_" + secrets.token_urlsafe(8)
    filename = _safe_filename(clean_title, "docx")
    out_path = artifacts_dir() / f"{file_id}.docx"
    doc.save(str(out_path))
    return await _register_file(
        uid=uid,
        file_type="docx",
        title=clean_title,
        filename=filename,
        path=out_path,
        summary=f"Word 汇报文档（{len(parsed_sections)} 个章节）",
        session_id=session_id,
    )


# ---------------------------------------------------------------------------
# 3. 生成专业多工作表 Excel (.xlsx)
# ---------------------------------------------------------------------------
def _coerce_excel_value(val: Any) -> Any:
    if val is None or isinstance(val, (int, float, bool)):
        return val
    s = str(val).strip()
    if s.startswith("="):
        return s  # 保留原生 Excel 公式
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


async def create_xlsx(
    uid: int,
    title: str,
    sheets: list[dict[str, Any]],
    session_id: int | None = None,
) -> dict[str, Any]:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    clean_title = (title or "").strip()[:100]
    if not clean_title or not sheets:
        raise ValueError("表格标题与工作表内容均不能为空")

    wb = Workbook()
    # 移除默认空白表
    wb.remove(wb.active)

    header_fill = PatternFill(start_color="235745", end_color="235745", fill_type="solid")
    zebra_fill = PatternFill(start_color="F5F7F2", end_color="F5F7F2", fill_type="solid")
    summary_fill = PatternFill(start_color="E6EFE0", end_color="E6EFE0", fill_type="solid")
    header_font = Font(name="Microsoft YaHei", size=11, bold=True, color="FFFFFF")
    body_font = Font(name="Microsoft YaHei", size=10.5, color="1F3A32")
    bold_font = Font(name="Microsoft YaHei", size=10.5, bold=True, color="1F3A32")
    thin = Side(border_style="thin", color="D5DBD0")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    total_rows = 0
    for idx, sh in enumerate(sheets[:10], start=1):
        if not isinstance(sh, dict):
            continue
        raw_name = SAFE_NAME_RE.sub("_", str(sh.get("name") or f"Sheet{idx}"))[:28] or f"Sheet{idx}"
        ws = wb.create_sheet(title=raw_name)
        headers = [str(h) for h in (sh.get("headers") or [])]
        rows = sh.get("rows") or []
        summary_row = sh.get("summary_row")

        col_widths: list[float] = [max(10.0, _display_width(h) + 4.0) for h in headers]

        if headers:
            ws.append(headers)
            ws.row_dimensions[1].height = 26
            for ci in range(1, len(headers) + 1):
                cell = ws.cell(row=1, column=ci)
                cell.fill = header_fill
                cell.font = header_font
                cell.border = border
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

        for r_idx, row in enumerate(rows[:2000], start=2 if headers else 1):
            coerced = [_coerce_excel_value(v) for v in (row if isinstance(row, list) else [row])]
            ws.append(coerced)
            ws.row_dimensions[r_idx].height = 22
            total_rows += 1
            for ci, val in enumerate(coerced, start=1):
                cell = ws.cell(row=r_idx, column=ci)
                cell.font = body_font
                cell.border = border
                if r_idx % 2 == 1 and headers:
                    cell.fill = zebra_fill
                cell.alignment = Alignment(
                    horizontal="right" if isinstance(val, (int, float)) else "left",
                    vertical="center",
                    wrap_text=True,
                )
                w = _display_width(str(val)) + 3.0
                if ci - 1 < len(col_widths):
                    col_widths[ci - 1] = min(48.0, max(col_widths[ci - 1], w))
                else:
                    col_widths.append(min(48.0, max(10.0, w)))

        if isinstance(summary_row, list) and summary_row:
            s_row_idx = ws.max_row + 1
            coerced_sum = [_coerce_excel_value(v) for v in summary_row]
            ws.append(coerced_sum)
            ws.row_dimensions[s_row_idx].height = 24
            for ci, val in enumerate(coerced_sum, start=1):
                cell = ws.cell(row=s_row_idx, column=ci)
                cell.font = bold_font
                cell.fill = summary_fill
                cell.border = border
                cell.alignment = Alignment(horizontal="right" if isinstance(val, (int, float)) else "left", vertical="center")

        if headers:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, ws.max_row)}"

        for ci, w in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(ci)].width = round(w, 1)

    if not wb.sheetnames:
        raise ValueError("未能创建有效工作表")

    file_id = "xls_" + secrets.token_urlsafe(8)
    filename = _safe_filename(clean_title, "xlsx")
    out_path = artifacts_dir() / f"{file_id}.xlsx"
    wb.save(str(out_path))
    return await _register_file(
        uid=uid,
        file_type="xlsx",
        title=clean_title,
        filename=filename,
        path=out_path,
        summary=f"Excel 表格（{len(wb.sheetnames)} 个工作表，共 {total_rows} 行数据）",
        session_id=session_id,
    )


# ---------------------------------------------------------------------------
# 4. 生成可交互可视化 HTML 报告/看板 (.html，支持浏览器在线预览与离线打开)
# ---------------------------------------------------------------------------
async def create_html_report(
    uid: int,
    title: str,
    subtitle: str = "",
    executive_summary: str = "",
    metrics: list[dict[str, Any]] | None = None,
    sections: list[dict[str, Any]] | None = None,
    session_id: int | None = None,
) -> dict[str, Any]:
    clean_title = (title or "").strip()[:100]
    sec_list = sections or []
    if not clean_title or (not sec_list and not executive_summary):
        raise ValueError("HTML 报告标题与正文内容均不能为空")

    e = html_lib.escape
    today_str = dt.date.today().strftime("%Y-%m-%d")

    kpi_html = ""
    if metrics:
        cards = []
        for m in metrics[:6]:
            if not isinstance(m, dict):
                continue
            cards.append(
                f'<div class="kpi"><div class="kpi-l">{e(str(m.get("label") or ""))}</div>'
                f'<div class="kpi-v">{e(str(m.get("value") or ""))}</div>'
                + (f'<div class="kpi-s">{e(str(m.get("delta") or ""))}</div>' if m.get("delta") else "")
                + "</div>"
            )
        if cards:
            kpi_html = f'<section class="kpi-grid">{"".join(cards)}</section>'

    summary_html = (
        f'<section class="summary"><strong>核心结论</strong><p>{e(executive_summary.strip())}</p></section>'
        if (executive_summary or "").strip()
        else ""
    )

    sec_blocks: list[str] = []
    chart_count = 0
    for idx, sec in enumerate(sec_list[:20], 1):
        if not isinstance(sec, dict):
            continue
        parts: list[str] = []
        heading = str(sec.get("heading") or f"章节 {idx}").strip()
        parts.append(f"<h2>{e(heading)}</h2>")
        for p in sec.get("paragraphs") or []:
            if str(p).strip():
                parts.append(f"<p>{e(str(p).strip())}</p>")
        bullets = [str(b).strip() for b in (sec.get("bullets") or []) if str(b).strip()]
        if bullets:
            parts.append("<ul>" + "".join(f"<li>{e(b)}</li>" for b in bullets) + "</ul>")

        chart_spec = sec.get("chart")
        if isinstance(chart_spec, dict):
            try:
                data_uri = charts.chart_to_data_uri(chart_spec)
                chart_count += 1
                cap = e(str(chart_spec.get("title") or ""))
                parts.append(
                    f'<figure class="chart-box"><img src="{data_uri}" alt="{cap}" />'
                    + (f"<figcaption>{cap}</figcaption>" if cap else "")
                    + "</figure>"
                )
            except Exception:
                pass

        tbl = sec.get("table")
        if isinstance(tbl, dict) and tbl.get("headers") and tbl.get("rows"):
            headers = [str(x) for x in tbl["headers"][:10]]
            rows_data = tbl["rows"][:150]
            tid = f"tbl_{idx}"
            th_html = "".join(
                f'<th data-sort-col="{ci}" title="点击排序">{e(h)} ↕</th>' for ci, h in enumerate(headers)
            )
            tr_html = "".join(
                "<tr>" + "".join(f"<td>{e(str(r[ci]) if ci < len(r) else '')}</td>" for ci in range(len(headers))) + "</tr>"
                for r in rows_data
            )
            parts.append(
                f'<div class="tbl-tools"><input type="search" class="tbl-filter" data-target="{tid}" placeholder="筛选表格关键词…" /></div>'
                f'<div class="tbl-wrap"><table id="{tid}"><thead><tr>{th_html}</tr></thead><tbody>{tr_html}</tbody></table></div>'
            )

        sec_blocks.append(f'<section class="card">{"".join(parts)}</section>')

    html_doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>{e(clean_title)}</title>
<style>
  :root {{ --ink:#1f3a32; --muted:#5f6f67; --paper:#f6f4ef; --card:#fffdf8; --line:#d7dbd0; --green:#235745; --accent:#c98c2b; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:28px 18px 60px; background:var(--paper); color:var(--ink); font:15px/1.68 "PingFang SC","Noto Sans CJK SC",system-ui,sans-serif; }}
  .wrap {{ max-width:980px; margin:0 auto; display:flex; flex-direction:column; gap:18px; }}
  header {{ background:var(--green); color:#fff; padding:28px 30px; border-radius:18px; border-left:8px solid var(--accent); }}
  header h1 {{ margin:0 0 6px; font-size:28px; line-height:1.25; }}
  header .sub {{ opacity:.86; font-size:14px; }}
  .kpi-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; }}
  .kpi {{ background:var(--card); border:1px solid var(--line); border-radius:14px; padding:16px 18px; }}
  .kpi-l {{ color:var(--muted); font-size:12px; }}
  .kpi-v {{ font-size:24px; font-weight:750; color:var(--green); margin-top:4px; }}
  .kpi-s {{ font-size:12px; color:var(--accent); margin-top:2px; }}
  .summary {{ background:#eaf2ea; border-left:4px solid var(--green); border-radius:12px; padding:16px 20px; }}
  .summary p {{ margin:6px 0 0; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:16px; padding:22px 24px; }}
  .card h2 {{ margin:0 0 12px; font-size:19px; color:var(--green); border-bottom:1px solid var(--line); padding-bottom:8px; }}
  .card p {{ margin:8px 0; }}
  .card ul {{ margin:8px 0 12px; padding-left:22px; }}
  .card li {{ margin:5px 0; }}
  .chart-box {{ margin:14px 0; text-align:center; }}
  .chart-box img {{ max-width:100%; height:auto; border-radius:10px; border:1px solid #e6e8e0; }}
  .chart-box figcaption {{ font-size:12px; color:var(--muted); margin-top:6px; }}
  .tbl-tools {{ margin:10px 0 6px; display:flex; justify-content:flex-end; }}
  .tbl-filter {{ padding:6px 10px; border:1px solid var(--line); border-radius:8px; background:#fff; min-width:210px; font-size:13px; }}
  .tbl-wrap {{ overflow-x:auto; }}
  table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
  th, td {{ padding:9px 11px; border-bottom:1px solid var(--line); text-align:left; }}
  th {{ background:var(--green); color:#fff; cursor:pointer; user-select:none; white-space:nowrap; }}
  tbody tr:nth-child(even) {{ background:#f5f7f3; }}
  footer {{ text-align:center; color:var(--muted); font-size:12px; margin-top:10px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>{e(clean_title)}</h1>
    <div class="sub">{e(subtitle.strip() + " · " if subtitle.strip() else "")}{today_str} · 合家 AI 交互式可视化报告</div>
  </header>
  {kpi_html}
  {summary_html}
  {"".join(sec_blocks)}
  <footer>由合家 AI 自动生成 · 支持点击表头排序与关键词筛选 · 可按 Ctrl/Cmd+P 导出 PDF</footer>
</div>
<script>
document.querySelectorAll('.tbl-filter').forEach(inp => {{
  inp.addEventListener('input', () => {{
    const q = inp.value.trim().toLowerCase();
    const tbl = document.getElementById(inp.dataset.target);
    if (!tbl) return;
    tbl.querySelectorAll('tbody tr').forEach(tr => {{
      tr.style.display = !q || tr.textContent.toLowerCase().includes(q) ? '' : 'none';
    }});
  }});
}});
document.querySelectorAll('th[data-sort-col]').forEach(th => {{
  th.addEventListener('click', () => {{
    const col = Number(th.dataset.sortCol);
    const tbl = th.closest('table');
    const tbody = tbl.querySelector('tbody');
    const asc = th.dataset.dir !== 'asc';
    th.dataset.dir = asc ? 'asc' : 'desc';
    const rows = Array.from(tbody.querySelectorAll('tr'));
    rows.sort((a, b) => {{
      const av = (a.children[col]?.textContent || '').trim();
      const bv = (b.children[col]?.textContent || '').trim();
      const an = parseFloat(av.replace(/[%¥$,亿万]/g, ''));
      const bn = parseFloat(bv.replace(/[%¥$,亿万]/g, ''));
      if (!Number.isNaN(an) && !Number.isNaN(bn)) return asc ? an - bn : bn - an;
      return asc ? av.localeCompare(bv, 'zh-CN') : bv.localeCompare(av, 'zh-CN');
    }});
    rows.forEach(r => tbody.appendChild(r));
  }});
}});
</script>
</body>
</html>"""

    file_id = "htm_" + secrets.token_urlsafe(8)
    filename = _safe_filename(clean_title, "html")
    out_path = artifacts_dir() / f"{file_id}.html"
    out_path.write_text(html_doc, encoding="utf-8")
    return await _register_file(
        uid=uid,
        file_type="html",
        title=clean_title,
        filename=filename,
        path=out_path,
        summary=f"交互式可视化 HTML 报告（{len(sec_list)} 个章节，含 {chart_count} 张图表，支持在线预览与筛选排序）",
        session_id=session_id,
    )
