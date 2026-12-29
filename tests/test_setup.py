"""Onboarding's setup flow (docs/specs/onboarding-AD1.md): the done rule, the redirect, the
state machine, the quiz, the pull rule, the wait bar, page 20, the history and second-factor
cards, the error log and the report form."""

import html
import json
import os
import re
from contextlib import closing

import pytest

import app as app_module
import builders
import db
import generations
import jobs
import problems
import roundtrip
import routes_catalog
import setup
import setup_reopen
import snapshot
import spotify_client
import suggestions
from auth import store as auth_store
from conftest import FROZEN_NOW, TEST_ACCOUNT_ID
from test_routes import corpus, stub_jobs  # noqa: F401  (fixtures)

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _stamp(days_before=0, hours_before=0):
    from datetime import timedelta
    return (FROZEN_NOW - timedelta(days=days_before, hours=hours_before)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def mid(client, conn):
    """The test account part-way through setup, at page 6."""
    conn.execute("DELETE FROM meta WHERE key = 'setup_done'")
    db.set_meta(conn, "setup_step", "how_long")
    conn.commit()
    return client


def _at(conn, step):
    setup.set_step(conn, step)
    conn.commit()


def _step(conn):
    conn.rollback()
    return setup.current_step(conn)


def _post(client, step, **form):
    return client.post(f"/setup/{step}", data=form)


def _connected(conn):
    spotify_client.put_app_for_migration(
        conn, "cid", "secret", {"access_token": "t", "refresh_token": "r", "expires_at": 9999999999})
    conn.commit()


def _flashes(client, path="/setup"):
    found = re.findall(r'alert-dismissible[^>]*role="(?:alert|status)">\s*<svg.*?</svg><span class="notice-text">(.*?)</span>\s*<button',
                       client.get(path).get_data(as_text=True), re.S)
    return [html.unescape(text).strip() for text in found]


# -- The done rule (§4.1) -------------------------------------------------------------------------


def test_a_new_account_with_no_step_and_no_pull_is_not_done(conn):
    # source: onboarding-AD1 §4.1 -- a brand-new account is not done (the case that would pass if the rule only looked at setup_done)
    assert setup.is_done(conn) is False


def test_an_account_with_no_setup_done_and_a_completed_pull_is_done(conn):
    # source: onboarding-AD1 §4.1 -- "no setup_done and at least one completed library pull counts as done"
    db.set_meta(conn, "last_refresh_at", _stamp())
    assert setup.is_done(conn) is True


def test_an_account_with_a_step_and_no_completed_pull_is_not_done(conn):
    # source: onboarding-AD1 §4.1 -- "one with no completed pull and a setup_step is not"
    db.set_meta(conn, "setup_step", "likes")
    assert setup.is_done(conn) is False


def test_a_completed_pull_does_not_finish_an_account_that_has_a_step(conn):
    # source: onboarding-AD1 §4.1 -- the account at page 20 has its pull and must not be let in by it
    # (departure: the spec's rule read literally would release it at page 19)
    db.set_meta(conn, "setup_step", "generations")
    db.set_meta(conn, "last_full_pull_at", _stamp())
    assert setup.is_done(conn) is False


def test_setup_done_is_done_whatever_else(conn):
    # source: onboarding-AD1 §4.1 -- setup_done marks the end
    db.set_meta(conn, "setup_step", "done")
    db.set_meta(conn, "setup_done", "1")
    assert setup.is_done(conn) is True


# -- The redirect (§4.2) ----------------------------------------------------------------------------


def test_an_unfinished_account_is_sent_to_setup_from_a_page(mid):
    # source: onboarding-AD1 §4.2 -- "redirected to /setup on every page GET"
    for path in ("/", "/playlists", "/settings", "/admin", "/search?q=x"):
        resp = mid.get(path)
        assert resp.status_code == 302 and resp.headers["Location"] == "/setup", path


def test_the_redirect_leaves_the_account_pages_static_health_and_api_alone(mid):
    # source: onboarding-AD1 §4.2 -- the exceptions: /account, the auth pages, /static/, /health, /spotify/login, /callback, /api/*
    assert mid.get("/account").status_code == 200
    assert mid.get("/static/css/style.css").status_code == 200
    assert mid.get("/health").get_data(as_text=True) == "ok"
    assert mid.get("/api/snapshot/status").status_code != 302
    login = mid.get("/spotify/login")
    assert login.headers["Location"].endswith("/settings")  # no app yet: its own answer, not the hook's
    assert mid.get("/api/v1/").status_code != 302


def test_a_finished_account_is_never_redirected(client):
    # source: onboarding-AD1 §4.2 -- the hook is for an account whose setup is not done
    assert client.get("/playlists").status_code == 200
    assert client.get("/setup").headers["Location"] == "/"


def test_the_redirect_only_applies_to_gets(mid, conn):
    # source: onboarding-AD1 §4.2 -- "on every page GET"
    resp = mid.post("/settings/advanced", data={"advanced": "1"})
    assert resp.status_code == 302 and resp.headers["Location"] == "/settings"


# -- The sweep, mid-setup (§4.2, §18) ----------------------------------------------------------------


@pytest.mark.parametrize("step", ["how_long", "upload", "app_credentials", "connect", "wait", "generations", "to_listen"])
def test_every_route_returns_non_5xx_for_an_account_mid_setup(mid, corpus, conn, stub_jobs, fake_spotify, step):  # noqa: F811
    # source: onboarding-AD1 §4.2 -- "every page and endpoint must still answer an account in any state of setup without a 5xx"
    conn.execute("DELETE FROM meta WHERE key = 'setup_done'")
    _at(conn, step)
    for case in routes_catalog.cases_for(conn):
        resp = routes_catalog.issue(mid, case)
        assert resp.status_code < 500, f"{case.slug} at {step} -> {resp.status_code}"


@pytest.mark.parametrize("step", setup.STEPS)
def test_every_page_renders_at_its_step_with_back_where_the_spec_gives_it(mid, conn, step):
    # source: onboarding-AD1 §2 and §4.3 -- each page renders; no Back on the first page, the one after the connection (page 9 since AD1's verify), the wait and the end
    if step in setup.LIST_STEPS:
        _playlists(conn)  # the pull has listed them
    _at(conn, step)
    page = mid.get("/setup")
    text = page.get_data(as_text=True)
    assert page.status_code == 200
    assert text.count("<h1") == 1
    assert ('name="action" value="back"' in text) == (step not in {"how_long", "likes", "wait", "done"})
    assert "Report a problem" in text


_HEADINGS = {
    "how_long": "Setup takes about 15 minutes",
    "time_zone": "Is this timezone right?",
    "have_export": "Do you have your streaming history export?",
    "upload": "Upload your export",
    "request_new": "Request a new export now",
    "request_export": "Request your streaming history",
    "likes": "What do you do with songs you like right now?",
    "tired": "What do you do when you get tired of them?",
    "no_generations": "Symr will score without generations",
    "restore": "Restore your deleted playlists",
    "app_1": "Create a Spotify app",
    "app_2": "Fill in the form",
    "app_3": "Find the client ID and secret",
    "app_credentials": "Enter the client ID and secret",
    "connect": "Connect to Spotify",
    "others": "Do other people's playlists count as yours?",
    "advanced": "Show the advanced pages?",
    "scrobbler": "Keep the scrobbler on?",
    "loader": "Make the round-trip playlist",
    "wait": "Reading your library",
    "generations": "What are your playlists named?",
    "catch_all": "Do you have a playlist you add to and never take anything out of?",
    "to_listen": "Do you have a playlist of songs you have been meaning to listen to?",
    "done": "You are set up",
}


@pytest.mark.parametrize("step", setup.STEPS)
def test_each_page_says_what_it_asks(mid, conn, step):
    # source: onboarding-AD1 §2 -- the table of pages, one decision each
    if step in setup.LIST_STEPS:
        _playlists(conn)
    _at(conn, step)
    assert _HEADINGS[step] in mid.get("/setup").get_data(as_text=True)


def test_no_setup_template_contains_an_em_dash():
    # source: onboarding-AD1 §18 Copy -- CLAUDE.md's Frontend rule, no em dashes
    folder = os.path.join(ROOT, "templates", "setup")
    names = os.listdir(folder)
    assert len(names) >= 25
    for name in names:
        assert "—" not in open(os.path.join(folder, name)).read(), name
    assert "—" not in open(os.path.join(ROOT, "auth", "templates", "auth", "signup.html")).read()


# -- The state machine (§4.1, §4.3) ---------------------------------------------------------------------


def test_a_page_not_reached_shows_the_current_one_and_a_post_to_it_changes_nothing(mid, conn):
    # source: onboarding-AD1 §4.1 -- "A request for a page the account has not reached, or a POST to any page but the current one, lands on the current page and changes nothing"
    got = mid.get("/setup/wait")
    assert got.status_code == 302 and got.headers["Location"] == "/setup"
    sent = _post(mid, "likes", choice="liked_songs")
    assert sent.status_code == 302 and sent.headers["Location"] == "/setup"
    assert _step(conn) == "how_long"
    assert setup.answer(conn, "likes") is None


def test_continue_moves_on_and_back_returns(mid, conn):
    # source: onboarding-AD1 §1 -- "Each page has Back and Continue"
    assert _post(mid, "how_long").status_code == 302
    assert _step(conn) == "time_zone"
    _post(mid, "time_zone", action="back")
    assert _step(conn) == "how_long"


@pytest.mark.parametrize("step", ["how_long", "likes", "wait", "done"])
def test_back_is_refused_where_the_spec_gives_none(mid, conn, step):
    # source: onboarding-AD1 §4.3 -- none on the first page, the page after the connection (page 9 since AD1's verify), the wait and the end
    _at(conn, step)
    resp = _post(mid, step, action="back")
    assert _step(conn) == step
    assert "There is no page before this one." in _flashes(mid)
    assert resp.status_code == 302


def test_progress_is_kept_and_a_returning_person_lands_where_they_left(mid, conn):
    # source: onboarding-AD1 §1 -- "a person who leaves comes back to the page they left"
    _post(mid, "how_long")
    _post(mid, "time_zone", zone="America/Toronto")
    _post(mid, "have_export", choice="no")
    assert _step(conn) == "request_export"
    assert "Request your streaming history" in mid.get("/setup").get_data(as_text=True)


# -- Pages 7 and 8 -----------------------------------------------------------------------------------------


def test_page_7_routes_yes_to_the_upload_and_no_to_the_instructions(mid, conn):
    # source: onboarding-AD1 §2 -- "Yes -> 8a. No -> 8b"; the answer stored as given (§6.3)
    _at(conn, "have_export")
    _post(mid, "have_export", choice="yes")
    assert _step(conn) == "upload" and setup.answer(conn, "have_export") == "yes"
    _at(conn, "have_export")
    _post(mid, "have_export", choice="no")
    assert _step(conn) == "request_export" and setup.answer(conn, "have_export") == "no"


def test_page_7_refuses_an_answer_that_is_neither(mid, conn):
    # source: onboarding-AD1 §5.1 -- a closed yes or no
    _at(conn, "have_export")
    _post(mid, "have_export", choice="maybe")
    assert _step(conn) == "have_export" and setup.answer(conn, "have_export") is None
    assert "Choose an answer." in _flashes(mid)


def test_remind_me_how_shows_the_instructions_and_comes_back(mid, conn):
    # source: onboarding-AD1 §5.4 -- "Remind me how shows page 8b's instructions, then comes back"
    setup.record_answer(conn, "have_export", "yes")
    _at(conn, "request_new")
    _post(mid, "request_new", action="how")
    assert _step(conn) == "request_export"
    _post(mid, "request_export")
    assert _step(conn) == "request_new"
    _post(mid, "request_new")
    assert _step(conn) == "app_1"  # the quiz comes after the connection since AD1's verify


def test_the_instructions_page_is_not_in_the_upload_path_but_back_from_it_returns(mid, conn):
    # source: onboarding-AD1 §5.3 -- 8b's Back: the upload path returns to 8c, the no path to page 7
    setup.record_answer(conn, "have_export", "yes")
    _at(conn, "request_export")
    _post(mid, "request_export", action="back")
    assert _step(conn) == "request_new"
    setup.record_answer(conn, "have_export", "no")
    _at(conn, "request_export")
    _post(mid, "request_export", action="back")
    assert _step(conn) == "have_export"


def test_the_upload_starts_an_import_only_on_its_own_page(mid, conn, monkeypatch, tmp_path):
    # source: onboarding-AD1 §5.2 -- the zip goes through history_import; only page 8a takes it
    import io
    started = []

    def record(name, target, *args, after=None):
        started.append(name)
        return True

    monkeypatch.setattr(jobs, "try_start", record)
    stub_jobs = started
    body = {"file": (io.BytesIO(b"PK"), "export.zip")}
    _post_wrong = mid.post("/setup/import", data=body, content_type="multipart/form-data")
    assert _post_wrong.headers["Location"] == "/setup" and stub_jobs == []
    _at(conn, "upload")
    mid.post("/setup/import", data={"file": (io.BytesIO(b"PK"), "notes.txt")}, content_type="multipart/form-data")
    assert stub_jobs == []
    assert "Choose the export's .zip file itself." in _flashes(mid)
    mid.post("/setup/import", data={"file": (io.BytesIO(b"PK"), "export.zip")}, content_type="multipart/form-data")
    assert stub_jobs == ["history_import"]


# -- The quiz (§6) ---------------------------------------------------------------------------------------------


def _likes(mid, conn, *choices):
    _at(conn, "likes")
    return _post(mid, "likes", choice=list(choices))


def test_just_play_alone_skips_page_10_and_turns_generations_off(mid, conn):
    # source: onboarding-AD1 §6.2 -- "Page 10 is skipped when page 9's only answer is just queue or play them; generations are then off"
    setup.record_answer(conn, "tired", ["delete"])
    conn.commit()
    _likes(mid, conn, "just_play")
    conn.rollback()
    assert _step(conn) == "no_generations"
    assert generations.enabled(conn) is False
    assert setup.answer(conn, "likes") == ["just_play"]
    assert setup.answer(conn, "tired") is None


def test_just_play_with_another_answer_still_asks_page_10(mid, conn):
    # source: onboarding-AD1 §6.2 -- skipped only when it is page 9's *only* answer
    _likes(mid, conn, "just_play", "liked_songs")
    assert _step(conn) == "tired"
    assert setup.answer(conn, "likes") == ["liked_songs", "just_play"]


@pytest.mark.parametrize("answers,on,lands", [
    (["stay"], False, "no_generations"),
    (["take_out"], False, "no_generations"),
    (["stay", "take_out"], False, "no_generations"),
    (["new_playlist"], True, "others"),
    (["delete"], True, "restore"),
    (["take_out", "delete"], True, "restore"),
    (["new_playlist", "delete"], True, "restore"),
    (["stay", "new_playlist"], True, "others"),
])
def test_page_10_sets_generations_and_page_11(mid, conn, answers, on, lands):
    # source: onboarding-AD1 §6.2 and §2 page 11 -- generations on for a new playlist or a deleted one, either alone; the restore page whenever delete is among the answers, the no-generations page exactly when they end up off
    setup.record_answer(conn, "likes", ["liked_songs"])
    conn.commit()
    _at(conn, "tired")
    _post(mid, "tired", choice=answers)
    conn.rollback()
    assert generations.enabled(conn) is on
    assert _step(conn) == lands
    assert setup.answer(conn, "tired") == [a for a in ("stay", "new_playlist", "take_out", "delete") if a in answers]


def test_the_quiz_sets_suggestions_on_and_leaves_the_pattern_at_its_default(mid, conn):
    # source: onboarding-AD1 §6.2 -- "with suggestions on and the pattern left at its default until page 20"
    generations.set_settings(conn, suggest=False)
    conn.commit()
    setup.record_answer(conn, "likes", ["liked_songs"])
    conn.commit()
    _at(conn, "tired")
    _post(mid, "tired", choice=["new_playlist"])
    conn.rollback()
    assert generations.suggesting(conn) is True
    assert generations.current_pattern(conn) == "v#.#.#"


def test_a_quiz_page_needs_a_known_answer(mid, conn):
    # source: onboarding-AD1 §6.1 -- tick all that apply: at least one, from the page's own options
    _likes(mid, conn, "nonsense")
    assert _step(conn) == "likes" and setup.answer(conn, "likes") is None
    assert "Choose at least one." in _flashes(mid)


def test_the_other_answers_set_their_settings_and_are_stored_as_given(mid, conn):
    # source: onboarding-AD1 §10 and §6.3 -- pages 15 to 17 through the writers /settings uses, raw answers beside them
    _at(conn, "others")
    _post(mid, "others", choice="yes")
    _post(mid, "advanced", choice="yes")
    _post(mid, "scrobbler", choice="no")
    conn.rollback()
    assert db.count_others(conn) is True
    assert db.advanced_enabled(conn) is True
    assert db.get_meta(conn, "scrobble_enabled") == "0"
    assert [setup.answer(conn, q) for q in ("others", "advanced", "scrobbler")] == ["yes", "yes", "no"]
    assert _step(conn) == "loader"


# -- Page 12 to 14: the app and the connection ------------------------------------------------------------------


def test_the_credentials_are_checked_like_settings_and_saved_with_a_fresh_second_factor(mid, conn):
    # source: onboarding-AD1 §8.4 -- "saved through spotify_client.set_app with the same checks as /settings's form"
    _at(conn, "app_credentials")
    bad = _post(mid, "app_credentials", client_id="not valid!", client_secret="s")
    assert spotify_client.has_app(conn) is False and "The client ID is letters and digits only." in _flashes(mid)
    assert bad.headers["Location"] == "/setup"
    _post(mid, "app_credentials", client_id="abc123", client_secret="")
    assert "Enter the client secret." in _flashes(mid)
    _post(mid, "app_credentials", client_id="abc123", client_secret="the-secret")
    conn.rollback()
    assert spotify_client.app_status(conn)["client_id"] == "abc123"
    assert _step(conn) == "connect"


def test_the_credentials_need_a_fresh_second_factor_and_are_not_kept_across_the_redirect(app, mid, conn):
    # source: onboarding-AD1 §8.4 -- "the same fresh-second-factor rule ... sent to /account/fresh and back"
    _at(conn, "app_credentials")
    with closing(auth_store.connect(app.extensions["auth"].settings.db_path)) as c:
        c.execute("UPDATE auth_sign_ins SET last_fresh_at = NULL")
    resp = _post(mid, "app_credentials", client_id="abc123", client_secret="the-secret")
    assert resp.status_code == 302 and resp.headers["Location"] == "/account/fresh?next=/setup"
    assert spotify_client.has_app(conn) is False and _step(conn) == "app_credentials"


def test_an_app_already_saved_shows_as_done_and_continues_without_retyping(mid, conn):
    # source: onboarding-AD1 §4.3 -- "A page whose step is already satisfied shows that state with Continue"
    spotify_client.set_app(conn, "abc123", "the-secret")
    _at(conn, "app_credentials")
    assert "Your app is saved." in mid.get("/setup").get_data(as_text=True)
    _post(mid, "app_credentials")
    assert _step(conn) == "connect"


def test_a_secret_alone_does_not_pass_for_a_saved_app(mid, conn):
    # source: onboarding-AD1 §8.4 -- the same checks as /settings; "continue without retyping" needs both fields empty
    spotify_client.set_app(conn, "abc123", "the-secret")
    _at(conn, "app_credentials")
    _post(mid, "app_credentials", client_id="", client_secret="a-new-secret")
    assert _step(conn) == "app_credentials"
    assert "The client ID is letters and digits only." in _flashes(mid)


def test_continue_from_the_connect_page_needs_a_connection(mid, conn):
    # source: onboarding-AD1 §9.1 -- page 14 is satisfied by a connection
    spotify_client.set_app(conn, "abc123", "the-secret")
    _at(conn, "connect")
    _post(mid, "connect")
    assert _step(conn) == "connect" and "Connect to Spotify first." in _flashes(mid)
    _connected(conn)
    _post(mid, "connect")
    assert _step(conn) == "likes"


@pytest.fixture
def exchange(monkeypatch):
    """A /callback whose token exchange works (or raises) and whose pull does not run."""
    calls = []

    class _Manager:
        failing = False

        def get_access_token(self, code, as_dict=False):
            calls.append(code)
            if _Manager.failing:
                raise RuntimeError("Bearer SECRETTOKENVALUE")

    monkeypatch.setattr(app_module, "get_auth_manager", lambda account_id=None: _Manager())
    return _Manager, calls


def _start_connect(client, conn):
    spotify_client.set_app(conn, "abc123", "the-secret")
    _at(conn, "connect")
    client.get("/spotify/login?return=setup")
    with client.session_transaction() as sess:
        assert sess["oauth_return"] == "setup"
        return sess["oauth_state"]


def test_a_successful_connection_lands_on_the_quiz_and_starts_the_pull(mid, conn, exchange, stub_jobs, monkeypatch):  # noqa: F811
    # source: onboarding-AD1 §9.1 -- "comes back to /setup ... On success the first library pull starts"; the quiz follows since AD1's verify
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)
    _manager, calls = exchange
    state = _start_connect(mid, conn)
    monkeypatch.setattr(setup.spotify_client, "app_status", lambda c: {"connected": True})
    resp = mid.get(f"/callback?state={state}&code=c")
    assert resp.status_code == 302 and resp.headers["Location"] == "/setup"
    assert calls == ["c"] and _step(conn) == "likes"
    assert stub_jobs == ["snapshot"]


