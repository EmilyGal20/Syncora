from collections.abc import Callable

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import attributes, selectinload

from .database import get_db
from .models import AccessGrant, Organization, Role, User, WorkspaceMembership
from .security import decode_access_token

bearer = HTTPBearer(auto_error=False)


async def authenticated_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = decode_access_token(credentials.credentials)
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token") from exc
    result = await db.execute(
        select(User)
        .options(selectinload(User.roles).selectinload(Role.permissions))
        .where(User.id == payload.get("sub"))
    )
    user = result.scalar_one_or_none()
    workspace_id = payload.get("org")
    if not user or not user.is_active or not workspace_id:
        raise HTTPException(status_code=401, detail="Account is unavailable")
    home_organization_id = user.organization_id
    if workspace_id != home_organization_id:
        membership = await db.scalar(
            select(WorkspaceMembership.id).where(
                WorkspaceMembership.user_id == user.id,
                WorkspaceMembership.organization_id == workspace_id,
                WorkspaceMembership.is_active.is_(True),
            )
        )
        if not user.is_platform_admin or not membership:
            raise HTTPException(status_code=401, detail="Workspace access is unavailable")
    workspace = await db.scalar(
        select(Organization).where(Organization.id == workspace_id, Organization.is_active.is_(True))
    )
    if not workspace:
        raise HTTPException(status_code=401, detail="Workspace is unavailable")
    user._home_organization_id = home_organization_id
    user._workspace = workspace
    attributes.set_committed_value(user, "organization_id", workspace_id)
    role_ids = [role.id for role in user.roles]
    grants = list(
        (
            await db.scalars(
                select(AccessGrant)
                .options(selectinload(AccessGrant.permission))
                .where(
                    AccessGrant.organization_id == user.organization_id,
                    ((AccessGrant.principal_type == "user") & (AccessGrant.principal_id == user.id))
                    | ((AccessGrant.principal_type == "role") & (AccessGrant.principal_id.in_(role_ids))),
                )
            )
        ).all()
    )
    user._access_grants = grants
    return user


async def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    user = await authenticated_user(credentials, db)
    if user.must_change_password:
        raise HTTPException(status_code=403, detail="Password change required")
    return user


def permission_codes(user: User) -> set[str]:
    return set(permission_scopes(user))


def permission_scopes(user: User) -> dict[str, str]:
    codes = set()
    for grant in getattr(user, "_access_grants", []):
        permission = getattr(grant, "permission", None)
        code = getattr(permission, "code", None) if permission is not None else None
        if code:
            codes.add(code)
    return {code: scope for code in codes if (scope := access_scope(user, code)) is not None}


SCOPE_RANK = {"OWN": 0, "TEAM": 1, "DEPARTMENT": 2, "ORGANIZATION": 3}


def access_scope(user: User, code: str) -> str | None:
    if user.is_platform_admin:
        return "ORGANIZATION"
    grants = [g for g in getattr(user, "_access_grants", []) if g.permission.code == code]
    direct = [g for g in grants if g.principal_type == "user"]
    if any(g.effect == "deny" for g in direct):
        return None
    direct_allow = [g.scope for g in direct if g.effect == "allow"]
    if direct_allow:
        return max(direct_allow, key=lambda value: SCOPE_RANK[value])
    role_scopes = [g.scope for g in grants if g.principal_type == "role" and g.effect == "allow"]
    if role_scopes:
        return max(role_scopes, key=lambda value: SCOPE_RANK[value])
    return None


def explicit_scope(user: User, code: str) -> str | None:
    grants = [grant for grant in getattr(user, "_access_grants", []) if getattr(getattr(grant, "permission", None), "code", None) == code]
    direct = [grant for grant in grants if grant.principal_type == "user"]
    if any(grant.effect == "deny" for grant in direct):
        return None
    direct_allow = [grant.scope for grant in direct if grant.effect == "allow"]
    if direct_allow:
        return max(direct_allow, key=lambda value: SCOPE_RANK[value])
    role_scopes = [grant.scope for grant in grants if grant.principal_type == "role" and grant.effect == "allow"]
    if role_scopes:
        return max(role_scopes, key=lambda value: SCOPE_RANK[value])
    return None


def require_platform(code: str) -> Callable:
    async def dependency(user: User = Depends(current_user)) -> User:
        if not user.is_platform_admin or explicit_scope(user, code) is None:
            raise HTTPException(status_code=403, detail=f"Platform permission required: {code}")
        return user

    return dependency


def require_permission(code: str) -> Callable:
    async def dependency(user: User = Depends(current_user)) -> User:
        if access_scope(user, code) is None:
            raise HTTPException(status_code=403, detail=f"Permission required: {code}")
        return user

    return dependency


def require_any_permission(*codes: str) -> Callable:
    async def dependency(user: User = Depends(current_user)) -> User:
        if any(access_scope(user, code) is not None for code in codes):
            return user
        raise HTTPException(status_code=403, detail=f"Permission required: {' or '.join(codes)}")

    return dependency


def assert_tenant(entity_organization_id: str, user: User) -> None:
    if entity_organization_id != user.organization_id:
        raise HTTPException(status_code=404, detail="Resource not found")
