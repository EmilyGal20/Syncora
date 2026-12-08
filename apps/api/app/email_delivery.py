"""Outbound mail. Disabled until Microsoft Graph application credentials are configured."""

import logging

import httpx

from .config import get_settings

logger = logging.getLogger("syncora.email")


async def send_email(to: str, subject: str, text: str) -> bool:
    settings = get_settings()
    if not settings.email_enabled or settings.email_provider != "graph":
        logger.info("email skipped provider=%s enabled=%s", settings.email_provider, settings.email_enabled)
        return False
    token = await _graph_token()
    payload = {
        "message": {
            "subject": subject,
            "body": {"contentType": "Text", "content": text},
            "from": {"emailAddress": {"address": settings.graph_sender}},
            "toRecipients": [{"emailAddress": {"address": to}}],
        },
        "saveToSentItems": True,
    }
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            f"https://graph.microsoft.com/v1.0/users/{settings.graph_sender}/sendMail",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
        response.raise_for_status()
    return True


async def notify_support(subject: str, body: str) -> bool:
    settings = get_settings()
    if not settings.email_enabled:
        return False
    return await send_email(settings.email_support, subject, body)


async def _graph_token() -> str:
    settings = get_settings()
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            f"https://login.microsoftonline.com/{settings.graph_tenant_id}/oauth2/v2.0/token",
            data={
                "client_id": settings.graph_client_id,
                "client_secret": settings.graph_client_secret,
                "scope": "https://graph.microsoft.com/.default",
                "grant_type": "client_credentials",
            },
        )
        response.raise_for_status()
        return response.json()["access_token"]
