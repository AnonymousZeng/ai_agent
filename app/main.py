"""FastAPI 主入口：生命周期管理、安全响应头、健康检查与静态 PWA 托管。"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import WEB_DIR, is_https_enabled
from app.db import get_db, init_db
from app.routes import auth, chat, health, knowledge, memory, settings


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    yield


app = FastAPI(title="合家 AI · 个人智能助手", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next) -> Response:
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    if is_https_enabled():
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith("/api/"):
        if "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
    else:
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(knowledge.router)
app.include_router(health.router)
app.include_router(memory.router)
app.include_router(settings.router)


@app.get("/healthz")
async def healthz() -> dict[str, bool]:
    try:
        async with get_db() as db:
            await db.execute("SELECT 1 FROM users LIMIT 1")
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="数据服务尚未就绪") from exc


if (WEB_DIR / "js").exists():
    app.mount("/js", StaticFiles(directory=str(WEB_DIR / "js")), name="js")


@app.get("/style.css")
async def serve_css():
    return FileResponse(WEB_DIR / "style.css", media_type="text/css; charset=utf-8")


@app.get("/manifest.webmanifest")
async def serve_manifest():
    return FileResponse(WEB_DIR / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/")
async def serve_index():
    return FileResponse(WEB_DIR / "index.html", media_type="text/html; charset=utf-8")
