"""V4 线上办公交付测试：PPT (.pptx)、Word (.docx)、Excel (.xlsx) 生成、校验、下载与撤销。"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

import httpx
import openpyxl
import pytest
from docx import Document
from pptx import Presentation

from app import artifacts, db
from app.main import app


@pytest.fixture
async def authed_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HEJIA_DATA", str(tmp_path))
    await db.init_db()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        res = await c.post("/api/auth/setup", json={"name": "阿明", "password": "password12345"})
        assert res.status_code == 200
        yield c


async def test_generate_and_download_ppt_docx_xlsx(authed_client: httpx.AsyncClient):
    async with db.get_db() as conn:
        uid = (await (await conn.execute("SELECT id FROM users LIMIT 1")).fetchone())[0]

    # 1. 生成多版式 16:9 PPT（含 KPI 指标卡、双栏对比、表格和演讲备注）
    ppt_info = await artifacts.create_ppt(
        uid=uid,
        title="2026 Q4 工作与投资复盘",
        subtitle="数据驱动 · 持续复盘",
        theme="business",
        author="阿明",
        slides=[
            {
                "title": "核心指标概览",
                "metrics": [{"label": "持仓数量", "value": "5 只"}, {"label": "今日均涨", "value": "+2.85%"}],
                "bullets": ["坚持基本面与安全边际", "建立明确的失效条件复盘机制"],
                "notes": "开场先亮核心数字。",
            },
            {
                "title": "优势与待改进对比",
                "layout": "two_column",
                "left_title": "做得好的地方",
                "left_bullets": ["能克制情绪追涨", "坚持记录复盘日志"],
                "right_title": "待改进",
                "right_bullets": ["缺少定量仓位分散度检查", "财报季跟踪不够及时"],
            },
            {
                "title": "持仓明细一览",
                "layout": "table",
                "table": {
                    "headers": ["标的", "代码", "最新价", "涨跌幅"],
                    "rows": [["三花智控", "002050", "35.47", "+5.94%"], ["紫光股份", "000938", "24.67", "+4.67%"]],
                },
            },
        ],
    )
    dl_ppt = await authed_client.get(ppt_info["download_url"])
    assert dl_ppt.status_code == 200
    prs = Presentation(BytesIO(dl_ppt.content))
    assert len(prs.slides) == 4  # 封面 + 3 页正文

    # 2. 生成正式 Word 汇报文档（支持结构化章节 + 表格）
    doc_info = await artifacts.create_docx(
        uid=uid,
        title="十一月工作进展与下月计划汇报",
        subtitle="个人效率与重点项目总结",
        executive_summary="本月完成智能体核心平台搭建，下月重点深化知识沉淀与投研闭环。",
        author="阿明",
        sections=[
            {
                "heading": "一、本月关键成果",
                "level": 1,
                "paragraphs": ["完成了个人智能助手云端部署与飞书双向集成。"],
                "bullets": ["打通 A 股实时行情与官方公告查询", "建立动态技能库与自我反思机制"],
            },
            {
                "heading": "二、重点事项进度表",
                "level": 1,
                "table": {
                    "headers": ["事项", "状态", "下一步"],
                    "rows": [["个人健康与儿童档案", "已上线", "补充疫苗接种提醒"], ["办公文件生成", "已完成", "日常投入使用"]],
                },
            },
        ],
    )
    dl_doc = await authed_client.get(doc_info["download_url"])
    assert dl_doc.status_code == 200
    parsed_doc = Document(BytesIO(dl_doc.content))
    assert any("十一月工作进展" in p.text for p in parsed_doc.paragraphs)
    assert len(parsed_doc.tables) >= 2  # 摘要框 + 进度表

    # 3. 生成带公式的 Excel 多工作表
    xls_info = await artifacts.create_xlsx(
        uid=uid,
        title="持仓与月度预算台账",
        sheets=[
            {
                "name": "持仓跟踪",
                "headers": ["股票", "代码", "现价", "持股数", "市值"],
                "rows": [
                    ["三花智控", "002050", 35.47, 1000, "=C2*D2"],
                    ["紫光股份", "000938", 24.67, 1000, "=C3*D3"],
                ],
                "summary_row": ["合计", "", "", "=SUM(D2:D3)", "=SUM(E2:E3)"],
            }
        ],
    )
    dl_xls = await authed_client.get(xls_info["download_url"])
    assert dl_xls.status_code == 200
    wb = openpyxl.load_workbook(BytesIO(dl_xls.content))
    assert "持仓跟踪" in wb.sheetnames
    ws = wb["持仓跟踪"]
    assert ws["E2"].value == "=C2*D2"
    assert ws["E4"].value == "=SUM(E2:E3)"

    # 4. 列表与删除接口验证
    listed = (await authed_client.get("/api/files")).json()["files"]
    assert len(listed) == 3
    assert (await authed_client.delete(f"/api/files/{ppt_info['id']}")).status_code == 200
    assert (await authed_client.get(ppt_info["download_url"])).status_code == 404
