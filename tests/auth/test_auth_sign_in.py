"""Signing in: password then a second factor, the sign-in cookie, its
lifetime, signing out, throttling, and accounts kept apart."""

import pytest

from auth import keys
from auth_helpers import (
    EMAIL, PASSWORD, PROD_ORIGIN, account_id, code_in, conn, password_step, sign_in, sign_up)
from auth_fixtures import client_for, make_app, prod_settings


@pytest.fixture
def owner(prod_app, prod_client, mailbox):
    """The account exists; prod_client is signed out."""
    sign_up(prod_client, mailbox)
    prod_client.post("/account/sign-ins/revoke-all")
    return prod_client


def _cookies(response):
    return response.headers.getlist("Set-Cookie")


def test_password_then_emailed_code_signs_in(owner, mailbox):
    # source: login-O "Signing in" -- password, then a second factor; the emailed code is sent by itself when TOTP isn't set up
    step = password_step(owner)
    assert step.status_code == 303 and step.headers["location"].startswith("/login/second")
    assert owner.get("/account").status_code == 401
    done = owner.post("/login/second", data={"kind": "email",
                                             "code": code_in(mailbox.last_body())})
    assert done.status_code == 303 and done.headers["location"] == "/"
    assert owner.get("/account").status_code == 200


def test_a_wrong_address_and_a_wrong_password_read_the_same(owner):
    # source: CLAUDE.md Auth and public pages -- "a wrong address and a wrong password get the same message"
    a = password_step(owner, email="nobody@example.test")
    b = password_step(owner, password="wrong password here")
    assert a.status_code == b.status_code == 401
    assert a.text == b.text and "Wrong email or password." in a.text


def test_the_address_is_matched_whatever_its_case(owner):
    # source: flow-auth multi-account -- addresses compare trimmed and lower-cased
    assert password_step(owner, email="  " + EMAIL.upper()).status_code == 303


def test_the_second_step_needs_the_pending_cookie(prod_app, owner, mailbox):
    # source: login-O "Signing in" -- the pending sign-in is a random token in its own short cookie, not a principal
    password_step(owner)
    code = code_in(mailbox.last_body())
    other = client_for(prod_app, PROD_ORIGIN)
    taken = other.post("/login/second", data={"kind": "email", "code": code})
    assert taken.status_code == 303 and taken.headers["location"] == "/login"
    assert other.get("/account").status_code == 401


def test_the_pending_sign_in_expires(owner, mailbox, clock):
    # source: login-O "Signing in" -- a pending sign-in lasts 10 minutes
    password_step(owner)
    code = code_in(mailbox.last_body())
    clock.advance(601)
    assert owner.post("/login/second", data={"kind": "email", "code": code}).headers[
        "location"] == "/login"


def test_the_pending_sign_in_is_used_once(prod_app, owner, mailbox):
    # source: CLAUDE.md Auth and public pages -- every use-once is one UPDATE whose row count says who won
    password_step(owner)
    raw = owner.get_cookie("__Host-symr-pending").value
    with conn(prod_app) as c:
        from auth import store
        assert store.consume_pending_login(c, keys.digest(raw))
        assert not store.consume_pending_login(c, keys.digest(raw))


def test_the_cookie_flags_on_https(owner, mailbox):
    # source: CLAUDE.md Auth and public pages -- "HttpOnly, SameSite=Lax, Path=/, and on HTTPS Secure with a __Host- name"
    done = sign_in(owner, mailbox)
    cookie = next(c for c in _cookies(done) if c.startswith("__Host-symr="))
    for flag in ("HttpOnly", "SameSite=Lax", "Path=/", "Secure", "Max-Age=3456000"):
        assert flag in cookie, flag
    assert "Domain" not in cookie


def test_the_cookie_over_plain_http(dev_client, tmp_path):
    # source: login-O "Signing in" -- on plain HTTP it can't be Secure, so it has the other name
    from auth_helpers import outbox_mails
    dev_client.post("/signup", data={"premium": "yes", "agree": "1", "email": EMAIL, "password": PASSWORD, "again": PASSWORD})
    code = code_in(outbox_mails(tmp_path / "outbox")[-1][2])
    done = dev_client.post("/signup/confirm", data={"code": code})
    cookie = next(c for c in _cookies(done) if c.startswith("symr_session="))
    assert "Secure" not in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_the_raw_sign_in_token_is_not_in_the_database(prod_app, prod_client, mailbox):
    # source: CLAUDE.md Auth and public pages -- "every random token, code and link as SHA-256"
    sign_up(prod_client, mailbox)
    raw = prod_client.get_cookie("__Host-symr").value
    with conn(prod_app) as c:
        hashes = [r[0] for r in c.execute("SELECT token_hash FROM auth_sign_ins")]
    assert hashes == [keys.digest(raw)]


