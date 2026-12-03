"""已生成办公文件（PPT / Word / Excel）列表、下载与删除路由。"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from app import artifacts
from app.auth import get_current_user

router = APIRouter(prefix="/api/files", tags=["files"])

MIME_MAP = {
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "html": "text/html; charset=utf-8",
}


@router.get("")
async def list_files_route(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"files": await artifacts.list_files(user["id"], limit=40)}


@router.get("/{file_id}/download")
async def download_file_route(file_id: str, user: dict[str, Any] = Depends(get_current_user)):
    rec = await artifacts.get_file_record(user["id"], file_id)
    if not rec:
        raise HTTPException(status_code=404, detail="文件不存在")
    path = Path(rec["file_path"])
    if not path.is_file():
        raise HTTPException(status_code=404, detail="文件内容已丢失")
    media_type = MIME_MAP.get(rec["file_type"], "application/octet-stream")
    encoded = quote(rec["filename"])
    return FileResponse(
        path=str(path),
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded}"},
    )


@router.get("/{file_id}/preview")
async def preview_file_route(file_id: str, user: dict[str, Any] = Depends(get_current_user)):
    """在线交互预览已生成的 HTML 可视化报告（沙箱化 CSP，允许内联交互脚本与离线图表）。"""
    rec = await artifacts.get_file_record(user["id"], file_id)
    if not rec:
        raise HTTPException(status_code=404, detail="文件不存在")
    if rec["file_type"] != "html":
        raise HTTPException(status_code=400, detail="仅 HTML 交互报告支持浏览器内直接预览")
    path = Path(rec["file_path"])
    if not path.is_file():
        raise HTTPException(status_code=404, detail="文件内容已丢失")
    html_text = path.read_text(encoding="utf-8", errors="replace")
    return HTMLResponse(
        content=html_text,
        headers={
            "Content-Security-Policy": (
                "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                "script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
            ),
            "Cache-Control": "no-store",
        },
    )


@router.delete("/{file_id}")
async def delete_file_route(file_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await artifacts.delete_file(user["id"], file_id):
        raise HTTPException(status_code=404, detail="文件不存在")
    return {"ok": True}