def test_a_refused_connection_comes_back_to_page_14_and_is_recorded(mid, conn, exchange):
    # source: onboarding-AD1 §9.1 -- "A refusal or failure at Spotify comes back to page 14 with what happened ... and is recorded on the Errors page, instead of the error page"
    state = _start_connect(mid, conn)
    resp = mid.get("/callback?error=access_denied")
    assert resp.status_code == 302 and resp.headers["Location"] == "/setup"
    assert "Spotify did not give access: it was refused." in _flashes(mid)
    forged = mid.get("/callback?state=forged&code=c")
    assert forged.headers["Location"] == "/setup"
    assert "The sign-in did not match this browser. Try again." in _flashes(mid)
    assert _step(conn) == "connect"
    rows = _problem_rows()
    assert [r["kind"] for r in rows] == ["connect_failed", "connect_failed"]
    assert state not in json.dumps(rows)


def test_a_failed_token_exchange_records_its_kind_and_never_its_text(mid, conn, exchange):
    # source: onboarding-AD1 §14.1 -- "built from the exception's kind ... never ... tokens"
    manager, calls = exchange
    manager.failing = True
    state = _start_connect(mid, conn)
    resp = mid.get(f"/callback?state={state}&code=c")
    assert resp.headers["Location"] == "/setup"
    assert "Spotify did not accept the app's client ID and secret." in _flashes(mid)
    rows = _problem_rows()
    assert [r["message"] for r in rows] == ["unexpected error (RuntimeError)"]
    assert "SECRETTOKENVALUE" not in json.dumps(rows)


