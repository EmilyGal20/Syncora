import json
import secrets
import socket
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..access_control import load_settings, private_session_open, session_expiry
from ..audit import record_audit
from ..config import get_settings
from ..database import get_db
from ..dependencies import require_platform
from ..models import (
    DeploymentRun,
    DevelopmentAgent,
    PrivateAccessLink,
    PrivateAccessSession,
    PrivateAccessUse,
    ReleaseRecord,
    RepositorySnapshot,
    User,
    WebhookDelivery,
)
from ..realtime import realtime_hub
from ..release_policy import (
    approval_is_current,
    public_release_allowed,
    deployment_lock_held,
    link_status,
    parse_version,
    rollback_allowed,
    suggest_version,
    sync_status,
    valid_sha,
    verify_github_signature,
)
import jwt

from ..security import decode_access_token, hash_token, new_refresh_token, verify_password

router = APIRouter(tags=["operations"])
settings = get_settings()


class VisibilityChange(BaseModel):
    mode: str
    password: str = ""
    message: str = ""


class MaintenanceChange(BaseModel):
    enabled: bool
    password: str
    message: str = ""
    until: datetime | None = None


class LinkCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    organization_id: str | None = None
    user_id: str | None = None
    expires_at: datetime | None = None
    max_uses: int | None = Field(default=None, ge=1)


class RedeemBody(BaseModel):
    token: str


class ReleaseCreate(BaseModel):
    version: str
    title: str = Field(min_length=1, max_length=200)
    notes: str = ""
    release_type: str
    commit_sha: str


class ReleaseAction(BaseModel):
    password: str
    commit_sha: str = ""


class AgentReport(BaseModel):
    branch: str
    commit_sha: str
    dirty: bool
    ahead: int = 0
    behind: int = 0
    changed_files: int = 0


def _public_version_payload(release: ReleaseRecord | None) -> dict:
    return {
        "version": release.version if release else None,
        "environment": settings.environment,
        "published": bool(release),
    }


async def _published(db: AsyncSession) -> ReleaseRecord | None:
    return await db.scalar(select(ReleaseRecord).where(ReleaseRecord.status == "published").order_by(ReleaseRecord.published_at.desc()))


async def _confirm(user: User, password: str) -> None:
    if not verify_password(password, user.password_hash):
        raise HTTPException(status_code=401, detail="Password confirmation failed")


def _app_origin() -> str:
    return (settings.public_app_url or "http://localhost:8600").rstrip("/")


@router.get("/version")
async def version(db: AsyncSession = Depends(get_db)):
    return _public_version_payload(await _published(db))


@router.get("/access/gate")
async def gate(request: Request, db: AsyncSession = Depends(get_db)):
    row = await load_settings(db)
    admitted = row.visibility_mode == "public" or await private_session_open(db, request.cookies.get("syncora_private_access"))
    release = await _published(db)
    administrator = False
    header = request.headers.get("authorization")
    if header and header.lower().startswith("bearer "):
        try:
            payload = decode_access_token(header.split(" ", 1)[1])
            account = await db.get(User, payload.get("sub"))
            administrator = bool(account and account.is_active and account.is_platform_admin)
        except jwt.PyJWTError:
            administrator = False
    return {
        "environment": settings.environment,
        "affects_production": settings.environment == "production",
        "visibility": row.visibility_mode,
        "maintenance": row.maintenance_enabled,
        "message": row.private_access_message,
        "maintenance_message": row.maintenance_message,
        "admitted": admitted or administrator,
        "administrator": administrator,
        "version": release.version if release else None,
        "production_verified": settings.environment == "production" and bool(release),
    }


@router.post("/access/redeem")
async def redeem(body: RedeemBody, response: Response, db: AsyncSession = Depends(get_db)):
    digest = hash_token(body.token.strip())
    link = await db.scalar(select(PrivateAccessLink).where(PrivateAccessLink.token_hash == digest))
    now = datetime.now(UTC)
    if not link or link_status(link, now) != "active":
        if link:
            db.add(PrivateAccessUse(link_id=link.id, outcome=link_status(link, now)))
            await db.commit()
        raise HTTPException(status_code=403, detail="Private access link is not valid")
    raw, digest_session = new_refresh_token()
    link.use_count += 1
    link.last_used_at = now
    db.add(PrivateAccessSession(link_id=link.id, token_hash=digest_session, expires_at=session_expiry()))
    db.add(PrivateAccessUse(link_id=link.id, outcome="accepted"))
    await db.commit()
    response.set_cookie(
        "syncora_private_access",
        raw,
        httponly=True,
        secure=settings.environment == "production",
        samesite="lax",
        path="/",
        max_age=12 * 3600,
    )
    return {"admitted": True}


