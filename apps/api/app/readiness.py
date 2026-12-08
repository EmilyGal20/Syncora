"""Honest production-readiness facts. Missing infrastructure stays unverified."""

import shutil
from pathlib import Path


def classify(configured: bool, connected: bool = False, verified: bool = False) -> str:
    if verified:
        return "verified"
    if connected:
        return "connected"
    if configured:
        return "verification_pending"
    return "not_configured"


def build_checklist(facts: dict) -> list[dict]:
    def item(key: str, label: str, mandatory: bool, status: str, detail: str) -> dict:
        return {"key": key, "label": label, "mandatory": mandatory, "status": status, "detail": detail}

    return [
        item("hosting", "Hosting configured", True, "not_verified", "No VPS has been approved or checked from this application."),
        item("docker", "Docker build and Compose startup", True, "not_verified", "Docker is not verified on this computer."),
        item("dns", "DNS configured", True, "not_verified" if not facts.get("dns_verified") else "verified", "Public DNS is checked only after the server exists."),
        item("https", "HTTPS verified", True, "verified" if facts.get("https_verified") else "not_verified", "Certificate checks run from the production server."),
        item("github", "GitHub connected", True, classify(facts.get("github_configured"), facts.get("github_connected"), facts.get("github_verified")), "A token in the environment is not the same as a successful API call."),
        item("deploy", "Deployment environment", True, "configured" if facts.get("deploy_enabled") else "not_configured", "DEPLOY_ENABLED stays false until you set it on the server."),
        item("agent", "Development agent", False, "connected" if facts.get("agent_online") else "disconnected", "Optional. Production keeps running when the computer is off."),
        item("migrations", "Database migrations", True, "verification_pending", "Alembic runs on container start. That has not been executed against production."),
        item("backup", "Backup and recovery", True, "not_verified", "Scripts exist. A production backup has not been verified."),
        item("admin", "Production administrator", True, "configured" if facts.get("bootstrap_configured") or facts.get("has_admin") else "not_configured", "The first production admin is created only on an empty production database."),
        item("external", "External access", True, "not_verified", "No phone or outside network has been checked."),
        item("visibility", "Public and private modes", True, "verification_pending", "The API enforces both modes. They have not been tested on the public domain."),
        item("publishing", "Publishing", True, "not_verified", "No release has been deployed and health-checked."),
        item("rollback", "Rollback", True, "not_verified", "Rollback needs a stored artifact digest from a real deployment."),
        item("email", "Email", False, classify(facts.get("email_configured"), facts.get("email_enabled")), "Optional. Mail stays off until Graph credentials exist."),
        item("staging", "Staging", False, "not_configured", "Optional. staging.syncora.life is not provisioned."),
    ]


def disk_facts() -> dict:
    try:
        usage = shutil.disk_usage(Path.cwd().anchor or ".")
    except OSError as exc:
        return {"available": False, "reason": type(exc).__name__}
    return {"available": True, "total_bytes": usage.total, "free_bytes": usage.free, "used_bytes": usage.used}


def host_metrics() -> dict:
    return {
        "cpu": {"available": False, "reason": "No host metrics agent is connected."},
        "memory": {"available": False, "reason": "No host metrics agent is connected."},
        "disk": disk_facts(),
        "caddy": {"available": False, "reason": "Caddy is not running on this computer."},
    }
