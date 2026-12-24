"""Transactional email. SMTP in production; file outbox for local development and E2E tests."""

from __future__ import annotations

import json
import smtplib
import ssl
import uuid
from datetime import UTC, datetime
from email.message import EmailMessage

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger("email")


def send_email(to: str, subject: str, text: str, kind: str) -> None:
    settings = get_settings()
    if settings.email_backend == "smtp":
        msg = EmailMessage()
        msg["From"] = settings.email_from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(text)
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
            if settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_username and settings.smtp_password:
                smtp.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            smtp.send_message(msg)
        log.info("email_sent", kind=kind)
        return
    if settings.email_backend == "file":
        # Development-only outbox; refused in production by Settings validation.
        outdir = settings.email_file_dir
        outdir.mkdir(parents=True, exist_ok=True)
        payload = {"to": to, "subject": subject, "text": text, "kind": kind,
                   "sent_at": datetime.now(UTC).isoformat()}
        (outdir / f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%f')}-{uuid.uuid4().hex[:8]}.json").write_text(
            json.dumps(payload, indent=2)
        )
        log.info("email_written_to_outbox", kind=kind)
        return
    log.info("email_console", kind=kind, subject=subject)


def verification_email(to: str, name: str, token: str) -> None:
    url = f"{get_settings().public_base_url}/verify-email?token={token}"
    send_email(
        to,
        "Verify your ReguLens email address",
        f"Hello {name},\n\nConfirm your email address to activate your ReguLens account:\n\n{url}\n\n"
        f"This link expires in {get_settings().email_verification_ttl_hours} hours. "
        "If you did not create an account, ignore this email.\n",
        "verify_email",
    )


def password_reset_email(to: str, name: str, token: str) -> None:
    url = f"{get_settings().public_base_url}/reset-password?token={token}"
    send_email(
        to,
        "Reset your ReguLens password",
        f"Hello {name},\n\nA password reset was requested for your account. Use this link to choose a "
        f"new password:\n\n{url}\n\nThe link can be used once and expires in "
        f"{get_settings().password_reset_ttl_minutes} minutes. If you did not request this, ignore this "
        "email — your password will not change.\n",
        "password_reset",
    )
