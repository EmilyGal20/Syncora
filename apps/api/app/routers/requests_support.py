import io
import re
import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record_audit
from ..platform_permissions import PLATFORM_ONLY
from ..email_delivery import notify_support
from ..database import get_db
from ..dependencies import access_scope, current_user, require_permission
from ..infrastructure.mongodb.models import SupportMessageDocument
from ..infrastructure.mongodb.repositories import support_repository
from ..models import (
    AccessGrant,
    BandMemberProfile,
    Dashboard,
    DashboardAssignment,
    NavigationItem,
    Notification,
    Organization,
    Permission,
    RegistrationRequest,
    RegistrationReviewEvent,
    Role,
    StoredFile,
    SupportMessage,
    SupportTicket,
    User,
    UserPreference,
    WorkspaceMembership,
    user_roles,
)
from ..rate_limit import public_limiter
from ..realtime import realtime_hub
from ..schemas import (
    RegistrationDecision,
    RegistrationReject,
    RegistrationRequestInput,
    SupportMessageInput,
    SupportStatusInput,
    SupportTicketInput,
)
from ..security import hash_password, hash_token
from ..storage import StorageAdapter, get_storage
from .collaboration import create_notification, notification_json
from .platform import file_json, save_upload

router = APIRouter(tags=["access and support"])


def workspace_slug(name: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:80]
    return value or "workspace"


async def users_who_can_grant(db: AsyncSession, organization_id: str | None) -> list[User]:
    permission = await db.scalar(select(Permission).where(Permission.code == "access_requests.manage"))
    platform = list((await db.scalars(select(User).where(User.is_platform_admin.is_(True), User.is_active.is_(True)))).all())
    if not permission:
        return platform
    query = select(AccessGrant).where(AccessGrant.permission_id == permission.id, AccessGrant.effect == "allow")
    if organization_id:
        query = query.where(AccessGrant.organization_id == organization_id)
    grants = list((await db.scalars(query)).all())
    role_ids = [grant.principal_id for grant in grants if grant.principal_type == "role"]
    user_ids = {grant.principal_id for grant in grants if grant.principal_type == "user"}
    if role_ids:
        user_ids.update((await db.scalars(select(user_roles.c.user_id).where(user_roles.c.role_id.in_(role_ids)))).all())
    if user_ids:
        scoped = list((await db.scalars(select(User).where(User.id.in_(user_ids), User.is_active.is_(True)))).all())
        if organization_id:
            scoped = [user for user in scoped if user.organization_id == organization_id or user.is_platform_admin]
        by_id = {user.id: user for user in platform}
        for user in scoped:
            by_id[user.id] = user
        return list(by_id.values())
    return platform


async def notify_grantors(db: AsyncSession, organization_id: str | None, event_type: str, title: str, message: str, resource_id: str) -> list[tuple[Notification, User]]:
    values = []
    for admin in await users_who_can_grant(db, organization_id):
        notification = await create_notification(
            db,
            organization_id=admin.organization_id,
            recipient_id=admin.id,
            event_type=event_type,
            title=title,
            message=message,
            resource_type="registration_request",
            resource_id=resource_id,
            route="/settings?panel=requests",
        )
        values.append((notification, admin))
    return values


async def apply_permission_codes(db: AsyncSession, organization_id: str, user_id: str, role_ids: list[str], codes: list[str]) -> None:
    if not codes:
        return
    permissions = {item.code: item for item in (await db.scalars(select(Permission).where(Permission.code.in_(codes)))).all()}
    role_grants = list(
        (
            await db.scalars(
                select(AccessGrant)
                .where(AccessGrant.principal_type == "role", AccessGrant.principal_id.in_(role_ids), AccessGrant.effect == "allow")
            )
        ).all()
    ) if role_ids else []
    inherited = {grant.permission_id for grant in role_grants}
    extras = [permissions[code] for code in codes if code in permissions and permissions[code].id not in inherited]
    db.add_all(
        [
            AccessGrant(
                organization_id=organization_id,
                principal_type="user",
                principal_id=user_id,
                permission_id=item.id,
                scope="ORGANIZATION" if item.code.endswith(".manage") or "delete" in item.code else "OWN",
                effect="allow",
            )
            for item in extras
        ]
    )
    if role_ids:
        wanted = {permissions[code].id for code in codes if code in permissions}
        missing = inherited - wanted
        if missing:
            denied = list((await db.scalars(select(Permission).where(Permission.id.in_(missing)))).all())
            db.add_all(
                [
                    AccessGrant(
                        organization_id=organization_id,
                        principal_type="user",
                        principal_id=user_id,
                        permission_id=item.id,
                        scope="OWN",
                        effect="deny",
                    )
                    for item in denied
                ]
            )