@router.post("/access/recover")
async def recover(body: RedeemBody, response: Response, db: AsyncSession = Depends(get_db)):
    configured = settings.platform_recovery_code
    if not configured or not secrets.compare_digest(body.token, configured):
        raise HTTPException(status_code=404, detail="Not found")
    raw, digest_session = new_refresh_token()
    db.add(PrivateAccessSession(link_id=None, token_hash=digest_session, expires_at=session_expiry(1)))
    await db.commit()
    response.set_cookie("syncora_private_access", raw, httponly=True, secure=settings.environment == "production", samesite="lax", path="/", max_age=3600)
    return {"admitted": True}


@router.get("/platform/website")
async def website(user: User = Depends(require_platform("platform.website.view")), db: AsyncSession = Depends(get_db)):
    row = await load_settings(db)
    links = (await db.scalars(select(PrivateAccessLink).order_by(PrivateAccessLink.created_at.desc()))).all()
    return {
        "environment": settings.environment,
        "affects_production": settings.environment == "production",
        "visibility": row.visibility_mode,
        "maintenance": row.maintenance_enabled,
        "maintenance_manual": row.maintenance_manual,
        "maintenance_message": row.maintenance_message,
        "maintenance_until": row.maintenance_until,
        "message": row.private_access_message,
        "updated_at": row.updated_at,
        "links": [_link_json(item) for item in links],
        "addresses": {
            "local_production": "http://127.0.0.1:8700",
            "development": "http://127.0.0.1:8600",
            "public_domain": "https://app.syncora.life",
        },
    }


def _mode_file() -> Path:
    return Path(__file__).resolve().parents[4] / "runtime" / "operating-mode"


def _write_mode(mode: str) -> None:
    path = _mode_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(mode, encoding="utf-8")


def _tcp(host: str, port: int, timeout: float = 2) -> bool:
    try:
        with socket.create_connection((host, port), timeout):
            return True
    except OSError:
        return False


@router.get("/platform/website/connectivity")
async def connectivity(_: User = Depends(require_platform("platform.domain.view")), db: AsyncSession = Depends(get_db)):
    row = await load_settings(db)
    database = "connected"
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        database = "unavailable"
    internet = _tcp("1.1.1.1", 443)
    domain = {"checked": False, "reason": "No internet connection"} if not internet else _resolve("syncora.life")
    github = await _github_head()
    published = await _published(db)
    checked_at = datetime.now(UTC).isoformat()
    successful = database == "connected" and _tcp("127.0.0.1", 8710, 0.4)
    stamp = _mode_file().parent / "last-connectivity.txt"
    last_success = stamp.read_text(encoding="utf-8").strip() if stamp.exists() else None
    if successful:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(checked_at, encoding="utf-8")
        last_success = checked_at
    return {
        "configured_mode": row.visibility_mode,
        "maintenance": row.maintenance_enabled,
        "local_app": _tcp("127.0.0.1", 8700, 0.5),
        "database": database,
        "internet": internet,
        "cloudflare": _cloudflare(),
        "github": {"configured": bool(settings.github_token), "verified": bool(github.get("connected")), "reason": github.get("reason")},
        "domain": domain,
        "deploy_enabled": settings.deploy_enabled,
        "published_version": published.version if published else None,
        "published_origin": published.origin if published else None,
        "checked_at": checked_at,
        "last_successful_check": last_success,
    }


def _resolve(host: str) -> dict:
    try:
        addresses = sorted({item[4][0] for item in socket.getaddrinfo(host, 443)})
        return {"checked": True, "addresses": addresses}
    except OSError as exc:
        return {"checked": True, "error": type(exc).__name__}


