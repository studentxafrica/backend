"""Transactional email, plus the signed tokens those emails carry.

Emails go out through the providers named in EMAIL_PROVIDERS, in order
(default "mailtrap,brevo"). If a provider fails, the next one is tried.
When a provider says its sending limit is reached, it is skipped until
the time it gives (or for an hour) instead of being asked for every email.
Every email is recorded in email_deliveries with the provider that sent
it, so you can see how much went through each one.
"""
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Lock, Thread
from uuid import uuid4

import requests
from flask import current_app, render_template
from mailtrap import Mail, Address, MailtrapClient
from mailtrap.exceptions import APIError
from requests.exceptions import RequestException

from app.security import (
    EMAIL_CONFIRMATION,
    PASSWORD_RESET,
    TOKEN_MAX_AGE_SECONDS,
    find_account,
    fingerprint_matches,
    load_token,
    password_fingerprint,
    sign_token,
)

# Network errors are retried with the same provider: 1s, 2s, then give up
MAX_RETRIES = 3
RETRY_DELAY_BASE = 1

DEFAULT_PROVIDERS = 'mailtrap,brevo'
# How long to skip a provider that hit its limit without saying when to retry
DEFAULT_LIMIT_PAUSE = timedelta(hours=1)


def generate_confirmation_token(email):
    """
    Generate a token that confirms ownership of an email address.

    It is only accepted by confirm_token and cannot be used to reset a password.

    :param email: str - The email address to generate a token for
    :return: str - The generated token
    """
    return sign_token(email, EMAIL_CONFIRMATION)


def confirm_token(token, expiration=TOKEN_MAX_AGE_SECONDS):
    """
    Confirm an email verification token.

    :param token: str - The token to confirm
    :param expiration: int - The maximum age of the token in seconds
    :return: str or None - The email address if valid, None otherwise
    """
    email = load_token(token, EMAIL_CONFIRMATION, max_age=expiration)
    return email if isinstance(email, str) else None


def generate_password_reset_token(user):
    """
    Generate a password-reset token for a consumer or merchant.

    The token is bound to the account's current password, so it stops working
    once the password has been changed (including by using this token).

    :param user: Consumer | Merchant - The account to reset
    :return: str - The generated token
    """
    return sign_token(
        {"id": user.id, "pwd": password_fingerprint(user)}, PASSWORD_RESET
    )


def verify_password_reset_token(token, expiration=TOKEN_MAX_AGE_SECONDS):
    """
    Return the account a password-reset token belongs to, or None if the token
    is invalid, expired, issued for another purpose or already used.

    :param token: str - The token to verify
    :param expiration: int - The maximum age of the token in seconds
    :return: Consumer | Merchant | None
    """
    payload = load_token(token, PASSWORD_RESET, max_age=expiration)
    if not isinstance(payload, dict):
        return None
    from app.models import Consumer, Merchant

    user = find_account(payload.get("id"))
    if not isinstance(user, (Consumer, Merchant)):
        return None
    if not fingerprint_matches(user, payload.get("pwd")):
        return None
    return user


@dataclass
class OutgoingEmail:
    to: list
    subject: str
    html: str
    template: str
    sender_email: str
    sender_name: str
    category: str


class ProviderNotConfigured(Exception):
    """The provider has no credentials here; skip it quietly."""


class ProviderLimitReached(Exception):
    """The provider won't send more for now (daily limit, credits used up)."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


# Providers that hit their limit, and when to try them again. Kept per
# process; each worker finds out with its first refused email.
_paused_until = {}
_paused_lock = Lock()


def _now():
    return datetime.now(timezone.utc)


def _parse_retry_after(text):
    """Read "retry in 8h41m44s" from a provider's message."""
    match = re.search(r'retry in\s*(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+)s)?', text or '')
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds = (int(g or 0) for g in match.groups())
    return timedelta(hours=hours, minutes=minutes, seconds=seconds)


