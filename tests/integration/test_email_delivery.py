from __future__ import annotations

from datetime import timedelta

import pytest
from mailtrap.exceptions import APIError
from requests.exceptions import ConnectionError

import app.email as email_module
from app.email import OutgoingEmail, ProviderLimitReached, ProviderNotConfigured, deliver

LIMIT_MESSAGE = ("Your account has reached its daily sending limit. "
                 "Please upgrade your plan or retry in 8h41m44s.")


def _email(template="email/welcome"):
    return OutgoingEmail(to=["amina@example.com"], subject="Welcome", html="<p>Hi</p>",
                         template=template, sender_email="info@studentx.co.ke",
                         sender_name="StudentX", category="StudentX")


@pytest.fixture
def providers(app, db_session, monkeypatch):
    """Stand-in providers that record calls and do what each test says."""
    calls = []
    behaviour = {"mailtrap": "ok", "brevo": "ok"}

    def make(name):
        def send(_app, email):
            calls.append(name)
            outcome = behaviour[name]
            if isinstance(outcome, Exception):
                raise outcome
            if outcome == "ok":
                return f"{name}-id"
            raise AssertionError(outcome)
        return send

    monkeypatch.setattr(email_module, "PROVIDERS", {"mailtrap": make("mailtrap"), "brevo": make("brevo")})
    monkeypatch.setattr(email_module, "_paused_until", {})
    monkeypatch.setattr(email_module.time, "sleep", lambda _s: None)
    app.config["EMAIL_PROVIDERS"] = "mailtrap,brevo"
    yield calls, behaviour
    app.config.pop("EMAIL_PROVIDERS", None)


def _deliveries():
    from app.models import EmailDelivery
    from app import db
    db.session.expire_all()
    return db.session.query(EmailDelivery).order_by(EmailDelivery.created_at).all()


def test_mailtrap_sends_when_it_can(app, providers):
    calls, _ = providers
    assert deliver(app, _email()) is True
    assert calls == ["mailtrap"]
    [row] = _deliveries()
    assert (row.status, row.provider, row.provider_message_id, row.fell_back, row.error) == \
        ("sent", "mailtrap", "mailtrap-id", False, None)
    assert row.recipients == "amina@example.com"
    assert row.template == "email/welcome"


def test_brevo_takes_over_when_mailtrap_hits_its_limit_and_mailtrap_is_left_alone_until_then(app, providers):
    calls, behaviour = providers
    behaviour["mailtrap"] = ProviderLimitReached(LIMIT_MESSAGE, timedelta(hours=8, minutes=41, seconds=44))

    assert deliver(app, _email()) is True
    assert deliver(app, _email("email/verification_request")) is True
    # Mailtrap was asked once; the second email went straight to Brevo
    assert calls == ["mailtrap", "brevo", "brevo"]

    first, second = _deliveries()
    assert (first.provider, first.fell_back) == ("brevo", True)
    assert "limit reached" in first.error and "8h41m44s" in first.error
    assert (second.provider, second.fell_back) == ("brevo", True)
    assert "skipped" in second.error

    paused_until = email_module._paused("mailtrap")
    assert timedelta(hours=8, minutes=41) < paused_until - email_module._now() <= timedelta(hours=8, minutes=42)


def test_mailtrap_is_tried_again_once_its_pause_is_over(app, providers, monkeypatch):
    calls, behaviour = providers
    behaviour["mailtrap"] = ProviderLimitReached(LIMIT_MESSAGE, timedelta(minutes=5))
    deliver(app, _email())

    behaviour["mailtrap"] = "ok"
    later = email_module._now() + timedelta(minutes=6)
    monkeypatch.setattr(email_module, "_now", lambda: later)
    deliver(app, _email())
    assert calls == ["mailtrap", "brevo", "mailtrap"]


def test_network_errors_are_retried_before_falling_back(app, providers):
    calls, behaviour = providers
    behaviour["mailtrap"] = ConnectionError("Connection reset by peer")
    assert deliver(app, _email()) is True
    assert calls == ["mailtrap"] * email_module.MAX_RETRIES + ["brevo"]
    [row] = _deliveries()
    assert row.provider == "brevo" and "Connection reset by peer" in row.error
    # A network blip doesn't pause Mailtrap
    assert email_module._paused("mailtrap") is None


