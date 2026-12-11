"""Automatic library refresh (docs/specs/everyone-settings-AE2.md §3, §4.2, §9)."""

import os
from datetime import timedelta

import pytest

import api_log
import autorefresh
import conftest
import db
import jobs
import snapshot
import spotify_client
from conftest import FROZEN_NOW

A = conftest.TEST_ACCOUNT_ID
B = 2
HERE = os.path.dirname(os.path.dirname(__file__))


def _iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _connect(conn, last_refresh_ago=None, full_pull_ago=None, interval=None):
    """The account has an app and a token, and its completed pulls were this long ago."""
    spotify_client.set_app(conn, "cid", "secret")
    conn.execute("UPDATE spotify_app SET token_enc = 'x' WHERE id = 1")
    if last_refresh_ago is not None:
        db.set_meta(conn, "last_refresh_at", _iso(FROZEN_NOW - last_refresh_ago))
    if full_pull_ago is not None:
        db.set_meta(conn, "last_full_pull_at", _iso(FROZEN_NOW - full_pull_ago))
    if interval is not None:
        autorefresh.set_interval(conn, interval)
    conn.commit()


def _requests(conn, n, host="api.spotify.com"):
    for _ in range(n):
        conn.execute(
            "INSERT INTO api_request (ts, host, method, path, status) VALUES (?, ?, 'GET', '/v1/x', 200)",
            (_iso(FROZEN_NOW - timedelta(hours=1)), host),
        )
    conn.commit()


@pytest.fixture
def started(monkeypatch):
    """Replaces the slot with a recorder: (account, auto) per attempt, and each call
    answers the next of `results` (True once they run out)."""
    calls = []
    results = []

    def fake(auto=False):
        calls.append((api_log.current_account(), auto))
        return results.pop(0) if results else True

    monkeypatch.setattr(snapshot, "start_refresh", fake)
    monkeypatch.setattr(autorefresh, "account_ids", lambda: [A])
    fake.calls, fake.results = calls, results
    return fake


def _pass(at=FROZEN_NOW):
    autorefresh.serve_due(at)


# -- Production only (§9) --------------------------------------------------------------


def test_only_serve_py_starts_the_scheduler():
    # source: everyone-settings-AE2.md Tests -- "autorefresh.start is referenced by
    # serve.py and nothing else"
    callers = []
    for dirpath, dirnames, filenames in os.walk(HERE):
        dirnames[:] = [d for d in dirnames if d not in ("venv", ".git", "tests", "node_modules", "data")]
        for name in filenames:
            if name.endswith(".py") and "autorefresh.start(" in open(os.path.join(dirpath, name)).read():
                callers.append(name)
    assert callers == ["serve.py"]


def test_creating_the_app_starts_no_scheduler(monkeypatch, fake_spotify):
    # source: everyone-settings-AE2.md Tests -- "create_app() starts no thread that makes requests"
    import app as app_module
    monkeypatch.setattr(autorefresh, "start", lambda: pytest.fail("started by create_app"))
    app_module.create_app()
    assert autorefresh.running_here() is False


# -- When an account is due (§3.2) -----------------------------------------------------


@pytest.mark.parametrize(
    "ago, due",
    [(timedelta(hours=11, minutes=59), False), (timedelta(hours=12, minutes=1), True)],
)
def test_due_is_the_last_pull_plus_the_interval(conn, started, ago, due):
    # source: everyone-settings-AE2.md Tests -- "11h59m old on 12 hours must not be due,
    # and at 12h01m must be"
    _connect(conn, last_refresh_ago=ago, interval="12h")
    _pass()
    assert started.calls == ([(A, True)] if due else [])


def test_the_later_of_the_two_completion_stamps_counts(conn, started):
    # source: everyone-settings-AE2.md §3.2 -- "last is the later of last_refresh_at and
    # last_full_pull_at" (D8: a manual one counts too)
    _connect(conn, last_refresh_ago=timedelta(hours=30), full_pull_ago=timedelta(hours=1), interval="12h")
    _pass()
    assert started.calls == []
    _connect(conn, last_refresh_ago=timedelta(hours=1), full_pull_ago=timedelta(hours=30))
    _pass()
    assert started.calls == []


def test_off_is_never_due(conn, started):
    # source: everyone-settings-AE2.md §3.2 -- "Off is never due"
    _connect(conn, last_refresh_ago=timedelta(days=30), interval="off")
    _pass()
    assert started.calls == []
    assert autorefresh.next_refresh_at(A) == "off"


