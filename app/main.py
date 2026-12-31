from __future__ import annotations
import hashlib
import logging
import mimetypes
import re
import threading
import time
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from pathlib import Path, PurePosixPath
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from app import __version__
from app.api.ai import router as ai_router
from app.api.health import router as health_router
from app.api.host import router as host_router
from app.api.lecture_sessions import router as lecture_sessions_router
from app.api.plugins import router as plugins_router
from app.api.settings import router as settings_router
from app.api.workspaces import router as workspaces_router
from app.api.workspace_rename import router as workspace_rename_router
from app.core.workspace.startup import pwa
from app.core.workspace.lifecycle import bootstrap as workspace_bootstrap
from app.core.config import current_workspace_id, load_current_workspace, settings
from app.core.db import init_db
from app.core.plugins.backend import load_backends
from app.core.plugins.lifecycle import update as plugin_update
from app.core.plugins.registry import discover_plugins
from app.core.security import local_write_token
def _serve_local_asset(root: Path, asset_path: str) -> FileResponse:
    resolved = root.resolve()
    relative = PurePosixPath(asset_path.replace("\\", "/"))
    if (
        not relative.parts
        or relative.is_absolute()
        or ".." in relative.parts
        or relative.parts[0].startswith(".") ):
        raise HTTPException(status_code=404, detail="资源路径非法")
    target = resolved.joinpath(*relative.parts)
    if target.is_symlink():
        raise HTTPException(status_code=404, detail="不允许符号链接")
    try:
        target.resolve().relative_to(resolved)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="资源路径越界") from exc
    media_types = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".gif": "image/gif", }
    media_type = media_types.get(target.suffix.lower())
    if media_type is None or not target.is_file():
        raise HTTPException(status_code=404, detail="资源不存在")
    return FileResponse(
        target,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "public, max-age=86400", }, )
NO_CACHE_HEADERS = {
    "Cache-Control": "no-cache, no-store, must-revalidate",
    "Pragma": "no-cache",
    "Expires": "0", }
_IMMUTABLE_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable"}
_REVALIDATE_HEADERS = {"Cache-Control": "no-cache, must-revalidate"}
_ASSET_CACHE: dict[str, tuple[int, int, bytes, str, str]] = {}
_PAGE_CACHE: dict[str, tuple[int, int, bytes, list, float, bytes]] = {}
_RENDER_TTL_SECONDS = 0.75
_ASSET_LOCK = threading.Lock()
_STATIC_REF_RE = re.compile(
    r"(/static/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:js|css))(?:\?[^\"'\s>]*)?")
def _asset_entry(path: Path) -> tuple[bytes, str, str]:
    key = str(path)
    stat = path.stat()
    with _ASSET_LOCK:
        hit = _ASSET_CACHE.get(key)
        if hit and hit[0] == stat.st_mtime_ns and hit[1] == stat.st_size:
            return hit[2], hit[3], hit[4]
    data = path.read_bytes()
    digest = hashlib.sha1(data).hexdigest()[:12]
    media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if media.startswith("text/") or media in ("application/javascript", "application/json"):
        media += "; charset=utf-8"
    with _ASSET_LOCK:
        _ASSET_CACHE[key] = (stat.st_mtime_ns, stat.st_size, data, digest, media)
    return data, digest, media
def _render_page(name: str) -> bytes:
    page = settings.static_dir / name
    stat = page.stat()
    now = time.monotonic()
    with _ASSET_LOCK:
        hit = _PAGE_CACHE.get(name)
    if hit and hit[0] == stat.st_mtime_ns and hit[1] == stat.st_size:
        if now < hit[4]:
            return hit[5]
        raw, refs = hit[2], hit[3]
    else:
        raw = page.read_bytes()
        refs = sorted(set(_STATIC_REF_RE.findall(raw.decode("utf-8"))))
    versions: dict[str, str] = {}
    for ref in refs:
        candidate = settings.static_dir / ref[len("/static/"):]
        if candidate.is_file():
            versions[ref] = _asset_entry(candidate)[1]
    text = raw.decode("utf-8")
    text = _STATIC_REF_RE.sub(
        lambda m: m.group(1) + ("?v=" + versions[m.group(1)] if m.group(1) in versions else ""),
        text, )
    rendered = text.encode("utf-8")
    with _ASSET_LOCK:
        _PAGE_CACHE[name] = (stat.st_mtime_ns, stat.st_size, raw, refs,
                             now + _RENDER_TTL_SECONDS, rendered)
    return rendered
def _page_response(name: str) -> Response:
    return Response(_render_page(name), media_type="text/html; charset=utf-8",
                    headers=NO_CACHE_HEADERS)
class RevalidatingStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        if scope.get("method") not in ("GET", "HEAD"):
            return await super().get_response(path, scope)
        full, stat_result = self.lookup_path(path)
        if not full or stat_result is None or not Path(full).is_file():
            return await super().get_response(path, scope)
        target = Path(full)
        data, digest, media = _asset_entry(target)
        query = scope.get("query_string", b"").decode("latin-1")
        match = re.search(r"(?:^|&)v=([^&]*)", query)
        version = match.group(1) if match else ""
        etag = '"' + digest + '"'
        headers = {"ETag": etag, "X-Content-Type-Options": "nosniff"}
        incoming = b""
        for key, value in scope.get("headers") or []:
            if key.lower() == b"if-none-match":
                incoming = value
                break
        match_etag = bool(incoming) and etag.encode("latin-1") in [
            item.strip() for item in incoming.split(b",")]
        if version == digest:
            headers.update(_IMMUTABLE_HEADERS)
            if match_etag:
                return Response(status_code=304, headers=headers)
        elif version:
            headers.update(NO_CACHE_HEADERS)
        else:
            headers.update(_REVALIDATE_HEADERS)
            if match_etag:
                return Response(status_code=304, headers=headers)
        body = b"" if scope.get("method") == "HEAD" else data
        return Response(content=body, media_type=media, headers=headers)