async def create_personal_workspace(db: AsyncSession, request: RegistrationRequest, actor: User) -> Organization:
    slug = workspace_slug(request.requested_workspace_name)
    existing = await db.scalar(select(Organization.id).where(or_(Organization.slug == slug, Organization.name == request.requested_workspace_name)))
    if existing:
        raise HTTPException(status_code=409, detail="Workspace name already exists")
    org = Organization(
        name=request.requested_workspace_name,
        slug=slug,
        workspace_type="band" if request.workspace_type == "band" else "general",
        default_locale=request.preferred_locale,
        timezone=request.timezone,
    )
    db.add(org)
    await db.flush()
    permissions = list((await db.scalars(select(Permission))).all())
    admin_role = Role(organization_id=org.id, name="Workspace Administrator", description="Full workspace administration")
    member_role = Role(organization_id=org.id, name="Member", description="Standard member")
    db.add_all([admin_role, member_role])
    await db.flush()
    db.add_all(
        [
            AccessGrant(organization_id=org.id, principal_type="role", principal_id=admin_role.id, permission_id=item.id, scope="ORGANIZATION", effect="allow")
            for item in permissions
            if item.code not in PLATFORM_ONLY
        ]
    )
    db.add_all(
        [
            NavigationItem(organization_id=org.id, title=title, icon=icon, route=route, required_permission=permission, order=order)
            for title, icon, route, permission, order in [
                ("Dashboard", "Dashboard", "/dashboard", "dashboard.view", 0),
                ("My Work", "CheckCircle", "/tasks", "tasks.view", 10),
                ("Schedule", "CalendarMonth", "/schedule", "schedule.view", 20),
                ("Notes", "Notes", "/notes", "notes.view_own", 25),
                ("Files", "Folder", "/files", "files.view", 30),
            ]
        ]
    )
    db.add(Dashboard(organization_id=org.id, name=f"{org.name} overview", is_default=True))
    db.add(WorkspaceMembership(user_id=actor.id, organization_id=org.id, access_level="administrator"))
    return org


def registration_json(value: RegistrationRequest, include_internal: bool = False) -> dict:
    result = {
        "id": value.id, "username": value.desired_username, "first_name": value.first_name,
        "last_name": value.last_name, "display_name": value.display_name, "email": value.email,
        "phone": value.phone, "preferred_locale": value.preferred_locale, "timezone": value.timezone,
        "workspace_mode": value.workspace_mode, "workspace_type": value.workspace_type,
        "workspace_name": value.requested_workspace_name, "requested_role": value.requested_role,
        "description": value.description, "details": value.details, "status": value.status,
        "resolved_organization_id": value.resolved_organization_id, "applicant_response": value.applicant_response,
        "created_at": value.created_at, "updated_at": value.updated_at,
    }
    if include_internal:
        result["internal_note"] = value.internal_note
    return result


def ticket_json(ticket: SupportTicket, messages: list[SupportMessage] | list[dict] | None = None, admin: bool = False, attachments: list[StoredFile] | None = None) -> dict:
    result = {"id": ticket.id, "organization_id": ticket.organization_id, "requester_user_id": ticket.requester_user_id, "requester_name": ticket.requester_name, "contact": ticket.contact, "category": ticket.category, "subject": ticket.subject, "description": ticket.description, "status": ticket.status, "priority": ticket.priority, "current_route": ticket.current_route, "created_at": ticket.created_at, "updated_at": ticket.updated_at}
    if messages is not None:
        result["messages"] = [
            {"id": m["message_id"], "author_name": m["sender_name"], "body": m["message"], "internal": m["message_type"] == "internal_note", "created_at": m["created_at"], "attachment_ids": m.get("attachment_ids", [])}
            if isinstance(m, dict) else {"id": m.id, "author_name": m.author_name, "body": m.body, "internal": m.is_internal, "created_at": m.created_at, "attachment_ids": []}
            for m in messages
            if admin or (m["message_type"] != "internal_note" if isinstance(m, dict) else not m.is_internal)
        ]
    if attachments is not None:
        result["attachments"] = [file_json(value) for value in attachments]
    return result


