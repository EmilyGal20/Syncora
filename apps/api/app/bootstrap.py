"""Create the first production administrator. Does nothing once any user exists."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import (
    Dashboard,
    DashboardWidget,
    NavigationItem,
    Organization,
    Permission,
    Role,
    User,
    UserPreference,
    WorkspaceMembership,
)
from .security import hash_password
from .seed import PERMISSIONS, ensure_access_grants, seed_default_app_notices

WEAK_PASSWORDS = {"ChangeMe123!", "Manager123!", "Member123!"}


def require_bootstrap_credentials(email: str, password: str) -> None:
    if "@" not in email:
        raise RuntimeError("BOOTSTRAP_ADMIN_EMAIL is required before the first production start")
    if len(password) < 12 or password in WEAK_PASSWORDS or "replace-with" in password.lower():
        raise RuntimeError("BOOTSTRAP_ADMIN_PASSWORD must be a unique password of at least 12 characters")


def local_admin_password() -> tuple[str, str]:
    from pathlib import Path
    import secrets

    folder = Path(__file__).resolve().parents[3] / "runtime" / "production"
    folder.mkdir(parents=True, exist_ok=True)
    email_file = folder / "admin-email.txt"
    password_file = folder / "admin-once.txt"
    email = email_file.read_text(encoding="utf-8").strip() if email_file.exists() else "admin@localhost"
    if password_file.exists():
        password = password_file.read_text(encoding="utf-8").strip()
    else:
        password = secrets.token_urlsafe(18)
        password_file.write_text(password, encoding="utf-8")
        email_file.write_text(email, encoding="utf-8")
    return email, password


async def bootstrap_production_admin(db: AsyncSession) -> None:
    settings = get_settings()
    if settings.environment not in {"production", "local"}:
        return
    if await db.scalar(select(User.id).limit(1)):
        return
    email = settings.bootstrap_admin_email.strip().lower()
    password = settings.bootstrap_admin_password
    if settings.environment == "local" and (not email or not password):
        email, password = local_admin_password()
    require_bootstrap_credentials(email, password)
    org = Organization(name="Syncora", slug="syncora")
    db.add(org)
    await db.flush()
    permissions = [
        Permission(code=code, group=code.split(".")[0].title(), description=code.replace(".", " ").title())
        for code in PERMISSIONS
    ]
    db.add_all(permissions)
    await db.flush()
    admin_role = Role(
        organization_id=org.id,
        name="Organization Admin",
        description="Full organization administration",
        permissions=permissions,
    )
    member_role = Role(organization_id=org.id, name="Member", description="Daily workspace access", permissions=[])
    db.add_all([admin_role, member_role])
    await db.flush()
    await ensure_access_grants(db, org, admin_role, member_role)
    username = email.split("@", 1)[0][:80] or "admin"
    admin = User(
        organization_id=org.id,
        username=username,
        email=email,
        full_name=settings.bootstrap_admin_name.strip() or "Syncora Administrator",
        password_hash=hash_password(password),
        roles=[admin_role],
        is_platform_admin=True,
        must_change_password=True,
        locale="en",
    )
    db.add(admin)
    await db.flush()
    db.add(UserPreference(user_id=admin.id, timezone="Asia/Jerusalem"))
    db.add(WorkspaceMembership(user_id=admin.id, organization_id=org.id, access_level="administrator"))
    db.add_all(
        [
            NavigationItem(organization_id=org.id, title=title, icon=icon, route=route, required_permission=permission, order=order)
            for title, icon, route, permission, order in (
                ("Dashboard", "Dashboard", "/dashboard", None, 0),
                ("My Work", "CheckCircle", "/tasks", "tasks.view", 10),
                ("Schedule", "CalendarMonth", "/schedule", "schedule.view", 20),
                ("Notes", "Notes", "/notes", "notes.view_own", 25),
                ("Teams", "Groups", "/teams", "teams.view", 30),
                ("Announcements", "Campaign", "/announcements", "announcements.view", 40),
            )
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
    await seed_default_app_notices(db, org)
    await db.commit()
