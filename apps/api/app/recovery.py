"""Single-use recovery codes. The raw code is never logged."""

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import RecoveryCode
from .security import hash_token


async def consume_recovery_code(db: AsyncSession, raw: str) -> bool:
    token = raw.strip()
    if len(token) < 16:
        return False
    digest = hash_token(token)
    now = datetime.now(UTC)
    saved = await db.scalar(select(RecoveryCode).where(RecoveryCode.code_hash == digest))
    if saved:
        if saved.used_at or saved.revoked_at or (saved.expires_at and saved.expires_at.replace(tzinfo=UTC) <= now):
            return False
        saved.used_at = now
        await db.commit()
        return True
    configured = get_settings().platform_recovery_code
    if not configured or not secrets.compare_digest(token, configured):
        return False
    db.add(RecoveryCode(code_hash=digest, used_at=now, created_at=now))
    await db.commit()
    return True


async def issue_recovery_code(db: AsyncSession, hours: int = 24) -> str:
    raw = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    unused = (await db.scalars(select(RecoveryCode).where(RecoveryCode.used_at.is_(None), RecoveryCode.revoked_at.is_(None)))).all()
    for item in unused:
        item.revoked_at = now
    db.add(RecoveryCode(code_hash=hash_token(raw), expires_at=now + timedelta(hours=hours), created_at=now))
    await db.commit()
    return raw