async def add_support_message(db: AsyncSession, ticket: SupportTicket, *, author_name: str, body: str, author_user_id: str | None = None, internal: bool = False, sender_type: str = "user") -> SupportMessage:
    message = SupportMessage(ticket_id=ticket.id, author_user_id=author_user_id, author_name=author_name, body=body, is_internal=internal)
    db.add(message)
    await db.flush()
    await support_repository.upsert(SupportMessageDocument(message_id=message.id, ticket_id=ticket.id, workspace_id=ticket.organization_id or "platform", sender_user_id=author_user_id, sender_name=author_name, sender_type="admin" if internal else sender_type, message=body, message_type="internal_note" if internal else "message", created_at=message.created_at))
    return message


async def notify_platform_admins(db: AsyncSession, event_type: str, title: str, message: str, route: str, resource_type: str, resource_id: str) -> list[tuple[Notification, User]]:
    admins = (await db.scalars(select(User).where(User.is_platform_admin.is_(True), User.is_active.is_(True)))).all()
    values = []
    for admin in admins:
        notification = await create_notification(db, organization_id=admin.organization_id, recipient_id=admin.id, event_type=event_type, title=title, message=message, resource_type=resource_type, resource_id=resource_id, route=route)
        values.append((notification, admin))
    return values


@router.post("/public/registration-requests", status_code=201)
async def submit_registration(body: RegistrationRequestInput, request: Request, db: AsyncSession = Depends(get_db)):
    public_limiter.check(request, "registration", 20, 3600)
    username = body.username.strip().lower()
    email = body.email.lower() if body.email else None
    duplicate = await db.scalar(select(RegistrationRequest.id).where(RegistrationRequest.status.in_(["PENDING", "UNDER_REVIEW"]), or_(RegistrationRequest.desired_username == username, RegistrationRequest.email == email) if email else RegistrationRequest.desired_username == username))
    if duplicate:
        raise HTTPException(status_code=409, detail="An active request already uses those account details")
    value = RegistrationRequest(desired_username=username, password_hash=hash_password(body.password), first_name=body.first_name.strip(), last_name=body.last_name.strip(), display_name=body.display_name.strip(), email=email, phone=body.phone, preferred_locale=body.preferred_locale, timezone=body.timezone, workspace_mode=body.workspace_mode, workspace_type=body.workspace_type, requested_workspace_name=body.workspace_name.strip(), requested_role=body.requested_role.strip(), description=body.description, details=body.details, status="PENDING")
    db.add(value)
    await db.flush()
    matched = None
    if value.workspace_mode == "existing":
        matched = await db.scalar(select(Organization).where(func.lower(Organization.name) == value.requested_workspace_name.lower()))
        if matched:
            value.resolved_organization_id = matched.id
    db.add(RegistrationReviewEvent(request_id=value.id, action="submitted", metadata_json={"workspace_mode": value.workspace_mode}))
    notifications = await notify_grantors(db, matched.id if matched else None, "registration.submitted", "New access request", f"{value.display_name} requested access to {value.requested_workspace_name}.", value.id)
    await db.commit()
    for notification, admin in notifications:
        await realtime_hub.publish(admin.organization_id, "registration.created", {"request_id": value.id}, {admin.id})
        await realtime_hub.publish(admin.organization_id, "notification.created", notification_json(notification), {admin.id})
    return {"id": value.id, "status": value.status}