def test_an_account_that_never_completed_a_pull_is_never_due_and_shows_the_banner(conn, started):
    # source: everyone-settings-AE2.md D11 / §4.2 -- waits for the first pull, with a banner
    _connect(conn)
    _pass()
    assert started.calls == []
    assert autorefresh.next_refresh_at(A) == "waiting"
    assert autorefresh.banner(conn) == {"kind": "waiting"}
    autorefresh.set_interval(conn, "off")
    assert autorefresh.banner(conn) is None


def test_an_unconnected_account_is_skipped_and_has_no_banner(conn, started):
    # source: everyone-settings-AE2.md §3.2 -- visits each account that has a Spotify connection
    spotify_client.set_app(conn, "cid", "secret")
    db.set_meta(conn, "last_refresh_at", _iso(FROZEN_NOW - timedelta(days=9)))
    conn.commit()
    _pass()
    assert started.calls == [] and autorefresh.banner(conn) is None


def test_the_setting_defaults_and_refuses_unknown_values(conn):
    # source: everyone-settings-AE2.md §3.1 -- absent means Default; one writer
    assert autorefresh.get_interval(conn) == "default"
    db.set_meta(conn, autorefresh.META_KEY, "yearly")
    assert autorefresh.get_interval(conn) == "default"
    with pytest.raises(ValueError):
        autorefresh.set_interval(conn, "yearly")


@pytest.mark.parametrize(
    "key, hours", [("6h", 6), ("1d", 24), ("2d", 48), ("3d", 72), ("7d", 168), ("default", 12)]
)
def test_every_interval_is_due_at_exactly_its_length(conn, started, key, hours):
    # source: everyone-settings-AE2.md D1 -- 6h / 12h / daily / 2 days / 3 days / weekly
    _connect(conn, last_refresh_ago=timedelta(hours=hours) - timedelta(minutes=1), interval=key)
    _pass()
    assert started.calls == []
    _connect(conn, last_refresh_ago=timedelta(hours=hours) + timedelta(minutes=1))
    _pass()
    assert started.calls == [(A, True)]


# -- Default's skip (D2) ---------------------------------------------------------------


def test_default_skips_a_due_refresh_when_the_account_was_busy_and_holds_it_to_24h(conn, started):
    # source: everyone-settings-AE2.md Tests -- "over 150 requests in 24h and a refresh 12h
    # ago -> skipped, held to last + 24h; at that time it runs even with the count over 150"
    _connect(conn, last_refresh_ago=timedelta(hours=12, minutes=1))
    _requests(conn, 151)
    _pass()
    assert started.calls == []
    assert autorefresh.next_refresh_at(A) == _iso(FROZEN_NOW - timedelta(hours=12, minutes=1) + timedelta(hours=24))
    later = FROZEN_NOW + timedelta(hours=12)
    _pass(later)
    assert started.calls == [(A, True)]


def test_a_busy_account_that_is_not_yet_due_keeps_its_12_hour_schedule(conn, started):
    # source: everyone-settings-AE2.md D2 -- the skip decides "a due refresh"; before it is due the
    # schedule is 12h, so a count that falls by then is not held to 24h
    _connect(conn, last_refresh_ago=timedelta(hours=11))
    _requests(conn, 400)
    _pass()
    assert started.calls == []
    assert autorefresh.next_refresh_at(A) == _iso(FROZEN_NOW + timedelta(hours=1))


def test_default_runs_at_150_requests_and_a_fixed_interval_never_skips(conn, started):
    # source: everyone-settings-AE2.md Tests -- "150 or fewer -> runs; a fixed 12-hour
    # interval with the count over 150 -> runs"
    _connect(conn, last_refresh_ago=timedelta(hours=13))
    _requests(conn, 150)
    _pass()
    assert started.calls == [(A, True)]
    started.calls.clear()
    autorefresh._hold.clear()
    _requests(conn, 50)
    autorefresh.set_interval(conn, "12h")
    conn.commit()
    _pass()
    assert started.calls == [(A, True)]


def test_only_quota_requests_count_towards_the_skip(conn, started):
    # source: everyone-settings-AE2.md Tests -- "a token refresh row must not tip it"
    _connect(conn, last_refresh_ago=timedelta(hours=13))
    _requests(conn, 100)
    _requests(conn, 100, host="accounts.spotify.com")
    _pass()
    assert started.calls == [(A, True)]


# -- A busy slot (D5) ------------------------------------------------------------------


