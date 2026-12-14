"""Mail, forgot password, reset links and the reset command."""

import logging
import os
import stat

from auth import accounts, mail, reset, store
from auth_helpers import (
    EMAIL, PASSWORD, PROD_ORIGIN, code_in, conn, link_token, outbox_mails, password_step,
    setup_totp, sign_up)
from auth_fixtures import client_for, make_app, prod_settings


def test_a_200_that_failed_is_a_failure_and_the_page_says_so(prod_client, mailbox, caplog):
    # source: CLAUDE.md Auth and public pages -- "A mail provider's 200 isn't a successful send"; "No refusal or failure is silent"
    mailbox.answer = {"data": {"succeeded": 0, "failed": 1, "error_code": "E_ApiResponseCodes"}}
    with caplog.at_level(logging.WARNING, logger="auth"):
        response = prod_client.post("/signup", data={"premium": "yes", "agree": "1", "email": EMAIL, "password": PASSWORD,
                                                     "again": PASSWORD})
    assert response.status_code == 503 and "Couldn&#39;t send the email." in response.text
    assert "status 200, error E_ApiResponseCodes" in caplog.text


def test_smtp2go_is_called_as_documented(prod_client, mailbox):
    # source: login-O "Mail" -- POST https://api.smtp2go.com/v3/email/send, the key in X-Smtp2go-Api-Key, plain text
    sign_up(prod_client, mailbox)
    sent = mailbox.sent[0]
    assert sent["url"] == mail.SMTP2GO_URL
    assert sent["headers"]["x-smtp2go-api-key"] == "api-key-for-tests"
    assert sent["json"]["sender"] == "Example <example@example.test>"
    assert set(sent["json"]) == {"sender", "to", "subject", "text_body"}


def test_a_log_line_never_holds_a_code_or_the_key(prod_client, mailbox, caplog):
    # source: CLAUDE.md Auth and public pages -- "One module sends mail, and it never logs a code, link, key or body"
    mailbox.status = 500
    with caplog.at_level(logging.DEBUG):
        prod_client.post("/signup", data={"premium": "yes", "agree": "1", "email": EMAIL, "password": PASSWORD, "again": PASSWORD})
    code = code_in(mailbox.sent[0]["json"]["text_body"])
    assert code not in caplog.text and "api-key-for-tests" not in caplog.text
    assert "status 500" in caplog.text


def test_dev_writes_mail_to_the_outbox_and_sends_none(dev_client, tmp_path):
    # source: CLAUDE.md Auth and public pages -- "Dev writes mail as files to an outbox ... and never sends real mail"
    dev_client.post("/signup", data={"premium": "yes", "agree": "1", "email": EMAIL, "password": PASSWORD, "again": PASSWORD})
    [(to, subject, body)] = outbox_mails(tmp_path / "outbox")
    assert (to, subject) == (EMAIL, "Symr code") and code_in(body)
    [path] = list((tmp_path / "outbox").iterdir())
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_each_security_event_mails(prod_client, mailbox, clock):
    # source: login-O "Mail" -- security emails: what happened and when, with the footer
    sign_up(prod_client, mailbox)
    setup_totp(prod_client)
    body = mailbox.last_body()
    assert body.startswith("An authenticator app was set up at 2026-12-08 07:00 EST.")
    assert body.endswith("If this wasn't you, reset your password from the sign-in page, then tell the site's owner.")
    assert mailbox.subjects()[-1] == "Symr security"


def test_a_failed_security_email_is_shown(prod_client, mailbox):
    # source: login-O "Mail" -- a failed security email is logged and shown on the page; the action still happened
    sign_up(prod_client, mailbox)
    mailbox.answer = {"data": {"succeeded": 0, "failed": 1}}
    done = prod_client.post("/account/recovery")
    assert "Couldn&#39;t send the security email." in done.text
    assert "10 left" in prod_client.get("/account").text


def _forgot(client, email=EMAIL):
    """The browser has the whole response: what was to run after it, runs (a
    WSGI server closes the response once it has sent it)."""
    response = client.post("/forgot", data={"email": email})
    response.close()
    return response


def test_forgot_answers_the_same_for_every_address(prod_app, prod_client, mailbox):
    # source: CLAUDE.md Auth and public pages -- "forgot password answers the same for every address"
    sign_up(prod_client, mailbox)
    stranger = client_for(prod_app, PROD_ORIGIN)
    before = len(mailbox.sent)
    pending = stranger.post("/forgot", data={"email": EMAIL})
    # Nothing goes until the response has: its time says nothing about the address.
    assert len(mailbox.sent) == before
    pending.close()
    assert len(mailbox.sent) == before + 1
    a, b = _forgot(stranger), _forgot(stranger, "nobody@example.test")
    assert (a.status_code, a.text) == (b.status_code, b.text)
    assert mailbox.subjects()[-1] == "Symr password reset"
    assert mailbox.to("nobody@example.test") == []


def test_forgot_answers_the_same_when_the_send_fails(prod_app, prod_client, mailbox):
    # source: login-O departures -- /forgot answers the same when the send fails (logged, not shown)
    sign_up(prod_client, mailbox)
    stranger = client_for(prod_app, PROD_ORIGIN)
    ok = _forgot(stranger)
    mailbox.status = 500
    failed = _forgot(stranger)
    assert (ok.status_code, ok.text) == (failed.status_code, failed.text)