@router.get("/registration-requests")
async def list_registrations(status: str | None = None, search: str = "", actor: User = Depends(require_permission("access_requests.manage")), db: AsyncSession = Depends(get_db)):
    query = select(RegistrationRequest)
    if not actor.is_platform_admin:
        organization = await db.get(Organization, actor.organization_id)
        name = (organization.name if organization else "").lower()
        query = query.where(
            or_(
                RegistrationRequest.resolved_organization_id == actor.organization_id,
                func.lower(RegistrationRequest.requested_workspace_name) == name,
            )
        )
    if status:
        query = query.where(RegistrationRequest.status == status)
    if search:
        query = query.where(or_(RegistrationRequest.display_name.ilike(f"%{search}%"), RegistrationRequest.desired_username.ilike(f"%{search}%"), RegistrationRequest.requested_workspace_name.ilike(f"%{search}%")))
    values = (await db.scalars(query.order_by(RegistrationRequest.created_at.desc()))).all()
    return [registration_json(value, True) for value in values]


@router.post("/registration-requests/{request_id}/review")
async def review_registration(request_id: str, actor: User = Depends(require_permission("access_requests.manage")), db: AsyncSession = Depends(get_db)):
    value = await db.get(RegistrationRequest, request_id)
    if not value:
        raise HTTPException(status_code=404, detail="Request not found")
    organization = await db.get(Organization, actor.organization_id)
    same_workspace = bool(organization and value.requested_workspace_name.lower() == organization.name.lower())
    if not actor.is_platform_admin and value.resolved_organization_id not in {None, actor.organization_id} and not same_workspace:
        raise HTTPException(status_code=404, detail="Request not found")
    if value.status == "PENDING":
        value.status = "UNDER_REVIEW"
        db.add(RegistrationReviewEvent(request_id=value.id, actor_id=actor.id, action="review_started", metadata_json={}))
        await db.commit()
    return registration_json(value, True)


@router.get("/registration-requests/options/{organization_id}")
async def registration_options(organization_id: str, actor: User = Depends(require_permission("access_requests.manage")), db: AsyncSession = Depends(get_db)):
    if not actor.is_platform_admin and organization_id != actor.organization_id:
        raise HTTPException(status_code=403, detail="Cannot configure another workspace")
    organization = await db.get(Organization, organization_id)
    if not organization:
        raise HTTPException(status_code=404, detail="Workspace not found")
    roles = (await db.scalars(select(Role).where(Role.organization_id == organization_id, Role.is_active.is_(True)).order_by(Role.name))).all()
    dashboards = (await db.scalars(select(Dashboard).where(Dashboard.organization_id == organization_id).order_by(Dashboard.name))).all()
    return {"workspace": {"id": organization.id, "name": organization.name, "type": organization.workspace_type}, "roles": [{"id": role.id, "name": role.name} for role in roles], "dashboards": [{"id": dashboard.id, "name": dashboard.name, "status": dashboard.status} for dashboard in dashboards]}


