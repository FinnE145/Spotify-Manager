"""Sign-up in its three modes: the only place an account is created."""
import re

from auth import accounts, keys, store
from auth_helpers import EMAIL, PASSWORD, PROD_ORIGIN, code_in, conn, sign_up
from auth_fixtures import client_for, make_app, prod_settings


def _accounts(app):
    with conn(app) as c:
        return [r["email"] for r in c.execute("SELECT email FROM auth_accounts ORDER BY id")]


def test_sign_up_creates_the_account_and_signs_that_browser_in(prod_app, prod_client, mailbox):
    # source: onboarding-AD1 §3.3 -- email + password twice, an emailed code, then the account exists, that browser is signed in and the first page is /setup
    done = sign_up(prod_client, mailbox)
    assert done.status_code == 303 and done.headers["location"] == "/setup"
    assert _accounts(prod_app) == [EMAIL]
    assert prod_client.get("/account").status_code == 200


def test_nothing_is_created_until_the_code_is_entered(prod_app, prod_client, mailbox):
    # source: login-O "The account and sign-up" -- until the code is entered nothing is created except a pending sign-up
    prod_client.post("/signup", data={"premium": "yes", "agree": "1", "email": EMAIL, "password": PASSWORD, "again": PASSWORD})
    assert _accounts(prod_app) == []
    wrong = prod_client.post("/signup/confirm", data={"code": "000000"})
    assert wrong.status_code == 400 and "Wrong or expired code." in wrong.text
    assert _accounts(prod_app) == []


def test_a_pending_sign_up_expires_with_its_code(prod_app, prod_client, mailbox, clock):
    # source: login-O "The account and sign-up" -- a pending sign-up expires with its code, 10 minutes
    prod_client.post("/signup", data={"premium": "yes", "agree": "1", "email": EMAIL, "password": PASSWORD, "again": PASSWORD})
    code = code_in(mailbox.last_body())
    clock.advance(601)
    assert prod_client.post("/signup/confirm", data={"code": code}).status_code == 400
    assert _accounts(prod_app) == []


def test_the_sign_up_problems(prod_client):
    # source: login-O "The account and sign-up" -- at least 12 characters, at most 1024, the two must match, a valid address
    cases = [({"email": "nope", "password": PASSWORD, "again": PASSWORD}, "valid email"),
             ({"email": EMAIL, "password": "short", "again": "short"}, "at least 12"),
             ({"email": EMAIL, "password": "x" * 1025, "again": "x" * 1025}, "at most 1,024"),
             ({"email": EMAIL, "password": PASSWORD, "again": PASSWORD + "!"}, "don&#39;t match")]
    for data, problem in cases:
        response = prod_client.post("/signup", data={"premium": "yes", "agree": "1", **data})
        assert response.status_code == 400 and problem in response.text, problem


def test_owner_mode_closes_sign_up_once_an_account_exists(prod_app, prod_client, mailbox):
    # source: login-O "The account and sign-up" -- reachable only while no account exists; then the gate no longer allows it and its routes answer 404 to a signed-in caller
    sign_up(prod_client, mailbox)
    assert prod_client.get("/signup").status_code == 404
    stranger = client_for(prod_app, PROD_ORIGIN)
    assert stranger.get("/signup").status_code == 401
    assert stranger.post("/signup", data={"premium": "yes", "agree": "1", "email": "b@example.test", "password": PASSWORD,
                                          "again": PASSWORD}).status_code == 401
    assert "Sign up" not in stranger.get("/login").text


def test_a_stale_pending_sign_up_creates_nothing_once_the_owner_exists(prod_app, mailbox):
    # source: login-O "Tests" -- a sign-up completed after the account exists (a stale pending sign-up with a valid code) creates nothing
    late, first = client_for(prod_app, PROD_ORIGIN), client_for(prod_app, PROD_ORIGIN)
    late.post("/signup", data={"premium": "yes", "agree": "1", "email": "late@example.test", "password": PASSWORD,
                               "again": PASSWORD})
    late_code = code_in(mailbox.last_body("late@example.test"))
    sign_up(first, mailbox)
    # The gate has closed /signup to a browser with no sign-in.
    assert late.post("/signup/confirm", data={"code": late_code}).status_code == 401
    assert _accounts(prod_app) == [EMAIL]


