"""
services/email_service.py — Transactional Email Delivery
=========================================================
Wraps Flask-Mail with:
  • Jinja2-rendered HTML + plain-text multipart emails
  • Retry logic with exponential back-off (3 attempts)
  • Dev-mode console fallback (no SMTP required)
  • Structured logging for every send attempt
"""

import time
import logging
from typing import Optional

from flask import current_app, render_template
from flask_mail import Message

log = logging.getLogger(__name__)


# ── Public API ────────────────────────────────────────────────────────────────

def send_otp_email(user_email: str, user_name: str, otp_code: str) -> bool:
    """Send the 6-digit MFA OTP email."""
    return _send(
        to      = user_email,
        subject = f'{otp_code} is your AgriDirect verification code',
        html    = render_template(
            'emails/otp.html',
            user_name = user_name.split()[0],
            otp_code  = otp_code,
            expires_minutes = 10,
        ),
        text    = (
            f"Hi {user_name.split()[0]},\n\n"
            f"Your AgriDirect verification code is: {otp_code}\n\n"
            f"This code expires in 10 minutes.\n\n"
            f"If you didn't request this, please ignore this email.\n\n"
            f"— AgriDirect Security Team"
        ),
    )


def send_email_verification(user_email: str, user_name: str, verify_url: str) -> bool:
    """Send the account email-verification link."""
    return _send(
        to      = user_email,
        subject = 'Verify your AgriDirect account',
        html    = render_template(
            'emails/verify.html',
            user_name  = user_name.split()[0],
            verify_url = verify_url,
        ),
        text    = (
            f"Hi {user_name.split()[0]},\n\n"
            f"Please verify your email by visiting:\n{verify_url}\n\n"
            f"This link expires in 24 hours.\n\n"
            f"— AgriDirect Team"
        ),
    )


def send_password_reset(user_email: str, user_name: str, reset_url: str) -> bool:
    """Send the password-reset link."""
    return _send(
        to      = user_email,
        subject = 'Reset your AgriDirect password',
        html    = render_template(
            'emails/reset.html',
            user_name = user_name.split()[0],
            reset_url = reset_url,
        ),
        text    = (
            f"Hi {user_name.split()[0]},\n\n"
            f"Reset your password by visiting:\n{reset_url}\n\n"
            f"This link expires in 1 hour. If you didn't request a reset, "
            f"please ignore this email — your password will not change.\n\n"
            f"— AgriDirect Security Team"
        ),
    )


def send_account_locked_notice(user_email: str, user_name: str, locked_until_str: str) -> bool:
    """Notify user their account was temporarily locked."""
    return _send(
        to      = user_email,
        subject = 'AgriDirect account temporarily locked',
        html    = render_template(
            'emails/locked.html',
            user_name        = user_name.split()[0],
            locked_until_str = locked_until_str,
        ),
        text    = (
            f"Hi {user_name.split()[0]},\n\n"
            f"Your AgriDirect account has been temporarily locked due to too many "
            f"failed login attempts.\n\n"
            f"You can try again after: {locked_until_str}\n\n"
            f"If this wasn't you, contact support immediately.\n\n"
            f"— AgriDirect Security Team"
        ),
    )


# ── Internal send with retry ──────────────────────────────────────────────────

def _send(to: str, subject: str, html: str, text: str, max_retries: int = 3) -> bool:
    """
    Send a multipart email with exponential back-off retry.
    Falls back to console logging in dev mode (no SMTP configured).
    Returns True on success, False if all retries fail.
    """
    from app import mail   # import here to avoid circular import

    # ── Dev mode: print to console if no SMTP configured ──────────────────
    if not current_app.config.get('MAIL_USERNAME'):
        _dev_console_log(to, subject, text)
        return True

    msg = Message(
        subject    = subject,
        recipients = [to],
        html       = html,
        body       = text,
    )

    for attempt in range(1, max_retries + 1):
        try:
            mail.send(msg)
            log.info(f'[EMAIL] Sent "{subject}" → {to} (attempt {attempt})')
            return True
        except Exception as exc:
            wait = 2 ** attempt   # 2s, 4s, 8s
            log.warning(
                f'[EMAIL] Send failed (attempt {attempt}/{max_retries}) '
                f'→ {to}: {exc}. '
                f'{"Retrying in {}s…".format(wait) if attempt < max_retries else "Giving up."}'
            )
            if attempt < max_retries:
                time.sleep(wait)

    return False


def _dev_console_log(to: str, subject: str, text: str):
    """Print a clear email preview box to the console in dev mode."""
    divider = '─' * 60
    current_app.logger.info(
        f'\n{divider}\n'
        f'  📧 DEV EMAIL (no SMTP configured)\n'
        f'  To      : {to}\n'
        f'  Subject : {subject}\n'
        f'{divider}\n'
        f'{text}\n'
        f'{divider}\n'
    )