def test_the_reset_link_sets_a_password_once(prod_app, prod_client, mailbox):
    # source: login-O "Recovery" -- the link works once; the second factor is still needed afterwards
    sign_up(prod_client, mailbox)
    stranger = client_for(prod_app, PROD_ORIGIN)
    _forgot(stranger)
    token = link_token(mailbox.last_body())
    assert stranger.get(f"/reset/{token}").status_code == 200
    new = "a brand new long password"
    short = stranger.post(f"/reset/{token}", data={"password": "short", "again": "short"})
    assert short.status_code == 400
    done = stranger.post(f"/reset/{token}", data={"password": new, "again": new})
    assert done.headers["location"] == "/login?msg=reset"
    assert "Your password was changed" in mailbox.last_body()
    assert stranger.post(f"/reset/{token}", data={"password": new, "again": new}).status_code == 400
    # The old sign-in ended, and the new password still needs the second factor.
    assert prod_client.get("/api/things").status_code == 401
    step = password_step(stranger, password=new)
    assert step.headers["location"].startswith("/login/second")
    assert stranger.get("/api/things").status_code == 401


def test_a_reset_link_expires(prod_app, prod_client, mailbox, clock):
    # source: login-O "Recovery" -- the link lasts 30 minutes
    sign_up(prod_client, mailbox)
    _forgot(prod_client)
    token = link_token(mailbox.last_body())
    clock.advance(1801)
    assert prod_client.get(f"/reset/{token}").status_code == 400


def test_a_new_password_voids_an_outstanding_link(prod_client, mailbox):
    # source: login-O "The account pages" -- changing the password voids any outstanding reset link
    sign_up(prod_client, mailbox)
    _forgot(prod_client)
    token = link_token(mailbox.last_body())
    new = "a different long password"
    prod_client.post("/account/password", data={"current": PASSWORD, "password": new, "again": new})
    assert prod_client.get(f"/reset/{token}").status_code == 400


def test_forgot_links_count_against_the_mail_cap(prod_client, mailbox):
    # source: login-O departures -- /forgot is capped: the endpoint needs no sign-in, so it must not fill the inbox
    sign_up(prod_client, mailbox)
    for _ in range(10):
        _forgot(prod_client)
    links = [m for m in mailbox.to(EMAIL) if m["subject"] == "Symr password reset"]
    assert len(links) == accounts.SENDS_PER_ADDRESS_HOUR - 1


def _reset_cfg(tmp_path):
    return prod_settings(tmp_path)


def test_the_reset_command_clears_one_account(tmp_path, mailbox, clock):
    # source: login-O "Recovery" -- the reset command removes password, TOTP, passkeys and recovery codes, turns emailed codes on, ends every sign-in; its link lasts 15 minutes
    cfg = prod_settings(tmp_path, "open")
    app = make_app(cfg, mailbox)
    one, two = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    sign_up(one, mailbox)
    sign_up(two, mailbox, "other@example.test")
    setup_totp(one)
    one.post("/account/emailed-codes/off")
    one.post("/account/recovery")
    lines = []
    assert reset.run(cfg, app.extensions["auth"].mailer, EMAIL.upper(), lines.append) == 0
    token = lines[-1].rsplit("/reset/", 1)[1]
    assert "The reset command was run" in mailbox.last_body()
    with conn(app) as c:
        row = c.execute("SELECT * FROM auth_accounts WHERE email_key = ?", (EMAIL,)).fetchone()
        assert row["password_hash"] is None and row["totp_secret_enc"] is None
        assert row["emailed_codes"] == 1
        assert store.count_recovery_codes(c, row["id"]) == 0
        other = c.execute("SELECT * FROM auth_accounts WHERE email_key = 'other@example.test'"
                          ).fetchone()
        assert other["password_hash"] is not None
    assert one.get("/api/things").status_code == 401
    assert two.get("/api/things").status_code == 200
    stranger = client_for(app, PROD_ORIGIN)
    clock.advance(14 * 60)
    assert stranger.get(f"/reset/{token}").status_code == 200
    clock.advance(61)
    assert stranger.get(f"/reset/{token}").status_code == 400


def test_the_reset_command_with_an_unknown_address_changes_nothing(tmp_path, mailbox):
    # source: login-O "Recovery" -- with no account it says so and changes nothing
    cfg = prod_settings(tmp_path)
    app = make_app(cfg, mailbox)
    sign_up(client_for(app, PROD_ORIGIN), mailbox)
    before = len(mailbox.sent)
    lines = []
    assert reset.run(cfg, app.extensions["auth"].mailer, "nobody@example.test", lines.append) == 1
    assert lines == ["No account has that address. Nothing was changed."]
    assert len(mailbox.sent) == before


def test_the_reset_command_is_never_imported_by_the_app():
    # source: CLAUDE.md Auth and public pages -- "Recovery's last step is a command I run on the box, never reachable through the web"
    import ast
    import pathlib
    checked = []
    for path in pathlib.Path(reset.__file__).parent.glob("*.py"):
        if path.name == "reset.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                names = [f"{node.module}.{a.name}" for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            assert "auth.reset" not in names, path.name
        checked.append(path.name)
    assert "flask_layer.py" in checked and "flows.py" in checked
