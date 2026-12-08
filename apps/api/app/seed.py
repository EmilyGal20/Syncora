from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .install_prompt import normalize_install_prompt
from .models import (
    AccessGrant,
    Announcement,
    AppNotice,
    Dashboard,
    DashboardWidget,
    Department,
    Event,
    NavigationItem,
    Organization,
    Permission,
    Role,
    Task,
    Team,
    User,
    UserPreference,
    WorkspaceMembership,
)
from .security import hash_password

_PERMISSIONS = [
    "dashboard.view",
    "dashboard.manage",
    "users.view",
    "users.create",
    "users.edit",
    "users.delete",
    "roles.manage",
    "teams.view",
    "teams.manage",
    "departments.view",
    "departments.manage",
    "tasks.view",
    "tasks.create",
    "tasks.edit",
    "tasks.delete",
    "navigation.manage",
    "settings.view",
    "settings.manage",
    "audit.view",
    "announcements.view",
    "announcements.manage",
    "schedule.view",
    "schedule.create",
    "schedule.edit",
    "schedule.delete",
    "schedule.manage",
    "announcements.create",
    "announcements.edit",
    "announcements.delete",
    "users.manage",
    "files.view",
    "files.upload",
    "files.download",
    "files.delete",
    "dashboards.create",
    "dashboards.edit",
    "dashboards.delete",
    "dashboards.publish",
    "dashboards.assign",
    "dashboards.export_pdf",
    "dashboards.export_excel",
    "platform.workspaces.manage",
    "shows.view",
    "shows.manage",
    "rehearsals.view",
    "rehearsals.manage",
    "songs.view",
    "songs.manage",
    "setlists.view",
    "setlists.manage",
    "setlists.export_pdf",
    "equipment.view",
    "equipment.manage",
    "expenses.view",
    "expenses.manage",
    "expenses.export_excel",
    "access_requests.manage",
    "support.view",
    "support.reply",
    "support.manage",
    "support.internal_notes",
    "notes.view_own",
    "notes.create",
    "notes.edit_own",
    "notes.delete_own",
    "notes.view_shared",
    "notes.manage_shared",
    "booking.manage",
    "profile.view",
    "profile.edit",
    "engine.dashboard",
    "engine.tasks",
    "engine.board",
    "engine.projects",
    "engine.calendar",
    "engine.analytics",
    "engine.planner",
    "app.install.navbar",
    "app.install.notice",
    "app.install.manage",
    "system_notifications.button",
    "system_notifications.receive",
    "system_notifications.enabled",
    "system_notifications.manage",
]


from .platform_permissions import PLATFORM_ONLY, PLATFORM_PERMISSIONS

PERMISSIONS = _PERMISSIONS + PLATFORM_PERMISSIONS


async def ensure_access_grants(db: AsyncSession, org: Organization, admin_role: Role, member_role: Role) -> None:
    existing_codes = set((await db.scalars(select(Permission.code))).all())
    db.add_all(
        [
            Permission(code=code, group=code.split(".")[0].title(), description=code.replace(".", " ").title())
            for code in PERMISSIONS
            if code not in existing_codes
        ]
    )
    await db.flush()
    obsolete_ids = list((await db.scalars(select(Permission.id).where(Permission.code.in_(["app.install", "app.install_notice"])))).all())
    if obsolete_ids:
        await db.execute(delete(AccessGrant).where(AccessGrant.permission_id.in_(obsolete_ids)))
        await db.execute(delete(Permission).where(Permission.id.in_(obsolete_ids)))
        await db.flush()
    live_ids = list((await db.scalars(select(Permission.id))).all())
    if live_ids:
        await db.execute(delete(AccessGrant).where(AccessGrant.permission_id.not_in(live_ids)))
        await db.flush()
    permissions = {p.code: p for p in (await db.scalars(select(Permission))).all()}
    existing_admin = set(
        (
            await db.scalars(
                select(AccessGrant.permission_id).where(
                    AccessGrant.organization_id == org.id,
                    AccessGrant.principal_type == "role",
                    AccessGrant.principal_id == admin_role.id,
                )
            )
        ).all()
    )
    existing_member = set(
        (
            await db.scalars(
                select(AccessGrant.permission_id).where(
                    AccessGrant.organization_id == org.id,
                    AccessGrant.principal_type == "role",
                    AccessGrant.principal_id == member_role.id,
                )
            )
        ).all()
    )
    db.add_all(
        [
            AccessGrant(
                organization_id=org.id,
                principal_type="role",
                principal_id=admin_role.id,
                permission_id=p.id,
                scope="ORGANIZATION",
                effect="allow",
            )
            for p in permissions.values()
            if p.id not in existing_admin and p.code not in PLATFORM_ONLY
        ]
    )
    member_codes = {
        "dashboard.view",
        "tasks.view",
        "tasks.create",
        "schedule.view",
        "schedule.create",
        "teams.view",
        "announcements.view",
        "notes.view_own",
        "notes.create",
        "notes.edit_own",
        "notes.delete_own",
        "engine.dashboard",
        "engine.tasks",
        "engine.board",
        "engine.projects",
        "engine.calendar",
        "engine.analytics",
        "engine.planner",
        "profile.view",
        "profile.edit",
        "app.install.navbar",
        "app.install.notice",
        "system_notifications.button",
        "system_notifications.receive",
        "system_notifications.enabled",
    }
    db.add_all(
        [
            AccessGrant(
                organization_id=org.id,
                principal_type="role",
                principal_id=member_role.id,
                permission_id=permissions[code].id,
                scope="OWN",
                effect="allow",
            )
            for code in member_codes
            if permissions[code].id not in existing_member
        ]
    )