def test_a_busy_slot_is_retried_at_5_and_10_minutes_and_then_runs(conn, started):
    # source: everyone-settings-AE2.md Tests -- "two refusals then a start -> the refresh ran
    # on the third try"
    _connect(conn, last_refresh_ago=timedelta(hours=13), interval="12h")
    started.results[:] = [False, False, True]
    _pass()
    _pass(FROZEN_NOW + timedelta(minutes=4, seconds=59))
    assert len(started.calls) == 1
    _pass(FROZEN_NOW + timedelta(minutes=5))
    _pass(FROZEN_NOW + timedelta(minutes=9, seconds=59))
    assert len(started.calls) == 2
    _pass(FROZEN_NOW + timedelta(minutes=10))
    assert len(started.calls) == 3


def test_three_refusals_wait_one_interval_from_the_first_attempt(conn, started):
    # source: everyone-settings-AE2.md Tests -- "three refusals -> nothing until one interval
    # after the first attempt"
    _connect(conn, last_refresh_ago=timedelta(hours=13), interval="6h")
    started.results[:] = [False, False, False]
    for minutes in (0, 5, 10):
        _pass(FROZEN_NOW + timedelta(minutes=minutes))
    assert len(started.calls) == 3
    _pass(FROZEN_NOW + timedelta(hours=5, minutes=59))
    assert len(started.calls) == 3
    _pass(FROZEN_NOW + timedelta(hours=6))
    assert len(started.calls) == 4


def test_a_started_run_is_not_started_again_on_the_next_tick(conn, started):
    # source: everyone-settings-AE2.md §3.2 -- one try per interval for a run that has not completed
    _connect(conn, last_refresh_ago=timedelta(hours=13), interval="12h")
    _pass()
    _pass(FROZEN_NOW + timedelta(minutes=1))
    assert started.calls == [(A, True)]


# -- Rate limited (§3.2) ---------------------------------------------------------------


def test_a_stored_back_off_holds_every_attempt_and_survives_a_fresh_process(conn, started):
    # source: everyone-settings-AE2.md Tests -- "no start_refresh before it; survives a
    # fresh module state (persisted)"
    _connect(conn, last_refresh_ago=timedelta(hours=13), interval="12h")
    db.set_meta(conn, snapshot.AUTO_BACKOFF_KEY, _iso(FROZEN_NOW + timedelta(hours=20)))
    conn.commit()
    autorefresh.reset_state()
    _pass()
    assert started.calls == []
    _pass(FROZEN_NOW + timedelta(hours=19, minutes=59))
    assert started.calls == []
    _pass(FROZEN_NOW + timedelta(hours=20))
    assert started.calls == [(A, True)]


def test_a_run_that_ends_rate_limited_stores_the_retry_after(conn, fake_spotify, monkeypatch):
    # source: everyone-settings-AE2.md §3.2 -- "stores meta.autorefresh_backoff_until from its
    # Retry-After", and an automatic run also leaves the standing failure
    def limited(*a, **k):
        raise jobs.RateLimited(7200)

    monkeypatch.setattr(snapshot, "_sync_playlists_and_get_targets", limited)
    snapshot._run_pull(False, True)
    assert db.get_meta(conn, snapshot.AUTO_BACKOFF_KEY) == _iso(FROZEN_NOW + timedelta(hours=2))
    assert "rate limit" in db.get_meta(conn, snapshot.AUTO_FAILED_ERROR_KEY)


def test_the_scheduler_only_ever_asks_for_a_refresh(conn, monkeypatch):
    # source: everyone-settings-AE2.md D4 -- refresh only, never a full pull
    seen = []
    monkeypatch.setattr(jobs, "try_start", lambda name, target, *args: seen.append((target, args)) or True)
    monkeypatch.setattr(autorefresh, "account_ids", lambda: [A])
    _connect(conn, last_refresh_ago=timedelta(hours=13))
    _pass()
    assert seen == [(snapshot._run_pull, (False, True))]


# -- The outcome and the banner (D9) ---------------------------------------------------


def test_an_aborted_automatic_run_leaves_a_failure_and_a_completed_manual_one_clears_it(conn, fake_spotify, monkeypatch):
    # source: everyone-settings-AE2.md Tests -- "an aborted automatic run sets the failure keys
    # ...; a completed manual refresh clears them"
    def broken(*a, **k):
        raise RuntimeError("secret detail that must not be shown")

    real = snapshot._sync_playlists_and_get_targets
    monkeypatch.setattr(snapshot, "_sync_playlists_and_get_targets", broken)
    snapshot._run_pull(False, True)
    assert db.get_meta(conn, snapshot.AUTO_FAILED_AT_KEY) == jobs.now_iso()
    assert db.get_meta(conn, snapshot.AUTO_FAILED_ERROR_KEY) == "unexpected error (RuntimeError)"

    monkeypatch.setattr(snapshot, "_sync_playlists_and_get_targets", real)
    snapshot._run_pull(False)
    assert db.get_meta(conn, snapshot.AUTO_FAILED_AT_KEY) is None
    assert db.get_meta(conn, snapshot.AUTO_FAILED_ERROR_KEY) is None


