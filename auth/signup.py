"""Sign-up, in its three modes: the only module that creates an account.

Invariants: in owner mode it serves nothing once an account exists (the gate
has already stopped allowing it; a signed-in caller gets 404 here). Creation is
the database's own rule (one statement, or one transaction with the invite), so
a stale pending sign-up, or two racing ones, create nothing extra. Nothing in
the normal sign-in path carries sign-up logic. An address that already has an
account reads exactly like a new one.

Since AD1 (docs/specs/onboarding-AD1.md §3) the form is four client-side slides of
one POST: Premium, email, password, privacy. **Nothing a person types is stored
before they have agreed**: a POST without the agreement, or without Premium, stores
no pending sign-up and sends no mail. The agreement is stored on the account as a
time and the version of the text (`settings.PRIVACY_VERSION`), and success lands on
`/setup`, whose first page is the next step.
"""

from auth import accounts, flows, gate, keys, settings, store

#: Sent when someone signs up with an address that already has an account: the
#: page answers exactly as for a new address, and the owner hears of it.
SIGNUP_NOTICE = ("Someone tried to sign up with this address, which already has an account. "
                 "If it was you, sign in, or reset your password from the sign-in page.")


def _invite_of(a, req):
    """The invite code sent (invite mode), or "" when the mode needs none."""
    if a.settings.signup_mode != "invite":
        return ""
    return req.form.get("invite") or req.query.get("invite") or ""


def _bad_invite(a, conn, invite):
    return (a.settings.signup_mode == "invite"
            and not (invite and store.invite_valid(conn, keys.digest(invite))))


def _invalid_invite():
    return flows.page("auth/message.html", 400, title="Sign up", text="This invite is not valid.")


#: Where a finished sign-up goes: the onboarding's first page (AD1 §3.3).
AFTER_SIGNUP_PATH = "/setup"


def _form(status=200, invite="", email="", problem="", slide="premium", premium=False):
    """The sign-up form on the slide that owns what went wrong (§3.1). `premium` keeps the
    first slide's answer: without it the next Agree is refused for no Premium (found in
    AD1's production round). The passwords are never sent back, so a problem found after
    them lands on a slide no later than theirs."""
    return flows.page("auth/signup.html", status, invite=invite, email=email,
                      problem=problem, slide=slide, premium=premium,
                      privacy_version=settings.PRIVACY_VERSION)


def signup_page(a, req):
    if not gate.signup_open(a):
        return flows.not_found()
    invite = _invite_of(a, req)
    with a.conn() as conn:
        if _bad_invite(a, conn, invite):
            return _invalid_invite()
    return _form(invite=invite)


def signup(a, req):
    if not gate.signup_open(a):
        return flows.not_found()
    invite = _invite_of(a, req)
    email = accounts.clean_email(req.form.get("email"))
    password, again = req.form.get("password", ""), req.form.get("again", "")
    typed = req.form.get("email", "")
    # Premium and the agreement come before anything is looked at, let alone stored.
    if req.form.get("premium") != "yes":
        return _form(400, invite, typed, "Symr needs Spotify Premium.", "premium")
    if req.form.get("agree") != "1":
        return _form(400, invite, typed, "Agree to the privacy points to sign up.", "privacy", True)
    slide, problem = "email", None
    if email is None:
        problem = "Enter a valid email address."
    elif accounts.password_problem(password):
        slide, problem = "password", accounts.password_problem(password)
    elif password != again:
        slide, problem = "password", "The passwords don't match."
    if problem:
        return _form(400, invite, typed, problem, slide, True)
    # Hashed whether or not the address is taken: the same work either way.
    password_hash = accounts.hash_password(password)
    raw = keys.new_token()
    with a.conn() as conn:
        if _bad_invite(a, conn, invite):
            return _invalid_invite()
        taken = store.find_account(conn, accounts.email_key(email))
        if taken is not None:
            # Nothing is stored, so no code can complete it; the owner hears of it.
            status = accounts.send_capped(conn, a.mailer, taken["email"], "signup_notice",
                                          f"{settings.APP_NAME} sign-up", SIGNUP_NOTICE)
        else:
            signup_id = store.insert_pending_signup(
                conn, keys.digest(raw), email, accounts.email_key(email), password_hash,
                keys.digest(invite) if invite else None, accounts.CODE_SECONDS,
                agreed_version=settings.PRIVACY_VERSION)
            status = accounts.send_code(conn, a.mailer, "sign_up", email, signup_id=signup_id)
    if status != "sent":
        # The send is Agree's, but the passwords have to be typed again first: the
        # privacy slide alone would submit a form whose hidden password fields are empty,
        # which the browser refuses without a word.
        return _form(503, invite, email, flows.NOTICES[status], "password", True)
    out = flows.page("auth/signup_code.html", problem="")
    out.cookies.append((a.signup_cookie, raw, accounts.CODE_SECONDS))
    return out


def signup_confirm(a, req):
    if not gate.signup_open(a):
        return flows.not_found()
    raw = req.cookies.get(a.signup_cookie, "")
    with a.conn() as conn:
        pending = store.get_pending_signup(conn, keys.digest(raw)) if raw else None
        # One message for no sign-up, an expired one and a wrong code: a sign-up
        # with a taken address has nothing stored, and must read the same.
        if pending is None or not accounts.check_code(conn, "sign_up", req.form.get("code", ""),
                                                      signup_id=pending["id"]):
            return flows.page("auth/signup_code.html", 400, problem="Wrong or expired code.")
        args = (pending["email"], pending["email_key"], pending["password_hash"],
                accounts.new_passkey_handle())
        mode = a.settings.signup_mode
        agreed = (pending["agreed_at"], pending["agreed_version"]) if pending["agreed_version"] else None
        if mode == "invite":
            account_id = store.create_account_with_invite(conn, *args, pending["invite_hash"],
                                                          agreed=agreed)
        else:
            account_id = store.create_account(conn, *args, only_if_none=mode == "owner",
                                              agreed=agreed)
        store.delete_pending_signup(conn, pending["id"])
        if account_id is None:
            if mode == "owner":
                return flows.not_found()
            return flows.page("auth/message.html", 400, title="Sign up",
                              text="This sign-up can't be completed. Start again.")
        out = flows.go(AFTER_SIGNUP_PATH)
        flows.start_session(a, conn, req, out, account_id)
    out.cookies.append((a.signup_cookie, "", 0))
    return out


ROUTES = [
    (("GET",), "/signup", signup_page),
    (("POST",), "/signup", signup),
    (("POST",), "/signup/confirm", signup_confirm),
]