def test_an_email_no_provider_could_send_is_recorded_as_failed(app, providers):
    _, behaviour = providers
    behaviour["mailtrap"] = RuntimeError("403 sender not allowed")
    behaviour["brevo"] = ProviderLimitReached("402 not enough credits")
    assert deliver(app, _email()) is False
    [row] = _deliveries()
    assert (row.status, row.provider) == ("failed", None)
    assert "mailtrap: 403 sender not allowed" in row.error
    assert "brevo: limit reached: 402 not enough credits" in row.error


def test_a_provider_without_credentials_is_skipped(app, providers):
    calls, behaviour = providers
    behaviour["mailtrap"] = ProviderNotConfigured("MAILTRAP_API_TOKEN is not set")
    assert deliver(app, _email()) is True
    [row] = _deliveries()
    assert row.provider == "brevo" and row.error is None


def test_the_order_can_be_changed(app, providers):
    calls, _ = providers
    app.config["EMAIL_PROVIDERS"] = "brevo, mailtrap"
    deliver(app, _email())
    assert calls == ["brevo"]
    assert _deliveries()[0].fell_back is False


def test_recording_a_delivery_does_not_commit_the_callers_changes(app, providers):
    from app import db
    from app.models import Consumer

    Consumer(first_name="Not", last_name="Saved", email="pending@example.com", password="x" * 12)
    deliver(app, _email())
    db.session.rollback()
    assert db.session.query(Consumer).filter_by(email="pending@example.com").count() == 0
    assert len(_deliveries()) == 1


def test_mailtrap_limit_errors_become_a_pause_with_the_time_it_gives(app, monkeypatch):
    class Client:
        def __init__(self, token):
            pass

        def send(self, mail):
            raise APIError(403, [LIMIT_MESSAGE])

    monkeypatch.setattr(email_module, "MailtrapClient", Client)
    app.config["MAILTRAP_API_TOKEN"] = "token"
    with pytest.raises(ProviderLimitReached) as caught:
        email_module._send_mailtrap(app, _email())
    assert caught.value.retry_after == timedelta(hours=8, minutes=41, seconds=44)


def test_brevo_is_sent_the_email_and_out_of_credit_is_a_limit(app, monkeypatch):
    sent = {}

    class Response:
        def __init__(self, status, body):
            self.status_code, self._body = status, body
            self.content = b"x"
            self.text = str(body)

        def json(self):
            return self._body

    def post(url, json, headers, timeout):
        sent.update(url=url, json=json, headers=headers)
        return Response(201, {"messageId": "<abc@smtp-relay.mailin.fr>"})

    monkeypatch.setattr(email_module.requests, "post", post)
    app.config["BREVO_API_KEY"] = "key"
    assert email_module._send_brevo(app, _email()) == "<abc@smtp-relay.mailin.fr>"
    assert sent["url"].endswith("/smtp/email")
    assert sent["headers"]["api-key"] == "key"
    assert sent["json"]["sender"] == {"email": "info@studentx.co.ke", "name": "StudentX"}
    assert sent["json"]["to"] == [{"email": "amina@example.com"}]
    assert sent["json"]["htmlContent"] == "<p>Hi</p>"

    monkeypatch.setattr(email_module.requests, "post",
                        lambda *a, **k: Response(402, {"code": "not_enough_credits"}))
    with pytest.raises(ProviderLimitReached):
        email_module._send_brevo(app, _email())


@pytest.mark.parametrize("text, expected", [
    (LIMIT_MESSAGE, timedelta(hours=8, minutes=41, seconds=44)),
    ("retry in 3m", timedelta(minutes=3)),
    ("retry in 45s", timedelta(seconds=45)),
    ("daily limit reached", None),
])
def test_reading_when_to_retry(text, expected):
    assert email_module._parse_retry_after(text) == expected


@pytest.mark.parametrize("inbox", [None, "4242"])
def test_mailtrap_sends_to_the_test_inbox_only_when_one_is_set(app, monkeypatch, inbox):
    made = {}

    class Client:
        def __init__(self, **kwargs):
            made.update(kwargs)

        def send(self, mail):
            return {"message_ids": ["m1"]}

    monkeypatch.setattr(email_module, "MailtrapClient", Client)
    monkeypatch.setitem(app.config, "MAILTRAP_API_TOKEN", "token")
    monkeypatch.setitem(app.config, "MAILTRAP_SANDBOX_INBOX_ID", inbox)

    assert email_module._send_mailtrap(app, _email()) == "m1"
    expected = {"token": "token", "sandbox": True, "inbox_id": inbox} if inbox else {"token": "token"}
    assert made == expected
