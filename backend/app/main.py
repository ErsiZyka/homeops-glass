"""FastAPI application entrypoint with fail-closed production check & protected docs."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.auth import get_current_user
from app.config import PROJECT_ROOT, get_settings
from app.routers import (
    agent,
    ai,
    alerts,
    auth,
    coolify,
    docker,
    files,
    ops,
    platform,
    processes,
    projects,
    security,
    system,
    terminal,
    workloads,
)
from app.services import orchestrator
from app.services.system_monitor import is_demo_mode

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings.validate_production_security()
    orchestrator.start_scheduler()
    try:
        yield
    finally:
        orchestrator.shutdown_scheduler()


app = FastAPI(
    title="MI9 Control API",
    version="2.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "server": settings.server_name,
        "mode": "demo" if is_demo_mode() else "live",
    }


@app.get("/api/openapi.json", include_in_schema=False)
def protected_openapi(
    _: str | None = Depends(get_current_user) if settings.demo_mode == "false" else None,
) -> JSONResponse:
    return JSONResponse(app.openapi())


@app.get("/api/docs", include_in_schema=False)
def protected_docs(
    _: str | None = Depends(get_current_user) if settings.demo_mode == "false" else None,
) -> HTMLResponse:
    return get_swagger_ui_html(openapi_url="/api/openapi.json", title="MI9 Control API")


app.include_router(auth.router)
app.include_router(system.router)
app.include_router(docker.router)
app.include_router(coolify.router)
app.include_router(projects.router)
app.include_router(workloads.router)
app.include_router(ai.router)
app.include_router(ops.router)
app.include_router(terminal.router)
app.include_router(files.router)
app.include_router(processes.router)
app.include_router(alerts.router)
app.include_router(platform.router)
app.include_router(agent.router)
app.include_router(security.router)


def _resolve_static_dir() -> Path | None:
    candidates: list[Path] = []
    if settings.static_dir:
        p = Path(settings.static_dir)
        if not p.is_absolute():
            p = (PROJECT_ROOT / p).resolve()
        candidates.append(p)
    candidates.extend(
        [
            Path("/app/static"),
            PROJECT_ROOT / "frontend" / "dist",
        ]
    )
    for cand in candidates:
        if (cand / "index.html").exists():
            return cand
    return None


_static_dir = _resolve_static_dir()
if _static_dir is not None:
    assets_dir = _static_dir / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str) -> FileResponse:
        if full_path.startswith("api/") or full_path == "api" or full_path.startswith("ws/"):
            raise HTTPException(status_code=404, detail="Endpoint non trovato")
        candidate = _static_dir / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_static_dir / "index.html")