# -- Page 18: the round-trip playlist ----------------------------------------------------------------------


def test_the_loader_is_required_and_create_it_for_me_sets_it(mid, conn, fake_spotify):
    # source: onboarding-AD1 §10.4 -- "Required (owner's call). Create it for me is the primary action (roundtrip.create_loader)"
    conn.execute("DELETE FROM meta WHERE key = ?", (roundtrip.LOADER_META_KEY,))
    conn.commit()
    _at(conn, "loader")
    _post(mid, "loader")
    assert _step(conn) == "loader" and "Set the round-trip playlist first." in _flashes(mid)
    _post(mid, "loader", action="create")
    conn.rollback()
    assert db.get_meta(conn, roundtrip.LOADER_META_KEY)
    _post(mid, "loader")
    assert _step(conn) == "generations"  # the playlist pages come next since AD1's verify


def test_a_loader_failure_shows_what_spotify_said_and_is_recorded_without_the_text(mid, conn, monkeypatch):
    # source: onboarding-AD1 §10.4 and §14.1 -- "A failure shows what Spotify said ... and is recorded"; nothing but the kind and status stored
    conn.execute("DELETE FROM meta WHERE key = ?", (roundtrip.LOADER_META_KEY,))
    conn.commit()
    _at(conn, "loader")

    def refuse(conn):
        raise roundtrip.CreateLoaderError("Bearer abc123SECRET", 403)

    monkeypatch.setattr(roundtrip, "create_loader", refuse)
    _post(mid, "loader", action="create")
    assert "Spotify did not create the playlist. It answered 403." in _flashes(mid)
    rows = _problem_rows()
    assert [(r["kind"], r["message"], r["step"]) for r in rows] == [
        ("loader_failed", "Spotify answered 403 (CreateLoaderError)", "loader")]
    assert "abc123SECRET" not in json.dumps(rows)


def test_a_pasted_playlist_goes_through_the_same_checks_as_settings(mid, conn, fake_spotify):
    # source: onboarding-AD1 §10.4 -- "I have one opens the paste field with the same checks as /settings"
    conn.execute("DELETE FROM meta WHERE key = ?", (roundtrip.LOADER_META_KEY,))
    conn.commit()
    _at(conn, "loader")
    _post(mid, "loader", action="have", playlist="not a link")
    assert "That is not a playlist link or id." in _flashes(mid)
    assert db.get_meta(conn, roundtrip.LOADER_META_KEY) is None
    assert _problem_rows() == []  # a typo is not recorded as a failure of the site


# -- The pull rule (§9.3) -----------------------------------------------------------------------------------


def _ready(conn, step="others"):
    _connected(conn)
    setup.set_step(conn, step)
    conn.commit()


def test_the_pull_starts_once_the_account_is_past_the_connection(conn, stub_jobs):  # noqa: F811
    # source: onboarding-AD1 §9.3 -- past page 14, no completed pull, no job, no back-off, retry not spent: start
    _ready(conn)
    assert setup.tick(conn) is True
    assert stub_jobs == ["snapshot"]
    assert db.get_meta(conn, "setup_pull_starts") == "1"


def test_the_pull_does_not_start_before_the_connection_page_is_passed(conn, stub_jobs):  # noqa: F811
    # source: onboarding-AD1 §9.3 -- "the account is past page 14"
    _ready(conn, "connect")
    assert setup.tick(conn) is False and stub_jobs == []


def test_the_pull_does_not_start_with_no_connection(conn, stub_jobs):  # noqa: F811
    # source: onboarding-AD1 §9.3 -- nothing to pull with
    setup.set_step(conn, "others")
    assert setup.tick(conn) is False and stub_jobs == []


def test_the_pull_does_not_start_when_one_has_completed(conn, stub_jobs):  # noqa: F811
    # source: onboarding-AD1 §9.3 -- "has no completed pull"
    _ready(conn)
    db.set_meta(conn, "last_full_pull_at", _stamp())
    assert setup.tick(conn) is False and stub_jobs == []


def test_the_pull_waits_for_a_running_job_such_as_the_import(conn, stub_jobs, monkeypatch):  # noqa: F811
    # source: onboarding-AD1 §9.3 -- "no job running": the import from page 8a holds the slot
    _ready(conn)
    monkeypatch.setattr(jobs, "active", lambda account_id=None: "history_import")
    assert setup.tick(conn) is False and stub_jobs == []
    monkeypatch.setattr(jobs, "active", lambda account_id=None: None)
    assert setup.tick(conn) is True and stub_jobs == ["snapshot"]


def test_the_pull_waits_out_a_back_off_and_then_does_not_spend_the_retry(conn, stub_jobs):  # noqa: F811
    # source: onboarding-AD1 §9.2 and §9.3 -- "does not use up the automatic retry"; "no back-off in the future"
    _ready(conn)
    db.set_meta(conn, "setup_pull_starts", "1")
    db.set_meta(conn, "setup_pull_started_at", _stamp(hours_before=3))
    db.set_meta(conn, snapshot.AUTO_BACKOFF_KEY, (FROZEN_NOW.replace(hour=14)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert setup.tick(conn) is False and stub_jobs == []  # two hours ahead of the frozen clock
    db.set_meta(conn, snapshot.AUTO_BACKOFF_KEY, _stamp(hours_before=1))  # over, and set after that start
    assert setup.tick(conn) is True and stub_jobs == ["snapshot"]
    assert db.get_meta(conn, "setup_pull_starts") == "1"  # the rate-limited start was not counted


def test_a_failed_pull_is_retried_once_by_itself_and_not_a_second_time(conn, stub_jobs):  # noqa: F811
    # source: onboarding-AD1 §9.2 -- "A failure retries once by itself; a second failure shows Retry"
    _ready(conn)
    assert setup.tick(conn) is True   # the first start
    assert setup.tick(conn) is True   # it failed (nothing completed, nothing running): the retry
    assert setup.tick(conn) is False  # failed again: no more by itself
    assert stub_jobs == ["snapshot", "snapshot"]
    assert setup.wait_state(conn)["state"] == "failed"
    setup.retry_pull(conn)
    assert setup.tick(conn) is True and stub_jobs == ["snapshot"] * 3


def test_a_pull_failure_is_recorded_once_per_run(conn, monkeypatch, stub_jobs):  # noqa: F811
    # source: onboarding-AD1 §9.2 -- "Each failure is recorded on the Errors page"; a rate limit too
    _ready(conn, "wait")
    status = {"phase": "error", "finished_at": _stamp(), "error_reason": "Spotify answered 500", "retry_at": None}
    monkeypatch.setattr(snapshot, "get_status", lambda: status)
    setup.tick(conn)
    setup.tick(conn)
    assert [(r["kind"], r["message"], r["step"]) for r in _problem_rows()] == [("pull_failed", "Spotify answered 500", "wait")]
    status.update(finished_at=_stamp(hours_before=-1), retry_at="2026-06-15T18:00:00Z", error_reason="Spotify rate limit")
    setup.tick(conn)
    assert [r["kind"] for r in _problem_rows()] == ["pull_failed", "rate_limited"]


# -- The wait page (§9.2) ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("fraction,baseline,shown", [
    (0.8, 0.8, 0.0), (0.9, 0.8, 0.5), (1.0, 0.8, 1.0), (0.5, 0.8, 0.0), (0.3, 0.0, 0.3), (1.0, 1.0, 1.0), (0.2, 1.0, 0.0),
])
def test_the_bar_is_the_share_of_what_was_left_when_the_page_opened(fraction, baseline, shown):
    # source: onboarding-AD1 §9.2 -- "a pull already 80% done fills from 0 to 100"; clamped, and never divides by zero at baseline 1
    assert setup.relative_progress(fraction, baseline) == pytest.approx(shown)


def test_the_wait_page_opens_at_zero_and_the_poll_measures_from_there(mid, conn, monkeypatch):
    # source: onboarding-AD1 §9.2 and §18 -- "a fixture at 80% shows 0"
    _ready(conn, "wait")
    monkeypatch.setattr(jobs, "active", lambda account_id=None: "snapshot")
    status = {"phase": "tracks", "run_done": 80, "run_total": 100}
    monkeypatch.setattr(snapshot, "get_status", lambda: status)
    page = mid.get("/setup").get_data(as_text=True)
    assert 'data-wait-baseline="0.77"' in page  # 0.05 + 0.9 * 0.8
    first = mid.get("/setup/status?baseline=0.77").get_json()
    assert first["wait"]["state"] == "running" and first["wait"]["shown"] == pytest.approx(0.0)
    status["run_done"] = 90
    later = mid.get("/setup/status?baseline=0.77").get_json()["wait"]
    assert later["fraction"] == pytest.approx(0.86) and later["shown"] == pytest.approx(0.3913, abs=1e-3)


def test_continue_appears_only_once_a_pull_has_completed(mid, conn, monkeypatch, stub_jobs):  # noqa: F811
    # source: onboarding-AD1 §9.2 -- "Continue appears only once a pull has completed"; no way into the site before
    _ready(conn, "wait")
    monkeypatch.setattr(jobs, "active", lambda account_id=None: None)
    waiting = mid.get("/setup").get_data(as_text=True)
    assert 'form="setup-form"' not in waiting
    _post(mid, "wait")
    assert _step(conn) == "wait" and "The first pull has not finished yet." in _flashes(mid)
    db.set_meta(conn, "last_full_pull_at", _stamp())
    conn.commit()
    assert 'form="setup-form"' in mid.get("/setup").get_data(as_text=True)
    _post(mid, "wait")
    assert _step(conn) == "done"


