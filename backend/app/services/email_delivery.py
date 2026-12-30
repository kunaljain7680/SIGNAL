"""Minimal SMTP email delivery for account verification and password recovery."""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import settings

logger = logging.getLogger(__name__)


class EmailDeliveryNotConfigured(RuntimeError):
    pass


def email_delivery_configured() -> bool:
    return bool(settings.SMTP_HOST and settings.SMTP_FROM_EMAIL)


def _deliver(message: EmailMessage) -> None:
    timeout = 15
    if settings.SMTP_USE_SSL:
        with smtplib.SMTP_SSL(
            settings.SMTP_HOST, settings.SMTP_PORT, timeout=timeout,
            context=ssl.create_default_context(),
        ) as server:
            if settings.SMTP_USERNAME:
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
            server.send_message(message)
        return

    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=timeout) as server:
        if settings.SMTP_STARTTLS:
            server.starttls(context=ssl.create_default_context())
        if settings.SMTP_USERNAME:
            server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
        server.send_message(message)


async def send_auth_code(email: str, code: str, purpose: str) -> None:
    if not email_delivery_configured():
        raise EmailDeliveryNotConfigured(
            "Email delivery is not configured. Set the SMTP environment variables to enable verification and password recovery."
        )
    if settings.SMTP_USERNAME and not settings.SMTP_PASSWORD:
        raise EmailDeliveryNotConfigured("SMTP_PASSWORD is required when SMTP_USERNAME is set.")
    if not settings.SMTP_USE_SSL and not settings.SMTP_STARTTLS:
        raise EmailDeliveryNotConfigured("SMTP delivery must use implicit TLS or STARTTLS.")

    subject, action = (
        ("Verify your SIGNAL account", "verify your email address")
        if purpose == "verify_email"
        else ("Reset your SIGNAL password", "reset your password")
    )
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.SMTP_FROM_EMAIL
    message["To"] = email
    message.set_content(
        f"Your SIGNAL verification code is {code}.\n\n"
        f"Use this code to {action}. It expires in {settings.AUTH_OTP_TTL_MINUTES} minutes.\n"
        "If you did not request this, you can ignore this email.\n"
    )
    try:
        await asyncio.to_thread(_deliver, message)
    except (OSError, smtplib.SMTPException) as exc:
        logger.exception("SIGNAL authentication email delivery failed.")
        raise RuntimeError("Email delivery failed. Please try again later.") from exc
