"""The account logic: passwords, second factors, recovery codes, passkeys,
sign-ins, throttling, invites and security email.

Invariants: runs no SQL (store.py does) and renders nothing (the templates
do). No failure here is silent: a refused code, a throttled try and a failed
mail all return something the flow turns into a sentence. Nothing is compared
with `==` where the value is a secret. Every function that acts on an
account's things takes the account id, and passes it to the query.
"""

import hmac
import json
import logging
import math
import re
import secrets
from datetime import timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pyotp
import segno
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.exceptions import InvalidTag
from webauthn import (
    generate_authentication_options, generate_registration_options, options_to_json,
    verify_authentication_response, verify_registration_response)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor, ResidentKeyRequirement,
    UserVerificationRequirement)

from auth import keys, settings, store

log = logging.getLogger("auth")

PASSWORD_MIN = 12
#: The hash's cost is bounded by bounding what goes into it.
PASSWORD_MAX = 1024
CODE_SECONDS = 600
CODE_TRIES = 5
#: Capped mail (codes, reset links, sign-up notices) per address per hour, and
#: in all per hour. The second sits under the provider's daily limit (SMTP2GO's
#: per-key limit is set in its console), so one bad hour can't spend the day.
SENDS_PER_ADDRESS_HOUR = 5
SENDS_PER_HOUR = 20
RESET_SECONDS = 1800
CHALLENGE_SECONDS = 300
INVITE_SECONDS = 7 * 86400
TOTP_STEP = 30
RECOVERY_COUNT = 10
#: Failures allowed before the wait starts; the wait doubles and stops at the cap.
THROTTLE_FREE = 2
THROTTLE_CAP = 300

_hasher = PasswordHasher()
# Verified against when the address is wrong or there is no password, so a
# wrong address costs the same work as a wrong password and neither is revealed.
_DUMMY_HASH = _hasher.hash("not-a-real-password")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


# -- addresses and passwords ----------------------------------------------------

def clean_email(text):
    """The address, trimmed; None if it isn't plausibly one."""
    email = (text or "").strip()
    return email if len(email) <= 254 and _EMAIL.fullmatch(email) else None


def email_key(text):
    """The address as compared: one account per address, whatever its case."""
    return (text or "").strip().lower()


def password_problem(password):
    if len(password) < PASSWORD_MIN:
        return f"Use at least {PASSWORD_MIN} characters."
    if len(password) > PASSWORD_MAX:
        return f"Use at most {PASSWORD_MAX:,} characters."
    return None


def hash_password(password):
    return _hasher.hash(password)


def check_password(stored_hash, candidate):
    """True if `candidate` matches; the same work whether or not there is a hash."""
    candidate = candidate[:PASSWORD_MAX + 1]
    try:
        _hasher.verify(stored_hash or _DUMMY_HASH, candidate)
    except (VerificationError, InvalidHashError):
        return False
    return stored_hash is not None


def rehash_if_old(conn, account_id, stored_hash, password):
    if _hasher.check_needs_rehash(stored_hash):
        store.set_account(conn, account_id, password_hash=hash_password(password))


def find_by_password(conn, email, password):
    """The account row when the address and password match, else None, after
    the same work either way."""
    row = store.find_account(conn, email_key(email))
    stored = row["password_hash"] if row is not None else None
    if check_password(stored, password) and row is not None:
        rehash_if_old(conn, row["id"], stored, password)
        return row
    return None


# -- throttling -------------------------------------------------------------------

def password_throttle(email):
    """Keyed by the address typed, not the account: an unknown address is
    throttled exactly like a real one, so the wait reveals nothing."""
    return "password:" + keys.digest(email_key(email))


def code_throttle(account_id):
    return f"code:{account_id}"


def throttle_wait(conn, key):
    """Seconds still to wait before the next try; 0 when it may go. Only tries
    that were checked count: a try refused for the wait is not a failure."""
    failures, last = store.get_throttle(conn, key)
    if failures <= THROTTLE_FREE:
        return 0
    delay = min(2 ** min(failures - THROTTLE_FREE - 1, 12), THROTTLE_CAP)
    elapsed = (store.utcnow() - store.parse_time(last)).total_seconds()
    return max(0, math.ceil(delay - elapsed))


def throttle_message(wait):
    return f"Too many tries. Wait {wait} seconds."


def failed(conn, key):
    store.add_failure(conn, key)


def succeeded(conn, key):
    store.clear_throttle(conn, key)


# -- capped mail ---------------------------------------------------------------------

def _over_cap(conn, to_key):
    since = store.later(-3600)
    return (store.count_sends_since(conn, since, to_key) >= SENDS_PER_ADDRESS_HOUR
            or store.count_sends_since(conn, since) >= SENDS_PER_HOUR)