def _pause(name, until):
    with _paused_lock:
        _paused_until[name] = until


def _paused(name):
    with _paused_lock:
        until = _paused_until.get(name)
        if until and until <= _now():
            del _paused_until[name]
            return None
        return until


def _send_mailtrap(app, email):
    token = app.config.get('MAILTRAP_API_TOKEN')
    if not token:
        raise ProviderNotConfigured('MAILTRAP_API_TOKEN is not set')
    mail = Mail(
        sender=Address(email=email.sender_email, name=email.sender_name),
        to=[Address(email=address) for address in email.to],
        subject=email.subject,
        html=email.html,
        category=email.category,
    )
    try:
        inbox_id = app.config.get('MAILTRAP_SANDBOX_INBOX_ID')
        client = (MailtrapClient(token=token, sandbox=True, inbox_id=inbox_id) if inbox_id
                  else MailtrapClient(token=token))
        response = client.send(mail)
    except APIError as e:
        message = str(e)
        if e.status == 429 or 'limit' in message.lower():
            raise ProviderLimitReached(message, _parse_retry_after(message)) from e
        raise
    ids = response.get('message_ids') if isinstance(response, dict) else None
    return ','.join(ids) if ids else None


def _send_brevo(app, email):
    key = app.config.get('BREVO_API_KEY')
    if not key:
        raise ProviderNotConfigured('BREVO_API_KEY is not set')
    url = (app.config.get('BREVO_API_URL') or 'https://api.brevo.com/v3').rstrip('/') + '/smtp/email'
    response = requests.post(url, timeout=15, headers={
        'api-key': key, 'accept': 'application/json', 'content-type': 'application/json',
    }, json={
        'sender': {'email': email.sender_email, 'name': email.sender_name},
        'to': [{'email': address} for address in email.to],
        'subject': email.subject,
        'htmlContent': email.html,
        'tags': [email.category, email.template],
    })
    if response.status_code in (402, 429):
        raise ProviderLimitReached(f'{response.status_code} {response.text[:300]}')
    if response.status_code >= 400:
        raise RuntimeError(f'{response.status_code} {response.text[:300]}')
    return (response.json() if response.content else {}).get('messageId')


PROVIDERS = {
    'mailtrap': _send_mailtrap,
    'brevo': _send_brevo,
}


def _provider_order(app):
    names = (app.config.get('EMAIL_PROVIDERS') or DEFAULT_PROVIDERS).split(',')
    return [name.strip().lower() for name in names if name.strip().lower() in PROVIDERS]


def _send_with_retry(app, name, email):
    """Send through one provider, retrying network errors."""
    for attempt in range(MAX_RETRIES):
        try:
            return PROVIDERS[name](app, email)
        except RequestException as e:
            if attempt == MAX_RETRIES - 1:
                raise
            delay = RETRY_DELAY_BASE * (2 ** attempt)
            app.logger.warning(f'[email] {name} attempt {attempt + 1}/{MAX_RETRIES} failed: {e}. '
                               f'Retrying in {delay}s')
            time.sleep(delay)


def _record(app, email, status, provider=None, message_id=None, fell_back=False, errors=()):
    """Write the outcome to email_deliveries, outside the caller's session."""
    from app import db
    from app.models import EmailDelivery

    now = _now()
    try:
        with db.engine.begin() as conn:
            conn.execute(EmailDelivery.__table__.insert().values(
                id=str(uuid4()),
                created_at=now,
                updated_at=now,
                template=email.template[:128],
                subject=email.subject[:255],
                recipients=', '.join(email.to)[:1024],
                status=status,
                provider=provider,
                provider_message_id=(message_id or None) and str(message_id)[:255],
                fell_back=fell_back,
                error='; '.join(errors)[:1024] or None,
            ))
    except Exception as e:
        # Tracking must never stop an email
        app.logger.error(f'[email] could not record delivery of {email.template}: {e}')