def test_the_owner_rule_holds_in_the_database(prod_app):
    # source: CLAUDE.md Auth and public pages -- "Every use-once ... says who won": two racing owner sign-ups can't both succeed
    with conn(prod_app) as c:
        first = store.create_account(c, "a@example.test", "a@example.test", "h", b"1", True)
        second = store.create_account(c, "b@example.test", "b@example.test", "h", b"2", True)
    assert first is not None and second is None


def test_one_account_per_address_whatever_its_case(prod_app):
    # source: flow-auth multi-account -- one account per address, compared trimmed and lower-cased
    with conn(prod_app) as c:
        assert store.create_account(c, "A@x.test", "a@x.test", "h", b"1") is not None
        assert store.create_account(c, "a@X.test", "a@x.test", "h", b"2") is None


def _invite_app(tmp_path, mailbox):
    app = make_app(prod_settings(tmp_path, "invite"), mailbox)
    owner = client_for(app, PROD_ORIGIN)
    # The first account comes in through an invite too: made here, as the
    # reset command's shell would.
    with conn(app) as c:
        store.insert_invite(c, None, keys.digest("first-invite"), 3600)
    sign_up(owner, mailbox, invite="first-invite")
    # Symr's rule (accounts-AB2.md D11): only the admin invites, and the admin is
    # set by a command on the box, never by signing up.
    with conn(app) as c:
        store.set_admin(c, store.find_account(c, EMAIL)["id"])
    return app, owner


def _invite_link(app):
    """A new invite's raw code, made the way the admin portal makes one (invites left
    /account in AF2, docs/specs/admin-portal-AF2.md §10.1)."""
    with conn(app) as c:
        raw, _ = accounts.make_invite(c, store.find_account(c, EMAIL)["id"])
    return raw


def test_invite_mode_needs_a_valid_invite(tmp_path, mailbox):
    # source: flow-auth sign-up modes -- "invite": sign-up needs an invite link an account made
    app = make_app(prod_settings(tmp_path, "invite"), mailbox)
    stranger = client_for(app, PROD_ORIGIN)
    assert stranger.get("/signup").status_code == 400
    assert stranger.get("/signup?invite=made-up").status_code == 400
    refused = stranger.post("/signup", data={"premium": "yes", "agree": "1", "email": EMAIL, "password": PASSWORD,
                                             "again": PASSWORD, "invite": "made-up"})
    assert refused.status_code == 400 and mailbox.sent == []
    assert "Sign up" not in stranger.get("/login").text


def test_an_invite_works_once(tmp_path, mailbox):
    # source: flow-auth sign-up modes -- an invite is single use
    app, owner = _invite_app(tmp_path, mailbox)
    invite = _invite_link(app)
    friend = client_for(app, PROD_ORIGIN)
    assert friend.get(f"/signup?invite={invite}").status_code == 200
    assert sign_up(friend, mailbox, "friend@example.test", invite=invite).status_code == 303
    again = client_for(app, PROD_ORIGIN)
    assert again.get(f"/signup?invite={invite}").status_code == 400
    assert _accounts(app) == [EMAIL, "friend@example.test"]


def test_an_invite_is_spent_only_with_the_account(tmp_path, mailbox):
    # source: flow-auth sign-up modes -- two sign-ups racing on one invite: only the first to confirm gets an account
    app, owner = _invite_app(tmp_path, mailbox)
    invite = _invite_link(app)
    one, two = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    for client, email in ((one, "one@example.test"), (two, "two@example.test")):
        client.post("/signup", data={"premium": "yes", "agree": "1", "email": email, "password": PASSWORD, "again": PASSWORD,
                                     "invite": invite})
    codes = {e: code_in(mailbox.last_body(e)) for e in ("one@example.test", "two@example.test")}
    assert one.post("/signup/confirm", data={"code": codes["one@example.test"]}).status_code == 303
    late = two.post("/signup/confirm", data={"code": codes["two@example.test"]})
    assert late.status_code == 400
    assert _accounts(app) == [EMAIL, "one@example.test"]


def test_an_invite_expires_and_can_be_revoked(tmp_path, mailbox, clock):
    # source: flow-auth sign-up modes -- invites last INVITE_SECONDS; revoking one needs no fresh check
    app, owner = _invite_app(tmp_path, mailbox)
    expiring, revoked = _invite_link(app), _invite_link(app)
    with conn(app) as c:
        invite_id = c.execute("SELECT id FROM auth_invites WHERE code_hash = ?",
                              (keys.digest(revoked),)).fetchone()[0]
    with conn(app) as c:
        assert store.revoke_invite(c, invite_id) is True
        assert store.revoke_invite(c, invite_id) is False  # already spent
    stranger = client_for(app, PROD_ORIGIN)
    assert stranger.get(f"/signup?invite={revoked}").status_code == 400
    assert stranger.get(f"/signup?invite={expiring}").status_code == 200
    clock.advance(7 * 86400)
    assert stranger.get(f"/signup?invite={expiring}").status_code == 400