def test_a_sign_in_lasts_forty_days_from_its_last_use(owner, mailbox, clock):
    # source: accounts-AB1.md D4 -- 40 days from its last use, inclusively; use extends it (replaces flow-auth's 7)
    sign_in(owner, mailbox)
    # 8 days idle: a 7-day lifetime would already have refused it, so this is what tells 40 from 7.
    clock.advance(8 * 86400)
    used = owner.get("/api/things")
    assert used.status_code == 200
    # The use moved it, and the cookie's Max-Age was refreshed with it.
    assert any(c.startswith("__Host-symr=") for c in _cookies(used))
    clock.advance(39 * 86400)
    assert owner.get("/api/things").status_code == 200
    clock.advance(40 * 86400 + 1)
    assert owner.get("/api/things").status_code == 401


def test_last_use_is_written_at_most_once_a_minute(owner, mailbox, clock):
    # source: login-O "Signing in" -- the stored last-use time is updated at most once a minute
    sign_in(owner, mailbox)
    clock.advance(30)
    assert not any(c.startswith("__Host-symr=") for c in _cookies(owner.get("/api/things")))
    clock.advance(31)
    assert any(c.startswith("__Host-symr=") for c in _cookies(owner.get("/api/things")))


def test_signing_out_isnt_undone_by_the_refresh(owner, mailbox, clock):
    # source: CLAUDE.md Auth and public pages -- "Anything that refreshes it on every response skips a response that already sets it, or it undoes sign-out"
    sign_in(owner, mailbox)
    clock.advance(120)
    out = owner.post("/account/sign-ins/revoke-all")
    cookies = [c for c in _cookies(out) if c.startswith("__Host-symr=")]
    assert len(cookies) == 1 and cookies[0].startswith("__Host-symr=;")
    assert owner.get("/api/things").status_code == 401


def test_signing_out_one_sign_in_leaves_the_others(prod_app, owner, mailbox):
    # source: login-O "The account pages" -- sign out any one sign-in; "this one" is marked
    phone, laptop = client_for(prod_app, PROD_ORIGIN), owner
    sign_in(phone, mailbox)
    sign_in(laptop, mailbox)
    page = laptop.get("/account").text
    assert page.count("(this one)") == 1
    with conn(prod_app) as c:
        phone_id = c.execute("SELECT id FROM auth_sign_ins WHERE token_hash = ?", (
            keys.digest(phone.get_cookie("__Host-symr").value),)).fetchone()[0]
    assert laptop.post(f"/account/sign-ins/{phone_id}/revoke").headers["location"] == "/account"
    assert phone.get("/api/things").status_code == 401
    assert laptop.get("/api/things").status_code == 200


def test_sign_out_everywhere_ends_them_all(prod_app, owner, mailbox):
    # source: login-O "The account pages" -- sign out everywhere (this one included)
    phone = client_for(prod_app, PROD_ORIGIN)
    sign_in(phone, mailbox)
    sign_in(owner, mailbox)
    owner.post("/account/sign-ins/revoke-all")
    assert phone.get("/api/things").status_code == 401
    assert owner.get("/api/things").status_code == 401


def test_changing_the_password_ends_every_other_sign_in(prod_app, owner, mailbox):
    # source: login-O "The account pages" -- changing the password signs out every other sign-in
    phone = client_for(prod_app, PROD_ORIGIN)
    sign_in(phone, mailbox)
    sign_in(owner, mailbox)
    new = "a different long password"
    done = owner.post("/account/password", data={"current": PASSWORD, "password": new,
                                                 "again": new})
    assert done.headers["location"] == "/account?msg=password"
    assert "Your password was changed" in mailbox.last_body()
    assert owner.get("/api/things").status_code == 200
    assert phone.get("/api/things").status_code == 401
    assert password_step(owner, password=PASSWORD).status_code == 401
    assert password_step(owner, password=new).status_code == 303


def test_the_third_failure_starts_the_wait_and_it_doubles_to_a_cap(owner, clock):
    # source: login-O "Throttling" -- from the 3rd consecutive failure the next try waits 2^(n-3) s, capped at 5 minutes
    for _ in range(3):
        assert password_step(owner, password="wrong password!").status_code == 401
    refused = password_step(owner)
    assert refused.status_code == 429 and "Wait 1 seconds." in refused.text
    clock.advance(1)
    assert password_step(owner, password="wrong password!").status_code == 401
    assert "Wait 2 seconds." in password_step(owner).text
    for _ in range(12):
        clock.advance(300)
        password_step(owner, password="wrong password!")
    assert "Wait 300 seconds." in password_step(owner).text