def _cloudflare() -> dict:
    import shutil
    import subprocess

    if not shutil.which("cloudflared"):
        return {"state": "not_configured"}
    try:
        completed = subprocess.run(["tasklist", "/FI", "IMAGENAME eq cloudflared.exe"], capture_output=True, text=True, timeout=5, check=False)
        running = "cloudflared.exe" in completed.stdout.lower()
    except OSError:
        return {"state": "installed", "running": False}
    return {"state": "running" if running else "stopped"}


def _link_json(link: PrivateAccessLink) -> dict:
    return {
        "id": link.id,
        "name": link.name,
        "prefix": link.token_prefix,
        "organization_id": link.organization_id,
        "user_id": link.user_id,
        "created_at": link.created_at,
        "expires_at": link.expires_at,
        "last_used_at": link.last_used_at,
        "use_count": link.use_count,
        "max_uses": link.max_uses,
        "status": link_status(link),
        "created_by": link.created_by,
    }


@router.post("/platform/control/mode")
async def control_mode(body: VisibilityChange, request: Request, db: AsyncSession = Depends(get_db)):
    from ..access_control import request_is_local

    expected = __import__("os").environ.get("LOCAL_CONTROL_TOKEN", "")
    supplied = request.headers.get("x-syncora-local-control", "")
    peer = request.client.host if request.client else ""
    if not expected or not request_is_local(peer, request.headers.get("host"), request.headers.get("x-forwarded-for")) or not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=404, detail="Not found")
    if body.mode not in {"public", "private", "local"}:
        raise HTTPException(status_code=422, detail="Mode must be public, private, or local")
    row = await load_settings(db)
    previous = row.visibility_mode
    row.visibility_mode = body.mode
    row.updated_at = datetime.now(UTC)
    await db.commit()
    _write_mode(body.mode)
    return {"previous": previous, "visibility": row.visibility_mode}


@router.patch("/platform/website/visibility")
async def change_visibility(body: VisibilityChange, user: User = Depends(require_platform("platform.website.visibility.manage")), db: AsyncSession = Depends(get_db)):
    if body.mode not in {"public", "private", "local"}:
        raise HTTPException(status_code=422, detail="Mode must be public, private, or local")
    await _confirm(user, body.password)
    row = await load_settings(db)
    previous = row.visibility_mode
    row.visibility_mode = body.mode
    if body.message.strip():
        row.private_access_message = body.message.strip()
    row.updated_at = datetime.now(UTC)
    row.updated_by = user.id
    if body.mode == "private":
        await _revoke_sessions(db)
    await db.commit()
    _write_mode(body.mode)
    await record_audit(user, "platform.visibility.changed", "platform_settings", row.id, {"previous": previous, "mode": body.mode, "environment": settings.environment})
    if body.mode == "private" or row.maintenance_enabled:
        await realtime_hub.close_except({user.id})
    return {"visibility": row.visibility_mode, "environment": settings.environment, "affects_production": settings.environment == "production"}


@router.patch("/platform/website/maintenance")
async def change_maintenance(body: MaintenanceChange, user: User = Depends(require_platform("platform.website.maintenance.manage")), db: AsyncSession = Depends(get_db)):
    await _confirm(user, body.password)
    row = await load_settings(db)
    row.maintenance_enabled = body.enabled
    row.maintenance_manual = body.enabled
    row.maintenance_message = body.message
    row.maintenance_until = body.until
    row.updated_at = datetime.now(UTC)
    row.updated_by = user.id
    await db.commit()
    await record_audit(user, "platform.maintenance.changed", "platform_settings", row.id, {"enabled": body.enabled})
    if body.enabled:
        await realtime_hub.close_except({user.id})
    return {"maintenance": row.maintenance_enabled, "visibility": row.visibility_mode}


async def _revoke_sessions(db: AsyncSession) -> None:
    now = datetime.now(UTC)
    sessions = (await db.scalars(select(PrivateAccessSession).where(PrivateAccessSession.revoked_at.is_(None)))).all()
    for item in sessions:
        item.revoked_at = now


@router.post("/platform/access-links", status_code=201)
async def create_link(body: LinkCreate, user: User = Depends(require_platform("platform.access_links.create")), db: AsyncSession = Depends(get_db)):
    raw = secrets.token_urlsafe(32)
    link = PrivateAccessLink(
        name=body.name.strip(),
        token_hash=hash_token(raw),
        token_prefix=raw[:6],
        organization_id=body.organization_id,
        user_id=body.user_id,
        expires_at=body.expires_at,
        max_uses=body.max_uses,
        created_by=user.id,
    )
    db.add(link)
    await db.commit()
    await record_audit(user, "platform.access_link.created", "private_access_link", link.id, {"name": link.name})
    return {**_link_json(link), "url": f"{_app_origin()}/access#token={raw}"}


