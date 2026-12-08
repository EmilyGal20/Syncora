from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    environment: str = "development"
    app_mode: bool = Field(default=False, validation_alias=AliasChoices("APP_MODE", "SYNCORA_APP"))
    database_url: str = "sqlite+aiosqlite:///./syncora.db"
    jwt_secret: str = Field(default="development-only-secret-change-me-32-chars")
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    cors_origins: str = "http://localhost:8600,http://127.0.0.1:8600"
    cors_origin_regex: str | None = (
        r"^https?://(localhost|127\.0\.0\.1|\[::1\]|10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|[a-zA-Z0-9-]+(?:\.local)?)(:\d+)?$"
    )
    audit_service_url: str = "http://localhost:8501"
    audit_service_key: str = "development-audit-key"
    dev_admin_email: str = "admin@syncora.dev"
    dev_admin_password: str = "ChangeMe123!"
    cookie_secure: bool | None = None
    cookie_samesite: str = "lax"
    cookie_domain: str = ""
    public_api_url: str = ""
    trusted_hosts: str = ""
    email_enabled: bool = False
    email_provider: str = "disabled"
    email_from: str = "info@syncora.life"
    email_support: str = "cosupport@syncora.life"
    graph_tenant_id: str = ""
    graph_client_id: str = ""
    graph_client_secret: str = ""
    graph_sender: str = "cosupport@syncora.life"
    github_token: str = ""
    github_repository: str = "EmilyGal20/Syncora"
    github_webhook_secret: str = ""
    deploy_enabled: bool = False
    platform_recovery_code: str = ""
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""
    bootstrap_admin_name: str = "Syncora Administrator"
    storage_backend: str = "local"
    storage_local_root: str = "./storage"
    upload_max_bytes: int = 25 * 1024 * 1024
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_database: str = "syncora_dev"
    public_app_url: str = "http://localhost:8600"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
