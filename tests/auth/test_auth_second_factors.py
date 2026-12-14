"""TOTP, emailed codes, recovery codes, and the fresh check."""

import os
import re

import pytest

from auth import accounts, keys, store
from auth_helpers import (
    PROD_ORIGIN, code_in, conn, password_step, setup_totp, sign_up, totp_now)
from auth_fixtures import client_for, make_app, prod_settings


@pytest.fixture
def signed_up(prod_client, mailbox, clock):
    sign_up(prod_client, mailbox)
    return prod_client


def _second(client, kind, code):
    return client.post("/login/second", data={"kind": kind, "code": code})


def _signed_out(client):
    client.post("/account/sign-ins/revoke-all")


# -- TOTP -------------------------------------------------------------------------

def test_totp_signs_in_and_a_code_is_never_accepted_twice(signed_up, clock):
    # source: login-O "Second factors" -- a TOTP code is never accepted twice: the last accepted step is stored
    secret = setup_totp(signed_up)
    _signed_out(signed_up)
    clock.advance(30)
    password_step(signed_up)
    code = totp_now(secret)
    assert _second(signed_up, "totp", code).status_code == 303
    _signed_out(signed_up)
    password_step(signed_up)
    assert _second(signed_up, "totp", code).status_code == 401


def test_a_step_before_the_last_accepted_is_refused(signed_up, clock):
    # source: login-O "Second factors" -- any step at or before the last accepted one is refused
    secret = setup_totp(signed_up)
    _signed_out(signed_up)
    clock.advance(60)
    password_step(signed_up)
    assert _second(signed_up, "totp", totp_now(secret, +1)).status_code == 303
    _signed_out(signed_up)
    password_step(signed_up)
    assert _second(signed_up, "totp", totp_now(secret)).status_code == 401


@pytest.mark.parametrize("offset, accepted", [(-1, True), (1, True), (-2, False), (2, False)])
def test_one_step_of_drift_either_way(signed_up, clock, offset, accepted):
    # source: login-O "Second factors" -- one step of drift either way
    secret = setup_totp(signed_up)
    _signed_out(signed_up)
    clock.advance(120)
    password_step(signed_up)
    status = _second(signed_up, "totp", totp_now(secret, offset)).status_code
    assert status == (303 if accepted else 401)


def test_the_stored_secret_is_encrypted(prod_app, signed_up):
    # source: CLAUDE.md Auth and public pages -- "a second-factor secret encrypted with a key that is never in the database"
    secret = setup_totp(signed_up)
    with conn(prod_app) as c:
        stored = c.execute("SELECT totp_secret_enc FROM auth_accounts").fetchone()[0]
        dump = "\n".join(c.iterdump())
    assert secret not in stored and secret not in dump
    assert keys.decrypt(prod_app.extensions["auth"].key, stored) == secret


def test_a_secret_the_key_cant_open_is_refused_without_counting(prod_app, signed_up, mailbox,
                                                              clock):
    # source: login-O departures -- a TOTP secret the key can't open is refused (503, not counted as a wrong try) and logged
    secret = setup_totp(signed_up)
    _signed_out(signed_up)
    prod_app.extensions["auth"].key = os.urandom(32)
    password_step(signed_up)
    for _ in range(4):
        refused = _second(signed_up, "totp", totp_now(secret))
        assert refused.status_code == 503 and "can&#39;t be checked" in refused.text
    # Not counted: an emailed code still goes straight through.
    signed_up.post("/login/email")
    assert _second(signed_up, "email", code_in(mailbox.last_body())).status_code == 303


def test_totp_setup_needs_a_current_code(signed_up):
    # source: login-O "Second factors" -- setting up is confirmed by entering a current code
    page = signed_up.get("/account/totp")
    assert "<svg" in page.text
    refused = signed_up.post("/account/totp", data={"code": "000000"})
    assert refused.status_code == 400 and "Wrong code." in refused.text
    assert "Authenticator app: off" in signed_up.get("/account").text


def test_totp_setup_and_removal_send_security_email(signed_up, mailbox):
    # source: login-O "Mail" -- security emails: TOTP set up or removed
    setup_totp(signed_up)
    assert "An authenticator app was set up" in mailbox.last_body()
    signed_up.post("/account/totp/remove")
    assert "The authenticator app was removed" in mailbox.last_body()


# -- emailed codes -----------------------------------------------------------------

def test_an_emailed_code_expires(signed_up, mailbox, clock):
    # source: login-O "Second factors" -- emailed codes are valid 10 minutes
    clock.advance(601)
    signed_up.post("/account/fresh/email")
    code = code_in(mailbox.last_body())
    clock.advance(601)
    assert signed_up.post("/account/fresh", data={"kind": "email", "code": code}).status_code == 401
    signed_up.post("/account/fresh/email")
    clock.advance(599)
    assert signed_up.post("/account/fresh", data={
        "kind": "email", "code": code_in(mailbox.last_body())}).status_code == 303


