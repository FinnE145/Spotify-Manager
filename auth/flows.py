"""Every sign-in, recovery and account step (sign-up is signup.py's), as a function from a
request to an outcome, with no web framework in sight.

Invariants: runs no SQL (store.py), sends no mail itself (through accounts and
the mailer), never decides who someone is (gate.py did, before routing). The
framework layer turns a `Req` into a call and an `Out` into a response, and
does nothing else: the order of the steps (a pending sign-in used up before a
sign-in starts, a reset link spent only by an accepted password) is security,
so it lives here once rather than once per framework.

Every action on an account's things uses `req.principal.account_id`, never an
id from the request alone.
"""

from dataclasses import dataclass, field
from urllib.parse import quote

from auth import accounts, gate, keys, settings, store

#: What `?msg=` may name. A fixed table, so a link can only ever select one of
#: these sentences, never put text on the page.
MESSAGES = {
    "password": "Password changed.",
    "totp": "Authenticator app set up.",
    "totp_removed": "Authenticator app removed.",
    "emailed_on": "Emailed codes are on.",
    "emailed_off": "Emailed codes are off.",
    "passkey": "Passkey added.",
    "passkey_removed": "Passkey removed.",
    "invite_revoked": "Invite revoked.",
    "signed_out": "Signed out.",
    "reset": "Password set. Sign in.",
}
NOTICES = {
    "sent": "Code sent.",
    "failed": "Couldn't send the email.",
    "capped": "Too many emails sent. Try again later.",
}
MAIL_FAILED = "Couldn't send the security email."
#: Extra links on the account page, as (label, path); an extension adds its own.
ACCOUNT_LINKS = []


def can_invite(principal):
    """Who may make invites in invite mode. This repo's rule (accounts-AB2.md D11):
    the admin account only."""
    return principal is not None and principal.kind == "user" and principal.is_admin


@dataclass
class Req:
    method: str
    path: str
    #: First value of each field; `form_lists` has every value (checkbox groups).
    form: dict = field(default_factory=dict)
    form_lists: dict = field(default_factory=dict)
    #: The JSON object sent, or None (absent, too large, not an object).
    json: dict | None = None
    query: dict = field(default_factory=dict)
    cookies: dict = field(default_factory=dict)
    #: Lower-case names.
    headers: dict = field(default_factory=dict)
    principal: gate.Principal | None = None


@dataclass
class Out:
    status: int = 200
    #: A page: a template name under templates/ and what it is given.
    template: str | None = None
    ctx: dict = field(default_factory=dict)
    #: A 303 redirect.
    location: str | None = None
    #: JSON: an object to serialise, or text already serialised.
    json: object = None
    raw_json: str | None = None
    #: (name, value, max_age); max_age 0 clears it.
    cookies: list = field(default_factory=list)
    #: Run after the response has gone (forgot password's send).
    after: list = field(default_factory=list)


def page(template, status=200, **ctx):
    return Out(status=status, template=template, ctx=ctx)


def go(location):
    return Out(status=303, location=location)


def js(data, status=200):
    return Out(status=status, json=data)


def not_found():
    return js({"error": "not found"}, 404)


def _q(value):
    return quote(value, safe="/")


def _mail_flag(sent):
    return "" if sent else "&mail=0"


# -- the dev sign-in ---------------------------------------------------------------

def dev_login_page(a, req):
    if a.dev_secret is None:
        return not_found()
    signed_in = gate.resolve_principal(a, req.headers, req.cookies) is not None
    return page("auth/dev_login.html", signed_in=signed_in, problem="")


def dev_login(a, req):
    # The gate never lets an unknown caller here in production; a signed-in
    # one gets a 404, as for any path that doesn't exist.
    if a.dev_secret is None:
        return not_found()
    flags_strict = dict(samesite="Strict")
    if req.form.get("action") == "signout":
        out = page("auth/dev_login.html", signed_in=False, problem="")
        out.cookies.append((a.dev_cookie, "", 0, flags_strict))
        return out
    secret = req.form.get("secret", "")
    if not secret or not keys.same(secret, a.dev_secret):
        return page("auth/dev_login.html", 401, signed_in=False, problem="Wrong secret.")
    out = page("auth/dev_login.html", signed_in=True, problem="")
    out.cookies.append((a.dev_cookie, a.dev_cookie_value(), settings.SIGN_IN_LIFETIME, flags_strict))
    return out


