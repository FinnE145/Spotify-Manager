"""Suspending an account (docs/specs/admin-portal-AF2.md §6): its sign-ins end, it
cannot sign in, and the answer is given only to someone who passed every factor."""

import re

import pytest

from auth import store
from auth_helpers import (
    EMAIL, PROD_ORIGIN, SoftAuthenticator, account_id, add_passkey, code_in, conn,
    link_token, password_step, sign_in, sign_up)
from auth_fixtures import client_for

REFUSED = "Failed to sign in."


@pytest.fixture
def member(prod_app, prod_client, mailbox):
    """The account exists, with one sign-in that is still live (prod_client's)."""
    sign_up(prod_client, mailbox)
    return prod_client


def _suspend(app, who=EMAIL):
    with conn(app) as c:
        assert store.set_suspended(c, account_id(app, who), True) is True


def _sign_ins(app):
    with conn(app) as c:
        return c.execute("SELECT COUNT(*) FROM auth_sign_ins").fetchone()[0]


def test_suspending_ends_every_sign_in_of_the_account_and_no_other(prod_app, member, mailbox):
    # source: admin-portal-AF2.md §6 -- "revokes every sign-in of the account at once"
    second = client_for(prod_app, PROD_ORIGIN)
    member.post("/account/sign-ins/revoke-all")
    sign_in(member, mailbox)
    sign_in(second, mailbox)
    assert member.get("/account").status_code == 200 and second.get("/account").status_code == 200
    with conn(prod_app) as c:  # a sign-in half-way through, password done, code not yet
        store.insert_pending_login(c, account_id(prod_app, EMAIL), "0" * 64, 600)
    _suspend(prod_app)
    assert member.get("/account").status_code == 401
    assert second.get("/account").status_code == 401
    with conn(prod_app) as c:
        assert c.execute("SELECT COUNT(*) FROM auth_sign_ins WHERE revoked_at IS NULL").fetchone()[0] == 0
        # source: store.set_suspended's docstring -- "also ends every ... half-way sign-in"
        assert c.execute("SELECT COUNT(*) FROM auth_pending_logins").fetchone()[0] == 0


def test_a_sign_in_that_slipped_through_is_no_principal(prod_app, member):
    # source: admin-portal-AF2.md §6 -- "the gate's principal lookup treats a suspended
    # account's sign-in as none". Set by hand, so the revocation does not do the work.
    assert member.get("/account").status_code == 200
    with conn(prod_app) as c:
        c.execute("UPDATE auth_accounts SET suspended_at = ?", (store.now(),))
    assert member.get("/account").status_code == 401


def test_suspending_does_not_touch_another_account(tmp_path, mailbox):
    # source: admin-portal-AF2.md §6 -- suspending one account leaves the rest alone
    from auth_fixtures import make_app, prod_settings
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    one, two = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    sign_up(one, mailbox)
    sign_up(two, mailbox, "other@example.test")
    _suspend(app)
    assert one.get("/account").status_code == 401
    assert two.get("/account").status_code == 200


def test_a_suspended_account_that_passes_every_factor_is_refused_and_no_sign_in_is_made(
        prod_app, member, mailbox):
    # source: admin-portal-AF2.md §6 -- "A suspended account then gets `Failed to sign in.`
    # (403) and no sign-in is created."
    member.post("/account/sign-ins/revoke-all")
    _suspend(prod_app)
    before = _sign_ins(prod_app)
    step = password_step(member)
    assert step.status_code == 303 and step.headers["location"].startswith("/login/second")
    done = member.post("/login/second", data={"kind": "email", "code": code_in(mailbox.last_body())})
    assert done.status_code == 403 and REFUSED in done.text
    assert _sign_ins(prod_app) == before
    assert member.get("/account").status_code == 401
    # The refusal drops the browser's pending cookie too; nothing is left to replay.
    assert member.get_cookie(prod_app.extensions["auth"].pending_cookie) is None
    # The pending sign-in is spent: the code cannot be replayed into a session.
    again = member.post("/login/second", data={"kind": "email", "code": code_in(mailbox.last_body())})
    assert again.status_code == 303 and again.headers["location"] == "/login"