@router.post("/platform/access-links/{link_id}/revoke")
async def revoke_link(link_id: str, user: User = Depends(require_platform("platform.access_links.revoke")), db: AsyncSession = Depends(get_db)):
    link = await db.get(PrivateAccessLink, link_id)
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    now = datetime.now(UTC)
    link.revoked_at = now
    sessions = (await db.scalars(select(PrivateAccessSession).where(PrivateAccessSession.link_id == link.id, PrivateAccessSession.revoked_at.is_(None)))).all()
    for item in sessions:
        item.revoked_at = now
    await db.commit()
    await record_audit(user, "platform.access_link.revoked", "private_access_link", link.id, {})
    return _link_json(link)


@router.post("/platform/access-links/{link_id}/deactivate")
async def deactivate_link(link_id: str, user: User = Depends(require_platform("platform.access_links.edit")), db: AsyncSession = Depends(get_db)):
    link = await db.get(PrivateAccessLink, link_id)
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    link.inactive = True
    await db.commit()
    return _link_json(link)


@router.get("/platform/access-links/{link_id}/uses")
async def link_uses(link_id: str, _: User = Depends(require_platform("platform.access_logs.view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(PrivateAccessUse).where(PrivateAccessUse.link_id == link_id).order_by(PrivateAccessUse.used_at.desc()))).all()
    return [{"used_at": row.used_at, "outcome": row.outcome} for row in rows]


@router.get("/platform/publishing")
async def publishing(_: User = Depends(require_platform("platform.publishing.view")), db: AsyncSession = Depends(get_db)):
    published = await _published(db)
    releases = (await db.scalars(select(ReleaseRecord).order_by(ReleaseRecord.created_at.desc()))).all()
    runs = (await db.scalars(select(DeploymentRun).order_by(DeploymentRun.started_at.desc()).limit(20))).all()
    agent = await db.scalar(select(DevelopmentAgent).where(DevelopmentAgent.revoked_at.is_(None)).order_by(DevelopmentAgent.last_seen_at.desc()))
    snapshot = None
    if agent:
        snapshot = await db.scalar(select(RepositorySnapshot).where(RepositorySnapshot.agent_id == agent.id).order_by(RepositorySnapshot.reported_at.desc()))
    online = bool(agent and agent.last_seen_at and (datetime.now(UTC) - agent.last_seen_at.replace(tzinfo=UTC)).total_seconds() < 120)
    remote = await _github_head()
    deployed = published.commit_sha if published else None
    local = _local_git() if settings.environment != "production" else {"available": False, "reason": "The production server does not read the development computer."}
    status = sync_status(
        dirty=bool(local.get("dirty") or (snapshot.dirty if snapshot else False)),
        ahead=int(local.get("ahead") or (snapshot.ahead if snapshot else 0)),
        behind=int(local.get("behind") or (snapshot.behind if snapshot else 0)),
        remote_sha=remote.get("sha"),
        deployed_sha=deployed,
        agent_online=online if settings.environment == "production" else True,
    )
    return {
        "environment": settings.environment,
        "affects_production": settings.environment == "production",
        "github": {"connected": bool(settings.github_token), "repository": settings.github_repository, "deploy_enabled": settings.deploy_enabled, "remote": remote},
        "local": local,
        "agent": {"online": online, "last_seen_at": agent.last_seen_at if agent else None},
        "deployed_sha": deployed,
        "deployed_version": published.version if published else None,
        "status": status,
        "suggested": {
            "patch": suggest_version(published.version if published else None, "patch"),
            "minor": suggest_version(published.version if published else None, "minor"),
            "major": suggest_version(published.version if published else None, "major"),
        },
        "releases": [_release_json(item) for item in releases],
        "runs": [_run_json(item) for item in runs],
        "domains": await _probe_domains(),
    }


def _release_json(item: ReleaseRecord) -> dict:
    return {
        "id": item.id,
        "version": item.version,
        "title": item.title,
        "notes": item.notes,
        "release_type": item.release_type,
        "origin": item.origin or "github",
        "status": item.status,
        "commit_sha": item.commit_sha,
        "approved": approval_is_current(item),
        "failure_reason": item.failure_reason,
        "published_at": item.published_at,
        "created_at": item.created_at,
        "alembic_revision": item.alembic_revision,
    }


def _run_json(item: DeploymentRun) -> dict:
    return {"id": item.id, "release_id": item.release_id, "status": item.status, "stages": item.stages, "log_excerpt": item.log_excerpt, "started_at": item.started_at, "finished_at": item.finished_at}


def _local_git() -> dict:
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[4]
    if not (root / ".git").exists():
        return {"available": False, "reason": "Git metadata is not available here."}
    def run(*args: str) -> str:
        completed = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=8, check=False)
        return completed.stdout.strip()
    from ..release_policy import parse_porcelain

    porcelain = run("status", "--porcelain")
    parsed = parse_porcelain(porcelain)
    sha = run("rev-parse", "HEAD")
    branch = run("rev-parse", "--abbrev-ref", "HEAD")
    counts = run("rev-list", "--left-right", "--count", "origin/main...HEAD")
    ahead = behind = 0
    if counts and "\t" in counts:
        left, right = counts.split("\t", 1)
        behind, ahead = int(left or 0), int(right or 0)
    return {"available": True, "branch": branch, "commit_sha": sha, "dirty": bool(porcelain.strip()), "ahead": ahead, "behind": behind, **parsed}


async def _github_head() -> dict:
    if not settings.github_token or not settings.github_repository:
        return {"connected": False, "reason": "GITHUB_TOKEN is not configured"}
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                f"https://api.github.com/repos/{settings.github_repository}/commits/main",
                headers={"Authorization": f"Bearer {settings.github_token}", "Accept": "application/vnd.github+json"},
            )
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPError as exc:
        return {"connected": False, "reason": type(exc).__name__}
    return {"connected": True, "sha": payload["sha"], "message": payload["commit"]["message"].split("\n", 1)[0]}


async def _probe_domains() -> list[dict]:
    if settings.environment != "production":
        return [{"host": host, "checked": False, "reason": "Public connectivity is checked from the production server, not from localhost."} for host in ("syncora.life", "www.syncora.life", "app.syncora.life", "api.syncora.life")]
    results = []
    async with httpx.AsyncClient(timeout=4, follow_redirects=True) as client:
        for host in ("syncora.life", "www.syncora.life", "app.syncora.life", "api.syncora.life"):
            url = f"https://{host}/health" if host.startswith("api.") else f"https://{host}/"
            try:
                response = await client.get(url)
                results.append({"host": host, "reachable": response.status_code < 500, "status_code": response.status_code})
            except httpx.HTTPError as exc:
                results.append({"host": host, "reachable": False, "error": type(exc).__name__})
    return results


@router.post("/platform/publishing/releases", status_code=201)
async def create_release(body: ReleaseCreate, user: User = Depends(require_platform("platform.releases.create")), db: AsyncSession = Depends(get_db)):
    try:
        parse_version(body.version)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not valid_sha(body.commit_sha):
        raise HTTPException(status_code=422, detail="Commit SHA must be the full 40-character commit")
    if await db.scalar(select(ReleaseRecord.id).where(ReleaseRecord.version == body.version)):
        raise HTTPException(status_code=409, detail="Version already exists")
    active = (await db.scalars(select(DeploymentRun.status).where(DeploymentRun.status.in_(["publishing", "verifying"])))).all()
    if deployment_lock_held(list(active)):
        raise HTTPException(status_code=409, detail="A deployment is already running")
    release = ReleaseRecord(
        version=body.version,
        title=body.title.strip(),
        notes=body.notes,
        release_type=body.release_type,
        status="draft",
        commit_sha=body.commit_sha.lower(),
        created_by=user.id,
        alembic_revision=_schema_head(),
    )
    db.add(release)
    await db.commit()
    await record_audit(user, "platform.release.created", "release", release.id, {"version": release.version, "commit": release.commit_sha})
    return _release_json(release)


@router.post("/platform/publishing/releases/{release_id}/approve")
async def approve(release_id: str, body: ReleaseAction, user: User = Depends(require_platform("platform.releases.publish")), db: AsyncSession = Depends(get_db)):
    await _confirm(user, body.password)
    release = await db.get(ReleaseRecord, release_id)
    if not release:
        raise HTTPException(status_code=404, detail="Release not found")
    if body.commit_sha.lower() != release.commit_sha.lower():
        release.approved_sha = None
        release.status = "draft"
        await db.commit()
        raise HTTPException(status_code=409, detail="The commit changed after the release was prepared. Approve the new commit.")
    release.approved_sha = release.commit_sha
    release.approved_at = datetime.now(UTC)
    release.approved_by = user.id
    release.status = "approved"
    await db.commit()
    await record_audit(user, "platform.release.approved", "release", release.id, {"commit": release.commit_sha})
    return _release_json(release)


@router.post("/platform/publishing/releases/{release_id}/publish")
async def publish(release_id: str, body: ReleaseAction, user: User = Depends(require_platform("platform.releases.publish")), db: AsyncSession = Depends(get_db)):
    await _confirm(user, body.password)
    if settings.environment != "production":
        raise HTTPException(status_code=409, detail="Publish Update runs on the production server. This development server was not changed.")
    release = await db.get(ReleaseRecord, release_id)
    if not release or not approval_is_current(release):
        raise HTTPException(status_code=409, detail="Approve this exact commit before publishing")
    if body.commit_sha and body.commit_sha.lower() != release.commit_sha.lower():
        raise HTTPException(status_code=409, detail="Approval does not match the commit being published")
    remote = await _github_head()
    if not public_release_allowed(release.origin or "github", release.commit_sha, remote.get("sha")):
        raise HTTPException(status_code=409, detail="A local release stays private until that exact commit is the verified GitHub main commit.")
    active = (await db.scalars(select(DeploymentRun.status).where(DeploymentRun.status.in_(["publishing", "verifying"])))).all()
    if deployment_lock_held(list(active)):
        raise HTTPException(status_code=409, detail="A deployment is already running")
    run = DeploymentRun(release_id=release.id, status="publishing", stages=[{"name": "dispatch", "status": "running"}], log_excerpt="", triggered_by=user.id)
    db.add(run)
    if not settings.deploy_enabled or not settings.github_token:
        release.status = "failed"
        release.failure_reason = "Production deployment is not configured. Set DEPLOY_ENABLED=true and GITHUB_TOKEN on the production server. No version was published."
        run.status = "failed"
        run.finished_at = datetime.now(UTC)
        run.stages = [{"name": "dispatch", "status": "failed", "detail": release.failure_reason}]
        run.log_excerpt = release.failure_reason
        await db.commit()
        await record_audit(user, "platform.release.failed", "release", release.id, {"reason": "deployment_not_configured"})
        return _release_json(release)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"https://api.github.com/repos/{settings.github_repository}/actions/workflows/release.yml/dispatches",
                headers={"Authorization": f"Bearer {settings.github_token}", "Accept": "application/vnd.github+json"},
                json={"ref": "main", "inputs": {"commit_sha": release.commit_sha, "version": release.version}},
            )
            response.raise_for_status()
    except httpx.HTTPError as exc:
        release.status = "failed"
        release.failure_reason = f"GitHub did not accept the deployment: {type(exc).__name__}"
        run.status = "failed"
        run.finished_at = datetime.now(UTC)
        run.log_excerpt = release.failure_reason
        await db.commit()
        return _release_json(release)
    release.status = "publishing"
    await db.commit()
    await record_audit(user, "platform.release.dispatch", "release", release.id, {"version": release.version, "commit": release.commit_sha})
    return _release_json(release)


