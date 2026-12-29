"""SUTRA FastAPI application: security middleware, routers and single-port SPA serving."""
from __future__ import annotations

import json
import logging
import mimetypes
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import database as db
from . import jobs
from .bootstrap_users import ensure_users
from .config import ROOT, get_settings
from .pipeline import bootstrap
from .routes import auth as auth_routes
from .routes import core as core_routes
from .routes import integrations as integration_routes
from .routes import sales as sales_routes
from .routes import site as site_routes
from .security import client_ip, limiter

DIST = ROOT / "frontend" / "dist"
STATIC_EXT = (".js", ".css", ".png", ".svg", ".map", ".ico", ".woff2", ".woff", ".ttf", ".jpg", ".jpeg", ".webp", ".json", ".txt")


# ============================================================================ structured logging
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"), "level": record.levelname, "logger": record.name,
               "msg": record.getMessage()}
        for k in ("request_id", "method", "path", "status", "ms", "ip", "user"):
            if hasattr(record, k):
                out[k] = getattr(record, k)
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False)


def configure_logging() -> None:
    root = logging.getLogger("sutra")
    if root.handlers:
        return
    h = logging.StreamHandler()
    h.setFormatter(JsonFormatter())
    root.addHandler(h)
    root.setLevel(logging.INFO)
    root.propagate = False


configure_logging()
log = logging.getLogger("sutra.http")


# ============================================================================ app
@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    if s.is_production:
        problems = []
        if not s.cookie_secure:
            problems.append("SUTRA_COOKIE_SECURE must be true in production (HTTPS)")
        if s.is_sqlite:
            problems.append("Use PostgreSQL (DATABASE_URL) in production")
        if not s.admin_password and not Path(ROOT / "data" / "initial-admin-password.txt").exists():
            logging.getLogger("sutra").warning("SUTRA_ADMIN_PASSWORD not set; a generated password will be written to data/")
        if problems:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))
    if s.auto_migrate:
        db.migrate()
    conn = db.connect()
    try:
        bootstrap(conn)
        ensure_users(conn)
    finally:
        conn.close()
    jobs.start()
    yield
    jobs.stop()


def fix_mime_types() -> None:
    """Windows reads file types from the registry, where .js is sometimes text/plain. With nosniff that is a blank page."""
    for ext, kind in ((".js", "text/javascript"), (".css", "text/css"), (".svg", "image/svg+xml"), (".woff2", "font/woff2"),
                      (".json", "application/json"), (".webmanifest", "application/manifest+json")):
        mimetypes.add_type(kind, ext)


fix_mime_types()
app = FastAPI(title="SUTRA: Customer Knowledge Graph & Sales Intelligence", version="2.0.0", lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)

_cors = get_settings().cors_origins
if _cors:  # same-origin SPA needs no CORS; only list extra trusted front-ends explicitly
    app.add_middleware(CORSMiddleware, allow_origins=_cors, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Content-Type", "X-CSRF-Token"])

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; font-src 'self' data:; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'")


@app.middleware("http")
async def security_and_logging(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    start = time.perf_counter()
    path = request.url.path
    s = get_settings()
    if path.startswith("/api/") and not path.startswith(("/api/health", "/api/webhooks/")):
        if not limiter.hit(f"api:{client_ip(request)}", s.rate_limit_per_minute):
            return JSONResponse({"detail": "Rate limit exceeded. Slow down and retry shortly."}, status_code=429,
                                headers={"Retry-After": "30", "X-Request-ID": rid})
    cl = request.headers.get("content-length")
    max_body = (s.max_upload_mb + 1) * 1024 * 1024
    if cl and cl.isdigit() and int(cl) > max_body:
        return JSONResponse({"detail": "Request body too large"}, status_code=413, headers={"X-Request-ID": rid})
    try:
        response = await call_next(request)
    except Exception:
        logging.getLogger("sutra.http").exception("Unhandled error", extra={"request_id": rid, "path": path})
        response = JSONResponse({"detail": "Internal error. Quote this reference to an administrator.", "request_id": rid},
                                status_code=500)
    ms = round((time.perf_counter() - start) * 1000, 1)
    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if path.startswith("/api/docs"):
        pass  # Swagger UI loads its own assets from a CDN
    else:
        response.headers["Content-Security-Policy"] = CSP
    if s.cookie_secure:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if path.startswith("/api/") and path != "/api/health":
        user = getattr(request.state, "user", None)
        log.info("request", extra={"request_id": rid, "method": request.method, "path": path, "status": response.status_code,
                                   "ms": ms, "ip": client_ip(request), "user": getattr(user, "id", None)})
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errs = [{"field": ".".join(str(x) for x in e.get("loc", [])[1:]), "message": e.get("msg")} for e in exc.errors()][:20]
    return JSONResponse({"detail": "Invalid request: " + "; ".join(f"{e['field']}: {e['message']}" for e in errs[:3]),
                         "errors": errs}, status_code=422)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


app.include_router(auth_routes.router)
app.include_router(auth_routes.users_router)
app.include_router(core_routes.router)
app.include_router(sales_routes.router)
app.include_router(site_routes.router)
app.include_router(integration_routes.router)
app.include_router(integration_routes.public)

# ============================================================================ single-port SPA serving
if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(DIST / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def spa(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        raise HTTPException(404, "API route not found")
    target = (DIST / full_path).resolve()
    if full_path and target.is_file() and DIST.resolve() in target.parents:
        return FileResponse(str(target))
    if full_path.lower().endswith(STATIC_EXT):
        raise HTTPException(404, "Static asset not found")
    index = DIST / "index.html"
    if not index.is_file():
        return JSONResponse({"detail": "Frontend not built. Run `cd frontend && npm install && npm run build`.", "api": "/api/health"},
                            status_code=503)
    return FileResponse(str(index))
