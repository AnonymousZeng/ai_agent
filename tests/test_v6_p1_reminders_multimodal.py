"""V6 P1 回归测试：通用一次性提醒/待办（含原子到期推送与 L1 撤销）+ 多模态附件解析（Word/Excel/PPT/文本/识图）。"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import time
from unittest.mock import patch

from docx import Document
import httpx
import openpyxl
from pptx import Presentation
import pytest

from app import auth, db
from app.domains import reminders
from app.llm import ModelRouter
from app.main import app
from app.tools import execute_tool_with_policy, undo_action


@pytest.fixture
async def authed_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    auth._LIMITS.clear()
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        res = await c.post("/api/auth/setup", json={"name": "友根", "password": "password12345"})
        assert res.status_code == 200
        yield c


async def test_reminders_crud_heartbeat_fire_and_tool_undo(authed_client: httpx.AsyncClient):
    # 1. 创建一条已到期的提醒，验证心跳原子推送且绝不重复触发
    past_ts = int(time.time()) - 60
    r1 = await reminders.create_reminder(
        uid=1,
        title="带果果打麻腮风疫苗",
        due_at=past_ts,
        note="带接种本和医保卡",
        priority="high",
        notify_feishu=False,
    )
    assert r1["status"] == "pending"

    fired_1 = await reminders.fire_due_reminders()
    fired_2 = await reminders.fire_due_reminders()
    assert fired_1 == 1
    assert fired_2 == 0  # 原子去重

    overview = (await authed_client.get("/api/proactive/overview")).json()
    assert len(overview["reminders"]) == 1
    assert any("带果果打麻腮风疫苗" in n["title"] for n in overview["notifications"])

    # 2. 通过 REST API 创建、切换完成、删除提醒
    created = await authed_client.post(
        "/api/proactive/reminders",
        json={"title": "周五前发月度复盘", "due_at": "2026-12-04 17:00", "priority": "normal", "notify_feishu": False},
    )
    assert created.status_code == 200
    rid = created.json()["reminder"]["id"]

    toggled = await authed_client.put(f"/api/proactive/reminders/{rid}/toggle", json={"done": True})
    assert toggled.status_code == 200
    assert toggled.json()["reminder"]["status"] == "done"

    deleted = await authed_client.delete(f"/api/proactive/reminders/{rid}")
    assert deleted.status_code == 200

    # 3. 通过 Agent L1 工具创建并验证一键撤销
    res, act = await execute_tool_with_policy(
        uid=1,
        session_id=None,
        name="create_reminder",
        arguments={"title": "临时测试提醒", "due_at": "2026-12-05 10:00", "notify_feishu": False},
        ctx={"llm_router": ModelRouter(), "citations": [], "files": []},
    )
    assert res["ok"] is True
    assert act and act["risk_level"] == "L1"
    undone = await undo_action(1, act["id"])
    assert undone["status"] == "undone"
    remaining = await reminders.list_reminders(1, status="all")
    assert all(x["title"] != "临时测试提醒" for x in remaining)


async def test_multimodal_upload_docx_xlsx_pptx_and_vision(authed_client: httpx.AsyncClient):
    # 1. Word (.docx)
    doc = Document()
    doc.add_heading("三花智控季度调研纪要", level=1)
    doc.add_paragraph("热管理与机器人执行器双轮驱动，预计明年产能进一步释放，毛利率保持稳健。")
    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text, tbl.cell(0, 1).text = "业务线", "增速"
    tbl.cell(1, 0).text, tbl.cell(1, 1).text = "汽零热管理", "+22%"
    docx_buf = BytesIO()
    doc.save(docx_buf)

    r_doc = await authed_client.post(
        "/api/chat/upload",
        files={"file": ("sanhua_notes.docx", docx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert r_doc.status_code == 200
    att_doc = r_doc.json()["attachment"]
    assert att_doc["ok"] is True
    assert "热管理" in att_doc["extracted_text"]
    assert "+22%" in att_doc["extracted_text"]
    assert att_doc["doc_id"] is not None

    # 2. Excel (.xlsx)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "持仓明细"
    ws.append(["股票名称", "成本价", "股数"])
    ws.append(["三花智控", 24.5, 1000])
    ws.append(["紫光股份", 26.0, 800])
    xlsx_buf = BytesIO()
    wb.save(xlsx_buf)

    r_xls = await authed_client.post(
        "/api/chat/upload",
        files={"file": ("portfolio.xlsx", xlsx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_xls.status_code == 200
    att_xls = r_xls.json()["attachment"]
    assert att_xls["ok"] is True
    assert "持仓明细" in att_xls["extracted_text"]
    assert "紫光股份" in att_xls["extracted_text"]

    # 3. PPT (.pptx)
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "2026 年度计划"
    slide.placeholders[1].text = "聚焦核心能力提升与家庭健康管理，每周定期复盘进度与目标。"
    pptx_buf = BytesIO()
    prs.save(pptx_buf)

    r_ppt = await authed_client.post(
        "/api/chat/upload",
        files={"file": ("plan.pptx", pptx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
    )
    assert r_ppt.status_code == 200
    assert "2026 年度计划" in r_ppt.json()["attachment"]["extracted_text"]

    # 4. 图片上传：未配视觉模型时优雅引导，配置视觉模型后成功提取并入库
    fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    r_img_no_vis = await authed_client.post(
        "/api/chat/upload",
        files={"file": ("lab_report.png", fake_png, "image/png")},
    )
    assert r_img_no_vis.status_code == 200
    assert r_img_no_vis.json()["attachment"]["ok"] is False
    assert r_img_no_vis.json()["attachment"]["needs_vision_setup"] is True

    with (
        patch("app.llm.ModelRouter.has_vision_model", return_value=True),
        patch(
            "app.llm.ModelRouter.analyze_image",
            return_value="血常规化验单（2026-11-30）：白细胞 7.2×10^9/L（正常），血红蛋白 124g/L（正常），无明显异常。",
        ),
    ):
        r_img_ok = await authed_client.post(
            "/api/chat/upload",
            files={"file": ("lab_report.png", fake_png, "image/png")},
        )
    assert r_img_ok.status_code == 200
    att_img = r_img_ok.json()["attachment"]
    assert att_img["ok"] is True
    assert "白细胞 7.2" in att_img["extracted_text"]
    assert att_img["doc_id"] is not None
