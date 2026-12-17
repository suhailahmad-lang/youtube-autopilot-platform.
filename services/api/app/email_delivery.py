"""Minimal SMTP delivery for account-security messages."""
from email.message import EmailMessage
import smtplib
import ssl
from urllib.parse import urlencode, urlparse
import ipaddress

from app.config import get_settings


def _validated_web_app_url(settings) -> str:
    """Require HTTPS except for loopback-only personal development installs."""
    value = (settings.web_app_url or "").strip()
    parsed = urlparse(value)
    if not parsed.netloc or parsed.username or parsed.password:
        raise RuntimeError("WEB_APP_URL must be an absolute URL without credentials")
    if parsed.scheme == "https":
        return value.rstrip("/")
    if parsed.scheme == "http" and settings.app_env != "production":
        host = (parsed.hostname or "").lower()
        try:
            is_loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
        except ValueError:
            is_loopback = False
        if is_loopback:
            return value.rstrip("/")
    raise RuntimeError("WEB_APP_URL must use HTTPS; HTTP is allowed only for loopback development")


def send_password_reset_email(recipient: str, token: str) -> None:
    settings = get_settings()
    required = (settings.smtp_host, settings.smtp_from_email, settings.web_app_url)
    if not all(value and value.strip() for value in required):
        raise RuntimeError("Password-reset email delivery is not configured")

    web_app_url = _validated_web_app_url(settings)
    reset_url = f"{web_app_url}/reset-password#{urlencode({'token': token})}"
    message = EmailMessage()
    message["Subject"] = "Reset your YouTube Autopilot password"
    message["From"] = settings.smtp_from_email
    message["To"] = recipient
    message.set_content(
        "A password reset was requested for your account. "
        f"Use this one-time link within {settings.password_reset_ttl_minutes} minutes:\n\n"
        f"{reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )

    context = ssl.create_default_context()
    if settings.smtp_port == 465:
        with smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, timeout=15, context=context
        ) as client:
            _authenticate(client, settings.smtp_username, settings.smtp_password)
            client.send_message(message)
        return

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as client:
        client.ehlo()
        if settings.smtp_use_starttls:
            client.starttls(context=context)
            client.ehlo()
        elif settings.app_env == "production":
            raise RuntimeError("Production SMTP must use STARTTLS or implicit TLS")
        _authenticate(client, settings.smtp_username, settings.smtp_password)
        client.send_message(message)


def _authenticate(client, username: str | None, password) -> None:
    if bool(username) != bool(password):
        raise RuntimeError("SMTP username and password must be configured together")
    if username and password:
        client.login(username, password.get_secret_value())


def send_email_verification_email(recipient: str, token: str) -> None:
    """Send a one-time verification link using the configured TLS SMTP relay."""
    settings = get_settings()
    required = (settings.smtp_host, settings.smtp_from_email, settings.web_app_url)
    if not all(value and value.strip() for value in required):
        raise RuntimeError("Email verification delivery is not configured")
    web_app_url = _validated_web_app_url(settings)
    verification_url = f"{web_app_url}/verify-email#token={token}"
    message = EmailMessage()
    message["Subject"] = "Verify your YouTube Autopilot account"
    message["From"] = settings.smtp_from_email
    message["To"] = recipient
    message.set_content(
        f"Verify your email address within {settings.email_verification_ttl_minutes} minutes:\n\n"
        f"{verification_url}\n\n"
        "If you did not create this account, ignore this email."
    )
    context = ssl.create_default_context()
    if settings.smtp_port == 465:
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15, context=context) as client:
            _authenticate(client, settings.smtp_username, settings.smtp_password)
            client.send_message(message)
        return
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as client:
        client.ehlo()
        if settings.smtp_use_starttls:
            client.starttls(context=context)
            client.ehlo()
        elif settings.app_env == "production":
            raise RuntimeError("Production SMTP must use STARTTLS or implicit TLS")
        _authenticate(client, settings.smtp_username, settings.smtp_password)
        client.send_message(message)
