"""Passkeys, against a software authenticator building real WebAuthn responses."""

import pytest

from auth_helpers import (
    EMAIL, PROD_ORIGIN, SoftAuthenticator, account_id, add_passkey, conn, sign_up)
from auth_fixtures import client_for, make_app, prod_settings


@pytest.fixture
def phone():
    return SoftAuthenticator()


@pytest.fixture
def with_passkey(prod_client, mailbox, phone):
    sign_up(prod_client, mailbox)
    add_passkey(prod_client, phone)
    prod_client.post("/account/sign-ins/revoke-all")
    return prod_client


def _login(client, authenticator, **sign):
    options = client.post("/login/passkey/options").get_json()
    return client.post("/login/passkey/verify", json={
        "next": "/api/things", "credential": authenticator.sign(options, **sign)})


def test_a_passkey_signs_in_on_its_own(with_passkey, phone, mailbox):
    # source: login-O "Signing in" -- a passkey signs in on its own (no password, no second factor)
    assert "A passkey was added" in mailbox.last_body()
    done = _login(with_passkey, phone)
    assert done.status_code == 200 and done.get_json() == {"next": "/api/things"}
    assert with_passkey.get("/api/things").status_code == 200


def test_the_options_ask_for_a_discoverable_verified_credential(prod_client, mailbox):
    # source: login-O "Passkeys" -- residentKey required and userVerification required; the rp id is the origin's host
    sign_up(prod_client, mailbox)
    options = prod_client.post("/account/passkeys/options").get_json()
    assert options["rp"]["id"] == "example.fmje.dev"
    assert options["authenticatorSelection"]["residentKey"] == "required"
    assert options["authenticatorSelection"]["userVerification"] == "required"
    login = prod_client.post("/login/passkey/options").get_json()
    assert login["userVerification"] == "required" and login.get("allowCredentials", []) == []


def test_a_wrong_origin_is_refused(with_passkey, phone):
    # source: login-O "Passkeys" -- expected origin is the configured origin exactly
    assert _login(with_passkey, phone, origin="https://evil.example").status_code == 401
    assert with_passkey.get("/api/things").status_code == 401


def test_an_unverified_user_is_refused(with_passkey, phone):
    # source: login-O "Passkeys" -- userVerification: required
    assert _login(with_passkey, phone, user_verified=False).status_code == 401


def test_a_challenge_is_used_once(with_passkey, phone):
    # source: login-O "Passkeys" -- challenges are stored server-side, single use
    options = with_passkey.post("/login/passkey/options").get_json()
    first = phone.sign(options)
    assert with_passkey.post("/login/passkey/verify", json={"credential": first}).status_code == 200
    again = phone.sign(options)
    assert with_passkey.post("/login/passkey/verify", json={"credential": again}).status_code == 401


def test_a_challenge_is_bound_to_its_ceremony(with_passkey, phone):
    # source: login-O "Passkeys" -- challenges are bound to the ceremony that asked for them
    with_passkey.post("/login/passkey/options")  # a live login challenge exists
    _login(with_passkey, phone)
    fresh_options = with_passkey.post("/account/fresh/passkey/options").get_json()
    # A fresh-check challenge can't sign in.
    other = client_for(with_passkey.application, PROD_ORIGIN)
    refused = other.post("/login/passkey/verify",
                         json={"credential": phone.sign(fresh_options)})
    assert refused.status_code == 401


def test_a_backwards_sign_count_is_refused(with_passkey, phone):
    # source: login-O "Passkeys" -- a sign count that goes backwards (when not both zero) is refused
    assert _login(with_passkey, phone, counter=5).status_code == 200
    with_passkey.post("/account/sign-ins/revoke-all")
    assert _login(with_passkey, phone, counter=3).status_code == 401


def test_a_removed_passkey_no_longer_signs_in(prod_app, with_passkey, phone, mailbox):
    # source: login-O "Tests" -- removing a passkey stops it signing in
    _login(with_passkey, phone)
    with conn(prod_app) as c:
        passkey_id = c.execute("SELECT id FROM auth_passkeys").fetchone()[0]
    assert with_passkey.post(f"/account/passkeys/{passkey_id}/remove").headers["location"] == (
        "/account?msg=passkey_removed")
    assert "A passkey was removed" in mailbox.last_body()
    with_passkey.post("/account/sign-ins/revoke-all")
    assert _login(with_passkey, phone).status_code == 401


