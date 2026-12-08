import asyncio
from pathlib import Path

import pytest

from app.bootstrap import require_bootstrap_credentials
from app.config import Settings
from app.email_delivery import send_email
from app.production import assert_production_safe

ROOT = Path(__file__).resolve().parents[3]


def _production(**overrides) -> Settings:
    values = dict(
        environment="production",
        database_url="postgresql+asyncpg://syncora:secret@postgres:5432/syncora",
        jwt_secret="a" * 48,
        cors_origins="https://app.syncora.life",
        cors_origin_regex="",
        audit_service_key="b" * 32,
        public_app_url="https://app.syncora.life",
        public_api_url="https://api.syncora.life",
        trusted_hosts="api.syncora.life,localhost,127.0.0.1",
        cookie_secure=True,
        email_enabled=False,
    )
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_bootstrap_rejects_the_development_password():
    with pytest.raises(RuntimeError, match="BOOTSTRAP_ADMIN_PASSWORD"):
        require_bootstrap_credentials("admin@syncora.life", "ChangeMe123!")


def test_bootstrap_accepts_a_long_unique_password():
    require_bootstrap_credentials("admin@syncora.life", "a-long-unique-password")


def test_production_settings_are_accepted():
    assert_production_safe(_production())


def test_production_rejects_placeholder_secret():
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        assert_production_safe(_production(jwt_secret="development-only-secret-change-me-32-chars"))


def test_production_rejects_wildcard_cors():
    with pytest.raises(RuntimeError, match="CORS"):
        assert_production_safe(_production(cors_origins="*"))


def test_production_rejects_origin_regex():
    with pytest.raises(RuntimeError, match="CORS_ORIGIN_REGEX"):
        assert_production_safe(_production(cors_origin_regex=r"https://.*"))


def test_development_skips_production_checks():
    assert_production_safe(Settings(_env_file=None, environment="development"))


def test_refresh_cookie_is_secure_in_production(monkeypatch):
    from app.routers import auth

    monkeypatch.setattr(auth.settings, "environment", "production", raising=False)
    monkeypatch.setattr(auth.settings, "cookie_secure", None, raising=False)
    monkeypatch.setattr(auth.settings, "cookie_samesite", "lax", raising=False)
    monkeypatch.setattr(auth.settings, "cookie_domain", "", raising=False)
    params = auth.refresh_cookie_params()
    assert params["httponly"] is True
    assert params["secure"] is True
    assert params["samesite"] == "lax"
    assert params["path"] == "/api/v1/auth"


def test_email_stays_disabled():
    assert asyncio.run(send_email("person@example.com", "Hello", "Body")) is False


def test_production_compose_keeps_data_services_private():
    text = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "5432:5432" not in text
    assert "27017:27017" not in text
    assert "8500:8500" not in text
    assert "8501:8501" not in text
    assert '"80:80"' in text
    assert '"443:443"' in text


def test_caddy_routes_public_hosts_only():
    text = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    assert "app.syncora.life" in text
    assert "api.syncora.life" in text
    assert "www.syncora.life" in text
    assert "5432" not in text