# -- signing in ----------------------------------------------------------------------

def _signup_link(a):
    """Whether the sign-in page offers sign-up (never in invite mode: an invite is a link)."""
    return a.settings.signup_mode == "open" or (
        a.settings.signup_mode == "owner" and gate.signup_open(a))


def start_session(a, conn, req, out, account_id):
    """Sign in: a new cookie, the pending one dropped."""
    raw = accounts.start_sign_in(conn, account_id, req.headers.get("user-agent"))
    out.cookies.append((a.session_cookie, raw, settings.SIGN_IN_LIFETIME))
    out.cookies.append((a.pending_cookie, "", 0))


def _login(a, status=200, next_="", message="", problem=""):
    return page("auth/login.html", status, next=next_, message=message, problem=problem,
                passkey=a.secure, signup=_signup_link(a))


def login_page(a, req):
    principal = gate.resolve_principal(a, req.headers, req.cookies)
    next_ = req.query.get("next", "")
    if principal is not None and principal.kind == "user":
        return go(gate.safe_next(next_))
    return _login(a, next_=gate.safe_next(next_) if next_ else "",
                  message=MESSAGES.get(req.query.get("msg", ""), ""),
                  problem=MAIL_FAILED if req.query.get("mail") == "0" else "")


def login(a, req):
    next_ = gate.safe_next(req.form.get("next"))
    email, password = req.form.get("email", ""), req.form.get("password", "")
    throttle = accounts.password_throttle(email)
    with a.conn() as conn:
        wait = accounts.throttle_wait(conn, throttle)
        if wait:
            return _login(a, 429, next_, problem=accounts.throttle_message(wait))
        row = accounts.find_by_password(conn, email, password)
        if row is None:
            accounts.failed(conn, throttle)
            return _login(a, 401, next_, problem="Wrong email or password.")
        accounts.succeeded(conn, throttle)
        raw = keys.new_token()
        store.insert_pending_login(conn, row["id"], keys.digest(raw), gate.PENDING_LIFETIME)
        notice = ""
        if row["totp_secret_enc"] is None and row["emailed_codes"]:
            notice = accounts.send_code(conn, a.mailer, "sign_in", row["email"],
                                        account_id=row["id"])
    out = go(f"/login/second?next={_q(next_)}" + (f"&notice={notice}" if notice else ""))
    out.cookies.append((a.pending_cookie, raw, gate.PENDING_LIFETIME))
    return out


def _pending_account(a, req, conn):
    """The account row if this browser has a live pending sign-in, else None."""
    raw = req.cookies.get(a.pending_cookie, "")
    account_id = store.get_pending_login(conn, keys.digest(raw)) if raw else None
    return store.get_account(conn, account_id) if account_id is not None else None


def _second(row, next_, status=200, problem="", notice="", recovery=False):
    return page("auth/second.html", status, next=next_, totp=row["totp_secret_enc"] is not None,
                emailed=bool(row["emailed_codes"]), problem=problem,
                notice=NOTICES.get(notice, ""), recovery=recovery)


def second_page(a, req):
    with a.conn() as conn:
        row = _pending_account(a, req, conn)
    if row is None:
        return go("/login")
    return _second(row, gate.safe_next(req.query.get("next")), notice=req.query.get("notice", ""),
                   recovery=bool(req.query.get("recovery")))


