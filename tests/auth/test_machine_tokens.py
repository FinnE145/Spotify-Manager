"""The machine-tokens example: its mechanics and switchyard's permission model.
A repo that rewrites the model rewrites the model's tests with it."""

import itertools
import re

import pytest

from auth import gate, keys, machine_tokens
from auth_helpers import EMAIL, PROD_ORIGIN, conn, sign_up
from conftest import client_for, make_app, prod_settings


@pytest.fixture
def owner(tokens_client, mailbox, clock):
    sign_up(tokens_client, mailbox)
    return tokens_client


def _make(client, name="ci", everything="read", chosen="none", own="none", expiry="never",
          things=()):
    page = client.post("/account/tokens", data={
        "name": name, "everything": everything, "chosen": chosen, "own": own,
        "expiry": expiry, "thing": [str(t) for t in things]})
    match = re.search(r"<code>(tok_[\w-]+)</code>", page.text)
    return match.group(1) if match else page


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_a_token_reaches_the_api_and_never_an_account_page(owner, mailbox):
    # source: login-O "Principals" -- a machine token reaches what its permissions allow, never an account page
    token = _make(owner)
    assert "A machine token was made: ci" in mailbox.last_body()
    assert owner.get("/api/things", headers=_bearer(token)).get_json()["kind"] == "machine"
    for path in ("/account", "/account/tokens", "/account/password"):
        assert owner.get(path, headers=_bearer(token)).status_code == 403, path


def test_the_raw_token_is_shown_once_and_stored_nowhere(tokens_app, owner):
    # source: login-O "Machine tokens" -- shown once; the database stores only its SHA-256
    token = _make(owner)
    assert token.startswith(machine_tokens.TOKEN_PREFIX) and len(token) == 4 + 43
    assert token not in owner.get("/account/tokens").text
    with conn(tokens_app) as c:
        dump = "\n".join(c.iterdump())
    assert token not in dump and keys.digest(token) in dump


def test_a_revoked_or_expired_token_is_refused_like_an_unknown_one(owner, clock):
    # source: login-O "Machine tokens" -- revoked and expired tokens are refused like an unknown one
    revoked, expiring = _make(owner, "a"), _make(owner, "b", expiry="30")
    with conn(owner.application) as c:
        revoked_id = machine_tokens.get_live_token(c, keys.digest(revoked))["id"]
    clock.advance(11 * 60)
    # Revoking needs no fresh check.
    assert owner.post(f"/account/tokens/{revoked_id}/revoke").headers["location"] == (
        "/account?msg=token_revoked")
    unknown = owner.get("/api/things", headers=_bearer("tok_unknown"))
    refused = owner.get("/api/things", headers=_bearer(revoked))
    assert (refused.status_code, refused.get_json()) == (unknown.status_code, unknown.get_json())
    assert owner.get("/api/things", headers=_bearer(expiring)).status_code == 200
    clock.advance(30 * 86400)
    assert owner.get("/api/things", headers=_bearer(expiring)).status_code == 401


def test_last_use_is_recorded(owner, clock):
    # source: login-O "Machine tokens" -- last used, updated at most once a minute
    token = _make(owner)
    owner.get("/api/things", headers=_bearer(token))
    with conn(owner.application) as c:
        used = c.execute("SELECT last_used_at FROM auth_tokens").fetchone()[0]
    assert used == "2026-12-08T12:00:00Z"


def test_the_token_page_needs_the_fresh_check(owner, clock):
    # source: login-O "The account pages" -- opening the token page (so making a token) needs the fresh check
    clock.advance(601)
    assert owner.get("/account/tokens").headers["location"] == "/account/fresh?next=/account/tokens"
    assert owner.post("/account/tokens", data={"name": "x"}).status_code == 303


def test_the_form_refuses_what_it_doesnt_offer(owner):
    # source: login-O "Machine tokens" -- a name, the permissions and an expiry from the form's choices
    assert _make(owner, name="").status_code == 400
    assert _make(owner, everything="admin").status_code == 400
    assert _make(owner, expiry="7").status_code == 400
    # Nothing to choose from until the repo fills `choices`.
    assert _make(owner, chosen="read", things=[1]).status_code == 400


