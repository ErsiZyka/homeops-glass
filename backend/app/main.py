"""FastAPI application entrypoint with security headers, CSRF, runtime docs guard, and safe SPA static."""

from contextlib import asynccontextmanager
import hmac
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.auth import COOKIE_NAME, CSRF_COOKIE_NAME, decode_access_token
from app.config import PROJECT_ROOT, Settings, get_settings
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
from app.services.system_monitor import (
    is_demo_mode,
    start_telemetry_collector,
    stop_telemetry_collector,
)

settings = get_settings()

_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_CSRF_EXEMPT_PATHS = {"/api/auth/login", "/api/auth/logout"}


@asynccontextmanager
async def lifespan(_: FastAPI):
    cfg = get_settings()
    cfg.validate_production_security()
    orchestrator.start_scheduler()
    start_telemetry_collector()
    try:
        yield
    finally:
        stop_telemetry_collector()
        orchestrator.shutdown_scheduler()


app = FastAPI(
    title="MI9 Control API",
    version="2.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


@app.middleware("http")
async def security_and_csrf_middleware(request: Request, call_next):
    cfg = get_settings()

    # Enforce Origin + double-submit CSRF token on cookie-authenticated mutations
    if request.method in _MUTATING_METHODS and request.url.path not in _CSRF_EXEMPT_PATHS:
        has_cookie_session = bool(request.cookies.get(COOKIE_NAME))
        has_header_auth = bool(
            request.headers.get("x-mi9-key") or request.headers.get("authorization")
        )
        if has_cookie_session and not has_header_auth:
            origin = (request.headers.get("origin") or "").strip().rstrip("/")
            referer = (request.headers.get("referer") or "").strip()
            host = (request.headers.get("host") or "").strip()
            allowed = {o.rstrip("/") for o in cfg.cors_origin_list}
            if host:
                allowed.add(f"http://{host}")
                allowed.add(f"https://{host}")
            if origin and origin not in allowed:
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"detail": "CSRF check fallito: Origin non consentita."},
                )
            if not origin and referer:
                parsed_ref = urlparse(referer)
                ref_origin = f"{parsed_ref.scheme}://{parsed_ref.netloc}" if parsed_ref.netloc else ""
                if ref_origin and ref_origin not in allowed:
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={"detail": "CSRF check fallito: Referer non consentito."},
                    )
            csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME) or ""
            csrf_header = request.headers.get("x-mi9-csrf") or ""
            if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"detail": "Token CSRF mancante o non valido (header X-MI9-CSRF)."},
                )

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self' data:; connect-src 'self' ws: wss:; "
        "object-src 'none'; frame-ancestors 'none'; base-uri 'self'",
    )
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-MI9-Key",
        "X-MI9-CSRF",
        "X-MI9-StepUp-Token",
        "X-MI9-Confirm",
    ],
)


def _require_auth_if_live(
    request: Request,
    cfg: Settings = Depends(get_settings),
) -> None:
    if is_demo_mode():
        return
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        auth_h = request.headers.get("authorization") or ""
        parts = auth_h.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1].strip()
    if not token or not decode_access_token(token, cfg):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticazione richiesta per consultare la documentazione API in live mode",
        )


@app.get("/api/health")
def health() -> dict[str, Any]:
    cfg = get_settings()
    return {
        "status": "ok",
        "server": cfg.server_name,
        "mode": "demo" if is_demo_mode() else "live",
    }


@app.get("/api/openapi.json", include_in_schema=False)
def protected_openapi(_: None = Depends(_require_auth_if_live)) -> JSONResponse:
    return JSONResponse(app.openapi())


@app.get("/api/docs", include_in_schema=False)
def protected_docs(_: None = Depends(_require_auth_if_live)) -> HTMLResponse:
    resp = get_swagger_ui_html(openapi_url="/api/openapi.json", title="HomeOps Glass API")
    # Swagger UI loads assets from jsDelivr and initializes via an inline <script>
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "img-src 'self' data: https://fastapi.tiangolo.com; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; frame-ancestors 'none'; base-uri 'self'"
    )
    return resp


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
    _static_root = _static_dir.resolve()
    assets_dir = _static_root / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str) -> FileResponse:
        if full_path.startswith("api/") or full_path == "api" or full_path.startswith("ws/"):
            raise HTTPException(status_code=404, detail="Endpoint non trovato")
        candidate = (_static_root / full_path).resolve()
        if not candidate.is_relative_to(_static_root):
            raise HTTPException(status_code=403, detail="Accesso negato")
        if full_path and candidate.is_file() and not candidate.is_symlink():
            return FileResponse(candidate)
        return FileResponse(_static_root / "index.html")