def second(a, req):
    next_, kind = gate.safe_next(req.form.get("next")), req.form.get("kind", "")
    code = req.form.get("code", "")
    with a.conn() as conn:
        row = _pending_account(a, req, conn)
        if row is None:
            return go("/login")
        account_id = row["id"]
        throttle = accounts.code_throttle(account_id)

        def retry(problem, status):
            return _second(row, next_, status, problem, recovery=kind == "recovery")

        wait = accounts.throttle_wait(conn, throttle)
        if wait:
            return retry(accounts.throttle_message(wait), 429)
        if kind == "totp" and row["totp_secret_enc"] is not None:
            good = accounts.verify_totp(conn, a.key, account_id, code)
            if good is None:
                # Not a wrong try: no code could pass (accounts.UNREADABLE).
                return retry(accounts.UNREADABLE, 503)
        elif kind == "email" and row["emailed_codes"]:
            good = accounts.check_code(conn, "sign_in", code, account_id=account_id)
        elif kind == "recovery":
            good = accounts.use_recovery_code(conn, account_id, code)
        else:
            good = False
        if not good:
            accounts.failed(conn, throttle)
            return retry("Wrong code.", 401)
        accounts.succeeded(conn, throttle)
        if not store.consume_pending_login(conn, keys.digest(req.cookies.get(a.pending_cookie, ""))):
            return go("/login")
        sent = True
        if kind == "recovery":
            sent = accounts.notify(conn, a.mailer, account_id, "A recovery code was used to sign in")
        out = go(next_ if sent else "/account?mail=0")
        start_session(a, conn, req, out, account_id)
    return out


def login_email(a, req):
    next_ = gate.safe_next(req.form.get("next"))
    with a.conn() as conn:
        row = _pending_account(a, req, conn)
        if row is None:
            return go("/login")
        # With emailed codes off nothing is sent (they are not a second factor then).
        notice = (accounts.send_code(conn, a.mailer, "sign_in", row["email"], account_id=row["id"])
                  if row["emailed_codes"] else "")
    return go(f"/login/second?next={_q(next_)}&notice={notice}")


def login_passkey_options(a, req):
    with a.conn() as conn:
        return Out(raw_json=accounts.assertion_options(conn, a.rp_id, "login"))


def login_passkey_verify(a, req):
    data = req.json
    if data is None or not isinstance(data.get("credential"), dict):
        return js({"error": "invalid request"}, 422)
    with a.conn() as conn:
        account_id = accounts.verify_assertion(conn, a.rp_id, a.origin, data["credential"], "login")
        if account_id is None:
            return js({"error": "passkey refused"}, 401)
        out = js({"next": gate.safe_next(data.get("next"))})
        start_session(a, conn, req, out, account_id)
    return out


# -- forgot password and reset --------------------------------------------------------------

def _send_reset_link(a, account_id, address):
    with a.conn() as conn:
        token = keys.new_token()
        accounts.send_capped(
            conn, a.mailer, address, "reset", f"{settings.APP_NAME} password reset",
            f"Reset your password: {a.origin}/reset/{token}\n"
            f"This link lasts {accounts.RESET_SECONDS // 60} minutes.",
            before_send=lambda: store.insert_reset_link(
                conn, account_id, keys.digest(token), "forgot", accounts.RESET_SECONDS))