def test_a_rate_limit_says_until_when_and_a_finished_pull_with_a_job_still_running_is_not_ready(mid, conn, monkeypatch):
    # source: onboarding-AD1 §9.2 -- "A rate limit says exactly what happened and how long ... a clock time and a span"; ready needs the job gone
    _ready(conn, "wait")
    monkeypatch.setattr(jobs, "active", lambda account_id=None: None)
    db.set_meta(conn, snapshot.AUTO_BACKOFF_KEY, "2026-06-16T09:30:00Z")
    conn.commit()
    state = setup.wait_state(conn)
    assert state["state"] == "rate_limited" and state["until"] == "2026-06-16T09:30:00Z"
    assert "Spotify will not take requests from this app until" in mid.get("/setup").get_data(as_text=True)
    db.set_meta(conn, "last_full_pull_at", _stamp())
    conn.execute("DELETE FROM meta WHERE key = ?", (snapshot.AUTO_BACKOFF_KEY,))
    monkeypatch.setattr(jobs, "active", lambda account_id=None: "snapshot")
    assert setup.wait_state(conn)["state"] == "running"


# -- Page 20 (§11.1) ---------------------------------------------------------------------------------------------


def _playlists(conn):
    ids = {}
    for name in ("v1.0.0", "v1.0.1", "Chill", "v2", "Favourites 1"):
        ids[name] = builders.make_playlist(conn, "p-" + name, name=name)
    conn.commit()
    return ids


def test_a_pattern_ticks_exactly_the_playlists_it_matches(conn):
    # source: onboarding-AD1 §11.1 -- "Choosing a pattern ticks every playlist that matches it" (generations.matches, the one implementation)
    _playlists(conn)
    rows = {r["name"]: r for r in setup.generation_rows(conn, "v#.#.#")}
    assert {n for n, r in rows.items() if r["ticked"]} == {"v1.0.0", "v1.0.1"}
    assert not any(r["warn"] for r in rows.values())
    rows = {r["name"]: r for r in setup.generation_rows(conn, "* #")}
    assert {n for n, r in rows.items() if r["ticked"]} == {"Favourites 1"}


def test_unticking_a_playlist_the_pattern_matched_warns_beside_it_and_only_it(conn):
    # source: onboarding-AD1 §11.1 -- "Unticking a playlist the pattern matched shows a warning beside it"
    ids = _playlists(conn)
    rows = {r["name"]: r for r in setup.generation_rows(conn, "v#.#.#", ticked={ids["v1.0.0"], ids["Chill"]})}
    assert [n for n, r in rows.items() if r["warn"]] == ["v1.0.1"]
    assert rows["Chill"]["ticked"] and not rows["Chill"]["matched"] and not rows["Chill"]["warn"]