def test_the_refusal_comes_only_after_the_factors(prod_app, member, mailbox):
    # source: admin-portal-AF2.md §6 -- "Before that point everything answers exactly as
    # for any account: a wrong password still gets the usual message"; a wrong code too.
    member.post("/account/sign-ins/revoke-all")
    _suspend(prod_app)
    wrong_password = password_step(member, password="wrong password here")
    unknown = password_step(member, email="nobody@example.test", password="wrong password here")
    assert wrong_password.status_code == unknown.status_code == 401
    assert wrong_password.text == unknown.text and "Wrong email or password." in wrong_password.text
    assert REFUSED not in wrong_password.text
    password_step(member)
    wrong_code = member.post("/login/second", data={"kind": "email", "code": "000000"})
    assert wrong_code.status_code == 401 and "Wrong code." in wrong_code.text
    assert REFUSED not in wrong_code.text


def test_a_recovery_code_completing_the_sign_in_is_refused_too(prod_app, member, mailbox):
    # source: admin-portal-AF2.md §6 -- "whichever completes the sign-in"
    page = member.post("/account/recovery")
    code = re.findall(r"<code>([A-Z2-7-]{19})</code>", page.text)[0]
    member.post("/account/sign-ins/revoke-all")
    _suspend(prod_app)
    before = _sign_ins(prod_app)
    password_step(member)
    done = member.post("/login/second", data={"kind": "recovery", "code": code})
    assert done.status_code == 403 and REFUSED in done.text
    assert _sign_ins(prod_app) == before


def test_a_passkey_completing_the_sign_in_is_refused_too(prod_app, member):
    # source: admin-portal-AF2.md §6 -- "a passkey"
    phone = SoftAuthenticator()
    add_passkey(member, phone)
    member.post("/account/sign-ins/revoke-all")
    _suspend(prod_app)
    before = _sign_ins(prod_app)
    options = member.post("/login/passkey/options").get_json()
    done = member.post("/login/passkey/verify", json={"credential": phone.sign(options)})
    assert done.status_code == 403 and done.get_json() == {"error": REFUSED}
    assert _sign_ins(prod_app) == before
    # A wrong passkey is still the ordinary refusal, not this one.
    other = SoftAuthenticator()
    wrong = member.post("/login/passkey/options").get_json()
    refused = member.post("/login/passkey/verify", json={"credential": other.sign(wrong)})
    assert refused.status_code == 401


def test_a_reset_completes_and_the_sign_in_after_it_is_refused(prod_app, member, mailbox):
    # source: admin-portal-AF2.md §6 -- "a reset completes, and the sign-in after it is refused"
    member.post("/account/sign-ins/revoke-all")
    _suspend(prod_app)
    member.post("/forgot", data={"email": EMAIL}).close()  # the mail goes after the response
    token = link_token(mailbox.last_body())
    done = member.post(f"/reset/{token}", data={"password": "a brand new long passphrase",
                                                "again": "a brand new long passphrase"})
    assert done.status_code == 303 and done.headers["location"].startswith("/login?msg=reset")
    password_step(member, password="a brand new long passphrase")
    refused = member.post("/login/second", data={"kind": "email", "code": code_in(mailbox.last_body())})
    assert refused.status_code == 403 and REFUSED in refused.text


def test_unsuspending_lets_the_sign_in_through(prod_app, member, mailbox):
    # source: admin-portal-AF2.md §6 -- "Unsuspending clears suspended_at ... it signs in again"
    member.post("/account/sign-ins/revoke-all")
    _suspend(prod_app)
    with conn(prod_app) as c:
        assert store.set_suspended(c, account_id(prod_app), False) is True
        assert store.set_suspended(c, account_id(prod_app), False) is False
    assert sign_in(member, mailbox).status_code == 303
    assert member.get("/account").status_code == 200


def test_suspending_twice_changes_nothing_the_second_time(prod_app, member):
    # source: admin-portal-AF2.md §6 -- one UPDATE whose row count says whether it changed
    _suspend(prod_app)
    with conn(prod_app) as c:
        first = c.execute("SELECT suspended_at FROM auth_accounts").fetchone()[0]
        assert store.set_suspended(c, account_id(prod_app), True) is False
        assert c.execute("SELECT suspended_at FROM auth_accounts").fetchone()[0] == first