@router.post("/registration-requests/{request_id}/approve")
async def approve_registration(request_id: str, body: RegistrationDecision, actor: User = Depends(require_permission("access_requests.manage")), db: AsyncSession = Depends(get_db)):
    value = await db.get(RegistrationRequest, request_id)
    if not value or value.status not in {"PENDING", "UNDER_REVIEW"}:
        raise HTTPException(status_code=404, detail="Request or workspace not found")
    if body.create_workspace:
        if not actor.is_platform_admin:
            raise HTTPException(status_code=403, detail="Only a platform administrator can create a personal workspace")
        organization = await create_personal_workspace(db, value, actor)
        admin_role = await db.scalar(select(Role).where(Role.organization_id == organization.id, Role.name == "Workspace Administrator"))
        body.role_ids = [admin_role.id] if admin_role else []
        body.organization_id = organization.id
    else:
        organization = await db.get(Organization, body.organization_id) if body.organization_id else None
        if not organization:
            raise HTTPException(status_code=404, detail="Request or workspace not found")
        if not actor.is_platform_admin and organization.id != actor.organization_id:
            raise HTTPException(status_code=403, detail="Cannot approve into another workspace")
    if await db.scalar(select(User.id).where(User.organization_id == organization.id, or_(User.username == value.desired_username, User.email == value.email) if value.email else User.username == value.desired_username)):
        raise HTTPException(status_code=409, detail="Account details are no longer available")
    roles = list((await db.scalars(select(Role).where(Role.organization_id == organization.id, Role.id.in_(body.role_ids)))).all()) if body.role_ids else []
    if len(roles) != len(set(body.role_ids)):
        raise HTTPException(status_code=422, detail="Invalid role selection")
    dashboard = await db.scalar(select(Dashboard).where(Dashboard.id == body.dashboard_id, Dashboard.organization_id == organization.id)) if body.dashboard_id else None
    if body.dashboard_id and not dashboard:
        raise HTTPException(status_code=422, detail="Invalid dashboard selection")
    user = User(organization_id=organization.id, username=value.desired_username, email=value.email, full_name=value.display_name, first_name=value.first_name, last_name=value.last_name, phone=value.phone, job_title=value.requested_role or None, notes=value.description or None, password_hash=value.password_hash, locale=value.preferred_locale, team_id=body.team_id, department_id=body.department_id, roles=roles, is_active=True)
    db.add(user)
    await db.flush()
    db.add(UserPreference(user_id=user.id, locale=value.preferred_locale, timezone=value.timezone))
    await apply_permission_codes(db, organization.id, user.id, [role.id for role in roles], body.permission_codes)
    if dashboard:
        db.add(DashboardAssignment(organization_id=organization.id, dashboard_id=dashboard.id, principal_type="user", principal_id=user.id, assigned_by=actor.id))
    if organization.workspace_type == "band":
        db.add(BandMemberProfile(organization_id=organization.id, user_id=user.id, stage_name=str(value.details.get("stage_name", ""))[:160], instruments=list(value.details.get("instruments", []))[:20], band_role=str(value.details.get("band_role", value.requested_role))[:120], public_details=str(value.details.get("public_details", ""))))
    value.status = "APPROVED";value.resolved_organization_id = organization.id;value.reviewed_by = actor.id;value.reviewed_at = datetime.now(UTC);value.applicant_response = body.applicant_response;value.internal_note = body.internal_note
    db.add(RegistrationReviewEvent(request_id=value.id, actor_id=actor.id, action="approved", metadata_json={"organization_id": organization.id, "role_ids": body.role_ids, "dashboard_id": body.dashboard_id, "create_workspace": body.create_workspace}))
    await db.commit()
    await record_audit(actor, "registration.approved", "registration_request", value.id, {"user_id": user.id, "organization_id": organization.id})
    await realtime_hub.publish(actor.organization_id, "registration.updated", {"request_id": value.id, "status": value.status}, {actor.id})
    return {"user_id": user.id, "status": value.status}


@router.post("/registration-requests/{request_id}/reject")
async def reject_registration(request_id: str, body: RegistrationReject, actor: User = Depends(require_permission("access_requests.manage")), db: AsyncSession = Depends(get_db)):
    value = await db.get(RegistrationRequest, request_id)
    if not value or value.status not in {"PENDING", "UNDER_REVIEW"} or (not actor.is_platform_admin and value.resolved_organization_id != actor.organization_id):
        raise HTTPException(status_code=404, detail="Request not found")
    value.status = "REJECTED";value.reviewed_by = actor.id;value.reviewed_at = datetime.now(UTC);value.applicant_response = body.applicant_response;value.internal_note = body.internal_note
    db.add(RegistrationReviewEvent(request_id=value.id, actor_id=actor.id, action="rejected", metadata_json={}))
    await db.commit()
    await record_audit(actor, "registration.rejected", "registration_request", value.id)
    return {"status": value.status}


async def _email_support(subject: str, body: str) -> None:
    try:
        await notify_support(f"Syncora support: {subject}", body)
    except Exception:
        return


async def optional_user(credentials: HTTPAuthorizationCredentials | None, db: AsyncSession) -> User | None:
    return await current_user(credentials, db) if credentials else None