def test_one_account_cant_revoke_anothers_token(tmp_path, mailbox, clock):
    # source: flow-auth multi-account -- a token belongs to one account and acts for it
    app = make_app(prod_settings(tmp_path, "open"), mailbox, [machine_tokens])
    one, two = client_for(app, PROD_ORIGIN), client_for(app, PROD_ORIGIN)
    sign_up(one, mailbox)
    sign_up(two, mailbox, "other@example.test")
    token = _make(one)
    with conn(app) as c:
        token_id = machine_tokens.get_live_token(c, keys.digest(token))["id"]
    assert two.post(f"/account/tokens/{token_id}/revoke").status_code == 404
    assert "ci" not in two.get("/account/tokens").text.split("<h2>")[0]
    assert one.get("/api/things", headers=_bearer(token)).get_json()["account"] == 1


def test_the_reset_command_keeps_tokens(tokens_app, owner, mailbox):
    # source: login-O "Recovery" -- the reset command keeps machine tokens
    from auth import reset
    token = _make(owner)
    cfg = tokens_app.extensions["auth"].settings
    assert reset.run(cfg, tokens_app.extensions["auth"].mailer, EMAIL, lambda line: None) == 0
    assert owner.get("/api/things", headers=_bearer(token)).status_code == 200


def _machine(everything="none", chosen="none", own="none", chosen_ids=(), token_id=7):
    return gate.Principal("machine", account_id=1, extra=machine_tokens.Token(
        token_id, "t", everything, chosen, own, tuple(chosen_ids)))


@pytest.mark.parametrize("area", ["everything", "chosen", "own"])
@pytest.mark.parametrize("level", ["none", "read", "write"])
def test_each_area_alone_allows_exactly_its_level(area, level):
    # source: login-O "Machine tokens" -- three areas, each none, read or write (write includes read)
    principal = _machine(**{area: level}, chosen_ids=(3,))
    thing, creator = (3, None) if area == "chosen" else ((None, 7) if area == "own" else (None, None))
    assert machine_tokens.allowed(principal, "read", thing, creator) == (level != "none")
    assert machine_tokens.allowed(principal, "write", thing, creator) == (level == "write")


def test_the_areas_reach_only_their_own_things():
    # source: login-O "Tests" -- a chosen-things token can't touch another thing; an own-only token can't read what it didn't create
    chosen = _machine(chosen="write", chosen_ids=(3,))
    assert not machine_tokens.allowed(chosen, "read", 4, None)
    own = _machine(own="write")
    assert not machine_tokens.allowed(own, "read", None, 8)
    assert not machine_tokens.allowed(own, "read", None, None)


def test_two_areas_give_the_union():
    # source: login-O "Machine tokens" -- a token may do something if any area allows it
    principal = _machine(chosen="read", own="write", chosen_ids=(3,))
    assert machine_tokens.allowed(principal, "read", 3, None)
    assert not machine_tokens.allowed(principal, "write", 3, None)
    assert machine_tokens.allowed(principal, "write", 3, 7)


def test_allowed_anywhere_reads_every_area():
    # source: login-O departures -- allowed_anywhere: without a place it needs write in any area
    for levels in itertools.product(("none", "read", "write"), repeat=3):
        principal = _machine(*levels)
        assert machine_tokens.allowed_anywhere(principal, "write") == ("write" in levels)
        assert machine_tokens.allowed_anywhere(principal, "read") == (levels != ("none",) * 3)


def test_accounts_and_dev_pass_and_an_unknown_kind_doesnt():
    # source: machine_tokens.allowed -- a signed-in account and the dev sign-in pass; anything else is refused
    assert machine_tokens.allowed(gate.Principal("user", account_id=1), "write", None, None)
    assert machine_tokens.allowed(gate.Principal("dev"), "write", None, None)
    assert not machine_tokens.allowed(gate.Principal("oauth"), "read", None, None)
