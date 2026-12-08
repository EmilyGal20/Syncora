from .config import Settings


def assert_production_safe(settings: Settings) -> None:
    if settings.environment != "production":
        return
    secret = settings.jwt_secret
    if len(secret) < 32 or any(marker in secret.lower() for marker in ("change", "development", "replace-with")):
        raise RuntimeError("JWT_SECRET is not safe for production")
    if len(settings.audit_service_key) < 16 or "development" in settings.audit_service_key.lower():
        raise RuntimeError("AUDIT_SERVICE_KEY is not safe for production")
    if not settings.database_url.startswith("postgresql"):
        raise RuntimeError("Production DATABASE_URL must use PostgreSQL")
    origins = [origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()]
    if not origins or any(origin == "*" or not origin.startswith("https://") for origin in origins):
        raise RuntimeError("Production CORS_ORIGINS must be an explicit https origin list")
    if settings.cors_origin_regex:
        raise RuntimeError("Production must not use CORS_ORIGIN_REGEX")
    if not settings.public_app_url.startswith("https://"):
        raise RuntimeError("PUBLIC_APP_URL must use HTTPS in production")
    if not settings.public_api_url.startswith("https://"):
        raise RuntimeError("PUBLIC_API_URL must use HTTPS in production")
    if settings.cookie_secure is False:
        raise RuntimeError("COOKIE_SECURE must stay enabled in production")
    hosts = [host.strip() for host in settings.trusted_hosts.split(",") if host.strip()]
    if not any(any(char.isalpha() for char in host) for host in hosts):
        raise RuntimeError("TRUSTED_HOSTS must include the public API hostname")
    if settings.email_enabled and settings.email_provider != "graph":
        raise RuntimeError("EMAIL_ENABLED requires EMAIL_PROVIDER=graph")
    if settings.email_enabled and not all(
        (settings.graph_tenant_id, settings.graph_client_id, settings.graph_client_secret, settings.graph_sender)
    ):
        raise RuntimeError("Microsoft Graph credentials are incomplete")
