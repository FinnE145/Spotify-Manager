"""Automatic library refresh (docs/specs/everyone-settings-AE2.md §3): decides
*when* each connected account's library is refreshed and asks snapshot.py to do
it. Since AF1 (docs/specs/advanced-mode-AF1.md §7) the same tick also offers the
account's automatic round-trip to roundtrip.maybe_auto_start, on every tick that did
not start a refresh; roundtrip owns every condition of it, and this thread is what
makes it production-only. Not a job -- it never touches jobs.py's slot itself, it calls
snapshot.start_refresh() the way the Refresh button does, and so takes the
account's slot only for the run.

Production-only by construction, like the scrobbler: start() is called from
serve.py and nowhere else, so a dev checkout or a test never makes a Spotify
request nobody asked for (§9). Refresh only, never a full pull (D4), and never
for an account whose first pull has not completed (D11).

Everything about *when* is derived from the account's own rows and never
checkpointed: the next refresh is the last completed pull of any kind plus the
interval (D8). The only in-process state is the short holds below, which a
restart clears at the cost of at most one extra attempt."""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

import api_log
import db
import roundtrip
import scrobble
import snapshot
import spotify_client

logger = logging.getLogger("autorefresh")

META_KEY = "autorefresh_interval"

DEFAULT = "default"
OFF = "off"

_HOUR = 3600
# (key, label, seconds) in the order the select shows them. Default is every 12
# hours with the adaptive skip below; a fixed interval never skips (D1, D2).
CHOICES = [
    (DEFAULT, "Default", 12 * _HOUR),
    ("6h", "6 hours", 6 * _HOUR),
    ("12h", "12 hours", 12 * _HOUR),
    ("1d", "Daily", 24 * _HOUR),
    ("2d", "2 days", 48 * _HOUR),
    ("3d", "3 days", 72 * _HOUR),
    ("7d", "Weekly", 168 * _HOUR),
    (OFF, "Off", None),
]
_SECONDS = {key: seconds for key, _label, seconds in CHOICES}

# D2: Default skips a due refresh when the account already spent this many
# quota requests in the last 24 hours and a refresh completed under 24 hours
# ago -- so at most one skip in a row, and never more than a day between
# refreshes. A warning, not a setting: a per-deployment value would leave two
# accounts on different, unrecorded rules.
BUSY_REQUESTS_24H = 150

# D5: the slot was busy. Retry this long after the first attempt, then again
# this long after it; after that, wait for the next interval.
_BUSY_RETRIES_SECONDS = (5 * 60, 10 * 60)

# How often the one thread looks for accounts that are due.
_TICK_SECONDS = 60

# In-process, keyed by account id; every one is lost on restart, deliberately.
_running = False
_next = {}   # what the last visit decided: an ISO time, OFF or "waiting"
_hold = {}   # (set at, no attempt before): both datetimes
_busy = {}   # (first attempt, refusals so far) while the slot is busy

WAITING = "waiting"


def reset_state():
    """Returns the in-process state to its start-of-process value (the suite's
    per-test reset)."""
    global _running
    _running = False
    _next.clear()
    _hold.clear()
    _busy.clear()


def get_interval(conn):
    """The account's choice; an absent or unknown stored value is Default, so
    every account starts on it with no migration (D3)."""
    value = db.get_meta(conn, META_KEY)
    return value if value in _SECONDS else DEFAULT


def set_interval(conn, key):
    """The one writer. Raises ValueError for anything not in CHOICES. Does not
    commit."""
    if key not in _SECONDS:
        raise ValueError(key)
    db.set_meta(conn, META_KEY, key)


def start():
    """Spawns the daemon scheduler thread. Called only from serve.py."""
    global _running
    _running = True
    threading.Thread(target=_loop, daemon=True).start()


def next_refresh_at(account_id=None):
    """What the scheduler decided at its last visit to the account: an ISO time,
    "off" or "waiting"; None when no scheduler has seen the account in this
    process (always so on the laptop). The thread's account unless one is named."""
    if account_id is None:
        account_id = api_log.current_account()
    return _next.get(account_id)


def running_here():
    return _running