def test_the_fifth_try_is_the_last(prod_app, signed_up, mailbox):
    # source: login-O "Second factors" -- at most 5 tries each, counted in one UPDATE
    with conn(prod_app) as c:
        store.insert_code(c, "sign_in", keys.digest("123456"), 600, account_id=1)
        for _ in range(4):
            assert not accounts.check_code(c, "sign_in", "000000", account_id=1)
        assert accounts.check_code(c, "sign_in", "123456", account_id=1)
        store.insert_code(c, "sign_in", keys.digest("123456"), 600, account_id=1)
        for _ in range(5):
            assert not accounts.check_code(c, "sign_in", "000000", account_id=1)
        assert not accounts.check_code(c, "sign_in", "123456", account_id=1)


def test_a_new_code_voids_the_previous_one(signed_up, mailbox):
    # source: login-O "Second factors" -- a new code voids the previous one
    _signed_out(signed_up)
    password_step(signed_up)
    first = code_in(mailbox.last_body())
    signed_up.post("/login/email")
    second = code_in(mailbox.last_body())
    if first != second:
        assert _second(signed_up, "email", first).status_code == 401
    assert _second(signed_up, "email", second).status_code == 303


def test_a_code_is_single_use(prod_app, signed_up):
    # source: login-O "Second factors" -- single use
    with conn(prod_app) as c:
        store.insert_code(c, "fresh", keys.digest("123456"), 600, account_id=1)
        assert accounts.check_code(c, "fresh", "123456", account_id=1)
        assert not accounts.check_code(c, "fresh", "123456", account_id=1)


def test_codes_are_capped_per_address_and_in_all(tmp_path, mailbox, clock):
    # source: CLAUDE.md Auth and public pages -- "Every endpoint that sends mail has an hourly cap under the provider's daily limit"
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    sign_up(client_for(app, PROD_ORIGIN), mailbox)  # one code to this address
    browser = client_for(app, PROD_ORIGIN)
    password_step(browser)
    for _ in range(3):
        assert "notice=sent" in browser.post("/login/email").headers["location"]
    assert "notice=capped" in browser.post("/login/email").headers["location"]
    assert "Too many emails sent." in browser.get(
        browser.post("/login/email").headers["location"]).text
    clock.advance(3601)
    assert "notice=sent" in password_step(browser).headers["location"]
    # And in all: SENDS_PER_HOUR across addresses.
    with conn(app) as c:
        for n in range(accounts.SENDS_PER_HOUR):
            store.record_send(c, f"someone-{n}", "code")
    assert "notice=capped" in browser.post("/login/email").headers["location"]


def test_emailed_codes_cant_be_turned_off_without_totp(signed_up, mailbox):
    # source: login-O "Second factors" -- emailed codes can be turned off only while TOTP is set up; removing TOTP turns them back on
    refused = signed_up.post("/account/emailed-codes/off")
    assert refused.status_code == 400
    setup_totp(signed_up)
    assert signed_up.post("/account/emailed-codes/off").headers["location"] == "/account?msg=emailed_off"
    assert "Emailed codes were turned off" in mailbox.last_body()
    signed_up.post("/account/totp/remove")
    assert "Emailed codes: on" in signed_up.get("/account").text


def test_with_emailed_codes_off_none_is_sent_or_accepted(signed_up, mailbox, clock):
    # source: login-O "Second factors" -- with emailed codes off they are not a second factor
    secret = setup_totp(signed_up)
    signed_up.post("/account/emailed-codes/off")
    _signed_out(signed_up)
    sent_before = len(mailbox.sent)
    password_step(signed_up)
    signed_up.post("/login/email")
    assert len(mailbox.sent) == sent_before
    assert _second(signed_up, "email", "123456").status_code == 401
    clock.advance(30)
    assert _second(signed_up, "totp", totp_now(secret)).status_code == 303


# -- recovery codes ---------------------------------------------------------------------

def _recovery_codes(client):
    page = client.post("/account/recovery")
    return re.findall(r"<code>([A-Z2-7-]{19})</code>", page.text)


def test_a_recovery_code_works_once(signed_up, mailbox):
    # source: login-O "Second factors" -- recovery codes are single use, and using one sends the security email
    codes = _recovery_codes(signed_up)
    assert len(codes) == 10
    assert "New recovery codes were made" in mailbox.last_body()
    _signed_out(signed_up)
    password_step(signed_up)
    assert _second(signed_up, "recovery", codes[0].lower()).status_code == 303
    assert "A recovery code was used" in mailbox.last_body()
    assert "9 left" in signed_up.get("/account").text
    _signed_out(signed_up)
    password_step(signed_up)
    assert _second(signed_up, "recovery", codes[0]).status_code == 401


def test_new_recovery_codes_void_the_old_set(signed_up):
    # source: login-O "Second factors" -- making new ones voids the old set
    old = _recovery_codes(signed_up)
    _recovery_codes(signed_up)
    _signed_out(signed_up)
    password_step(signed_up)
    assert _second(signed_up, "recovery", old[1]).status_code == 401