@router.post("/platform/publishing/releases/{release_id}/rollback")
async def rollback(release_id: str, body: ReleaseAction, user: User = Depends(require_platform("platform.releases.rollback")), db: AsyncSession = Depends(get_db)):
    await _confirm(user, body.password)
    if settings.environment != "production":
        raise HTTPException(status_code=409, detail="Rollback runs on the production server.")
    target = await db.get(ReleaseRecord, release_id)
    current = await _published(db)
    if not target or target.status not in {"published", "rolled_back"}:
        raise HTTPException(status_code=404, detail="Published release not found")
    if not rollback_allowed(target.alembic_revision, current.alembic_revision if current else target.alembic_revision):
        raise HTTPException(status_code=409, detail="This release used a different database revision. Rolling it back could lose or reject current data. Ship a forward fix instead.")
    if not settings.deploy_enabled or not settings.github_token:
        raise HTTPException(status_code=409, detail="Rollback deployment is not configured. The published version was not changed.")
    target.status = "publishing"
    await db.commit()
    await record_audit(user, "platform.release.rollback_requested", "release", target.id, {"version": target.version})
    return _release_json(target)


@router.post("/platform/agents", status_code=201)
async def create_agent(user: User = Depends(require_platform("platform.environments.manage")), db: AsyncSession = Depends(get_db)):
    raw, digest = new_refresh_token()
    agent = DevelopmentAgent(name="Development computer", token_hash=digest)
    db.add(agent)
    await db.commit()
    return {"id": agent.id, "token": raw}