def send_capped(conn, mailer, to, kind, subject, body, before_send=None):
    """"sent", "capped" (an hourly cap) or "failed" (the mail didn't go).
    `before_send` runs only when the mail will go (storing a code: one stored
    while capped would be live with nobody holding it)."""
    to_key = keys.digest(email_key(to))
    if _over_cap(conn, to_key):
        return "capped"
    if before_send is not None:
        before_send()
    store.record_send(conn, to_key, kind)
    return "sent" if mailer.send(to, subject, body) else "failed"


# -- the TOTP secret ------------------------------------------------------------------

#: What the pages say when the stored secret won't decrypt (see `_readable`).
UNREADABLE = "The authenticator app can't be checked. Use another way."


def _readable(key, token):
    """The secret, or None when this key can't open it: the key file was lost
    or replaced, so every code would fail. Logged, so it is never silent; the
    way back is an emailed or recovery code, or the reset command."""
    try:
        return keys.decrypt(key, token)
    except InvalidTag:
        log.warning("an authenticator secret can't be decrypted: the secret key file changed. "
                    "Sign in another way and set TOTP up again, or run the reset command.")
        return None


def totp_uri(secret, email):
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=settings.APP_NAME)


def qr_svg(text):
    return segno.make(text, error="m").svg_inline(scale=5, border=2, dark="#000", light="#fff")


def _digits(code):
    code = re.sub(r"\s", "", code or "")
    return code if re.fullmatch(r"\d{6}", code) else None


def _totp_step(secret, code):
    """The 30-second step `code` is valid for, within one step of drift either
    way; None if it matches none."""
    code = _digits(code)
    if code is None:
        return None
    totp = pyotp.TOTP(secret)
    now_step = int(store.utcnow().timestamp() // TOTP_STEP)
    for step in (now_step - 1, now_step, now_step + 1):
        if hmac.compare_digest(totp.at(step * TOTP_STEP), code):
            return step
    return None


def verify_totp(conn, key, account_id, code):
    """True once per code: the accepted step is stored, and a step at or before
    it is refused. None when the secret can't be decrypted (no code could pass)."""
    row = store.get_account(conn, account_id)
    if row is None or row["totp_secret_enc"] is None:
        return False
    secret = _readable(key, row["totp_secret_enc"])
    if secret is None:
        return None
    step = _totp_step(secret, code)
    return step is not None and store.advance_totp_step(conn, account_id, step)


def begin_totp_setup(conn, key, account_id):
    """A fresh secret held (encrypted) until a current code confirms it; returns it."""
    secret = pyotp.random_base32()
    store.set_account(conn, account_id, totp_pending_enc=keys.encrypt(key, secret))
    return secret


def pending_totp_secret(conn, key, account_id):
    row = store.get_account(conn, account_id)
    # Unreadable is the same as none: the setup page starts a new one.
    return (_readable(key, row["totp_pending_enc"])
            if row and row["totp_pending_enc"] else None)


def confirm_totp_setup(conn, key, account_id, code):
    secret = pending_totp_secret(conn, key, account_id)
    step = _totp_step(secret, code) if secret else None
    if step is None:
        return False
    store.set_account(conn, account_id, totp_secret_enc=keys.encrypt(key, secret),
                      totp_pending_enc=None, totp_last_step=step)
    return True


def remove_totp(conn, account_id):
    """Removing TOTP turns emailed codes back on: a sign-in must always have a
    second factor."""
    store.set_account(conn, account_id, totp_secret_enc=None, totp_pending_enc=None,
                      totp_last_step=None, emailed_codes=1)


# -- emailed codes ---------------------------------------------------------------------

def send_code(conn, mailer, purpose, to, account_id=None, signup_id=None):
    """"sent", "capped" or "failed". A new code voids the owner's previous one."""
    code = f"{secrets.randbelow(10 ** 6):06d}"
    return send_capped(
        conn, mailer, to, "code", f"{settings.APP_NAME} code",
        f"Your code is {code}. It expires in {CODE_SECONDS // 60} minutes.",
        before_send=lambda: store.insert_code(conn, purpose, keys.digest(code), CODE_SECONDS,
                                              account_id, signup_id))


def check_code(conn, purpose, code, account_id=None, signup_id=None):
    """Every try counts, right or wrong; the live code dies at its fifth."""
    code = _digits(code)
    row = store.spend_code_try(conn, purpose, CODE_TRIES, account_id, signup_id)
    if row is None or code is None:
        return False
    return (hmac.compare_digest(keys.digest(code), row["code_hash"])
            and store.use_code(conn, row["id"]))


# -- recovery codes -----------------------------------------------------------------------

def _normalize_recovery(text):
    return re.sub(r"[\s-]", "", text or "").upper()


def make_recovery_codes(conn, account_id):
    """Ten new codes (the old set is void); returned for showing once."""
    plain = ["".join(secrets.choice(_B32) for _ in range(16)) for _ in range(RECOVERY_COUNT)]
    store.replace_recovery_codes(conn, account_id, [keys.digest(code) for code in plain])
    return ["-".join(code[i:i + 4] for i in range(0, 16, 4)) for code in plain]


def use_recovery_code(conn, account_id, text):
    code = _normalize_recovery(text)
    if len(code) != 16 or any(c not in _B32 for c in code):
        return False
    return store.use_recovery_code(conn, account_id, keys.digest(code))


# -- sign-ins ------------------------------------------------------------------------------

def start_sign_in(conn, account_id, user_agent):
    """A new sign-in (which counts as a fresh check); returns the raw cookie value."""
    raw = keys.new_token()
    store.insert_sign_in(conn, account_id, keys.digest(raw), (user_agent or "")[:300])
    return raw


def device_label(user_agent):
    """A coarse "Browser on OS" from a User-Agent; it is only a label."""
    ua = user_agent or ""
    browser = next((name for needle, name in (
        ("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"),
        ("CriOS/", "Chrome"), ("Safari/", "Safari")) if needle in ua), "Browser")
    system = next((name for needle, name in (
        ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
        ("Mac OS X", "macOS"), ("CrOS", "ChromeOS"), ("Linux", "Linux")) if needle in ua),
        "unknown system")
    return f"{browser} on {system}"


# -- invites --------------------------------------------------------------------------------

def make_invite(conn, account_id):
    """A new invite; returns (the raw code, the invite's id). The code is shown once
    (as a link) and kept nowhere; the id is what the admin log may hold."""
    raw = keys.new_token()
    invite_id = store.insert_invite(conn, account_id, keys.digest(raw), INVITE_SECONDS)
    return raw, invite_id


# -- security email ---------------------------------------------------------------------------

def local_time(moment):
    try:
        local = moment.astimezone(ZoneInfo(settings.TIME_ZONE))
    except ZoneInfoNotFoundError:
        # A slim image without tz data: say UTC rather than fail the mail.
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return local.strftime("%Y-%m-%d %H:%M %Z")


def notify(conn, mailer, account_id, what):
    """The security email for one event; True if it went. The action it
    reports is already done and never waits on this or fails because of it.
    Not capped: these are rare and must arrive."""
    row = store.get_account(conn, account_id)
    if row is None:
        return False
    body = f"{what} at {local_time(store.utcnow())}.\n{settings.SECURITY_FOOTER}"
    return mailer.send(row["email"], f"{settings.APP_NAME} security", body)


# -- passkeys -------------------------------------------------------------------------------

def _challenge_of(credential):
    """The challenge the browser signed, from the client data it sent back."""
    data = json.loads(base64url_to_bytes(credential["response"]["clientDataJSON"]))
    return base64url_to_bytes(data["challenge"])


def registration_options(conn, rp_id, account_id, sign_in_id):
    row = store.get_account(conn, account_id)
    options = generate_registration_options(
        rp_id=rp_id, rp_name=settings.APP_NAME, user_name=row["email"],
        user_id=bytes(row["passkey_handle"]),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=bytes(p["credential_id"]))
                             for p in store.list_passkeys(conn, account_id)])
    store.insert_challenge(conn, options.challenge, "register", sign_in_id, CHALLENGE_SECONDS)
    return options_to_json(options)


