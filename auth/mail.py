"""Outgoing mail.

Invariant: this is the only module that sends mail, and it never logs a code,
a link, a key or a message body. A failed send is logged as a status and the
provider's error code, nothing else, because the body of a code mail is the
code. `send` answers True or False and never raises: the caller decides what
the page says.
"""

import itertools
import logging
import os
import time

import httpx

log = logging.getLogger("auth")

SMTP2GO_URL = "https://api.smtp2go.com/v3/email/send"
_counter = itertools.count()


class OutboxMailer:
    """Dev mode: one file per message under `directory`, mode 600, so a
    session reads a code without the owner. Dev never sends real mail."""

    def __init__(self, directory):
        self.directory = directory

    def send(self, to, subject, body):
        os.makedirs(self.directory, exist_ok=True)
        name = f"{time.time_ns()}-{next(_counter)}.txt"
        fd = os.open(os.path.join(self.directory, name),
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"To: {to}\nSubject: {subject}\n\n{body}\n")
        return True


class Smtp2goMailer:
    """Production: SMTP2GO's HTTP API, plain text."""

    def __init__(self, api_key, sender, transport=None):
        self._key = api_key
        self._sender = sender
        # A fake transport in tests; the real network otherwise.
        self._transport = transport

    def __repr__(self):
        return f"Smtp2goMailer(sender={self._sender!r})"

    def send(self, to, subject, body):
        try:
            with httpx.Client(timeout=10, transport=self._transport) as client:
                response = client.post(
                    SMTP2GO_URL, headers={"X-Smtp2go-Api-Key": self._key},
                    json={"sender": self._sender, "to": [to], "subject": subject,
                          "text_body": body})
        except httpx.HTTPError as exc:
            log.warning("mail send failed: %s", type(exc).__name__)
            return False
        try:
            answer = response.json()
        except ValueError:
            answer = None
        data = answer.get("data") if isinstance(answer, dict) else None
        if not isinstance(data, dict):
            data = {}
        # SMTP2GO answers 200 even when the send failed (measured, switchyard
        # step O): success is a 200 whose data says one succeeded and none failed.
        if response.status_code == 200 and data.get("succeeded") == 1 and data.get("failed") == 0:
            return True
        log.warning("mail send failed: status %s, error %s", response.status_code,
                    data.get("error_code"))
        return False


def make_mailer(settings, transport=None):
    """The outbox in dev mode, SMTP2GO otherwise."""
    if settings.dev:
        return OutboxMailer(settings.mail_outbox)
    return Smtp2goMailer(settings.smtp2go_key, settings.mail_from, transport)