async def seed_default_app_notices(db: AsyncSession, org: Organization) -> None:
    existing = await db.scalar(select(AppNotice.id).where(AppNotice.organization_id == org.id))
    if existing:
        return
    prompt = normalize_install_prompt(getattr(org, "install_prompt", None))
    db.add(
        AppNotice(
            organization_id=org.id,
            message=prompt["message"],
            enabled=prompt["notice"],
            audience="organization",
            target_ids=[],
        )
    )


async def ensure_platform_grants(db: AsyncSession) -> None:
    existing = set((await db.scalars(select(Permission.code))).all())
    db.add_all(
        [
            Permission(code=code, group="Platform", description=code.replace(".", " ").title())
            for code in PLATFORM_PERMISSIONS
            if code not in existing
        ]
    )
    await db.flush()
    permissions = {
        item.code: item
        for item in (await db.scalars(select(Permission).where(Permission.code.in_(PLATFORM_PERMISSIONS)))).all()
    }
    admins = (await db.scalars(select(User).where(User.is_platform_admin.is_(True)))).all()
    for admin in admins:
        held = set(
            (
                await db.scalars(
                    select(Permission.code)
                    .join(AccessGrant, AccessGrant.permission_id == Permission.id)
                    .where(
                        AccessGrant.organization_id == admin.organization_id,
                        AccessGrant.principal_type == "user",
                        AccessGrant.principal_id == admin.id,
                        AccessGrant.effect == "allow",
                    )
                )
            ).all()
        )
        db.add_all(
            [
                AccessGrant(
                    organization_id=admin.organization_id,
                    principal_type="user",
                    principal_id=admin.id,
                    permission_id=permission.id,
                    scope="ORGANIZATION",
                    effect="allow",
                )
                for code, permission in permissions.items()
                if code not in held
            ]
        )
    await db.commit()