def test_a_passkey_makes_the_sign_in_fresh(with_passkey, phone, clock):
    # source: login-O "The account pages" -- the fresh check accepts a passkey
    _login(with_passkey, phone)
    clock.advance(901)  # past the 15-minute fresh window
    assert with_passkey.get("/account/password").status_code == 303
    options = with_passkey.post("/account/fresh/passkey/options").get_json()
    done = with_passkey.post("/account/fresh/passkey/verify", json={
        "next": "/account/password", "credential": phone.sign(options)})
    assert done.get_json() == {"next": "/account/password"}
    assert with_passkey.get("/account/password").status_code == 200


def test_the_passkey_pages_are_absent_on_plain_http(dev_client):
    # source: login-O "Signing in" -- the button is absent on the plain-HTTP dev server, where browsers refuse WebAuthn
    assert "data-passkey" not in dev_client.get("/login").text


def test_each_account_signs_in_with_its_own_passkey(tmp_path, mailbox):
    # source: flow-auth multi-account -- a discoverable passkey signs in the account it belongs to
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    one, two = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    key_one, key_two = SoftAuthenticator(), SoftAuthenticator()
    sign_up(one, mailbox)
    sign_up(two, mailbox, "other@example.test")
    add_passkey(one, key_one)
    add_passkey(two, key_two)
    # Each account's user handle is its own and says nothing about the account.
    assert key_one.user_handle != key_two.user_handle
    assert EMAIL.encode() not in key_one.user_handle
    browser = client_for(app, PROD_ORIGIN)
    _login(browser, key_two)
    assert browser.get("/api/things").get_json()["account"] == account_id(app, "other@example.test")


def test_another_accounts_passkey_doesnt_make_a_sign_in_fresh(tmp_path, mailbox, clock):
    # source: flow-auth multi-account -- another account's passkey proves nothing about this one
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    one, two = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    key_two = SoftAuthenticator()
    sign_up(one, mailbox)
    sign_up(two, mailbox, "other@example.test")
    add_passkey(two, key_two)
    clock.advance(901)  # past the 15-minute fresh window
    options = one.post("/account/fresh/passkey/options").get_json()
    refused = one.post("/account/fresh/passkey/verify", json={"credential": key_two.sign(options)})
    assert refused.status_code == 401
    assert one.get("/account/password").status_code == 303


def test_one_account_cant_remove_anothers_passkey(tmp_path, mailbox):
    # source: flow-auth multi-account -- every action on an account's things is scoped to the account
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    one, two = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    key_one = SoftAuthenticator()
    sign_up(one, mailbox)
    sign_up(two, mailbox, "other@example.test")
    add_passkey(one, key_one)
    with conn(app) as c:
        passkey_id = c.execute("SELECT id FROM auth_passkeys").fetchone()[0]
    assert two.post(f"/account/passkeys/{passkey_id}/remove").status_code == 404
    one.post("/account/sign-ins/revoke-all")
    assert _login(one, key_one).status_code == 200


def test_the_expected_origin_is_the_configured_one(tmp_path, mailbox):
    # source: login-O "Passkeys" -- relying party id: the origin's host; expected origin: the origin exactly
    origin = "https://auth.example.test"
    cfg = prod_settings(tmp_path)
    app = make_app(cfg.__class__(**{**cfg.__dict__, "origin": origin}), mailbox)
    client = client_for(app, origin)
    key = SoftAuthenticator(rp_id="auth.example.test", origin=origin)
    sign_up(client, mailbox)
    add_passkey(client, key)
    client.post("/account/sign-ins/revoke-all")
    assert _login(client, key).status_code == 200


def test_a_sign_count_that_moved_meanwhile_refuses(prod_app, with_passkey, phone, monkeypatch):
    # source: CLAUDE.md Auth and public pages -- every use-once is one UPDATE whose row count says who won (two sign-ins racing on one assertion)
    from auth import store
    monkeypatch.setattr(store, "use_passkey", lambda *args: False)
    assert _login(with_passkey, phone).status_code == 401
    assert with_passkey.get("/api/things").status_code == 401


def test_the_reset_command_removes_passkeys(prod_app, with_passkey, phone):
    # source: login-O "Recovery" -- the reset command removes every passkey
    from auth import reset
    a = prod_app.extensions["auth"]
    reset.run(a.settings, a.mailer, EMAIL, lambda line: None)
    assert _login(with_passkey, phone).status_code == 401