@router.post("/platform/agents/{agent_id}/revoke")
async def revoke_agent(agent_id: str, user: User = Depends(require_platform("platform.environments.manage")), db: AsyncSession = Depends(get_db)):
    agent = await db.get(DevelopmentAgent, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    agent.revoked_at = datetime.now(UTC)
    await db.commit()
    await record_audit(user, "platform.agent.revoked", "development_agent", agent.id, {})
    return {"revoked": True}


@router.post("/platform/agents/report")
async def report_agent(body: AgentReport, request: Request, db: AsyncSession = Depends(get_db)):
    raw = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    agent = await db.scalar(select(DevelopmentAgent).where(DevelopmentAgent.token_hash == hash_token(raw))) if raw else None
    if not agent or agent.revoked_at:
        raise HTTPException(status_code=401, detail="Development agent is not authorized")
    if not valid_sha(body.commit_sha):
        raise HTTPException(status_code=422, detail="Commit SHA is invalid")
    agent.last_seen_at = datetime.now(UTC)
    published = await _published(db)
    status = sync_status(dirty=body.dirty, ahead=body.ahead, behind=body.behind, remote_sha=None, deployed_sha=published.commit_sha if published else None, agent_online=True)
    db.add(RepositorySnapshot(agent_id=agent.id, branch=body.branch[:240], commit_sha=body.commit_sha.lower(), dirty=body.dirty, ahead=body.ahead, behind=body.behind, changed_files=body.changed_files, status=status))
    await db.commit()
    return {"accepted": True, "status": status}


@router.post("/webhooks/github")
async def github_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request.body()
    if not settings.github_webhook_secret:
        raise HTTPException(status_code=503, detail="GitHub webhook secret is not configured")
    if not verify_github_signature(settings.github_webhook_secret, body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    delivery = request.headers.get("x-github-delivery") or ""
    if not delivery or await db.scalar(select(WebhookDelivery.id).where(WebhookDelivery.delivery_id == delivery)):
        return {"duplicate": True}
    db.add(WebhookDelivery(delivery_id=delivery))
    payload = json.loads(body or b"{}")
    conclusion = ((payload.get("workflow_run") or {}).get("conclusion"))
    head = ((payload.get("workflow_run") or {}).get("head_sha"))
    if head and conclusion:
        release = await db.scalar(select(ReleaseRecord).where(ReleaseRecord.commit_sha == head, ReleaseRecord.status == "publishing"))
        if release:
            if conclusion == "success":
                previous = await _published(db)
                if previous and previous.id != release.id:
                    previous.status = "rolled_back"
                release.status = "published"
                release.published_at = datetime.now(UTC)
                release.failure_reason = None
            else:
                release.status = "failed"
                release.failure_reason = f"GitHub Actions concluded {conclusion}. The previous published version was left in place."
    await db.commit()
    return {"accepted": True}


def _schema_head() -> str:
    versions = Path(__file__).resolve().parents[2] / "migrations" / "versions"
    revisions = {}
    downs = set()
    for path in versions.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        revision = down = None
        for line in text.splitlines():
            if line.startswith("revision = "):
                revision = line.split("=", 1)[1].strip().strip('"').strip("'")
            if line.startswith("down_revision = "):
                down = line.split("=", 1)[1].strip().strip('"').strip("'")
        if revision:
            revisions[revision] = down
            if down and down != "None":
                downs.add(down)
    heads = [revision for revision in revisions if revision not in downs]
    return heads[0] if len(heads) == 1 else ""
