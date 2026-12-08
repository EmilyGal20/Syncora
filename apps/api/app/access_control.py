"""Private-access decisions. Public mode and private mode both keep the server online."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import PlatformSettings, PrivateAccessLink, PrivateAccessSession
from .release_policy import link_status
from .security import hash_token

OPEN_PATHS = {
    "/health",
    "/api/v1/access/gate",
    "/api/v1/access/redeem",
    "/api/v1/access/recover",
    "/api/v1/version",
    "/api/v1/webhooks/github",
    "/api/v1/platform/control/mode",
}
_cache: dict = {"at": 0.0, "mode": None, "maintenance": None}


def default_mode() -> str:
    environment = get_settings().environment
    if environment == "production":
        return "private"
    if environment == "local":
        return "local"
    return "public"


def request_is_local(peer: str | None, host_header: str | None, forwarded_for: str | None = None) -> bool:
    """Loopback peer plus a loopback Host. X-Forwarded-For is ignored."""
    del forwarded_for
    if (peer or "").lower() not in {"127.0.0.1", "::1"}:
        return False
    raw = (host_header or "").split(",")[0].strip()
    name = raw[1:].split("]", 1)[0].lower() if raw.startswith("[") else raw.split(":", 1)[0].lower()
    return name in {"localhost", "127.0.0.1", "::1"}


async def load_settings(db: AsyncSession) -> PlatformSettings:
    row = await db.get(PlatformSettings, "platform")
    if row:
        return row
    row = PlatformSettings(
        id="platform",
        visibility_mode=default_mode(),
        private_access_message="Syncora is currently operating in private access mode. An authorized invitation is required to access the platform.",
    )
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await db.get(PlatformSettings, "platform")
        if existing:
            return existing
        raise
    await db.refresh(row)
    return row


async def private_session_open(db: AsyncSession, raw: str | None) -> bool:
    if not raw:
        return False
    saved = await db.scalar(select(PrivateAccessSession).where(PrivateAccessSession.token_hash == hash_token(raw)))
    now = datetime.now(UTC)
    if not saved or saved.revoked_at or saved.expires_at.replace(tzinfo=UTC) <= now:
        return False
    if not saved.link_id:
        return True
    link = await db.get(PrivateAccessLink, saved.link_id)
    return bool(link) and link_status(link, now) == "active"


def gate_decision(*, mode: str, maintenance: bool, admitted: bool, platform_admin: bool, loopback: bool = True) -> str:
    if mode == "local" and not loopback:
        return "local"
    if platform_admin:
        return "allow"
    if maintenance:
        return "maintenance"
    if mode in {"public", "local"} or admitted:
        return "allow"
    return "private"


def session_expiry(hours: int = 12) -> datetime:
    return datetime.now(UTC) + timedelta(hours=hours)