async def seed(db: AsyncSession) -> None:
    existing_org = await db.scalar(select(Organization).limit(1))
    if existing_org:
        roles = {
            role.name: role
            for role in (await db.scalars(select(Role).where(Role.organization_id == existing_org.id))).all()
        }
        if "Organization Admin" in roles and "Member" in roles:
            await ensure_access_grants(db, existing_org, roles["Organization Admin"], roles["Member"])
            platform = await db.scalar(
                select(User).where(
                    User.email == get_settings().dev_admin_email.lower(), User.organization_id == existing_org.id
                )
            )
            if platform:
                platform.is_platform_admin = True
                membership = await db.scalar(
                    select(WorkspaceMembership.id).where(
                        WorkspaceMembership.user_id == platform.id,
                        WorkspaceMembership.organization_id == existing_org.id,
                    )
                )
                if not membership:
                    db.add(
                        WorkspaceMembership(
                            user_id=platform.id, organization_id=existing_org.id, access_level="administrator"
                        )
                    )
            notes_nav = await db.scalar(
                select(NavigationItem).where(
                    NavigationItem.organization_id == existing_org.id, NavigationItem.route == "/notes"
                )
            )
            if not notes_nav:
                db.add(
                    NavigationItem(
                        organization_id=existing_org.id,
                        title="Notes",
                        title_en="Notes",
                        title_he="Notes",
                        icon="Notes",
                        route="/notes",
                        required_permission="notes.view_own",
                        order=25,
                    )
                )
            await seed_default_app_notices(db, existing_org)
            await db.commit()
        return
    settings = get_settings()
    org = Organization(name="Syncora Demo", slug="syncora-demo")
    db.add(org)
    await db.flush()
    sales = Department(organization_id=org.id, name="Operations")
    product = Team(organization_id=org.id, name="Product")
    db.add_all([sales, product])
    await db.flush()
    perms = [
        Permission(code=code, group=code.split(".")[0].title(), description=code.replace(".", " ").title())
        for code in PERMISSIONS
    ]
    db.add_all(perms)
    await db.flush()
    admin_role = Role(
        organization_id=org.id,
        name="Organization Admin",
        description="Full organization administration",
        permissions=perms,
    )
    member_role = Role(
        organization_id=org.id,
        name="Member",
        description="Daily workspace access",
        permissions=[
            p
            for p in perms
            if p.code
            in {"dashboard.view", "tasks.view", "tasks.create", "teams.view", "schedule.view", "announcements.view"}
        ],
    )
    db.add_all([admin_role, member_role])
    await db.flush()
    await ensure_access_grants(db, org, admin_role, member_role)
    admin = User(
        organization_id=org.id,
        username="admin",
        email=settings.dev_admin_email.lower(),
        full_name="Demo Administrator",
        password_hash=hash_password(settings.dev_admin_password),
        department_id=sales.id,
        team_id=product.id,
        roles=[admin_role],
        is_platform_admin=True,
    )
    manager = User(
        organization_id=org.id,
        username="manager",
        email="manager@syncora.dev",
        full_name="Maya Cohen",
        password_hash=hash_password("Manager123!"),
        department_id=sales.id,
        team_id=product.id,
        roles=[member_role],
    )
    employee = User(
        organization_id=org.id,
        username="member",
        email="member@syncora.dev",
        full_name="Noah Levi",
        password_hash=hash_password("Member123!"),
        department_id=sales.id,
        team_id=product.id,
        roles=[member_role],
    )
    db.add_all([admin, manager, employee])
    await db.flush()
    db.add_all([UserPreference(user_id=u.id, timezone="Asia/Jerusalem") for u in [admin, manager, employee]])
    db.add(WorkspaceMembership(user_id=admin.id, organization_id=org.id, access_level="administrator"))
    nav = [
        ("Dashboard", "Dashboard", "/dashboard", None, 0),
        ("My Work", "CheckCircle", "/tasks", "tasks.view", 10),
        ("Schedule", "CalendarMonth", "/schedule", "schedule.view", 20),
        ("Notes", "Notes", "/notes", "notes.view_own", 25),
        ("Teams", "Groups", "/teams", "teams.view", 30),
        ("Announcements", "Campaign", "/announcements", "announcements.view", 40),
    ]
    db.add_all(
        [
            NavigationItem(organization_id=org.id, title=t, icon=i, route=r, required_permission=p, order=o)
            for t, i, r, p, o in nav
        ]
    )
    dashboard = Dashboard(organization_id=org.id, name="Company overview", is_default=True)
    dashboard.widgets = [
        DashboardWidget(type="kpi", title="Open tasks", position=0, width=4, configuration={"metric": "open_tasks"}),
        DashboardWidget(type="task_summary", title="Work at a glance", position=1, width=8, configuration={}),
        DashboardWidget(type="announcements", title="Announcements", position=2, width=6, configuration={}),
        DashboardWidget(type="schedule", title="Upcoming", position=3, width=6, configuration={}),
    ]
    db.add(dashboard)
    db.add_all(
        [
            Task(
                organization_id=org.id,
                title="Review onboarding workflow",
                description="Confirm ownership and due dates",
                status="in_progress",
                priority="high",
                assignee_id=manager.id,
                creator_id=admin.id,
                team_id=product.id,
                due_date=datetime.now(UTC) + timedelta(days=2),
                tags=["operations"],
            ),
            Task(
                organization_id=org.id,
                title="Publish weekly update",
                status="todo",
                priority="medium",
                assignee_id=employee.id,
                creator_id=admin.id,
                team_id=product.id,
                due_date=datetime.now(UTC) + timedelta(days=4),
                tags=["communication"],
            ),
            Event(
                organization_id=org.id,
                title="Company planning",
                starts_at=datetime.now(UTC) + timedelta(days=1),
                ends_at=datetime.now(UTC) + timedelta(days=1, hours=1),
                creator_id=admin.id,
                owner_user_id=admin.id,
            ),
            Announcement(
                organization_id=org.id,
                title="Welcome to Syncora",
                body="Your shared workspace is ready.",
                published=True,
            ),
        ]
    )
    await seed_default_app_notices(db, org)
    await db.commit()