def test_recovery_codes_are_stored_hashed(prod_app, signed_up):
    # source: CLAUDE.md Auth and public pages -- "every random token, code and link as SHA-256"
    codes = _recovery_codes(signed_up)
    with conn(prod_app) as c:
        dump = "\n".join(c.iterdump())
    assert not any(code.replace("-", "") in dump or code in dump for code in codes)


def test_one_accounts_recovery_code_doesnt_work_for_another(tmp_path, mailbox):
    # source: flow-auth multi-account -- recovery codes belong to one account
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    one, two = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    sign_up(one, mailbox)
    sign_up(two, mailbox, "other@example.test")
    codes = _recovery_codes(one)
    two.post("/account/sign-ins/revoke-all")
    password_step(two, email="other@example.test")
    assert _second(two, "recovery", codes[0]).status_code == 401


def test_second_factor_failures_are_throttled(signed_up, clock):
    # source: login-O "Throttling" -- failed second-factor codes have their own counter
    _signed_out(signed_up)
    password_step(signed_up)
    for _ in range(3):
        assert _second(signed_up, "email", "000000").status_code == 401
    assert _second(signed_up, "email", "000000").status_code == 429


# -- the fresh check ----------------------------------------------------------------------

FRESH_GETS = ["/account/password", "/account/totp", "/account/passkeys/add"]
FRESH_POSTS = ["/account/password", "/account/totp", "/account/totp/remove",
               "/account/emailed-codes/on", "/account/emailed-codes/off", "/account/recovery"]


def test_each_guarded_action_needs_a_fresh_second_factor(signed_up, clock):
    # source: login-O "The account pages" -- the listed actions need a second factor entered in the last 15 minutes (10 until AD1's verify); signing in counts
    for path in FRESH_GETS:
        assert signed_up.get(path).status_code == 200, path
    clock.advance(899)
    assert signed_up.get(FRESH_GETS[0]).status_code == 200
    clock.advance(2)
    for path in FRESH_GETS:
        refused = signed_up.get(path)
        assert refused.status_code == 303 and refused.headers["location"].startswith(
            "/account/fresh?next="), path
    for path in FRESH_POSTS:
        refused = signed_up.post(path)
        assert refused.status_code == 303 and refused.headers["location"].startswith(
            "/account/fresh?next="), path
    for path in ("/account/passkeys/options", "/account/passkeys/verify"):
        assert signed_up.post(path, json={}).status_code == 403, path


def test_an_emailed_code_makes_the_sign_in_fresh(signed_up, mailbox, clock):
    # source: login-O "The account pages" -- the fresh check accepts a TOTP code, an emailed code or a passkey, then continues
    clock.advance(901)  # past the 15-minute fresh window
    signed_up.post("/account/fresh/email", data={"next": "/account/password"})
    done = signed_up.post("/account/fresh", data={"kind": "email", "next": "/account/password",
                                                  "code": code_in(mailbox.last_body())})
    assert done.headers["location"] == "/account/password"
    assert signed_up.get("/account/password").status_code == 200
    clock.advance(901)  # past the 15-minute fresh window
    assert signed_up.get("/account/password").status_code == 303


def test_a_totp_code_makes_the_sign_in_fresh(signed_up, clock):
    # source: login-O "The account pages" -- the fresh check accepts a TOTP code
    secret = setup_totp(signed_up)
    clock.advance(901)  # past the 15-minute fresh window
    wrong = signed_up.post("/account/fresh", data={"kind": "totp", "code": "000000"})
    assert wrong.status_code == 401
    done = signed_up.post("/account/fresh", data={"kind": "totp", "code": totp_now(secret)})
    assert done.headers["location"] == "/"  # accounts-AB1.md §3.2: next falls back to "/"
    assert signed_up.get("/account/password").status_code == 200


def test_a_recovery_code_doesnt_make_the_sign_in_fresh(signed_up, clock):
    # source: login-O "Second factors" -- a recovery code works at sign-in, not for the fresh check (it would burn one)
    codes = _recovery_codes(signed_up)
    clock.advance(901)  # past the 15-minute fresh window
    assert signed_up.post("/account/fresh", data={"kind": "recovery",
                                                  "code": codes[0]}).status_code == 401


def test_making_things_safer_needs_no_fresh_check(prod_app, signed_up, clock):
    # source: login-O "The account pages" -- revoking a token or signing out a sign-in needs none
    clock.advance(601)
    other = client_for(prod_app, PROD_ORIGIN)
    with conn(prod_app) as c:
        mine = c.execute("SELECT id FROM auth_sign_ins").fetchone()[0]
    assert signed_up.post(f"/account/sign-ins/{mine}/revoke").headers["location"] == (
        "/login?msg=signed_out")
    assert other.get("/account").status_code == 401