def test_invites_are_offered_only_in_invite_mode(prod_client, mailbox):
    # source: flow-auth sign-up modes -- invites belong to invite mode
    sign_up(prod_client, mailbox)
    assert "Invites" not in prod_client.get("/account").text
    assert prod_client.post("/account/invites").status_code == 404


def test_open_mode_lets_anyone_sign_up(tmp_path, mailbox):
    # source: flow-auth sign-up modes -- "open": anyone can sign up
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    sign_up(client_for(app, PROD_ORIGIN), mailbox)
    assert "Sign up" in client_for(app, PROD_ORIGIN).get("/login").text
    sign_up(client_for(app, PROD_ORIGIN), mailbox, "second@example.test")
    assert _accounts(app) == [EMAIL, "second@example.test"]


def test_a_taken_address_reads_like_a_new_one_and_its_owner_hears(tmp_path, mailbox):
    # source: CLAUDE.md Auth and public pages -- "Nothing reveals whether an account exists"
    app = make_app(prod_settings(tmp_path, "open"), mailbox)
    sign_up(client_for(app, PROD_ORIGIN), mailbox)
    taken, fresh = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    data = {"password": "another long password", "again": "another long password",
            "premium": "yes", "agree": "1"}
    a = taken.post("/signup", data={"premium": "yes", "agree": "1", "email": EMAIL.upper(), **data})
    b = fresh.post("/signup", data={"premium": "yes", "agree": "1", "email": "new@example.test", **data})
    assert a.status_code == b.status_code == 200
    assert a.text == b.text
    assert ("Set-Cookie" in a.headers) and ("Set-Cookie" in b.headers)
    assert "already has an account" in mailbox.last_body(EMAIL)
    # No code went to the owner, and any code fails exactly like a wrong one.
    wrong_a = taken.post("/signup/confirm", data={"code": "123456"})
    wrong_b = fresh.post("/signup/confirm", data={"code": "123456"})
    assert (wrong_a.status_code, wrong_a.text) == (wrong_b.status_code, wrong_b.text)
    assert _accounts(app) == [EMAIL]


def test_two_racing_owner_sign_ups_create_one_account(prod_app, mailbox, monkeypatch):
    # source: login-O "The account and sign-up" -- one account, so two racing sign-ups can't both succeed
    from auth import flows, gate, signup
    one, two = client_for(prod_app, PROD_ORIGIN), client_for(prod_app, PROD_ORIGIN)
    for client, email in ((one, EMAIL), (two, "two@example.test")):
        client.post("/signup", data={"premium": "yes", "agree": "1", "email": email, "password": PASSWORD, "again": PASSWORD})
    late_code = code_in(mailbox.last_body("two@example.test"))
    assert one.post("/signup/confirm", data={"code": code_in(mailbox.last_body())}).status_code == 303
    # Both passed the "is sign-up open" check before either created the account.
    monkeypatch.setattr(gate, "signup_open", lambda a: True)
    req = flows.Req("POST", "/signup/confirm", form={"code": late_code},
                    cookies={"__Host-symr-signup": two.get_cookie("__Host-symr-signup").value})
    out = signup.signup_confirm(prod_app.extensions["auth"], req)
    assert out.status == 404
    assert _accounts(prod_app) == [EMAIL]


# -- Onboarding's sign-up (docs/specs/onboarding-AD1.md §3) -------------------------------------


def _pending(app):
    with conn(app) as c:
        return c.execute("SELECT COUNT(*) FROM auth_pending_signups").fetchone()[0]


def _form(**changes):
    data = {"email": EMAIL, "password": PASSWORD, "again": PASSWORD, "premium": "yes", "agree": "1"}
    data.update(changes)
    return {k: v for k, v in data.items() if v is not None}