logger = logging.getLogger("uvicorn.error")
def _resume_plugin_updates() -> None:
    try:
        outcome = plugin_update.resume_pending()
    except Exception:  # noqa: BLE001 - 续更是增强能力，任何异常都不许拖垮底座
        logger.exception("重启续更失败，已跳过；可在「设置与控制台 → 插件」里再点一次更新")
        return
    if not outcome.get("had_pending"):
        return
    for row in outcome.get("resumed") or []:
        logger.info("续更完成：%s %s → %s（保住本机文件 %d 个）", row.get("id"),
                    row.get("from") or "?", row.get("to"), len(row.get("preserved") or []))
    for row in outcome.get("failed") or []:
        logger.warning("续更失败：%s（%s）", row.get("id"), row.get("reason"))
def _log_plugin_dependency_problems() -> None:
    try:
        report = discover_plugins()
    except Exception:  # noqa: BLE001 - 自检是增强能力，不允许挡住启动
        logger.exception("插件依赖自检失败，已跳过")
        return
    for row in report.get("dependency_blocked") or []:
        logger.warning("插件依赖不满足：%s", row.get("reason") or row.get("id"))
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    workspace_bootstrap.bootstrap()
    init_db()
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    _log_plugin_dependency_problems()
    threading.Thread(target=_resume_plugin_updates, name="jzo-update-resume", daemon=True).start()
    runtime = getattr(app.state, "backend_runtime", None)
    if runtime is not None:
        await runtime.start_all()
    try:
        yield
    finally:
        if runtime is not None:
            await runtime.stop_all()
def create_app() -> FastAPI:
    load_current_workspace()
    app = FastAPI(
        title="Jiuzhang Operator",
        version=__version__,
        description="九章算子底座：鉴权、导航、数据总线与插件生命周期。",
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan, )
    app.include_router(health_router)
    app.include_router(plugins_router)
    app.include_router(workspaces_router)
    app.include_router(workspace_rename_router)
    app.include_router(settings_router)
    app.include_router(host_router)
    app.include_router(ai_router)
    app.include_router(lecture_sessions_router)
    app.state.backend_runtime = load_backends(app)
    @app.get("/static/uploads/{asset_path:path}", include_in_schema=False)
    async def read_upload(asset_path: str) -> FileResponse:
        return _serve_local_asset(settings.uploads_dir, asset_path)
    @app.get("/static/pending/{asset_path:path}", include_in_schema=False)
    async def read_pending_asset(asset_path: str) -> FileResponse:
        return _serve_local_asset(settings.pending_assets_dir, asset_path)
    @app.get("/static/pool/{asset_path:path}", include_in_schema=False)
    async def read_pool_asset(asset_path: str) -> FileResponse:
        return _serve_local_asset(settings.pool_assets_dir, asset_path)
    app.mount("/static", RevalidatingStaticFiles(directory=settings.static_dir), name="static")
    @app.get("/sw.js", include_in_schema=False)
    async def read_service_worker() -> FileResponse:
        return FileResponse(
            settings.static_dir / "sw.js",
            media_type="application/javascript; charset=utf-8",
            headers={
                **NO_CACHE_HEADERS,
                "Service-Worker-Allowed": "/", }, )
    @app.get(pwa.MANIFEST_PATH, include_in_schema=False)
    async def read_web_manifest() -> JSONResponse:
        return JSONResponse(
            content=pwa.MANIFEST.as_dict(),
            media_type=pwa.MANIFEST_MEDIA_TYPE,
            headers=NO_CACHE_HEADERS, )
    @app.get("/", include_in_schema=False)
    async def read_root() -> Response:
        return _page_response("workspace.html")
    @app.get("/workspace", include_in_schema=False)
    async def read_workspace_page() -> Response:
        return _page_response("workspace.html")
    @app.get("/e", include_in_schema=False)
    async def read_workbench_entry() -> Response:
        return _page_response("workspace.html")
    @app.get("/about", include_in_schema=False)
    async def read_about_page() -> Response:
        return _page_response("index.html")
    @app.get("/api/settings", summary="获取系统设置与令牌")
    async def get_settings() -> dict[str, str]:
        return {"local_token": local_write_token(), "workspace_id": current_workspace_id()}
    @app.get("/plugins", include_in_schema=False)
    async def read_plugins_page() -> Response:
        return _page_response("plugins.html")
    @app.get("/settings", include_in_schema=False)
    async def read_settings_page() -> Response:
        return _page_response("settings.html")
    @app.get("/plugins/index-example", include_in_schema=False)
    async def read_example_index() -> FileResponse:
        return FileResponse(
            settings.project_root / "examples" / "plugins-index.example.toml",
            media_type="application/toml; charset=utf-8", )
    @app.get("/spec/question", include_in_schema=False)
    async def read_question_contract() -> FileResponse:
        return FileResponse(
            settings.docs_dir / "QUESTION_CONTRACT.md",
            media_type="text/markdown; charset=utf-8", )
    @app.get("/spec/plugin", include_in_schema=False)
    async def read_plugin_spec() -> FileResponse:
        return FileResponse(
            settings.docs_dir / "PLUGIN_SPEC.md",
            media_type="text/markdown; charset=utf-8", )
    return app
app = create_app()
