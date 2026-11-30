"""已生成办公文件（PPT / Word / Excel）列表、下载与删除路由。"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from app import artifacts
from app.auth import get_current_user

router = APIRouter(prefix="/api/files", tags=["files"])

MIME_MAP = {
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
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


@router.delete("/{file_id}")
async def delete_file_route(file_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not await artifacts.delete_file(user["id"], file_id):
        raise HTTPException(status_code=404, detail="文件不存在")
    return {"ok": True}