def test_a_success_resets_the_count(owner, clock):
    # source: login-O "Throttling" -- a success resets that counter
    for _ in range(2):
        password_step(owner, password="wrong password!")
    assert password_step(owner).status_code == 303
    for _ in range(2):
        password_step(owner, password="wrong password!")
    assert password_step(owner).status_code == 303


def test_a_throttled_right_password_is_still_refused(owner, clock):
    # source: login-O "Throttling" -- a throttled right password is still refused until the wait is over; a refused try isn't a failure
    for _ in range(4):
        password_step(owner, password="wrong password!")
    assert password_step(owner).status_code == 429
    assert password_step(owner).status_code == 429
    clock.advance(2)
    assert password_step(owner).status_code == 303


def test_an_unknown_address_is_throttled_like_a_real_one(owner, clock):
    # source: CLAUDE.md Auth and public pages -- "Nothing reveals whether an account exists"; the throttle is keyed by the address typed
    for email in ("nobody@example.test", EMAIL):
        for _ in range(3):
            password_step(owner, email=email, password="wrong password!")
        refused = password_step(owner, email=email)
        assert refused.status_code == 429 and "Wait 1 seconds." in refused.text


def test_one_address_failing_doesnt_slow_another(tmp_path, mailbox, clock):
    # source: flow-auth multi-account -- the throttle is per address, so one account's guesser doesn't lock out the others
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    for email in (EMAIL, "other@example.test"):
        sign_up(client_for(app, PROD_ORIGIN), mailbox, email)
    browser = client_for(app, PROD_ORIGIN)
    for _ in range(4):
        password_step(browser, password="wrong password!")
    assert password_step(browser).status_code == 429
    assert password_step(browser, email="other@example.test").status_code == 303


def test_one_accounts_code_doesnt_sign_in_another(tmp_path, mailbox):
    # source: flow-auth multi-account -- codes belong to one account
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    for email in (EMAIL, "other@example.test"):
        sign_up(client_for(app, PROD_ORIGIN), mailbox, email)
    browser = client_for(app, PROD_ORIGIN)
    password_step(client_for(app, PROD_ORIGIN))
    own_code = code_in(mailbox.last_body(EMAIL))
    password_step(browser, email="other@example.test")
    refused = browser.post("/login/second", data={"kind": "email", "code": own_code})
    assert refused.status_code == 401
    assert browser.get("/api/things").status_code == 401


def test_a_sign_in_is_its_own_account(tmp_path, mailbox):
    # source: flow-auth multi-account -- the principal carries the account the sign-in belongs to
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    one, two = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    sign_up(one, mailbox)
    sign_up(two, mailbox, "other@example.test")
    assert one.get("/api/things").get_json()["account"] == account_id(app)
    assert two.get("/api/things").get_json()["account"] == account_id(app, "other@example.test")


def test_one_account_cant_sign_out_anothers_sign_in(tmp_path, mailbox):
    # source: flow-auth multi-account -- every action on an account's things is scoped to the account
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    one, two = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    sign_up(one, mailbox)
    sign_up(two, mailbox, "other@example.test")
    with conn(app) as c:
        ones = c.execute("SELECT id FROM auth_sign_ins WHERE account_id = ?",
                         (account_id(app),)).fetchone()[0]
    assert two.post(f"/account/sign-ins/{ones}/revoke").status_code == 404
    assert one.get("/api/things").status_code == 200


def test_a_pending_sign_in_completes_one_sign_in_only(prod_app, owner, mailbox):
    # source: login-O "Signing in" -- the pending sign-in is used up by the second factor that completes it
    password_step(owner)
    raw = owner.get_cookie("__Host-symr-pending").value
    owner.post("/login/second", data={"kind": "email", "code": code_in(mailbox.last_body())})
    codes = __import__("re").findall(r"<code>([A-Z2-7-]{19})</code>",
                                     owner.post("/account/recovery").text)
    replay = client_for(prod_app, PROD_ORIGIN)
    replay.set_cookie("__Host-symr-pending", raw)
    again = replay.post("/login/second", data={"kind": "recovery", "code": codes[0]})
    assert again.headers["location"] == "/login"
    assert replay.get("/api/things").status_code == 401


def test_an_account_with_no_password_cant_be_signed_into_with_one(prod_app, owner, mailbox):
    # source: accounts.check_password -- the same work whether or not there is a hash, and no hash matches nothing
    from auth import reset
    a = prod_app.extensions["auth"]
    reset.run(a.settings, a.mailer, EMAIL, lambda line: None)
    for guess in ("not-a-real-password", "", PASSWORD):
        assert password_step(owner, password=guess).status_code == 401