def test_continue_adds_exactly_the_ticked_playlists_as_generations_once_the_pull_completes(mid, conn):
    # source: onboarding-AD1 §11.1 -- "Continue adds the ticked playlists as generations and saves the pattern with suggestions on";
    # departures (AD1's verify) -- added when the pull completes, since a generation's place comes from its contents
    ids = _playlists(conn)
    _at(conn, "generations")
    _post(mid, "generations", pattern_choice="v#.#.#", playlist=[ids["v1.0.1"], ids["Chill"]])
    conn.rollback()
    assert conn.execute("SELECT COUNT(*) FROM generation").fetchone()[0] == 0
    assert generations.current_pattern(conn) == "v#.#.#" and _step(conn) == "catch_all"
    db.set_meta(conn, "last_full_pull_at", _stamp())
    _at(conn, "to_listen")
    _post(mid, "to_listen", playlist="none")  # the pull is done, so the wait is skipped
    conn.rollback()
    assert _step(conn) == "done"
    added = [r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation ORDER BY ordinal")]
    assert sorted(added) == sorted([ids["v1.0.1"], ids["Chill"]])
    assert generations.current_pattern(conn) == "v#.#.#" and generations.suggesting(conn) is True


def test_choosing_a_pattern_ticks_its_matches_on_the_page_and_ticking_none_is_allowed(mid, conn):
    # source: onboarding-AD1 §11.1 -- the page comes back with the matches ticked; "Ticking none is allowed"
    ids = _playlists(conn)
    _at(conn, "generations")
    _post(mid, "generations", pattern_choice="v#", action="apply")
    page = mid.get("/setup").get_data(as_text=True)
    ticked = re.findall(r'value="([^"]+)" id="p-\d+" checked', page)
    assert ticked == [ids["v2"]]
    _post(mid, "generations", pattern_choice="v#.#.#")
    conn.rollback()
    assert conn.execute("SELECT COUNT(*) FROM generation").fetchone()[0] == 0
    assert _step(conn) == "catch_all"


def test_a_bad_custom_pattern_is_refused_and_a_custom_one_is_saved(mid, conn):
    # source: onboarding-AD1 §11.1 -- "My own pattern", checked by generations.check_pattern
    _playlists(conn)
    _at(conn, "generations")
    _post(mid, "generations", pattern_choice="custom", custom_pattern="   ")
    assert _step(conn) == "generations" and "The pattern must be 1 to 100 characters." in _flashes(mid)
    _post(mid, "generations", pattern_choice="custom", custom_pattern="Fav*")
    conn.rollback()
    assert generations.current_pattern(conn) == "Fav*" and _step(conn) == "catch_all"


def test_page_20_is_skipped_when_generations_are_off(mid, conn):
    # source: onboarding-AD1 §2 -- page 20 "only when generations are on"
    generations.set_settings(conn, on=False)
    conn.commit()
    db.set_meta(conn, roundtrip.LOADER_META_KEY, "x" * 22)
    _at(conn, "loader")
    _post(mid, "loader")
    assert _step(conn) == "catch_all"


# -- Pages 21 and 22 (§11.2) and the end -----------------------------------------------------------------------


def test_the_catch_all_and_to_listen_answers_are_stored_and_read_by_nothing(mid, conn):
    # source: onboarding-AD1 §11.2 -- stored as meta.catch_all_playlist_id / to_listen_playlist_id and in the raw answers
    ids = _playlists(conn)
    _at(conn, "catch_all")
    _post(mid, "catch_all", playlist=ids["Chill"])
    _post(mid, "to_listen", playlist="none")
    conn.rollback()
    assert db.get_meta(conn, "catch_all_playlist_id") == ids["Chill"]
    assert db.get_meta(conn, "to_listen_playlist_id") is None
    assert setup.answer(conn, "catch_all") == {"has": True, "playlist_id": ids["Chill"]}
    assert setup.answer(conn, "to_listen") == {"has": False}
    assert _step(conn) == "wait"  # no completed pull yet


def test_an_unknown_playlist_is_refused_and_changes_nothing(mid, conn):
    # source: onboarding-AD1 §11.2 -- picked from the account's own playlists
    _playlists(conn)
    _at(conn, "catch_all")
    _post(mid, "catch_all", playlist="not-mine")
    assert _step(conn) == "catch_all" and db.get_meta(conn, "catch_all_playlist_id") is None
    assert "That playlist is not in your library." in _flashes(mid)


def test_the_last_page_marks_setup_done_and_goes_home(mid, conn):
    # source: onboarding-AD1 §2 page 23 -- "Marks setup finished and goes home"
    _at(conn, "done")
    resp = _post(mid, "done")
    conn.rollback()
    assert setup.is_done(conn) is True
    assert mid.get("/setup").headers["Location"] == "/"
    assert mid.get("/playlists").status_code == 200
    assert resp.status_code == 302


# -- The reopen command (§4.4) -------------------------------------------------------------------------------------


def test_reopen_puts_the_account_back_at_page_7_and_deletes_nothing(app, conn, client):
    # source: onboarding-AD1 §4.4 -- "clears setup_done and sets setup_step to page 7 ... it deletes nothing"
    setup.record_answer(conn, "likes", ["liked_songs"])
    db.set_meta(conn, "advanced_enabled", "1")
    conn.commit()
    before = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta") if r["key"] not in ("setup_done", "setup_step")}
    out = []
    assert setup_reopen.run(app.extensions["auth"].settings, "owner@example.test", out.append) == 0
    conn.rollback()
    assert setup.is_done(conn) is False and setup.current_step(conn) == "have_export"
    after = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta") if r["key"] not in ("setup_done", "setup_step")}
    assert after == before
    assert any("page 7" in line for line in out)


def test_reopen_refuses_an_unknown_address_and_changes_nothing(app, conn, client):
    # source: onboarding-AD1 §4.4 -- "refuses an unknown address"
    out = []
    assert setup_reopen.run(app.extensions["auth"].settings, "nobody@example.test", out.append) == 1
    conn.rollback()
    assert setup.is_done(conn) is True
    assert out == ["No account has that address. Nothing was changed."]


def test_the_app_never_imports_the_reopen_command():
    # source: onboarding-AD1 §4.4 -- "never imported by the app and never reachable through the web"
    for name in os.listdir(ROOT):
        if name.endswith(".py") and name != "setup_reopen.py":
            source = open(os.path.join(ROOT, name)).read()
            assert not re.search(r"^\s*(import setup_reopen|from setup_reopen)", source, re.M), name
    for folder in ("auth", "scripts"):
        for name in os.listdir(os.path.join(ROOT, folder)):
            if name.endswith(".py"):
                assert "setup_reopen" not in open(os.path.join(ROOT, folder, name)).read()


# -- The home cards (§13) ---------------------------------------------------------------------------------------------


def _import(conn, range_end, error=None):
    conn.execute(
        "INSERT INTO play_import (kind, folder, files_parsed, rows_read, rows_inserted, range_start, range_end, error) "
        "VALUES ('upload', 'f', 1, 1, 1, '2020-01-01T00:00:00Z', ?, ?)", (range_end, error))
    conn.commit()


def _poll(conn, started_at, oldest_played, gap=0):
    cursor = conn.execute(
        "INSERT INTO scrobble_poll (started_at, items_read, rows_inserted, oldest_played, newest_played, gap_warning) "
        "VALUES (?, 5, 5, ?, ?, ?)", (started_at, oldest_played, started_at, gap))
    conn.commit()
    return cursor.lastrowid


def test_no_import_at_all_is_reason_one(conn):
    # source: onboarding-AD1 §13.1 -- "No import yet (any account with no completed import)"
    assert suggestions.history_reason(conn) == ("none", {"none"}, {})
    _import(conn, "2026-06-01T00:00:00Z", error="boom")  # a failed import is not a completed one
    assert suggestions.history_reason(conn)[0] == "none"


def test_a_recent_import_with_an_overlapping_poll_shows_no_card(conn):
    # source: onboarding-AD1 §13.1 -- the card needs one of its three reasons
    _import(conn, "2026-06-01T00:00:00Z")
    _poll(conn, "2026-06-10T00:00:00Z", "2026-05-30T00:00:00Z")
    assert suggestions.history_reason(conn) is None


def test_plays_may_be_missing_when_the_first_poll_after_the_import_starts_later_than_it_ends(conn):
    # source: onboarding-AD1 §13.1 -- "the oldest play of the first poll after the import's range_end is later than range_end, so there is no overlap"
    _import(conn, "2026-06-01T00:00:00Z")
    _poll(conn, "2026-06-10T00:00:00Z", "2026-06-05T00:00:00Z")
    reason, members, details = suggestions.history_reason(conn)
    assert (reason, members) == ("gap", {"gap:2026-06-01T00:00:00Z"})
    assert details == {"range_end": "2026-06-01T00:00:00Z", "oldest_played": "2026-06-05T00:00:00Z"}


def test_a_first_poll_that_starts_exactly_where_the_export_ends_overlaps_it(conn):
    # source: onboarding-AD1 §13.1 -- "later than range_end" is the gap; equal is an overlap
    _import(conn, "2026-06-01T00:00:00Z")
    _poll(conn, "2026-06-10T00:00:00Z", "2026-06-01T00:00:00Z")
    assert suggestions.history_reason(conn) is None


def test_only_the_first_poll_after_the_import_decides_the_overlap(conn):
    # source: onboarding-AD1 §13.1 -- "the first poll after"; a poll before the import's end, or a later one, is not it
    _import(conn, "2026-06-01T00:00:00Z")
    _poll(conn, "2026-05-20T00:00:00Z", "2026-05-19T00:00:00Z")
    _poll(conn, "2026-06-10T00:00:00Z", "2026-05-30T00:00:00Z")   # the first after: overlaps
    _poll(conn, "2026-06-12T00:00:00Z", "2026-06-11T00:00:00Z")   # later, starts after: not the first
    assert suggestions.history_reason(conn) is None


def test_a_poll_gap_warning_counts_after_the_import_and_not_before(conn):
    # source: onboarding-AD1 §13.1 -- "a poll after range_end carries scrobble_poll.gap_warning"
    _import(conn, "2026-06-01T00:00:00Z")
    _poll(conn, "2026-05-20T00:00:00Z", "2026-05-19T00:00:00Z", gap=1)
    assert suggestions.history_reason(conn) is None
    poll = _poll(conn, "2026-06-10T00:00:00Z", "2026-05-30T00:00:00Z", gap=1)
    reason, members, details = suggestions.history_reason(conn)
    assert (reason, members) == ("gap", {f"poll:{poll}"}) and details["poll_at"] == "2026-06-10T00:00:00Z"


def test_an_old_export_is_reason_three_and_the_interval_comes_from_the_setting(conn):
    # source: onboarding-AD1 §13.1 and §13.3 -- older than the re-request interval, 3 months when absent or unknown
    _import(conn, "2026-01-01T00:00:00Z")
    assert suggestions.remind_months(conn) == 3
    assert suggestions.history_reason(conn) == ("age", {"age:2026-01-01T00:00:00Z"}, {"range_end": "2026-01-01T00:00:00Z"})
    suggestions.set_remind_months(conn, 12)
    assert suggestions.history_reason(conn) is None
    db.set_meta(conn, "history_remind_months", "7")
    assert suggestions.remind_months(conn) == 3 and suggestions.history_reason(conn)[0] == "age"
    suggestions.set_remind_months(conn, 6)
    assert suggestions.history_reason(conn) is None  # 5.5 months old against a 6 month interval
    suggestions.set_remind_months(conn, 1)
    assert suggestions.history_reason(conn)[0] == "age"
    with pytest.raises(ValueError):
        suggestions.set_remind_months(conn, 4)


def test_the_reasons_come_in_the_specs_order(conn):
    # source: onboarding-AD1 §13.1 -- "first that holds": gap before age
    _import(conn, "2025-01-01T00:00:00Z")
    _poll(conn, "2026-02-10T00:00:00Z", "2026-02-05T00:00:00Z")
    assert suggestions.history_reason(conn)[0] == "gap"


def test_a_dismissed_age_reminder_returns_only_after_a_new_import(conn):
    # source: onboarding-AD1 §13.1 -- "a dismissed age reminder comes back once per new import"
    _import(conn, "2026-01-01T00:00:00Z")
    assert [r["kind"] for r in suggestions.for_bell(conn) if r["kind"] == "history"] == ["history"]
    suggestions.dismiss(conn, "history")
    conn.commit()
    assert [r for r in suggestions.for_bell(conn) if r["kind"] == "history"] == []
    _import(conn, "2026-01-05T00:00:00Z")
    row = [r for r in suggestions.for_bell(conn) if r["kind"] == "history"]
    assert [(r["reason"], r["range_end"]) for r in row] == [("age", "2026-01-05T00:00:00Z")]


def test_the_history_card_has_two_buttons_the_second_at_the_setting(client, conn):
    # source: onboarding-AD1 §13.1 -- "the queue's two-button shape: the primary goes to /import, the secondary to /settings at the re-request setting"
    body = client.get("/api/notifications").get_json()["html"]
    card = re.search(r'data-suggestion="history".*?</li>', body, re.S).group(0)
    assert 'href="/import"' in card and 'href="/settings#history"' in card
    assert "No streaming history imported yet." in card


def test_the_history_card_names_each_reason_in_words(client, conn):
    # source: onboarding-AD1 §13.1 -- "naming the reason that applies ... Gives the dates"
    def card():
        body = client.get("/api/notifications").get_json()["html"]
        return re.search(r'data-suggestion="history".*?</li>', body, re.S).group(0)

    _import(conn, "2026-01-01T00:00:00Z")
    assert "Your streaming history export ends" in card() and "Request a newer one." in card()
    _poll(conn, "2026-06-10T00:00:00Z", "2026-06-05T00:00:00Z")
    gap = card()
    assert "Plays may be missing between your export's end" in gap and 'data-datetime="2026-06-05T00:00:00Z"' in gap


def test_the_second_factor_card_shows_only_without_an_authenticator_and_a_passkey(app, client):
    # source: onboarding-AD1 §13.2 -- "shown while the account has no authenticator app and no passkey"
    def shown():
        return 'data-suggestion="second_factor"' in client.get("/api/notifications").get_json()["html"]

    path = app.extensions["auth"].settings.db_path
    assert shown() is True
    with closing(auth_store.connect(path)) as c:
        auth_store.set_account(c, TEST_ACCOUNT_ID, totp_secret_enc="x")
    assert shown() is False
    with closing(auth_store.connect(path)) as c:
        auth_store.set_account(c, TEST_ACCOUNT_ID, totp_secret_enc=None)
    assert shown() is True
    with closing(auth_store.connect(path)) as c:
        c.execute("INSERT INTO auth_passkeys (account_id, credential_id, public_key, sign_count, name, created_at) "
                  "VALUES (?, ?, ?, 0, 'k', '2026-01-01T00:00:00Z')", (TEST_ACCOUNT_ID, b"cred", b"key"))
    assert shown() is False


def test_dismissing_the_second_factor_card_is_permanent(app, client, conn):
    # source: onboarding-AD1 §13.2 -- "Its one member never changes, so a dismissal is permanent"
    client.post("/suggestions/dismiss", data={"kind": "second_factor"})
    assert 'data-suggestion="second_factor"' not in client.get("/api/notifications").get_json()["html"]
    assert json.loads(db.get_meta(conn, "suggestion_dismissed:second_factor")) == ["none"]


def test_create_it_for_me_is_greyed_out_exactly_while_a_playlist_is_set(client, conn):
    # source: onboarding-AD1 §13.4 -- "greyed out while a round-trip playlist is set, with a popover"
    _connected(conn)

    def button():
        page = client.get("/settings").get_data(as_text=True)
        return re.search(r"<button[^>]*>\s*<i[^>]*></i> Create it for me</button>", page).group(0)

    db.set_meta(conn, roundtrip.LOADER_META_KEY, "a" * 22)
    conn.commit()
    assert " disabled" in button()
    conn.execute("DELETE FROM meta WHERE key = ?", (roundtrip.LOADER_META_KEY,))
    conn.commit()
    assert " disabled" not in button()


def test_the_reminder_interval_is_saved_from_settings_and_a_stray_value_is_a_400(client, conn):
    # source: onboarding-AD1 §13.3 -- "1 / 2 / 3 / 6 / 12 months, default 3"
    assert client.post("/settings/history-reminder", data={"months": "6"}).status_code == 302
    conn.rollback()
    assert suggestions.remind_months(conn) == 6
    assert client.post("/settings/history-reminder", data={"months": "4"}).status_code == 400
    assert client.post("/settings/history-reminder", data={}).status_code == 400
    conn.rollback()
    assert suggestions.remind_months(conn) == 6


# -- Errors and Report a problem (§14) ----------------------------------------------------------------------------------


def _problem_rows(account_id=TEST_ACCOUNT_ID):
    with closing(db.connect_catalog()) as c:
        return [dict(r) for r in c.execute("SELECT * FROM problem_log WHERE account_id = ? ORDER BY id", (account_id,))]


def test_recording_stores_the_kind_step_and_a_capped_message():
    # source: onboarding-AD1 §14.1 -- one row per error state: account, step, kind, a short message, the time
    problems.record(TEST_ACCOUNT_ID, "connect", "connect_failed", "x" * 1000)
    (row,) = _problem_rows()
    assert (row["account_id"], row["step"], row["kind"], row["at"]) == (TEST_ACCOUNT_ID, "connect", "connect_failed", "2026-06-15T12:00:00Z")
    assert len(row["message"]) == 300


def test_an_unknown_kind_is_refused_before_anything_is_written():
    # source: onboarding-AD1 §14.1 -- "a closed set"
    with pytest.raises(ValueError):
        problems.record(TEST_ACCOUNT_ID, "connect", "made_up", "m")
    assert _problem_rows() == []


def test_describe_uses_the_kind_and_status_and_never_the_text():
    # source: onboarding-AD1 §14.1 -- "built from the exception's kind and Spotify's status (never response bodies, tokens...)"
    class Boom(Exception):
        http_status = 429

    assert problems.describe(Boom("Bearer SECRETTOKEN")) == "Spotify answered 429 (Boom)"
    assert problems.describe(ValueError("client_secret=SECRETTOKEN")) == "unexpected error (ValueError)"


def test_recording_that_fails_does_not_break_the_page_that_records(mid, conn, monkeypatch):
    # source: onboarding-AD1 §14.1 -- "Recording never raises into the page that records"
    def broken():
        raise RuntimeError("catalog is gone")

    monkeypatch.setattr(db, "connect_catalog", broken)
    assert problems.record(TEST_ACCOUNT_ID, "connect", "connect_failed", "m") is None
    spotify_client.set_app(conn, "abc123", "the-secret")
    _at(conn, "connect")
    resp = mid.get("/callback?error=access_denied")
    assert resp.status_code == 302 and resp.headers["Location"] == "/setup"
    assert "Spotify did not give access: it was refused." in _flashes(mid)


def test_a_report_is_tied_to_the_last_error_of_the_last_hour(mid, conn):
    # source: onboarding-AD1 §14.3 -- "tied to the last error recorded for that account in the last hour, if any"
    older = problems.record(TEST_ACCOUNT_ID, "wait", "pull_failed", "old")
    newest = problems.record(TEST_ACCOUNT_ID, "wait", "pull_failed", "new")
    problems.record(2, "wait", "pull_failed", "someone else's, newer")
    resp = mid.post("/setup/report", data={"what": "it hung", "next": "/setup"})
    assert resp.headers["Location"] == "/setup"
    assert "Report sent." in _flashes(mid)
    report = [r for r in _problem_rows() if r["kind"] == "report"]
    assert [(r["message"], r["error_id"], r["step"]) for r in report] == [("it hung", newest, "how_long")]
    assert older != newest


def test_a_second_report_is_tied_to_the_error_and_not_to_the_first_report(mid):
    # source: onboarding-AD1 §14.3 -- tied to the last *error*; a report is not one
    error = problems.record(TEST_ACCOUNT_ID, "wait", "pull_failed", "the error")
    mid.post("/setup/report", data={"what": "one"})
    mid.post("/setup/report", data={"what": "two"})
    assert [r["error_id"] for r in _problem_rows() if r["kind"] == "report"] == [error, error]


def test_a_report_with_no_error_in_the_last_hour_is_tied_to_nothing(mid):
    # source: onboarding-AD1 §14.3 -- "if any"; an error two hours old is not the last hour's
    with closing(db.connect_catalog()) as c:
        c.execute("INSERT INTO problem_log (at, account_id, step, kind, message) VALUES (?, ?, 'wait', 'pull_failed', 'old')",
                  (_stamp(hours_before=2), TEST_ACCOUNT_ID))
        c.commit()
    mid.post("/setup/report", data={"what": "x"})
    assert [r["error_id"] for r in _problem_rows() if r["kind"] == "report"] == [None]


def test_the_eleventh_report_in_a_day_is_refused_and_older_ones_and_other_accounts_do_not_count(mid):
    # source: onboarding-AD1 §14.3 -- "Capped at 10 reports per account per day (an 11th is refused with a message)"
    with closing(db.connect_catalog()) as c:
        for account, hours in ((TEST_ACCOUNT_ID, 30), (TEST_ACCOUNT_ID, 25), (2, 1), (2, 1)):
            c.execute("INSERT INTO problem_log (at, account_id, step, kind, message) VALUES (?, ?, 'x', 'report', 'r')",
                      (_stamp(hours_before=hours), account))
        c.commit()
    for _ in range(10):
        mid.post("/setup/report", data={"what": "again"})
    kept = len([r for r in _problem_rows() if r["kind"] == "report" and r["message"] == "again"])
    assert kept == 10
    mid.post("/setup/report", data={"what": "eleventh"})
    assert "Too many reports today. Try again tomorrow." in _flashes(mid)
    assert not [r for r in _problem_rows() if r["message"] == "eleventh"]


def test_a_report_is_capped_in_length_and_its_return_is_a_local_path(mid):
    # source: onboarding-AD1 §14.3 -- "up to 2,000 characters"; CLAUDE.md -- next is followed only if it is a local path
    resp = mid.post("/setup/report", data={"what": "y" * 3000, "next": "//evil.example/x"})
    assert resp.headers["Location"] == "/setup"
    (row,) = [r for r in _problem_rows() if r["kind"] == "report"]
    assert len(row["message"]) == 2000


def test_a_finished_account_posting_to_setup_is_sent_home_and_changes_nothing(client, conn):
    # source: onboarding-AD1 §4.1 -- a finished account is not in the flow; a post must not write a step that would reopen it
    resp = _post(client, "have_export", choice="yes")
    assert resp.status_code == 302 and resp.headers["Location"] == "/"
    conn.rollback()
    assert db.get_meta(conn, "setup_step") is None and db.get_meta(conn, "quiz:have_export") is None
    assert setup.is_done(conn) is True


def test_a_report_from_a_finished_account_names_the_site_not_a_setup_page(client):
    # source: onboarding-AD1 §14.1 -- the row carries the setup step or page it came from
    client.post("/setup/report", data={"what": "from the error page", "next": "/"})
    assert [r["step"] for r in _problem_rows() if r["kind"] == "report"] == ["site"]


def test_the_report_form_is_on_the_error_page_for_a_signed_in_account_only(client, anon_client):
    # source: onboarding-AD1 §14.3 -- "on error.html for a signed-in account"
    assert "Report a problem" in client.get("/no-such-page").get_data(as_text=True)
    assert "Report a problem" not in anon_client.get("/no-such-page").get_data(as_text=True)


def test_the_errors_page_lists_newest_first_with_a_report_under_its_error(app, client, conn):
    # source: onboarding-AD1 §14.2 -- "newest first, paged like the log, each row its time, account, step, kind and message, a report's text shown under its error"
    with closing(auth_store.connect(app.extensions["auth"].settings.db_path)) as c:
        auth_store.set_admin(c, TEST_ACCOUNT_ID)
    first = problems.record(TEST_ACCOUNT_ID, "connect", "connect_failed", "the first one")
    problems.record(TEST_ACCOUNT_ID, "wait", "rate_limited", "the second one")
    client.post("/setup/report", data={"what": "please look"})
    page = client.get("/admin/errors").get_data(as_text=True)
    # the report is tied to the account's last error, so it sits under the second one
    assert page.index("the second one") < page.index("please look") < page.index("the first one")
    assert "owner@example.test" in page and "connect failed" in page and "rate limited" in page
    assert first == _problem_rows()[0]["id"]


# -- Verify's additions: one per mutant the suite above let through -------------------------------------------------


def test_a_failed_import_is_recorded_once_on_the_errors_page(conn, monkeypatch):
    # source: onboarding-AD1 §5.2 -- "A failed import ... is recorded on the Errors page"; once per run, like the pull's
    import history_import
    status = {"phase": "error", "finished_at": _stamp(), "error": "Bearer SECRET in a file name"}
    monkeypatch.setattr(history_import, "get_status", lambda: status)
    _at(conn, "upload")
    setup.tick(conn)
    setup.tick(conn)
    rows = _problem_rows()
    assert [(r["kind"], r["step"]) for r in rows] == [("import_failed", "upload")]
    assert "SECRET" not in json.dumps(rows)
    status["finished_at"] = _stamp(hours_before=-1)
    setup.tick(conn)
    assert [r["kind"] for r in _problem_rows()] == ["import_failed", "import_failed"]


def test_the_wait_bar_counts_the_import_from_page_8a_with_the_pull(conn, monkeypatch):
    # source: onboarding-AD1 §9.2 -- the bar "covers the import from page 8a too, when one is running"
    import history_import
    setup.record_answer(conn, "have_export", "yes")
    monkeypatch.setattr(snapshot, "get_status", lambda: {"phase": "idle"})
    monkeypatch.setattr(history_import, "get_status", lambda: {"files_done": 1, "files_total": 4})
    monkeypatch.setattr(jobs, "active", lambda account_id=None: "history_import")
    assert setup.overall_fraction(conn) == pytest.approx(0.125)  # (1/4 imported + nothing pulled) / 2
    monkeypatch.setattr(jobs, "active", lambda account_id=None: None)
    _import(conn, "2026-06-01T00:00:00Z")
    assert setup.overall_fraction(conn) == pytest.approx(0.5)  # imported, nothing pulled yet
    setup.record_answer(conn, "have_export", "no")
    assert setup.overall_fraction(conn) == pytest.approx(0.0)  # no export: the pull alone


def test_an_import_still_running_is_not_shown_as_imported(conn):
    # source: onboarding-AD1 §4.3 -- "an export imported" shows as done; a row the import has only started is not one
    conn.execute("INSERT INTO play_import (kind, folder, original_name) VALUES ('upload', 'f', 'x.zip')")
    conn.commit()
    assert setup.history_state(conn)["imported"] is False
    conn.execute("UPDATE play_import SET rows_inserted = 0, files_parsed = 1")
    conn.commit()
    assert setup.history_state(conn)["imported"] is True


def test_page_20_lists_the_playlists_without_liked_songs_and_pages_21_22_put_it_first(conn):
    # source: onboarding-AD1 §11.1 and §11.2 -- page 20 lists the account's playlists; 21 and 22 "(Liked Songs included)"
    ids = _playlists(conn)
    builders.make_playlist(conn, snapshot.LIKED_PLAYLIST_ID, name="Liked Songs")
    conn.commit()
    assert sorted(r["playlist_id"] for r in setup.generation_rows(conn, "*")) == sorted(ids.values())
    listed = [p["playlist_id"] for p in setup.page_data(conn, "catch_all")["playlists"]]
    assert listed[0] == snapshot.LIKED_PLAYLIST_ID and sorted(listed[1:]) == sorted(ids.values())


def test_retry_gives_a_fresh_start_and_its_own_automatic_retry(conn, stub_jobs):  # noqa: F811
    # source: characterization -- setup.retry_pull, "a fresh pair of starts"
    _ready(conn)
    db.set_meta(conn, "setup_pull_starts", "2")
    assert setup.tick(conn) is False
    setup.retry_pull(conn)
    assert setup.tick(conn) is True and setup.tick(conn) is True and setup.tick(conn) is False
    assert stub_jobs == ["snapshot", "snapshot"]


def test_refused_credentials_are_recorded_without_what_was_typed(mid, conn):
    # source: onboarding-AD1 §14.1 -- app_refused is a recorded kind; "never ... client secrets"
    _at(conn, "app_credentials")
    _post(mid, "app_credentials", client_id="not-alnum!", client_secret="TYPEDSECRET")
    rows = _problem_rows()
    assert [(r["kind"], r["step"], r["message"]) for r in rows] == [
        ("app_refused", "app_credentials", "the form was refused (client_id)")]
    assert "TYPEDSECRET" not in json.dumps(rows) and "not-alnum" not in json.dumps(rows)


def test_a_pasted_playlist_spotify_refuses_is_recorded_and_a_good_one_is_saved(mid, conn, fake_spotify):
    # source: onboarding-AD1 §10.4 -- "the same checks as /settings"; a refusal "is recorded" (§14.1 playlist_refused); "Once set, the page shows it as done"
    spotify_client.set_app(conn, "abc123", "secret")
    spotify_client.set_user(conn, fake_spotify.user["id"], "Me")
    conn.execute("DELETE FROM meta WHERE key = ?", (roundtrip.LOADER_META_KEY,))
    conn.commit()
    _at(conn, "loader")
    wrong, good = "5" * 22, "6" * 22
    fake_spotify.add_playlist(wrong, "My real favourites")
    fake_spotify.add_playlist(good, roundtrip.LOADER_NAME)
    _post(mid, "loader", action="have", playlist=wrong)
    assert f"That playlist is not named {roundtrip.LOADER_NAME}." in _flashes(mid)
    assert [(r["kind"], r["message"]) for r in _problem_rows()] == [("playlist_refused", "the playlist was refused (playlist_name)")]
    _post(mid, "loader", action="have", playlist=f"https://open.spotify.com/playlist/{good}?si=x")
    conn.rollback()
    assert db.get_meta(conn, roundtrip.LOADER_META_KEY) == good and _step(conn) == "loader"
    assert "Your round-trip playlist is set." in mid.get("/setup").get_data(as_text=True)


def test_continuing_page_20_again_removes_what_was_unticked(mid, conn):
    # source: onboarding-AD1 §4.3 -- "Going back and answering again overwrites the earlier answer and the settings it set"
    ids = _playlists(conn)
    _at(conn, "generations")
    _post(mid, "generations", pattern_choice="v#.#.#", playlist=[ids["v1.0.0"], ids["v1.0.1"]])
    conn.rollback()
    setup.apply_generations(conn)
    _at(conn, "generations")
    _post(mid, "generations", pattern_choice="v#.#.#", playlist=[ids["v1.0.1"]])
    conn.rollback()
    assert setup.apply_generations(conn) is True
    assert [r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation")] == [ids["v1.0.1"]]


def test_page_20_ignores_a_playlist_that_is_not_the_accounts(mid, conn):
    # source: onboarding-AD1 §11.1 -- the list is "all the account's playlists"; an id from elsewhere adds nothing and breaks nothing
    ids = _playlists(conn)
    _at(conn, "generations")
    resp = _post(mid, "generations", pattern_choice="v#.#.#", playlist=[ids["v2"], "not-mine"])
    assert resp.status_code == 302
    conn.rollback()
    setup.apply_generations(conn)
    assert [r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation")] == [ids["v2"]]


def test_the_draft_of_page_20_is_dropped_once_it_is_continued(mid, conn):
    # source: onboarding-AD1 departures -- "the draft is kept in meta.setup_generation_draft between them", and no longer
    ids = _playlists(conn)
    _at(conn, "generations")
    _post(mid, "generations", pattern_choice="v#", action="apply")
    conn.rollback()
    assert setup.generation_draft(conn) == {"pattern": "v#", "ticked": [ids["v2"]]}
    _post(mid, "generations", pattern_choice="v#", playlist=[ids["v2"]])
    conn.rollback()
    assert setup.generation_draft(conn) is None


def test_a_hand_edit_on_page_20_is_kept_until_continue(mid, conn):
    # source: onboarding-AD1 §11.1 -- "The person can tick or untick by hand"; Update keeps the edit (departures: action edit)
    ids = _playlists(conn)
    _at(conn, "generations")
    _post(mid, "generations", pattern_choice="v#.#.#", action="edit", playlist=[ids["v1.0.0"], ids["Chill"]])
    page = mid.get("/setup").get_data(as_text=True)
    ticked = set(re.findall(r'value="([^"]+)" id="p-\d+" checked', page))
    assert ticked == {ids["v1.0.0"], ids["Chill"]}
    assert page.count("data-generation-warning hidden") == len(ids) - 1  # v1.0.1 alone warns


def test_a_connection_made_from_a_later_page_does_not_move_the_account(mid, conn, exchange, stub_jobs, monkeypatch):  # noqa: F811
    # source: onboarding-AD1 §9.1 -- the callback satisfies page 14; an account already past it stays where it is
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)
    state = _start_connect(mid, conn)
    _at(conn, "loader")
    mid.get(f"/callback?state={state}&code=c")
    assert _step(conn) == "loader"


def test_the_errors_page_counts_errors_and_reports_with_none_to_sit_under(conn):
    # source: onboarding-AD1 §14.2 -- "a report's text shown under its error": a tied report is not a row of its own
    error = problems.record(TEST_ACCOUNT_ID, "wait", "pull_failed", "e")
    problems.report(TEST_ACCOUNT_ID, "wait", "tied")
    with closing(db.connect_catalog()) as c:
        c.execute("INSERT INTO problem_log (at, account_id, step, kind, message) VALUES (?, ?, 'x', 'report', 'alone')",
                  (_stamp(hours_before=5), TEST_ACCOUNT_ID))
        c.commit()
        assert problems.count(c) == 2
        assert [(r["message"], [x["message"] for x in r["reports"]]) for r in problems.listing(c, 50, 0)] == [
            ("alone", []), ("e", ["tied"])]
    assert error is not None


def test_the_dev_sign_in_is_never_sent_to_setup(app, mid, conn):
    # source: onboarding-AD1 §4.2 -- the redirect is for "a signed-in account"; the dev sign-in is not one (departures: user principals only)
    import conftest
    with closing(auth_store.connect(app.extensions["auth"].settings.db_path)) as c:
        auth_store.set_admin(c, TEST_ACCOUNT_ID)
    dev = conftest._browser(app)
    secret = open(os.environ["SYMR_DEV_LOGIN_FILE"]).read().strip()
    assert dev.post("/dev-login", data={"secret": secret}).status_code == 200
    assert mid.get("/playlists").headers["Location"] == "/setup"
    assert dev.get("/playlists").status_code == 200


def test_an_answer_that_changes_a_scoring_input_recomputes_once_a_pull_exists(mid, conn, monkeypatch):
    # source: onboarding-AD1 §4.3 -- an answer overwrites "the settings it set"; scoring-H -- recompute after every write to an input
    import scoring
    calls = []
    monkeypatch.setattr(scoring, "recompute", lambda c: calls.append(1))
    generations.set_settings(conn, on=True)
    _at(conn, "tired")
    _post(mid, "tired", choice="new_playlist")
    assert calls == []  # unchanged
    db.set_meta(conn, "last_full_pull_at", _stamp())
    _at(conn, "tired")
    _post(mid, "tired", choice="stay")
    assert calls == [1]


def test_a_new_account_with_no_spotify_app_can_load_setup(mid, conn, monkeypatch):
    # source: onboarding-AD1 §2 -- pages 6 to 13 come before the app exists; require_spotify would send them to /settings
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)
    assert not spotify_client.has_app(conn)
    page = mid.get("/setup")
    assert page.status_code == 200 and "Setup takes about" in page.get_data(as_text=True)
    assert mid.get("/setup/status").get_json()["step"] == "how_long"
    assert mid.post("/setup/how_long").headers["Location"] == "/setup"
    assert _step(conn) == "time_zone"


def test_i_dont_have_one_wins_over_a_playlist_left_ticked(mid, conn):
    # source: onboarding-AD1 §11.2 -- "Pick it ... or I don't have one": the button is the answer even with a radio ticked (the browser sends the radio first)
    ids = _playlists(conn)
    db.set_meta(conn, "catch_all_playlist_id", ids["Chill"])
    _at(conn, "catch_all")
    _post(mid, "catch_all", playlist=[ids["Chill"], "none"])
    conn.rollback()
    assert db.get_meta(conn, "catch_all_playlist_id") is None and setup.answer(conn, "catch_all") == {"has": False}
    assert _step(conn) == "to_listen"


def test_continue_with_no_playlist_picked_asks_for_an_answer(mid, conn):
    # source: onboarding-AD1 §11.2 -- pick one or say there is none; nothing picked is not an unknown playlist
    _playlists(conn)
    _at(conn, "to_listen")
    _post(mid, "to_listen")
    assert _step(conn) == "to_listen" and "Choose an answer." in _flashes(mid)


# -- AD1's verify: the reordered flow, the playlist pages during the pull, the repull, check-first -----------------


def test_the_quiz_and_the_playlist_pages_come_after_the_connection_and_the_wait_last(conn):
    # source: owner's call at AD1's verify -- pages 9 to 11 after page 14, then 15 to 18, then 20 to 22, then the wait, then done
    setup.record_answer(conn, "have_export", "no")
    setup.record_answer(conn, "likes", ["liked_songs"])
    setup.record_answer(conn, "tired", ["delete"])
    generations.set_settings(conn, on=True)
    assert setup.path(conn) == [
        "how_long", "time_zone", "have_export", "request_export", "app_1", "app_2", "app_3", "app_credentials",
        "connect", "likes", "tired", "restore", "others", "advanced", "scrobbler", "loader",
        "generations", "catch_all", "to_listen", "wait", "done"]


@pytest.mark.parametrize("step", setup.LIST_STEPS)
def test_a_playlist_page_waits_for_the_list_and_then_opens(mid, conn, step, monkeypatch):
    # source: owner's call at AD1's verify -- pages 20 to 22 need the list of playlists, not their contents
    monkeypatch.setattr(jobs, "active", lambda account_id=None: "snapshot")
    _at(conn, step)
    waiting = mid.get("/setup").get_data(as_text=True)
    assert "Reading your playlists" in waiting and "data-wait-list" in waiting
    assert 'form="setup-form"' not in waiting  # no Continue
    assert mid.get("/setup/status").get_json()["wait"]["listed"] is False
    _post(mid, step, playlist="none", pattern_choice="v#")
    assert _step(conn) == step and "Your playlists are still being read." in _flashes(mid)
    _playlists(conn)
    assert mid.get("/setup/status").get_json()["wait"]["listed"] is True
    assert _HEADINGS[step] in mid.get("/setup").get_data(as_text=True)


def test_liked_songs_is_offered_before_the_pull_lists_it(mid, conn):
    # source: onboarding-AD1 §11.2 -- "(Liked Songs included)"; the pull lists it only near its end
    ids = _playlists(conn)
    _at(conn, "catch_all")
    names = [p["name"] for p in setup.page_data(conn, "catch_all")["playlists"]]
    assert names[0] == "Liked Songs" and len(names) == len(ids) + 1
    _post(mid, "catch_all", playlist=snapshot.LIKED_PLAYLIST_ID)
    conn.rollback()
    assert db.get_meta(conn, "catch_all_playlist_id") == snapshot.LIKED_PLAYLIST_ID


def test_leaving_the_wait_adds_the_generations_and_recomputes(mid, conn, monkeypatch):
    # source: owner's call at AD1's verify -- page 20's answer is applied once the pull has read the contents
    import scoring
    calls = []
    monkeypatch.setattr(scoring, "recompute", lambda c: calls.append(1))
    ids = _playlists(conn)
    _at(conn, "generations")
    _post(mid, "generations", pattern_choice="v#.#.#", playlist=[ids["v1.0.0"]])
    _post(mid, "catch_all", playlist="none")
    _post(mid, "to_listen", playlist="none")
    assert _step(conn) == "wait" and calls == []
    db.set_meta(conn, "last_full_pull_at", _stamp())
    conn.commit()
    _post(mid, "wait")
    conn.rollback()
    assert _step(conn) == "done" and calls == [1]
    assert [r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation")] == [ids["v1.0.0"]]
    assert db.get_meta(conn, setup.CHOICE_KEY) is None


def test_a_choice_made_before_generations_were_turned_off_adds_nothing(conn):
    # source: onboarding-AD1 §4.3 -- going back and answering again overwrites the earlier answer
    ids = _playlists(conn)
    db.set_meta(conn, setup.CHOICE_KEY, json.dumps({"pattern": "v#", "ticked": [ids["v2"]]}))
    generations.set_settings(conn, on=False)
    assert setup.apply_generations(conn) is False
    assert conn.execute("SELECT COUNT(*) FROM generation").fetchone()[0] == 0
    assert db.get_meta(conn, setup.CHOICE_KEY) is None


def test_back_to_page_20_shows_the_answer_it_was_continued_with(mid, conn):
    # source: onboarding-AD1 §4.3 -- a page whose step is satisfied shows that state
    ids = _playlists(conn)
    _at(conn, "generations")
    _post(mid, "generations", pattern_choice="v#.#.#", playlist=[ids["Chill"]])
    _post(mid, "catch_all", action="back")
    page = mid.get("/setup").get_data(as_text=True)
    assert re.findall(r'value="([^"]+)" id="p-\d+" checked', page) == [ids["Chill"]]


def test_i_restored_some_asks_for_one_refresh_after_the_first_pull(mid, conn, stub_jobs, monkeypatch):  # noqa: F811
    # source: owner's call at AD1's verify -- page 11 comes during the pull, so a restored playlist needs one more read
    _ready(conn, "restore")
    _post(mid, "restore", action="restored")
    assert db.get_meta(conn, setup.REPULL_KEY) == "1" and _step(conn) == "others"
    monkeypatch.setattr(jobs, "active", lambda account_id=None: "snapshot")
    assert setup.tick(conn) is False  # the first pull is still running
    monkeypatch.setattr(jobs, "active", lambda account_id=None: None)
    db.set_meta(conn, "last_full_pull_at", _stamp())
    assert setup.wait_state(conn)["state"] == "starting"  # not ready: the refresh is owed
    stub_jobs.clear()
    kinds = []
    monkeypatch.setattr(snapshot, "start_refresh", lambda auto=False: kinds.append("refresh") or True)
    monkeypatch.setattr(snapshot, "start_full_pull", lambda: kinds.append("full") or True)
    assert setup.tick(conn) is True and kinds == ["refresh"]  # a refresh, never a second full pull
    assert db.get_meta(conn, setup.REPULL_KEY) is None
    assert setup.tick(conn) is False and kinds == ["refresh"]  # once
    assert setup.wait_state(conn)["state"] == "ready"


def test_the_repull_does_not_start_into_a_rate_limit(conn, stub_jobs):  # noqa: F811
    # source: onboarding-AD1 §9.3 -- "no back-off in the future"
    _ready(conn, "others")
    db.set_meta(conn, setup.REPULL_KEY, "1")
    db.set_meta(conn, "last_full_pull_at", _stamp())
    db.set_meta(conn, snapshot.AUTO_BACKOFF_KEY, (FROZEN_NOW.replace(hour=14)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert setup.tick(conn) is False and stub_jobs == []
    assert setup.wait_state(conn)["state"] == "rate_limited"


def test_continuing_page_11_without_restoring_takes_back_an_earlier_ask(mid, conn):
    # source: onboarding-AD1 §4.3 -- answering again overwrites the earlier answer
    _ready(conn, "restore")
    db.set_meta(conn, setup.REPULL_KEY, "1")
    conn.commit()
    _post(mid, "restore")
    conn.rollback()
    assert db.get_meta(conn, setup.REPULL_KEY) is None


def test_the_bar_measures_the_repull_while_it_runs(conn, monkeypatch):
    # source: onboarding-AD1 §9.2 -- the bar shows how far along what the page waits for is
    db.set_meta(conn, "last_full_pull_at", _stamp())
    monkeypatch.setattr(snapshot, "get_status", lambda: {"phase": "tracks", "run_done": 1, "run_total": 2})
    monkeypatch.setattr(jobs, "active", lambda account_id=None: "snapshot")
    assert setup.overall_fraction(conn) == pytest.approx(0.5)
    monkeypatch.setattr(jobs, "active", lambda account_id=None: None)
    assert setup.overall_fraction(conn) == pytest.approx(1.0)


def test_retry_is_taken_on_a_playlist_page_standing_in_for_the_wait(mid, conn):
    # source: onboarding-AD1 §9.2 -- Retry wherever the wait page shows
    _ready(conn, "catch_all")
    db.set_meta(conn, "setup_pull_starts", "2")
    conn.commit()
    _post(mid, "catch_all", action="retry")
    conn.rollback()
    assert db.get_meta(conn, "setup_pull_starts") == "0" and _step(conn) == "catch_all"


def test_page_13_asks_for_the_second_factor_before_the_secret_is_typed(app, mid, conn):
    # source: owner's call at AD1's verify; CLAUDE.md -- check before the form, so a secret is never typed twice
    _at(conn, "app_credentials")
    fresh = mid.get("/setup").get_data(as_text=True)
    assert "Confirm it's you" not in fresh and "<fieldset >" in fresh and 'form="setup-form"' in fresh
    with closing(auth_store.connect(app.extensions["auth"].settings.db_path)) as c:
        c.execute("UPDATE auth_sign_ins SET last_fresh_at = NULL")
        c.commit()
    stale = mid.get("/setup").get_data(as_text=True)
    assert "Confirm it&#39;s you before entering the secret." in stale or "Confirm it's you before entering the secret." in stale
    assert 'href="/account/fresh?next=/setup"' in stale and "<fieldset disabled>" in stale
    assert 'form="setup-form"' not in stale  # no app saved yet: nothing to continue with


def test_the_settings_app_form_asks_for_the_second_factor_first(app, client):
    # source: owner's call at AD1's verify; CLAUDE.md -- check before the form
    assert "Confirm it" not in client.get("/settings").get_data(as_text=True)
    with closing(auth_store.connect(app.extensions["auth"].settings.db_path)) as c:
        c.execute("UPDATE auth_sign_ins SET last_fresh_at = NULL")
        c.commit()
    page = client.get("/settings").get_data(as_text=True)
    assert 'href="/account/fresh?next=/settings"' in page and "<fieldset disabled>" in page


def test_the_no_export_path_goes_from_the_instructions_to_the_app_guide(mid, conn):
    # source: owner's call at AD1's verify -- the quiz comes after the connection, so page 8b leads to page 12
    setup.record_answer(conn, "have_export", "no")
    _at(conn, "request_export")
    _post(mid, "request_export")
    assert _step(conn) == "app_1"


def test_liked_songs_alone_is_not_the_list(conn):
    # source: owner's call at AD1's verify -- the playlist pages wait for the list; the pull writes Liked Songs' row near its end, apart from it
    builders.make_playlist(conn, snapshot.LIKED_PLAYLIST_ID, name="Liked Songs")
    conn.commit()
    assert setup.listed(conn) is False
    builders.make_playlist(conn, "p-one", name="One")
    assert setup.listed(conn) is True


def test_retry_before_the_connection_changes_nothing(mid, conn):
    # source: onboarding-AD1 §9.2 -- Retry belongs to the pull, which starts at page 14
    db.set_meta(conn, "setup_pull_starts", "2")
    _at(conn, "app_1")
    _post(mid, "app_1", action="retry")
    conn.rollback()
    assert db.get_meta(conn, "setup_pull_starts") == "2" and _step(conn) == "app_2"


def test_a_reopened_account_starts_page_20_from_its_own_generations(mid, conn):
    # source: onboarding-AD1 §4.4 -- reopening "deletes nothing"; found at AD1's verify, where Continue on page 20 removed every generation the pattern did not fit
    ids = _playlists(conn)
    generations.add_generation(conn, ids["v1.0.0"])
    generations.add_generation(conn, ids["Chill"])  # named outside the pattern
    db.set_meta(conn, "last_full_pull_at", _stamp())
    _at(conn, "generations")
    page = mid.get("/setup").get_data(as_text=True)
    assert set(re.findall(r'value="([^"]+)" id="p-\d+" checked', page)) == {ids["v1.0.0"], ids["Chill"]}
    _post(mid, "generations", pattern_choice="v#.#.#", playlist=[ids["v1.0.0"], ids["Chill"]])
    conn.rollback()
    assert {r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation")} == {ids["v1.0.0"], ids["Chill"]}


def test_the_time_zone_page_follows_how_long_and_saves_the_choice(mid, conn):
    # source: home-new-look-F.md §7 -- "Setup gains a page, time_zone, straight after how_long"
    _at(conn, "time_zone")
    assert setup.back_step(conn, "time_zone") == "how_long"
    _post(mid, "time_zone", zone="Europe/Paris")
    assert db.time_zone(conn) == "Europe/Paris" and _step(conn) == "have_export"


def test_the_time_zone_page_refuses_a_zone_it_does_not_know(mid, conn):
    # source: home-new-look-F.md §7 -- "An unknown zone is refused"
    _at(conn, "time_zone")
    _post(mid, "time_zone", zone="Mars/Olympus")
    assert _step(conn) == "time_zone" and db.get_meta(conn, "time_zone") is None
    assert _flashes(mid)


def test_settings_saves_a_time_zone_and_refuses_an_unknown_one(client, conn):
    # source: home-new-look-F.md §7 -- "/settings gets the same select in a card of its own"
    assert client.post("/settings/time-zone", data={"zone": "Europe/Paris"}).status_code == 302
    page = client.get("/settings").get_data(as_text=True)
    assert re.search(r'<option[^>]*value="Europe/Paris"[^>]*selected', page)
    assert client.post("/settings/time-zone", data={"zone": "Mars/Olympus"}).status_code == 400
    assert db.time_zone(conn) == "Europe/Paris"


def test_the_time_zone_page_offers_the_browsers_zone_only_before_one_is_saved(mid, conn):
    # source: home-new-look-F.md §7 -- the page starts from the browser's zone
    _at(conn, "time_zone")
    assert "data-detect" in mid.get("/setup").get_data(as_text=True)
    db.set_time_zone(conn, "Europe/Paris")
    conn.commit()
    assert "data-detect" not in mid.get("/setup").get_data(as_text=True)