def deliver(app, email):
    """
    Send through the first provider that accepts the email, and record it.

    :return: bool - True if a provider accepted the email
    """
    order = _provider_order(app)
    errors = []
    for name in order:
        paused_until = _paused(name)
        if paused_until:
            errors.append(f'{name}: skipped, limit reached until {paused_until:%Y-%m-%d %H:%M} UTC')
            continue
        try:
            message_id = _send_with_retry(app, name, email)
        except ProviderNotConfigured:
            continue
        except ProviderLimitReached as e:
            until = _now() + (e.retry_after or DEFAULT_LIMIT_PAUSE)
            _pause(name, until)
            app.logger.warning(f'[email] {name} limit reached; skipping it until {until:%Y-%m-%d %H:%M} UTC: {e}')
            errors.append(f'{name}: limit reached: {e}')
            continue
        except Exception as e:
            app.logger.error(f'[email] {name} failed to send {email.template}: {e}')
            errors.append(f'{name}: {e}')
            continue

        fell_back = name != order[0]
        app.logger.info(f'[email] sent {email.template} via {name}'
                        f'{" (fallback)" if fell_back else ""}: {message_id}')
        _record(app, email, 'sent', provider=name, message_id=message_id,
                fell_back=fell_back, errors=errors)
        return True

    app.logger.error(f'[email] could not send {email.template} to {len(email.to)} recipient(s): '
                     f'{"; ".join(errors) or "no email provider is configured"}')
    _record(app, email, 'failed', errors=errors or ['no email provider is configured'])
    return False


def _build_email(app, to, subject, template, kwargs):
    template_context = {
        'app_name': app.config.get('APP_NAME', 'StudentX'),
        'frontend_url': app.config.get('FRONTEND_URL', 'https://studentx.co.ke'),
        'backend_url': app.config.get('BACKEND_URL', 'https://api.studentx.co.ke'),
        'current_year': datetime.now().year,
        **kwargs
    }
    return OutgoingEmail(
        to=list(to),
        subject=subject,
        html=render_template(template + '.html', **template_context),
        template=template,
        sender_email=app.config.get('MAIL_DEFAULT_SENDER_EMAIL', 'info@studentx.co.ke'),
        sender_name=app.config.get('MAIL_DEFAULT_SENDER_NAME', 'StudentX'),
        category=app.config.get('APP_NAME', 'StudentX'),
    )


def send_async_email(app, email):
    """Send an email from a background thread."""
    with app.app_context():
        if app.config.get('TESTING'):
            app.logger.info(f"[TEST MODE] Email would be sent to: {email.to}")
            return True
        return deliver(app, email)


def send_email(to, subject, template, **kwargs):
    """
    Send an email in the background, with HTML templates.

    :param to: list - A list of email recipients
    :param subject: str - Email subject
    :param template: str - Base name of the email template (without the file
        extension)
    :param kwargs: dict - Additional keyword arguments to pass to the email
        templates

    :return thread: Thread - Represents the asynchronous email sending process
    """
    app = current_app._get_current_object()
    email = _build_email(app, to, subject, template, kwargs)
    thread = Thread(target=send_async_email, args=[app, email])
    thread.start()
    return thread


def send_email_sync(to, subject, template, **kwargs):
    """
    Send an email and wait for the result. Use this when you need to know
    whether it went.

    :param to: list - A list of email recipients
    :param subject: str - Email subject
    :param template: str - Base name of the email template (without the file
        extension)
    :param kwargs: dict - Additional keyword arguments to pass to the email
        templates

    :return: bool - True if email was sent successfully, False otherwise
    """
    app = current_app._get_current_object()

    if app.config.get('TESTING'):
        app.logger.info(f"[TEST MODE] Email would be sent to: {to}")
        return True

    return deliver(app, _build_email(app, to, subject, template, kwargs))
