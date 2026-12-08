import hashlib
import hmac
import re
from datetime import UTC, datetime

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
SHA = re.compile(r"^[0-9a-f]{40}$")
ACTIVE_DEPLOYMENTS = {"publishing", "verifying"}


def parse_version(value: str) -> tuple[int, int, int]:
    match = SEMVER.fullmatch(value.strip())
    if not match:
        raise ValueError("Version must use MAJOR.MINOR.PATCH")
    return tuple(int(part) for part in match.groups())


def suggest_version(current: str | None, kind: str) -> str:
    if kind not in {"major", "minor", "patch"}:
        raise ValueError("Release type must be major, minor, or patch")
    if not current:
        return {"major": "1.0.0", "minor": "0.2.0", "patch": "0.1.1"}[kind]
    major, minor, patch = parse_version(current)
    if kind == "major":
        return f"{major + 1}.0.0"
    if kind == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def valid_sha(value: str) -> bool:
    return bool(SHA.fullmatch(value.strip().lower()))


def link_status(link, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    if link.revoked_at:
        return "revoked"
    expires_at = link.expires_at
    if expires_at is not None and expires_at.replace(tzinfo=UTC) <= now:
        return "expired"
    if link.max_uses is not None and link.use_count >= link.max_uses:
        return "usage_limit"
    if link.inactive:
        return "inactive"
    return "active"


def approve_release(release, sha: str) -> None:
    if not valid_sha(sha) or sha.lower() != release.commit_sha.lower():
        raise ValueError("Approval must match the release commit")
    release.approved_sha = sha.lower()


def approval_is_current(release) -> bool:
    return bool(release.approved_sha) and release.approved_sha.lower() == release.commit_sha.lower()


def rollback_allowed(target_revision: str | None, current_revision: str | None) -> bool:
    if not target_revision or not current_revision:
        return False
    return target_revision == current_revision


def public_release_allowed(origin: str, commit_sha: str, github_sha: str | None) -> bool:
    if origin != "local":
        return True
    return bool(github_sha) and github_sha.lower() == commit_sha.lower()


def deployment_lock_held(statuses: list[str]) -> bool:
    return any(status in ACTIVE_DEPLOYMENTS for status in statuses)


def verify_github_signature(secret: str, body: bytes, header: str | None) -> bool:
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def sensitive_path(path: str) -> bool:
    name = path.replace("\\", "/").lower()
    base = name.rsplit("/", 1)[-1]
    return (
        base in {".env", ".env.production", ".env.local"}
        or base.startswith(".env.")
        or base.endswith((".pem", ".key", ".p12"))
        or "credentials" in base
        or name.startswith("dist/")
        or "/dist/" in f"/{name}"
        or name.endswith((".db", ".sqlite", ".sqlite3"))
    )


def parse_porcelain(text: str) -> dict[str, list[str]]:
    modified, added, deleted = [], [], []
    for line in text.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].split(" -> ")[-1]
        if sensitive_path(path):
            continue
        code = line[:2]
        if "D" in code:
            deleted.append(path)
        elif "?" in code or "A" in code:
            added.append(path)
        else:
            modified.append(path)
    return {"modified": modified, "added": added, "deleted": deleted}


def sync_status(*, dirty: bool, ahead: int, behind: int, remote_sha: str | None, deployed_sha: str | None, agent_online: bool | None) -> str:
    if behind and ahead:
        return "merge_required"
    if dirty:
        return "uncommitted_changes"
    if ahead:
        return "unpushed_commits"
    if behind:
        return "main_branch_behind"
    if remote_sha and deployed_sha and remote_sha != deployed_sha:
        return "ready_to_publish"
    if deployed_sha is None and remote_sha:
        return "ready_to_publish"
    if agent_online is False:
        return "development_computer_offline"
    if remote_sha and deployed_sha and remote_sha == deployed_sha:
        return "up_to_date"
    return "unknown"