def test_a_failing_manual_run_leaves_no_standing_failure(conn, fake_spotify, monkeypatch):
    # source: everyone-settings-AE2.md §3.2 -- only an automatic run's abort is the banner's
    monkeypatch.setattr(snapshot, "_sync_playlists_and_get_targets", lambda *a, **k: 1 / 0)
    snapshot._run_pull(False)
    assert db.get_meta(conn, snapshot.AUTO_FAILED_AT_KEY) is None


def test_a_playlist_failing_inside_a_run_is_not_a_failure_of_the_run(conn, fake_spotify, monkeypatch):
    # source: everyone-settings-AE2.md §3.2 -- "A playlist that fails inside the run ... is
    # not a failure of the run"
    fake_spotify.add_playlist("p1", "One")

    def boom(*a, **k):
        raise RuntimeError("403")

    monkeypatch.setattr(snapshot, "_pull_playlist_tracks", boom)
    snapshot._run_pull(False, True)
    assert db.get_meta(conn, snapshot.AUTO_FAILED_AT_KEY) is None
    assert db.get_meta(conn, "last_refresh_at") == jobs.now_iso()


def test_the_failure_banner_shows_on_a_page_and_on_an_account_page(client, conn):
    # source: everyone-settings-AE2.md Tests -- "the banner renders on a page and on an account page"
    _connect(conn, last_refresh_ago=timedelta(hours=1))
    snapshot.record_auto_failure(conn, "Spotify answered 403")
    conn.commit()
    for path in ("/settings", "/account"):
        page = client.get(path).get_data(as_text=True)
        assert "Automatic refresh failed: Spotify answered 403" in page, path
    snapshot._clear_auto_failure(conn)
    conn.commit()
    assert "Automatic refresh failed" not in client.get("/settings").get_data(as_text=True)


def test_the_waiting_banner_shows_on_a_page_and_on_an_account_page(client, conn, monkeypatch):
    # source: everyone-settings-AE2.md §4.2 -- the waiting banner, on both shells
    import app as app_module
    spotify_client.set_app(conn, "cid", "secret")
    conn.execute("UPDATE spotify_app SET token_enc = 'x' WHERE id = 1")
    conn.commit()
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: object())
    for path in ("/settings", "/account"):
        assert "Automatic refresh starts after your first library pull." in client.get(path).get_data(as_text=True), path


# -- Accounts are isolated (§9) --------------------------------------------------------


def test_one_accounts_schedule_failure_and_requests_leave_another_untouched(conn, monkeypatch):
    # source: everyone-settings-AE2.md Tests -- "account A's failure, hold and count leave
    # account B due and bannerless"
    calls = []
    monkeypatch.setattr(snapshot, "start_refresh", lambda auto=False: calls.append(api_log.current_account()) or True)
    monkeypatch.setattr(autorefresh, "account_ids", lambda: [A, B])
    _connect(conn, last_refresh_ago=timedelta(hours=13))
    _requests(conn, 400)
    snapshot.record_auto_failure(conn, "Spotify answered 403")
    db.set_meta(conn, snapshot.AUTO_BACKOFF_KEY, _iso(FROZEN_NOW + timedelta(days=1)))
    conn.commit()
    other = db.connect(B)
    try:
        _connect(other, last_refresh_ago=timedelta(hours=13))
        _pass()
        assert calls == [B]
        assert autorefresh.banner(other) is None
    finally:
        other.close()


def test_one_accounts_error_never_stops_the_pass(conn, monkeypatch):
    # source: everyone-settings-AE2.md §3.2 -- "one account's failure is recorded for that
    # account and never stops the others or the thread"
    calls = []
    real = db.connect

    def flaky(account_id):
        if account_id == A:
            raise RuntimeError("database is locked")
        return real(account_id)

    monkeypatch.setattr(snapshot, "start_refresh", lambda auto=False: calls.append(api_log.current_account()) or True)
    monkeypatch.setattr(autorefresh, "account_ids", lambda: [A, B])
    other = real(B)
    try:
        _connect(other, last_refresh_ago=timedelta(hours=13))
        monkeypatch.setattr(db, "connect", flaky)
        _pass()
    finally:
        other.close()
    assert calls == [B]
