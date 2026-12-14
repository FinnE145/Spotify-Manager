"""What several auth test files need: reading mail, walking the sign-up and
sign-in flows the way a browser does, and a software authenticator."""

import base64
import hashlib
import json
import os
import re
import struct
from contextlib import closing
from pathlib import Path

import httpx

DEV_ORIGIN = "http://127.0.0.1:45001"
PROD_ORIGIN = "https://example.fmje.dev"
EMAIL = "owner@example.test"
PASSWORD = "correct horse battery staple"


class MailBox:
    """A fake SMTP2GO: records what the app sends and answers as it does."""

    def __init__(self):
        self.sent = []
        self.answer = {"data": {"succeeded": 1, "failed": 0}}
        self.status = 200
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request):
        self.sent.append({"url": str(request.url), "headers": dict(request.headers),
                          "json": json.loads(request.content)})
        return httpx.Response(self.status, json=self.answer)

    def to(self, address):
        return [m["json"] for m in self.sent if m["json"]["to"] == [address]]

    def last_body(self, address=EMAIL):
        return self.to(address)[-1]["text_body"]

    def subjects(self, address=EMAIL):
        return [m["subject"] for m in self.to(address)]


def outbox_mails(outbox):
    """The dev outbox's messages, oldest first, as (to, subject, body)."""
    out = []
    for path in sorted(Path(outbox).glob("*.txt")):
        head, _, body = path.read_text().partition("\n\n")
        fields = dict(line.split(": ", 1) for line in head.splitlines())
        out.append((fields["To"], fields["Subject"], body.strip()))
    return out


def code_in(text):
    return re.search(r"Your code is (\d{6})\.", text).group(1)


def link_token(text):
    return re.search(r"https?://\S+/reset/(\S+)", text).group(1)


def sign_up(client, mailbox, email=EMAIL, password=PASSWORD, invite=None):
    """The real two-step sign-up; returns the confirm response."""
    data = {"email": email, "password": password, "again": password,
            "premium": "yes", "agree": "1"}
    if invite:
        data["invite"] = invite
    first = client.post("/signup", data=data)
    assert first.status_code == 200, first.text
    return client.post("/signup/confirm", data={"code": code_in(mailbox.last_body(email))})


def password_step(client, email=EMAIL, password=PASSWORD, next_=None):
    data = {"email": email, "password": password}
    if next_ is not None:
        data["next"] = next_
    return client.post("/login", data=data)


def sign_in(client, mailbox, email=EMAIL, password=PASSWORD, next_=None):
    """Password, then the emailed code that went out by itself (TOTP off)."""
    step = password_step(client, email, password, next_)
    assert step.status_code == 303, step.text
    data = {"kind": "email", "code": code_in(mailbox.last_body(email))}
    if next_:
        data["next"] = next_
    return client.post("/login/second", data=data)


def conn(app):
    from auth import store
    return closing(store.connect(app.extensions["auth"].settings.db_path))


def account_id(app, email=EMAIL):
    with conn(app) as c:
        return c.execute("SELECT id FROM auth_accounts WHERE email_key = ?",
                         (email.lower(),)).fetchone()[0]


def totp_now(secret, offset=0):
    import pyotp
    from auth import store
    return pyotp.TOTP(secret).at(int(store.utcnow().timestamp()) + 30 * offset)


def setup_totp(client):
    """Set TOTP up through the pages; returns the base32 secret."""
    page = client.get("/account/totp")
    assert page.status_code == 200, page.status_code
    secret = re.search(r"<code>([A-Z2-7]+)</code>", page.text).group(1)
    done = client.post("/account/totp", data={"code": totp_now(secret)})
    assert done.headers["location"].startswith("/account?msg=totp"), done.headers
    return secret


def _b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class SoftAuthenticator:
    """A P-256 software authenticator building real WebAuthn responses
    (attestation `none`, ES256), so the server's verification is exercised
    against the format it will see from a phone, not against a mock."""

    def __init__(self, rp_id="example.fmje.dev", origin=PROD_ORIGIN):
        from cryptography.hazmat.primitives.asymmetric import ec
        self.rp_id, self.origin = rp_id, origin
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(32)
        self.counter = 0
        self.user_handle = b""

    def _client_data(self, kind, challenge, origin):
        return json.dumps({"type": kind, "challenge": challenge, "origin": origin or self.origin,
                           "crossOrigin": False}).encode()

    def _rp_hash(self):
        return hashlib.sha256(self.rp_id.encode()).digest()

    def register(self, options, origin=None, user_verified=True):
        import cbor2
        numbers = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, "big"),
                            -3: numbers.y.to_bytes(32, "big")})
        # flags: user present, user verified (optional), attested credential data
        flags = 0x01 | (0x04 if user_verified else 0) | 0x40
        auth_data = (self._rp_hash() + bytes([flags]) + struct.pack(">I", self.counter)
                     + b"\x00" * 16 + struct.pack(">H", len(self.credential_id))
                     + self.credential_id + cose)
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        client_data = self._client_data("webauthn.create", options["challenge"], origin)
        self.user_handle = base64.urlsafe_b64decode(options["user"]["id"] + "==")
        return {"id": _b64u(self.credential_id), "rawId": _b64u(self.credential_id),
                "type": "public-key",
                "response": {"clientDataJSON": _b64u(client_data),
                             "attestationObject": _b64u(attestation)}}

    def sign(self, options, origin=None, counter=None, user_verified=True):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        self.counter = self.counter + 1 if counter is None else counter
        flags = 0x01 | (0x04 if user_verified else 0)
        auth_data = self._rp_hash() + bytes([flags]) + struct.pack(">I", self.counter)
        client_data = self._client_data("webauthn.get", options["challenge"], origin)
        signature = self.key.sign(auth_data + hashlib.sha256(client_data).digest(),
                                  ec.ECDSA(hashes.SHA256()))
        return {"id": _b64u(self.credential_id), "rawId": _b64u(self.credential_id),
                "type": "public-key",
                "response": {"clientDataJSON": _b64u(client_data),
                             "authenticatorData": _b64u(auth_data), "signature": _b64u(signature),
                             "userHandle": _b64u(self.user_handle)}}


def add_passkey(client, authenticator, name="Phone"):
    """Register `authenticator` on the signed-in, fresh browser."""
    options = client.post("/account/passkeys/options").get_json()
    done = client.post("/account/passkeys/verify",
                       json={"name": name, "credential": authenticator.register(options)})
    assert done.status_code == 200, done.get_data(as_text=True)
    return done