def finish_registration(conn, rp_id, origin, account_id, sign_in_id, credential, name):
    """True if the passkey was verified and stored."""
    try:
        challenge = _challenge_of(credential)
        if not store.claim_challenge(conn, challenge, "register", sign_in_id):
            return False
        verified = verify_registration_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
            expected_origin=origin, require_user_verification=True)
    except Exception as exc:  # the library raises many types for hostile input
        log.info("passkey registration refused: %s", type(exc).__name__)
        return False
    store.insert_passkey(conn, account_id, verified.credential_id,
                         verified.credential_public_key, verified.sign_count, name)
    return True


def assertion_options(conn, rp_id, ceremony, sign_in_id=None):
    # No allowed credentials: the passkey is discoverable, so nobody types an
    # address first.
    options = generate_authentication_options(
        rp_id=rp_id, user_verification=UserVerificationRequirement.REQUIRED)
    store.insert_challenge(conn, options.challenge, ceremony, sign_in_id, CHALLENGE_SECONDS)
    return options_to_json(options)


def verify_assertion(conn, rp_id, origin, credential, ceremony, sign_in_id=None):
    """The account id whose stored passkey signed a live challenge for this
    ceremony, or None."""
    try:
        challenge = _challenge_of(credential)
        # Claimed before verifying, so a failed attempt burns it too.
        if not store.claim_challenge(conn, challenge, ceremony, sign_in_id):
            return None
        passkey = store.get_passkey(conn, base64url_to_bytes(credential["rawId"]))
        if passkey is None:
            return None
        verified = verify_authentication_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
            expected_origin=origin, credential_public_key=bytes(passkey["public_key"]),
            credential_current_sign_count=passkey["sign_count"], require_user_verification=True)
    except Exception as exc:
        log.info("passkey sign-in refused: %s", type(exc).__name__)
        return None
    if not store.use_passkey(conn, passkey["id"], passkey["sign_count"], verified.new_sign_count):
        return None
    return passkey["account_id"]


def new_passkey_handle():
    return secrets.token_bytes(32)
