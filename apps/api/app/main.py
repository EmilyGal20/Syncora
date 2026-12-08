import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
import jwt
from sqlalchemy import select, text

from .bootstrap import bootstrap_production_admin
from .seed import ensure_platform_grants
from .config import get_settings
from .production import assert_production_safe
from .database import Base, SessionLocal, engine
from .models import RefreshToken, User
from .security import decode_access_token, hash_token
from .install_prompt import ensure_install_prompt_column
from .system_notifications import ensure_system_notifications_column
from .infrastructure.mongodb import mongo
from .infrastructure.mongodb.migration import migrate_compatibility_documents
from .access_control import OPEN_PATHS, gate_decision, load_settings, private_session_open, request_is_local
from .routers import auth, band, bookings, collaboration, core, notes, operations, phase2, platform, requests_support, system_notifications
from .seed import seed

settings = get_settings()
logger = logging.getLogger("syncora")


@asynccontextmanager
async def lifespan(_: FastAPI):
    assert_production_safe(settings)
    if settings.environment in {"production", "local"}:
        async with SessionLocal() as db:
            await bootstrap_production_admin(db)
    await mongo.connect()
    if settings.environment == "development" or settings.app_mode:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await connection.run_sync(ensure_install_prompt_column)
            await connection.run_sync(ensure_system_notifications_column)
        async with SessionLocal() as db:
            await seed(db)
            await migrate_compatibility_documents(db)
    async with SessionLocal() as db:
        await ensure_platform_grants(db)
    yield
    await mongo.close()


app = FastAPI(title="Syncora API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",")],
    allow_origin_regex=settings.cors_origin_regex if settings.environment == "development" or settings.app_mode else None,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
@app.middleware("http")
async def enforce_visibility(request: Request, call_next):
    path = request.url.path
    peer = request.client.host if request.client else ""
    loopback = request_is_local(peer, request.headers.get("host"), request.headers.get("x-forwarded-for"))
    async with SessionLocal() as db:
        row = await load_settings(db)
        if row.visibility_mode == "local" and not loopback:
            return JSONResponse(status_code=403, content={"detail": "Syncora is in local-only mode on this computer."})
        if request.method == "OPTIONS" or not path.startswith("/api/") or path in OPEN_PATHS:
            return await call_next(request)
        platform_admin = await _bearer_platform_admin(db, request.headers.get("authorization"))
        if not platform_admin and path.startswith("/api/v1/auth/"):
            platform_admin = await _refresh_platform_admin(db, request.cookies.get("syncora_refresh"))
        admitted = await private_session_open(db, request.cookies.get("syncora_private_access"))
        decision = gate_decision(
            mode=row.visibility_mode,
            maintenance=row.maintenance_enabled,
            admitted=admitted,
            platform_admin=platform_admin,
            loopback=loopback,
        )
        if decision == "allow":
            return await call_next(request)
        if decision == "maintenance":
            return JSONResponse(status_code=503, content={"detail": row.maintenance_message or "Syncora is temporarily unavailable for maintenance."})
        if decision == "local":
            return JSONResponse(status_code=403, content={"detail": "Syncora is in local-only mode on this computer."})
        return JSONResponse(status_code=403, content={"detail": row.private_access_message})


async def _bearer_platform_admin(db, header: str | None) -> bool:
    if not header or not header.lower().startswith("bearer "):
        return False
    try:
        payload = decode_access_token(header.split(" ", 1)[1])
    except jwt.PyJWTError:
        return False
    user = await db.get(User, payload.get("sub"))
    return bool(user and user.is_active and user.is_platform_admin)


async def _refresh_platform_admin(db, raw: str | None) -> bool:
    if not raw:
        return False
    saved = await db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw), RefreshToken.revoked_at.is_(None)))
    if not saved:
        return False
    user = await db.get(User, saved.user_id)
    return bool(user and user.is_active and user.is_platform_admin)


if settings.environment == "production":
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[host.strip() for host in settings.trusted_hosts.split(",") if host.strip()],
    )


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN" if settings.app_mode else "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if settings.environment == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    logger.exception("unhandled error")
    return JSONResponse(status_code=500, content={"detail": "An unexpected server error occurred"})


@app.get("/health", tags=["system"])
async def health():
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:
        if settings.environment == "production":
            return JSONResponse(status_code=503, content={"status": "unhealthy", "service": "syncora-api"})
        return JSONResponse(
            status_code=503, content={"status": "unhealthy", "service": "syncora-api", "database": "unavailable"}
        )
    if settings.environment == "production":
        return {"status": "healthy", "service": "syncora-api"}
    return {
        "status": "healthy" if (settings.app_mode or mongo.available) else "degraded",
        "service": "syncora-api",
        "database": "connected",
        "mongodb": "disabled" if settings.app_mode else ("connected" if mongo.available else "unavailable"),
        "audit": "configured",
        "realtime": "available",
    }


app.include_router(auth.router, prefix="/api/v1")
app.include_router(core.router, prefix="/api/v1")
app.include_router(phase2.router, prefix="/api/v1")
app.include_router(platform.router, prefix="/api/v1")
app.include_router(band.router, prefix="/api/v1")
app.include_router(collaboration.router, prefix="/api/v1")
app.include_router(requests_support.router, prefix="/api/v1")
app.include_router(notes.router, prefix="/api/v1")
app.include_router(bookings.router, prefix="/api/v1")
app.include_router(system_notifications.router, prefix="/api/v1")
app.include_router(operations.router, prefix="/api/v1")

WEB_DIST = Path(__file__).resolve().parents[3] / "apps" / "web" / "dist"


def _app_file(full_path: str):
    if not settings.app_mode or not WEB_DIST.exists():
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    if full_path.startswith("api/") or full_path in {"health", "docs", "openapi.json", "redoc"}:
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    root = WEB_DIST.resolve()
    candidate = (WEB_DIST / full_path).resolve() if full_path else root / "index.html"
    try:
        candidate.relative_to(root)
    except ValueError:
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    if candidate.is_file():
        return FileResponse(candidate)
    return FileResponse(root / "index.html")


@app.get("/", include_in_schema=False)
async def app_root():
    return _app_file("")


@app.get("/{full_path:path}", include_in_schema=False)
async def app_shell(full_path: str):
    return _app_file(full_path)