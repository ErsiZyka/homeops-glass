"""FastAPI application entrypoint serving API, WebSockets, and built SPA."""

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import PROJECT_ROOT, get_settings
from app.routers import (
    ai,
    auth,
    coolify,
    docker,
    ops,
    projects,
    system,
    terminal,
    workloads,
)
from app.services.system_monitor import is_demo_mode

settings = get_settings()

app = FastAPI(
    title="MI9 Control API",
    version="1.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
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


app.include_router(auth.router)
app.include_router(system.router)
app.include_router(docker.router)
app.include_router(coolify.router)
app.include_router(projects.router)
app.include_router(workloads.router)
app.include_router(ai.router)
app.include_router(ops.router)
app.include_router(terminal.router)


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
