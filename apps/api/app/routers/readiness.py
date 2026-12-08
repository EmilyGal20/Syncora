import shutil
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record_audit
from ..config import get_settings
from ..database import get_db
from ..dependencies import require_platform
from ..infrastructure.mongodb import mongo
from ..models import AlertEvent, BackupRecord, User
from ..readiness import build_checklist, host_metrics
from ..recovery import issue_recovery_code

router = APIRouter(prefix="/platform/operations", tags=["operations"])
settings = get_settings()


def _configured_secret(value: str) -> bool:
    return bool(value.strip()) and "replace-with" not in value.lower()


@router.get("")
async def overview(user: User = Depends(require_platform("platform.domain.view")), db: AsyncSession = Depends(get_db)):
    database = "connected"
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        database = "unavailable"
    audit = "unavailable"
    try:
        async with httpx.AsyncClient(timeout=2) as client:
            response = await client.get(f"{settings.audit_service_url}/health")
            audit = "connected" if response.status_code == 200 else "unavailable"
    except httpx.HTTPError:
        audit = "unavailable"
    facts = {
        "github_configured": _configured_secret(settings.github_token),
        "github_connected": False,
        "github_verified": False,
        "deploy_enabled": settings.deploy_enabled,
        "email_configured": settings.email_enabled and settings.email_provider == "graph",
        "email_enabled": settings.email_enabled,
        "agent_online": False,
        "has_admin": user.is_platform_admin,
        "bootstrap_configured": _configured_secret(settings.bootstrap_admin_password),
        "dns_verified": False,
        "https_verified": False,
    }
    backups = (await db.scalars(select(BackupRecord).order_by(BackupRecord.created_at.desc()).limit(10))).all()
    alerts = (await db.scalars(select(AlertEvent).order_by(AlertEvent.created_at.desc()).limit(10))).all()
    return {
        "environment": settings.environment,
        "affects_production": settings.environment == "production",
        "production_publishing_url": "https://app.syncora.life/platform/publishing",
        "checklist": build_checklist(facts),
        "configuration": {
            "domain": {"status": "verification_pending", "value": "syncora.life"},
            "github": {"status": "verification_pending" if facts["github_configured"] else "not_configured", "repository": settings.github_repository},
            "webhook": {"status": "configured" if _configured_secret(settings.github_webhook_secret) else "not_configured"},
            "deploy": {"status": "configured" if settings.deploy_enabled else "not_configured"},
            "email": {"status": "configured" if facts["email_configured"] else "not_configured", "sender": settings.graph_sender, "alias": settings.email_from, "enabled": settings.email_enabled},
            "staging": {"status": "not_configured", "domain": "staging.syncora.life"},
            "backup": {"status": "not_verified", "retention_days": 14},
            "monitoring": {"status": "not_configured"},
        },
        "health": {
            **host_metrics(),
            "database": database,
            "mongodb": "connected" if mongo.available else "unavailable",
            "audit": audit,
            "api": "running",
            "websocket": "available",
            "checked_at": datetime.now(UTC).isoformat(),
        },
        "backups": [{"id": item.id, "status": item.status, "detail": item.detail, "created_at": item.created_at} for item in backups],
        "alerts": [{"message": item.message, "created_at": item.created_at} for item in alerts],
    }


@router.post("/github/test")
async def test_github(_: User = Depends(require_platform("platform.repository.view"))):
    if not _configured_secret(settings.github_token):
        return {"connected": False, "status": "not_configured"}
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                f"https://api.github.com/repos/{settings.github_repository}",
                headers={"Authorization": f"Bearer {settings.github_token}", "Accept": "application/vnd.github+json"},
            )
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPError as exc:
        return {"connected": False, "status": "requires_attention", "reason": type(exc).__name__}
    return {"connected": True, "status": "connected", "private": payload.get("private"), "default_branch": payload.get("default_branch")}


@router.post("/recovery-codes", status_code=201)
async def rotate_recovery(user: User = Depends(require_platform("platform.environments.manage")), db: AsyncSession = Depends(get_db)):
    raw = await issue_recovery_code(db)
    await record_audit(user, "platform.recovery.rotated", "recovery_code", user.id, {})
    return {"code": raw, "expires_in_hours": 24}


@router.post("/backups", status_code=201)
async def request_backup(user: User = Depends(require_platform("platform.environments.manage")), db: AsyncSession = Depends(get_db)):
    if settings.environment != "production":
        record = BackupRecord(status="not_run", detail="Production backups run on the server. This development request did not copy or change any database.", created_by=user.id)
        db.add(record)
        await db.commit()
        return {"status": record.status, "detail": record.detail}
    script = shutil.which("bash")
    if not script:
        record = BackupRecord(status="unavailable", detail="bash is not available, so deploy/backup.sh was not started.", created_by=user.id)
        db.add(record)
        await db.commit()
        return {"status": record.status, "detail": record.detail}
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[4]
    completed = subprocess.run([script, str(root / "deploy" / "backup.sh")], cwd=root, capture_output=True, text=True, timeout=600, check=False)
    status = "completed" if completed.returncode == 0 else "failed"
    detail = (completed.stdout or completed.stderr or "backup finished")[-500:]
    record = BackupRecord(status=status, detail=detail, created_by=user.id)
    db.add(record)
    await db.commit()
    await record_audit(user, "platform.backup.requested", "backup", record.id, {"status": status})
    return {"status": status, "detail": detail}


@router.post("/email/test")
async def test_email(user: User = Depends(require_platform("platform.environments.manage"))):
    from ..email_delivery import send_email

    if not settings.email_enabled:
        raise HTTPException(status_code=409, detail="Email is disabled. No message was sent.")
    try:
        sent = await send_email(settings.email_support, "Syncora email test", "This is a configuration test from the platform administrator.")
    except Exception as exc:
        await record_audit(user, "platform.email.test_failed", "email", user.id, {"error": type(exc).__name__})
        raise HTTPException(status_code=502, detail="The email provider rejected the test.") from exc
    return {"sent": sent}