def forgot_page(a, req):
    return page("auth/forgot.html", sent=False, minutes=accounts.RESET_SECONDS // 60)


def forgot(a, req):
    """Answers the same for every address, and the same when the send fails
    (logged by mail.py): showing it would reveal the address has an account."""
    out = page("auth/forgot.html", sent=True, minutes=accounts.RESET_SECONDS // 60)
    with a.conn() as conn:
        row = store.find_account(conn, accounts.email_key(req.form.get("email", "")))
    if row is not None:
        # After the response, so the time it takes doesn't say whether the
        # address was an account's.
        out.after.append(lambda: _send_reset_link(a, row["id"], row["email"]))
    return out


def reset_page(a, req, token):
    with a.conn() as conn:
        valid = store.reset_link_valid(conn, keys.digest(token))
    return page("auth/reset.html", 200 if valid else 400, valid=valid, problem="")


def _finish_password_change(a, conn, account_id, keep_sign_in_id, password):
    """A new password, from any route: every other sign-in of the account ends
    and any outstanding link is void; the security email goes last."""
    store.set_account(conn, account_id, password_hash=accounts.hash_password(password))
    store.revoke_sign_ins(conn, account_id, except_id=keep_sign_in_id)
    store.void_reset_links(conn, account_id)
    return accounts.notify(conn, a.mailer, account_id, "Your password was changed")


def _password_problem(password, again):
    return accounts.password_problem(password) or (
        None if password == again else "The passwords don't match.")


def reset(a, req, token):
    password, again = req.form.get("password", ""), req.form.get("again", "")
    with a.conn() as conn:
        if not store.reset_link_valid(conn, keys.digest(token)):
            return page("auth/reset.html", 400, valid=False, problem="")
        problem = _password_problem(password, again)
        if problem:
            return page("auth/reset.html", 400, valid=True, problem=problem)
        # Spent only by a password that was accepted, so a typo doesn't burn
        # it; and spent atomically, so it can't be used twice.
        account_id = store.use_reset_link(conn, keys.digest(token))
        if account_id is None:
            return page("auth/reset.html", 400, valid=False, problem="")
        sent = _finish_password_change(a, conn, account_id, None, password)
    return go("/login?msg=reset" + _mail_flag(sent))


# -- the fresh check ------------------------------------------------------------------------

def need_fresh(req, back):
    """None when a second factor was entered in the last FRESH_SECONDS on this
    sign-in; else the redirect that asks for one and then returns to `back`."""
    if req.principal.fresh:
        return None
    return go(f"{gate.ACCOUNT_PATH}/fresh?next={_q(back)}")


def need_fresh_json(req):
    if req.principal.fresh:
        return None
    return js({"error": "Confirm it is you first."}, 403)


def _fresh_state(a, conn, account_id):
    row = store.get_account(conn, account_id)
    passkey = a.secure and bool(store.list_passkeys(conn, account_id))
    return row, row["totp_secret_enc"] is not None, bool(row["emailed_codes"]), passkey


def _fresh(a, conn, account_id, next_, status=200, problem="", notice=""):
    row, totp, emailed, passkey = _fresh_state(a, conn, account_id)
    return page("auth/fresh.html", status, next=next_, totp=totp, emailed=emailed,
                passkey=passkey, problem=problem, notice=NOTICES.get(notice, ""))


def fresh_page(a, req):
    with a.conn() as conn:
        return _fresh(a, conn, req.principal.account_id, gate.safe_next(req.query.get("next")),
                      notice=req.query.get("notice", ""))


def fresh(a, req):
    """A recovery code is not offered here: it would burn one."""
    next_, kind = gate.safe_next(req.form.get("next")), req.form.get("kind", "")
    account_id = req.principal.account_id
    throttle = accounts.code_throttle(account_id)
    with a.conn() as conn:
        row, totp, emailed, _ = _fresh_state(a, conn, account_id)
        wait = accounts.throttle_wait(conn, throttle)
        if wait:
            return _fresh(a, conn, account_id, next_, 429, accounts.throttle_message(wait))
        if kind == "totp" and totp:
            good = accounts.verify_totp(conn, a.key, account_id, req.form.get("code", ""))
            if good is None:
                return _fresh(a, conn, account_id, next_, 503, accounts.UNREADABLE)
        elif kind == "email" and emailed:
            good = accounts.check_code(conn, "fresh", req.form.get("code", ""),
                                       account_id=account_id)
        else:
            good = False
        if not good:
            accounts.failed(conn, throttle)
            return _fresh(a, conn, account_id, next_, 401, "Wrong code.")
        accounts.succeeded(conn, throttle)
        store.mark_fresh(conn, req.principal.sign_in_id)
    return go(next_)


def fresh_email(a, req):
    next_ = gate.safe_next(req.form.get("next"))
    with a.conn() as conn:
        row = store.get_account(conn, req.principal.account_id)
        notice = (accounts.send_code(conn, a.mailer, "fresh", row["email"], account_id=row["id"])
                  if row["emailed_codes"] else "")
    return go(f"{gate.ACCOUNT_PATH}/fresh?next={_q(next_)}&notice={notice}")


def fresh_passkey_options(a, req):
    with a.conn() as conn:
        return Out(raw_json=accounts.assertion_options(conn, a.rp_id, "fresh",
                                                       req.principal.sign_in_id))


def fresh_passkey_verify(a, req):
    data = req.json
    if data is None or not isinstance(data.get("credential"), dict):
        return js({"error": "invalid request"}, 422)
    with a.conn() as conn:
        account_id = accounts.verify_assertion(conn, a.rp_id, a.origin, data["credential"],
                                               "fresh", req.principal.sign_in_id)
        # Another account's passkey proves nothing about this one.
        if account_id is None or account_id != req.principal.account_id:
            return js({"error": "passkey refused"}, 401)
        store.mark_fresh(conn, req.principal.sign_in_id)
    return js({"next": gate.safe_next(data.get("next"))})


# -- the account pages -------------------------------------------------------------------------

def _done(msg, sent):
    return go(f"{gate.ACCOUNT_PATH}?msg={msg}" + _mail_flag(sent))


def account_home(a, req):
    principal = req.principal
    with a.conn() as conn:
        row = store.get_account(conn, principal.account_id)
        passkeys = [dict(p) for p in store.list_passkeys(conn, principal.account_id)]
        sign_ins = [dict(s, label=accounts.device_label(s["user_agent"]),
                         this=s["id"] == principal.sign_in_id)
                    for s in store.list_sign_ins(conn, principal.account_id, settings.SIGN_IN_LIFETIME)]
        invites = ([dict(i) for i in store.list_invites(conn, principal.account_id)]
                   if a.settings.signup_mode == "invite" and can_invite(principal) else None)
        return page(
            "auth/account.html", email=row["email"], totp=row["totp_secret_enc"] is not None,
            emailed=bool(row["emailed_codes"]), passkeys=passkeys, passkey_enabled=a.secure,
            recovery_left=store.count_recovery_codes(conn, principal.account_id),
            sign_ins=sign_ins, invites=invites, links=list(ACCOUNT_LINKS),
            message=MESSAGES.get(req.query.get("msg", ""), ""),
            problem=MAIL_FAILED if req.query.get("mail") == "0" else "")


def password_page(a, req):
    return need_fresh(req, "/account/password") or page("auth/password.html", problem="")


def change_password(a, req):
    if (refused := need_fresh(req, "/account/password")):
        return refused
    current, password, again = (req.form.get(k, "") for k in ("current", "password", "again"))
    account_id = req.principal.account_id
    with a.conn() as conn:
        row = store.get_account(conn, account_id)
        throttle = accounts.password_throttle(row["email"])
        wait = accounts.throttle_wait(conn, throttle)
        if wait:
            return page("auth/password.html", 429, problem=accounts.throttle_message(wait))
        if not accounts.check_password(row["password_hash"], current):
            accounts.failed(conn, throttle)
            return page("auth/password.html", 400, problem="Wrong password.")
        accounts.succeeded(conn, throttle)
        problem = _password_problem(password, again)
        if problem:
            return page("auth/password.html", 400, problem=problem)
        sent = _finish_password_change(a, conn, account_id, req.principal.sign_in_id, password)
    return _done("password", sent)


def _totp(secret, email, status=200, problem=""):
    return page("auth/totp.html", status, secret=secret,
                svg=accounts.qr_svg(accounts.totp_uri(secret, email)), problem=problem)


def totp_page(a, req):
    if (refused := need_fresh(req, "/account/totp")):
        return refused
    account_id = req.principal.account_id
    with a.conn() as conn:
        row = store.get_account(conn, account_id)
        if row["totp_secret_enc"] is not None:
            return go(gate.ACCOUNT_PATH)
        secret = accounts.begin_totp_setup(conn, a.key, account_id)
    return _totp(secret, row["email"])


def totp_confirm(a, req):
    if (refused := need_fresh(req, "/account/totp")):
        return refused
    account_id = req.principal.account_id
    throttle = accounts.code_throttle(account_id)
    with a.conn() as conn:
        secret = accounts.pending_totp_secret(conn, a.key, account_id)
        if secret is None:
            return go("/account/totp")
        email = store.get_account(conn, account_id)["email"]
        wait = accounts.throttle_wait(conn, throttle)
        if wait:
            return _totp(secret, email, 429, accounts.throttle_message(wait))
        if not accounts.confirm_totp_setup(conn, a.key, account_id, req.form.get("code", "")):
            accounts.failed(conn, throttle)
            return _totp(secret, email, 400, "Wrong code.")
        accounts.succeeded(conn, throttle)
        sent = accounts.notify(conn, a.mailer, account_id, "An authenticator app was set up")
    return _done("totp", sent)


def totp_remove(a, req):
    if (refused := need_fresh(req, gate.ACCOUNT_PATH)):
        return refused
    with a.conn() as conn:
        accounts.remove_totp(conn, req.principal.account_id)
        sent = accounts.notify(conn, a.mailer, req.principal.account_id,
                               "The authenticator app was removed and emailed codes turned on")
    return _done("totp_removed", sent)


def emailed_codes(a, req, state):
    if state not in ("on", "off"):
        return not_found()
    if (refused := need_fresh(req, gate.ACCOUNT_PATH)):
        return refused
    account_id = req.principal.account_id
    with a.conn() as conn:
        if state == "off" and store.get_account(conn, account_id)["totp_secret_enc"] is None:
            # Without TOTP they are the only second factor besides a recovery code.
            return page("auth/message.html", 400, title="Emailed codes",
                        text="Set up an authenticator app first.")
        store.set_account(conn, account_id, emailed_codes=int(state == "on"))
        sent = accounts.notify(conn, a.mailer, account_id, f"Emailed codes were turned {state}")
    return _done(f"emailed_{state}", sent)


def passkey_add_page(a, req):
    if not a.secure:
        return not_found()
    return need_fresh(req, "/account/passkeys/add") or page("auth/passkey_add.html")


def passkey_options(a, req):
    if (refused := need_fresh_json(req)):
        return refused
    with a.conn() as conn:
        return Out(raw_json=accounts.registration_options(
            conn, a.rp_id, req.principal.account_id, req.principal.sign_in_id))


def passkey_verify(a, req):
    if (refused := need_fresh_json(req)):
        return refused
    data = req.json
    if data is None or not isinstance(data.get("credential"), dict):
        return js({"error": "invalid request"}, 422)
    name = str(data.get("name") or "").strip()[:60] or "Passkey"
    account_id = req.principal.account_id
    with a.conn() as conn:
        if not accounts.finish_registration(conn, a.rp_id, a.origin, account_id,
                                            req.principal.sign_in_id, data["credential"], name):
            return js({"error": "passkey refused"}, 400)
        sent = accounts.notify(conn, a.mailer, account_id, "A passkey was added")
    return js({"next": f"{gate.ACCOUNT_PATH}?msg=passkey" + _mail_flag(sent)})


def passkey_remove(a, req, passkey_id):
    if (refused := need_fresh(req, gate.ACCOUNT_PATH)):
        return refused
    with a.conn() as conn:
        if not store.delete_passkey(conn, req.principal.account_id, passkey_id):
            return not_found()
        sent = accounts.notify(conn, a.mailer, req.principal.account_id, "A passkey was removed")
    return _done("passkey_removed", sent)


def recovery(a, req):
    if (refused := need_fresh(req, gate.ACCOUNT_PATH)):
        return refused
    with a.conn() as conn:
        codes = accounts.make_recovery_codes(conn, req.principal.account_id)
        sent = accounts.notify(conn, a.mailer, req.principal.account_id,
                               "New recovery codes were made")
    return page("auth/recovery.html", codes=codes, problem="" if sent else MAIL_FAILED)


def _signed_out(a):
    out = go("/login?msg=signed_out")
    out.cookies.append((a.session_cookie, "", 0))
    return out


def sign_out_everywhere(a, req):
    with a.conn() as conn:
        store.revoke_sign_ins(conn, req.principal.account_id)
    return _signed_out(a)


def sign_out_one(a, req, sign_in_id):
    # No fresh check: making things safer is never made harder.
    with a.conn() as conn:
        if not store.revoke_sign_in(conn, req.principal.account_id, sign_in_id):
            return not_found()
    if sign_in_id != req.principal.sign_in_id:
        return go(gate.ACCOUNT_PATH)
    return _signed_out(a)


# -- invites (invite mode) -------------------------------------------------------------------

def _invites_allowed(a, req):
    return a.settings.signup_mode == "invite" and can_invite(req.principal)


def make_invite(a, req):
    if not _invites_allowed(a, req):
        return not_found()
    if (refused := need_fresh(req, gate.ACCOUNT_PATH)):
        return refused
    with a.conn() as conn:
        raw = accounts.make_invite(conn, req.principal.account_id)
    return page("auth/invite.html", link=f"{a.origin}/signup?invite={raw}",
                days=accounts.INVITE_SECONDS // 86400)


def revoke_invite(a, req, invite_id):
    if not _invites_allowed(a, req):
        return not_found()
    with a.conn() as conn:
        if not store.revoke_invite(conn, req.principal.account_id, invite_id):
            return not_found()
    return go(f"{gate.ACCOUNT_PATH}?msg=invite_revoked")


# -- the routes ----------------------------------------------------------------------------------
# (methods, rule, flow). Rules use Flask's converter syntax; another layer
# translates `<int:x>` to its own. Sign-up's are in signup.py; an extension
# (machine tokens) has its own.

ROUTES = [
    (("GET",), "/dev-login", dev_login_page),
    (("POST",), "/dev-login", dev_login),
    (("GET",), "/login", login_page),
    (("POST",), "/login", login),
    (("GET",), "/login/second", second_page),
    (("POST",), "/login/second", second),
    (("POST",), "/login/email", login_email),
    (("POST",), "/login/passkey/options", login_passkey_options),
    (("POST",), "/login/passkey/verify", login_passkey_verify),
    (("GET",), "/forgot", forgot_page),
    (("POST",), "/forgot", forgot),
    (("GET",), "/reset/<token>", reset_page),
    (("POST",), "/reset/<token>", reset),
    (("GET",), "/account", account_home),
    (("GET",), "/account/password", password_page),
    (("POST",), "/account/password", change_password),
    (("GET",), "/account/totp", totp_page),
    (("POST",), "/account/totp", totp_confirm),
    (("POST",), "/account/totp/remove", totp_remove),
    (("POST",), "/account/emailed-codes/<state>", emailed_codes),
    (("GET",), "/account/passkeys/add", passkey_add_page),
    (("POST",), "/account/passkeys/options", passkey_options),
    (("POST",), "/account/passkeys/verify", passkey_verify),
    (("POST",), "/account/passkeys/<int:passkey_id>/remove", passkey_remove),
    (("POST",), "/account/recovery", recovery),
    (("POST",), "/account/sign-ins/revoke-all", sign_out_everywhere),
    (("POST",), "/account/sign-ins/<int:sign_in_id>/revoke", sign_out_one),
    (("GET",), "/account/fresh", fresh_page),
    (("POST",), "/account/fresh", fresh),
    (("POST",), "/account/fresh/email", fresh_email),
    (("POST",), "/account/fresh/passkey/options", fresh_passkey_options),
    (("POST",), "/account/fresh/passkey/verify", fresh_passkey_verify),
    (("POST",), "/account/invites", make_invite),
    (("POST",), "/account/invites/<int:invite_id>/revoke", revoke_invite),
]