def _parse(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


def _iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def last_pull(conn):
    """The later of the two completion stamps, or None when no pull has ever
    completed (both are written only when a pull runs to its end)."""
    stamps = [
        _parse(db.get_meta(conn, key)) for key in ("last_refresh_at", "last_full_pull_at")
    ]
    stamps = [s for s in stamps if s is not None]
    return max(stamps) if stamps else None


def plan(conn, account_id, now):
    """("off", None), ("waiting", None) or ("at", moment): when the account is
    next due, with every hold applied."""
    key = get_interval(conn)
    if key == OFF:
        return OFF, None
    last = last_pull(conn)
    if last is None:
        return WAITING, None
    due = last + timedelta(seconds=_SECONDS[key])
    # D2: a busy account's due refresh waits until a day after its last one. No
    # separate "and the last one was under 24h ago" test: once it is, `last + 24h` is
    # already past and the refresh runs whatever the count (at most one skip in a row).
    if key == DEFAULT and now >= due and api_log.request_counts(conn)["last_24h"] > BUSY_REQUESTS_24H:
        due = last + timedelta(hours=24)
    backoff = _parse(db.get_meta(conn, snapshot.AUTO_BACKOFF_KEY))
    if backoff is not None:
        due = max(due, backoff)
    return "at", due


def _held(account_id, due, last):
    """`due` pushed out by the account's hold, unless a pull has completed since the
    hold was set: a hold stands in for a run that may never complete, and once one
    has, the plan already counts from it. Without that, a hold set under a longer
    interval outlived a change to a shorter one (found at Verify, 2026-12-12)."""
    entry = _hold.get(account_id)
    if entry is None:
        return due
    since, until = entry
    if last is not None and last >= since:
        del _hold[account_id]
        return due
    return max(due, until)


def _set_hold(account_id, now, until):
    # Whole seconds, like the completion stamps it is compared with: a run that
    # completes within the second it started must still end the hold.
    _hold[account_id] = (now.replace(microsecond=0), until)


def account_ids():
    return scrobble.account_ids()


def serve_due(now=None):
    """One pass over every account. One account's failure never stops the
    others -- nothing restarts the thread, so an exception escaping here would
    end automatic refresh for everyone, silently, for the life of the container."""
    now = now or datetime.now(timezone.utc)
    for account_id in account_ids():
        _serve(account_id, now)


def _serve(account_id, now):
    with api_log.as_account(account_id):
        try:
            conn = db.connect(account_id)
        except Exception as e:
            _record_error(account_id, e)
            return
        try:
            if not spotify_client.app_status(conn)["connected"]:
                _next.pop(account_id, None)
                return
            started = _visit_refresh(account_id, conn, now)
            if not started:
                # A tick that started a refresh has no completed pull to follow yet;
                # any other may be the first one after a pull finished (§7).
                roundtrip.maybe_auto_start(conn, now)
        except Exception as e:
            _record_error(account_id, e)
        finally:
            conn.close()


def _visit_refresh(account_id, conn, now):
    """The refresh half of one visit. True only if it started a refresh."""
    state, due = plan(conn, account_id, now)
    if state != "at":
        _next[account_id] = state
        _busy.pop(account_id, None)
        return False
    if now < due:
        # Not due on its own account: nothing that was counting
        # refusals is still true.
        _busy.pop(account_id, None)
    due = _held(account_id, due, last_pull(conn))
    _next[account_id] = _iso(due)
    if now >= due:
        return _attempt(account_id, conn, now)
    return False


def _attempt(account_id, conn, now):
    interval = timedelta(seconds=_SECONDS[get_interval(conn)])
    if snapshot.start_refresh(auto=True):
        _busy.pop(account_id, None)
        # A run that does not complete leaves `last` where it was, which would
        # leave the account due on the next tick: one try per interval.
        _set_hold(account_id, now, now + interval)
        _next[account_id] = _iso(now + interval)
        return True
    first, refusals = _busy.get(account_id, (now, 0))
    refusals += 1
    if refusals <= len(_BUSY_RETRIES_SECONDS):
        _busy[account_id] = (first, refusals)
        until = first + timedelta(seconds=_BUSY_RETRIES_SECONDS[refusals - 1])
    else:
        _busy.pop(account_id, None)
        until = first + interval
    _set_hold(account_id, first, until)
    _next[account_id] = _iso(until)
    return False


def _loop():
    # Set once for the thread's lifetime; a contextvar set on the main thread
    # would not be seen here.
    api_log.api_context.set("autorefresh")
    while True:
        try:
            serve_due()
        except Exception:
            logger.exception("autorefresh pass failed")
        time.sleep(_TICK_SECONDS)


def _record_error(account_id, exc):
    """Best-effort, on a fresh connection (the one that raised may be the
    problem), and it swallows its own failures: the point is that the thread
    survives. Names the exception's class only, never its text."""
    logger.warning("autorefresh for account %s failed: %s", account_id, type(exc).__name__)
    try:
        conn = db.connect(account_id)
        try:
            snapshot.record_auto_failure(conn, f"scheduler error ({type(exc).__name__})")
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def banner(conn):
    """The standing banner for the page shell (§4.2) or None: the failed one, or
    the account is connected, automatic refresh is on and no pull has ever
    completed. Neither is dismissible; each clears itself with its condition."""
    failed_at = db.get_meta(conn, snapshot.AUTO_FAILED_AT_KEY)
    if failed_at:
        return {
            "kind": "failed",
            "reason": db.get_meta(conn, snapshot.AUTO_FAILED_ERROR_KEY) or "unknown error",
            "at": failed_at,
        }
    if (
        get_interval(conn) != OFF
        and last_pull(conn) is None
        and spotify_client.app_status(conn)["connected"]
    ):
        return {"kind": "waiting"}
    return None


def page_status(conn, account_id, now=None):
    """What the Playlists and Library pulls pages' status line shows (§3.3): "not_running" while this
    process has no scheduler for the account (a dev checkout), "off", "waiting"
    or "at" with the time, plus the standing failure when there is one.

    Normally the scheduler's own answer from its last visit. Within one tick of a
    completed pull it is worked out from the stored times instead (owner's call,
    2026-12-11): the scheduler has not looked again yet, and the line would show the
    time the pull just replaced. Only for that minute, so if the two ever disagreed the
    page would be wrong for a minute at most, never for longer."""
    entry = next_refresh_at(account_id)
    now = now or datetime.now(timezone.utc)
    last = last_pull(conn)
    if entry is not None and last is not None and now - last < timedelta(seconds=_TICK_SECONDS):
        state, due = plan(conn, account_id, now)
        entry = _iso(due) if state == "at" else state
    if entry is None:
        state, at = "not_running", None
    elif entry in (OFF, WAITING):
        state, at = entry, None
    else:
        state, at = "at", entry
    return {
        "state": state,
        "at": at,
        "failed_at": db.get_meta(conn, snapshot.AUTO_FAILED_AT_KEY),
        "failed_error": db.get_meta(conn, snapshot.AUTO_FAILED_ERROR_KEY),
    }
