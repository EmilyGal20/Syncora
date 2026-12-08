from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.access_control import gate_decision, request_is_local
from app.release_policy import (
    public_release_allowed,
    approval_is_current,
    deployment_lock_held,
    link_status,
    parse_porcelain,
    parse_version,
    rollback_allowed,
    sensitive_path,
    suggest_version,
    sync_status,
    verify_github_signature,
)


def test_private_mode_blocks_anonymous_visitors():
    assert gate_decision(mode="private", maintenance=False, admitted=False, platform_admin=False) == "private"


def test_platform_admin_keeps_access_in_private_and_maintenance():
    assert gate_decision(mode="private", maintenance=True, admitted=False, platform_admin=True) == "allow"


def test_maintenance_blocks_regular_users_and_restores_visibility_only_by_toggle():
    assert gate_decision(mode="public", maintenance=True, admitted=True, platform_admin=False) == "maintenance"
    assert gate_decision(mode="public", maintenance=False, admitted=False, platform_admin=False) == "allow"


def test_local_mode_blocks_public_hosts_and_spoofed_forwarded_headers():
    assert request_is_local("127.0.0.1", "localhost:8700", "8.8.8.8") is True
    assert request_is_local("8.8.8.8", "localhost", "127.0.0.1") is False
    assert request_is_local("127.0.0.1", "app.syncora.life", None) is False
    assert gate_decision(mode="local", maintenance=False, admitted=False, platform_admin=True, loopback=False) == "local"
    assert gate_decision(mode="local", maintenance=False, admitted=False, platform_admin=False, loopback=True) == "allow"


def test_mode_switch_does_not_imply_a_database_change():
    assert gate_decision(mode="public", maintenance=False, admitted=False, platform_admin=False, loopback=False) == "allow"
    assert gate_decision(mode="private", maintenance=False, admitted=False, platform_admin=False, loopback=True) == "private"
    assert gate_decision(mode="local", maintenance=True, admitted=True, platform_admin=False, loopback=True) == "maintenance"


def test_valid_private_session_is_admitted():
    assert gate_decision(mode="private", maintenance=False, admitted=True, platform_admin=False) == "allow"


def test_link_statuses():
    now = datetime.now(UTC)
    active = SimpleNamespace(revoked_at=None, expires_at=None, max_uses=None, use_count=0, inactive=False)
    assert link_status(active, now) == "active"
    assert link_status(SimpleNamespace(**{**active.__dict__, "revoked_at": now}), now) == "revoked"
    assert link_status(SimpleNamespace(**{**active.__dict__, "expires_at": now - timedelta(minutes=1)}), now) == "expired"
    assert link_status(SimpleNamespace(**{**active.__dict__, "max_uses": 1, "use_count": 1}), now) == "usage_limit"


def test_versions_and_duplicate_protection():
    assert suggest_version(None, "major") == "1.0.0"
    assert suggest_version("0.1.0", "patch") == "0.1.1"
    assert parse_version("1.2.3") == (1, 2, 3)
    with pytest.raises(ValueError):
        parse_version("1.2")


def test_approval_is_bound_to_the_commit():
    release = SimpleNamespace(commit_sha="a" * 40, approved_sha=None)
    release.approved_sha = "b" * 40
    assert approval_is_current(release) is False
    release.approved_sha = "a" * 40
    assert approval_is_current(release) is True


def test_pushing_main_is_not_treated_as_deployed():
    assert sync_status(dirty=False, ahead=0, behind=0, remote_sha="a" * 40, deployed_sha="b" * 40, agent_online=False) == "ready_to_publish"
    assert sync_status(dirty=False, ahead=0, behind=0, remote_sha="a" * 40, deployed_sha="a" * 40, agent_online=False) == "development_computer_offline"


def test_local_release_is_not_public_until_github_has_the_same_commit():
    assert public_release_allowed("local", "a" * 40, None) is False
    assert public_release_allowed("local", "a" * 40, "b" * 40) is False
    assert public_release_allowed("local", "a" * 40, "a" * 40) is True
    assert public_release_allowed("github", "a" * 40, None) is True


def test_incompatible_rollback_is_blocked_and_data_revision_must_match():
    assert rollback_allowed("0015_publishing", "0015_publishing") is True
    assert rollback_allowed("0014_system_notifications", "0015_publishing") is False


def test_deployment_lock_and_secret_paths():
    assert deployment_lock_held(["published", "publishing"]) is True
    assert sensitive_path(".env.production") is True
    parsed = parse_porcelain(" M apps/web/src/App.tsx\n?? .env\nD  old.txt\n")
    assert parsed["modified"] == ["apps/web/src/App.tsx"]
    assert parsed["deleted"] == ["old.txt"]
    assert ".env" not in parsed["added"]


def test_webhook_signature_rejects_tampering():
    body = b'{"ok":true}'
    import hashlib
    import hmac

    secret = "webhook-secret"
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_github_signature(secret, body, signature) is True
    assert verify_github_signature(secret, body, "sha256=deadbeef") is False
    assert verify_github_signature("", body, signature) is False