@router.post("/public/support", status_code=201)
async def create_guest_support(body: SupportTicketInput, request: Request, db: AsyncSession = Depends(get_db)):
    public_limiter.check(request, "guest-support", 20, 3600)
    if not body.requester_name.strip() or not body.contact:
        raise HTTPException(status_code=422, detail="Name and contact are required")
    raw_token = secrets.token_urlsafe(32)
    ticket = SupportTicket(requester_name=body.requester_name.strip(), contact=body.contact, guest_token_hash=hash_token(raw_token), category=body.category, subject=body.subject, description=body.description, current_route=body.current_route)
    db.add(ticket);await db.flush();await add_support_message(db, ticket, author_name=ticket.requester_name, body=ticket.description, sender_type="guest")
    notifications = await notify_platform_admins(db, "support.created", "New support request", ticket.subject, "/admin", "support_ticket", ticket.id)
    await db.commit()
    for notification, admin in notifications:
        await realtime_hub.publish(admin.organization_id, "support.created", {"ticket_id": ticket.id}, {admin.id});await realtime_hub.publish(admin.organization_id, "notification.created", notification_json(notification), {admin.id})
    await _email_support(ticket.subject, ticket.description)
    return {"id": ticket.id, "access_token": raw_token, "status": ticket.status}


@router.post("/support", status_code=201)
async def create_user_support(body: SupportTicketInput, actor: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    ticket = SupportTicket(organization_id=actor.organization_id, requester_user_id=actor.id, requester_name=actor.full_name, contact=actor.email or actor.phone, category=body.category, subject=body.subject, description=body.description, current_route=body.current_route)
    db.add(ticket);await db.flush();await add_support_message(db, ticket, author_user_id=actor.id, author_name=actor.full_name, body=ticket.description)
    notifications = await notify_platform_admins(db, "support.created", "New support request", ticket.subject, "/admin", "support_ticket", ticket.id)
    await db.commit()
    for notification, admin in notifications:
        await realtime_hub.publish(admin.organization_id, "support.created", {"ticket_id": ticket.id}, {admin.id});await realtime_hub.publish(admin.organization_id, "notification.created", notification_json(notification), {admin.id})
    await _email_support(ticket.subject, ticket.description)
    return ticket_json(ticket)


@router.get("/support")
async def list_support(actor: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    if access_scope(actor, "support.view") is not None:
        query = select(SupportTicket) if actor.is_platform_admin else select(SupportTicket).where(SupportTicket.organization_id == actor.organization_id)
    else:
        query = select(SupportTicket).where(SupportTicket.requester_user_id == actor.id, SupportTicket.organization_id == actor.organization_id)
    return [ticket_json(value) for value in (await db.scalars(query.order_by(SupportTicket.updated_at.desc()))).all()]


async def visible_ticket(ticket_id: str, actor: User, db: AsyncSession, manage: bool = False) -> SupportTicket:
    ticket = await db.get(SupportTicket, ticket_id)
    admin = access_scope(actor, "support.manage" if manage else "support.view") is not None
    if not ticket or (not (admin and (actor.is_platform_admin or ticket.organization_id == actor.organization_id)) and ticket.requester_user_id != actor.id):
        raise HTTPException(status_code=404, detail="Support ticket not found")
    return ticket


@router.get("/support/{ticket_id}")
async def support_detail(ticket_id: str, actor: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    ticket = await visible_ticket(ticket_id, actor, db)
    admin = access_scope(actor, "support.view") is not None
    messages = await support_repository.list(ticket.organization_id or "platform", ticket.id, admin)
    attachments = (await db.scalars(select(StoredFile).where(StoredFile.organization_id == actor.organization_id, StoredFile.context_type == "support_ticket", StoredFile.context_id == ticket.id).order_by(StoredFile.created_at))).all()
    return ticket_json(ticket, messages, admin, list(attachments))


@router.post("/support/{ticket_id}/attachments", status_code=201)
async def upload_support_attachment(
    ticket_id: str,
    file: UploadFile = File(...),
    actor: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
    storage: StorageAdapter = Depends(get_storage),
):
    ticket = await visible_ticket(ticket_id, actor, db)
    if not ticket.organization_id:
        raise HTTPException(status_code=422, detail="Guest tickets use the secure guest conversation flow")
    item = await save_upload(file, actor.organization_id, actor.id, "support_ticket", ticket.id, storage)
    db.add(item)
    await db.commit()
    await db.refresh(item, attribute_names=["attachments"])
    await record_audit(actor, "support.attachment_uploaded", "support_ticket", ticket.id, {"file_id": item.id, "name": item.display_name, "size": item.size})
    return file_json(item)


@router.get("/support/{ticket_id}/attachments/{file_id}")
async def download_support_attachment(
    ticket_id: str,
    file_id: str,
    actor: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
    storage: StorageAdapter = Depends(get_storage),
):
    ticket = await visible_ticket(ticket_id, actor, db)
    item = await db.scalar(select(StoredFile).where(StoredFile.id == file_id, StoredFile.organization_id == actor.organization_id, StoredFile.context_type == "support_ticket", StoredFile.context_id == ticket.id))
    if not item:
        raise HTTPException(status_code=404, detail="Attachment not found")
    safe = re.sub(r"[^A-Za-z0-9._ -]", "_", item.display_name)
    await record_audit(actor, "support.attachment_downloaded", "support_ticket", ticket.id, {"file_id": item.id})
    return StreamingResponse(io.BytesIO(await storage.read(item.storage_key)), media_type=item.content_type, headers={"Content-Disposition": f'attachment; filename="{safe}"', "X-Content-Type-Options": "nosniff"})


@router.post("/support/{ticket_id}/messages", status_code=201)
async def support_reply(ticket_id: str, body: SupportMessageInput, actor: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    ticket = await visible_ticket(ticket_id, actor, db)
    admin = access_scope(actor, "support.reply") is not None
    if body.internal and access_scope(actor, "support.internal_notes") is None:
        raise HTTPException(status_code=403, detail="Internal note permission required")
    message = await add_support_message(db, ticket, author_user_id=actor.id, author_name=actor.full_name, body=body.body, internal=body.internal, sender_type="admin" if admin else "user")
    ticket.updated_at = datetime.now(UTC)
    recipient = ticket.requester_user_id if admin and not body.internal else None
    notification = await create_notification(db, organization_id=ticket.organization_id, recipient_id=recipient, event_type="support.reply", title="New support reply", message=ticket.subject, resource_type="support_ticket", resource_id=ticket.id, route="/support") if recipient and ticket.organization_id else None
    await db.commit()
    recipients = {ticket.requester_user_id} if admin and ticket.requester_user_id and not body.internal else set()
    if not admin:
        recipients = {user.id for user in (await db.scalars(select(User).where(User.is_platform_admin.is_(True), User.is_active.is_(True)))).all()}
    await realtime_hub.publish(ticket.organization_id or actor.organization_id, "support.message", {"ticket_id": ticket.id}, recipients)
    if notification:
        await realtime_hub.publish(ticket.organization_id, "notification.created", notification_json(notification), {recipient})
    return {"id": message.id}


@router.patch("/support/{ticket_id}/status")
async def support_status(ticket_id: str, body: SupportStatusInput, actor: User = Depends(require_permission("support.manage")), db: AsyncSession = Depends(get_db)):
    ticket = await visible_ticket(ticket_id, actor, db, True);ticket.status = body.status;await db.commit()
    await realtime_hub.publish(ticket.organization_id or actor.organization_id, "support.updated", {"ticket_id": ticket.id, "status": ticket.status}, {ticket.requester_user_id} if ticket.requester_user_id else set())
    return ticket_json(ticket)


@router.get("/public/support/{ticket_id}")
async def guest_support_detail(ticket_id: str, token: str, db: AsyncSession = Depends(get_db)):
    ticket = await db.scalar(select(SupportTicket).where(SupportTicket.id == ticket_id, SupportTicket.guest_token_hash == hash_token(token)))
    if not ticket:
        raise HTTPException(status_code=404, detail="Support ticket not found")
    messages = await support_repository.list(ticket.organization_id or "platform", ticket.id, False)
    return ticket_json(ticket, messages)


@router.post("/public/support/{ticket_id}/messages", status_code=201)
async def guest_support_reply(ticket_id: str, token: str, body: SupportMessageInput, request: Request, db: AsyncSession = Depends(get_db)):
    public_limiter.check(request, "guest-support-reply", 20, 3600)
    ticket = await db.scalar(select(SupportTicket).where(SupportTicket.id == ticket_id, SupportTicket.guest_token_hash == hash_token(token)))
    if not ticket:
        raise HTTPException(status_code=404, detail="Support ticket not found")
    message = await add_support_message(db, ticket, author_name=ticket.requester_name, body=body.body, sender_type="guest");ticket.updated_at = datetime.now(UTC);await db.commit()
    return {"id": message.id}