def test_a_post_without_the_agreement_stores_and_sends_nothing(prod_app, prod_client, mailbox):
    # source: onboarding-AD1 §3.1 -- "nothing a person types is stored before they have agreed"
    # (a post with every field valid but no agreement: the old form had none to withhold)
    response = prod_client.post("/signup", data=_form(agree=None))
    assert response.status_code == 400
    assert 'data-start="privacy"' in response.text
    assert "Agree to the privacy points to sign up." in response.text
    assert _pending(prod_app) == 0
    assert mailbox.sent == []


def test_a_post_without_premium_stores_and_sends_nothing(prod_app, prod_client, mailbox):
    # source: onboarding-AD1 §3.2 -- "A sign-up POST without Premium is refused"; nothing stored
    for value in (None, "no", "1"):
        response = prod_client.post("/signup", data=_form(premium=value))
        assert response.status_code == 400
        assert 'data-start="premium"' in response.text
    assert _pending(prod_app) == 0
    assert mailbox.sent == []


def test_the_agreement_ends_up_on_the_account_with_the_text_version(prod_app, prod_client, mailbox):
    # source: onboarding-AD1 §3.1 -- "The agreement is stored on the account ... the time and a version string"
    from auth import settings
    prod_client.post("/signup", data=_form())
    prod_client.post("/signup/confirm", data={"code": code_in(mailbox.last_body())})
    with conn(prod_app) as c:
        row = c.execute("SELECT agreed_at, agreed_version FROM auth_accounts").fetchone()
    assert row["agreed_version"] == settings.PRIVACY_VERSION == "2026-12-14"
    assert row["agreed_at"].startswith("20") and row["agreed_at"].endswith("Z")


def test_a_server_problem_shows_on_the_slide_that_owns_the_field(prod_app, prod_client):
    # source: onboarding-AD1 §3.1 -- "re-renders the form on the slide that owns the field, with the problem shown there"
    bad_email = prod_client.post("/signup", data=_form(email="nope"))
    assert 'data-start="email"' in bad_email.text and "valid email" in bad_email.text
    weak = prod_client.post("/signup", data=_form(password="short", again="short"))
    assert 'data-start="password"' in weak.text
    mismatch = prod_client.post("/signup", data=_form(again=PASSWORD + "!"))
    assert 'data-start="password"' in mismatch.text and "match" in mismatch.text


def test_the_sign_up_page_is_four_slides_with_no_report_form_and_no_inline_script(prod_app, prod_client):
    # source: onboarding-AD1 §3.1 -- "slides of the one existing sign-up form ... external file"; "Pages 1-5 carry no Report a problem form"
    page = prod_client.get("/signup").text
    for slide in ("premium", "email", "password", "privacy"):
        assert f'data-slide="{slide}"' in page
    assert "Report a problem" not in page
    assert 'src="/auth/static/signup.js"' in page or "signup.js" in page
    # the one inline script is the theme's, which the CSP admits by hash; nothing else
    inline = [s for s in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", page)]
    assert len(inline) == 1


def test_the_sign_in_a_sign_up_starts_counts_as_fresh(prod_app, prod_client, mailbox):
    # source: onboarding-AD1 §3.3 -- "The sign-in it starts counts as fresh", so page 13 needs no second check
    sign_up(prod_client, mailbox)
    with conn(prod_app) as c:
        assert c.execute("SELECT last_fresh_at FROM auth_sign_ins").fetchone()[0] is not None


def test_a_failed_send_comes_back_on_the_password_slide_with_premium_kept(prod_app, prod_client, mailbox):
    # source: onboarding-AD1 §3.1 -- "A server-side problem (... a failed send) re-renders the form"; departures (production round) -- on the password slide, since the passwords must be typed again
    mailbox.answer = {"data": {"succeeded": 0, "failed": 1, "error_code": "E_ApiResponseCodes"}}
    response = prod_client.post("/signup", data=_form())
    assert response.status_code == 503 and 'data-start="password"' in response.text  # found in AD1's production round: the passwords come back empty, so Agree alone could not submit
    assert 'id="premium" required checked' in response.text


def test_a_problem_after_the_first_slide_keeps_the_premium_answer(prod_app, prod_client):
    # source: onboarding-AD1 §3.1 -- the re-rendered form is the same form on a later slide; found in AD1's production round, where the next Agree was refused for no Premium
    for changes in ({"email": "nope"}, {"password": "short", "again": "short"}, {"agree": None}):
        response = prod_client.post("/signup", data=_form(**changes))
        assert 'id="premium" required checked' in response.text, changes
    refused = prod_client.post("/signup", data=_form(premium=None))
    assert 'id="premium" required>' in refused.text
