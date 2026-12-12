"""One background job at a time *per account*: the single lock, the active-job
name for each account, and the status/event-log plumbing all four jobs share.

Symr runs four long jobs -- the snapshot pull, the play-history import, the
foreign-track round-trip and the album backfill -- and an account may run exactly
one at a time: they all write that account's file, and three of them spend the same
Spotify request budget. Since AB2 (docs/specs/accounts-AB2.md §4, D4) every account
has a slot of its own, so one person's hour-long pull blocks nobody else; two
accounts' jobs share only the catalog, whose writes are serialized by the
connections themselves (db.py's IMMEDIATE transactions). Claiming a slot is one
atomic check-and-set under one lock, so there is no lock ordering, no deadlock, and
no window in which two starters both see "nothing running". (The modules previously
each held their own lock and checked the other's status without one, which raced.)

*Which* account is the thread's: `api_log.account_context`, set by a request's hook
and by try_start's thread, never a module global -- a pull for one account and a
page load for another run at the same moment."""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from spotipy.exceptions import SpotifyException

import api_log

logger = logging.getLogger("jobs")

# The one lock and the job slots.
_lock = threading.Lock()
_active = {}  # account id -> "snapshot" | "history_import" | "roundtrip" | "backfill"
_stop_requested = set()  # account ids whose running job has been asked to wind up

# Entries kept in a JobStatus event log. Old entries drop off the front, so
# the status payload stays small however long a run goes.
_LOG_LIMIT = 200

# A rate-limit wait this short is routine (Spotify's rolling 30s window) and
# safe to sleep through; anything longer means an app-level quota is
# exhausted, and we fail fast instead of blocking the background thread.
_SHORT_WAIT_LIMIT_SECONDS = 30


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# -- The job slot -------------------------------------------------


def active(account_id=None):
    """The name of the account's running job, or None. The thread's account
    unless one is named."""
    if account_id is None:
        account_id = api_log.current_account()
    with _lock:
        return _active.get(account_id)


def active_accounts():
    """Every account that has a job running right now, for the shutdown drain and
    for the checks that must not look at one account's slot only."""
    with _lock:
        return sorted(_active)


def try_start(name, target, *args, after=None):
    """Claims the thread's account's job slot and spawns the daemon thread, or
    returns False if that account's slot is held. The slot is released in a
    finally, so a job that crashes can never wedge the app.

    `after(result)`, if given, runs in the job's own thread once the slot is free,
    with what `target` returned -- and not at all if `target` raised. It exists
    because a job cannot start another from inside itself (it still holds the slot),
    and is the one place a job's end starts a job: the history import's start of an
    automatic round-trip (docs/specs/advanced-mode-AF1.md §7). A failure in it is
    logged and goes no further."""
    account_id = api_log.current_account()
    with _lock:
        if account_id in _active:
            return False
        _active[account_id] = name
        # A stop asked for during the previous run must not kill this one
        # before it starts.
        _stop_requested.discard(account_id)

    def run():
        # A fresh thread gets its own contextvars Context by construction, so
        # this can't race a concurrent page-load request's own label (see
        # api_log.api_context) -- and it is where the job learns whose it is.
        api_log.account_context.set(account_id)
        api_log.api_context.set(name)
        result = None
        try:
            result = target(*args)
        finally:
            with _lock:
                _active.pop(account_id, None)
            # Every job can add catalog tracks, so the server's auto-group looks
            # again once the slot is free (accounts-AB2.md §9.5). Imported here:
            # canonical_autogroup reaches this module through scoring.
            import canonical_autogroup

            canonical_autogroup.request_run()
        # Only reached when the target returned: a raise leaves run() above.
        if after is not None:
            try:
                after(result)
            except Exception:
                logger.exception("after-hook of the %s job failed", name)

    threading.Thread(target=run, daemon=True).start()
    return True


def request_stop(name):
    """Asks the account's named job to wind up, and returns False if it isn't the
    one running. Takes the name for the same reason try_start does: the caller
    must not be able to stop a job it didn't mean to, and checking
    `active() == name` outside this lock leaves a gap between the check and
    the set.

    Cooperative, never a kill: the job checks stop_requested() at its own safe
    points and exits through its normal stopped-early path with everything
    committed. Interrupting a job mid-write is exactly how a half-written
    batch would be misattributed."""
    account_id = api_log.current_account()
    with _lock:
        if _active.get(account_id) != name:
            return False
        _stop_requested.add(account_id)
        return True


def stop_requested():
    account_id = api_log.current_account()
    with _lock:
        return account_id in _stop_requested


_DRAIN_POLL_SECONDS = 0.05


def drain(timeout=40):
    """Asks every account's running job to stop and waits for the slots to clear
    -- the container's graceful-shutdown path (serve.py's SIGTERM handler).
    Cooperative like request_stop: never kills anything, so a job that
    ignores the flag just times out and Docker's SIGKILL is the backstop.

    Polls a fixed number of times rather than against a time.monotonic()
    deadline: the test suite runs every test under a frozen clock
    (freezegun), which would make a monotonic-based deadline never arrive.
    time.sleep is not frozen, so a fixed count of real sleeps is the form of
    timeout that survives that (conftest.py's _background_threads_settled
    faces the identical constraint).

    Returns True once every slot is clear (immediately if nothing was running),
    False if they didn't clear within timeout.
    """
    with _lock:
        if not _active:
            return True
        # Every running account, not just the thread's: this is called from the
        # signal handler, which belongs to no account.
        _stop_requested.update(_active)
    attempts = max(1, int(timeout / _DRAIN_POLL_SECONDS))
    for _ in range(attempts):
        if not active_accounts():
            return True
        time.sleep(_DRAIN_POLL_SECONDS)
    return not active_accounts()


def reset_slots():
    """Clears every slot and stop flag: for a test's start and end, nothing else."""
    global _active, _stop_requested
    with _lock:
        _active = {}
        _stop_requested = set()


# -- Spotify calls -------------------------------------------------


class RateLimited(Exception):
    def __init__(self, retry_after_seconds):
        self.retry_after_seconds = retry_after_seconds
        self.retry_at = (
            datetime.now(timezone.utc) + timedelta(seconds=retry_after_seconds)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        super().__init__(f"Rate limited by Spotify — retry after {self.retry_at}")


def call(status, fn, *args, **kwargs):
    """Calls a Spotipy method, retrying once through a short rate-limit wait
    but raising RateLimited on a long one instead of blocking.

    Every Spotify request a job makes goes through here, counted into that
    job's own status, which is what makes the run's request counter a single
    increment. A 429 retry counts too -- it really did hit the API."""
    for attempt in range(2):
        status.count_request()
        try:
            return fn(*args, **kwargs)
        except SpotifyException as e:
            if e.http_status != 429:
                raise
            retry_after = int(e.headers.get("Retry-After", 1))
            if retry_after > _SHORT_WAIT_LIMIT_SECONDS or attempt == 1:
                raise RateLimited(retry_after) from e
            time.sleep(retry_after)
    raise AssertionError("unreachable")


# -- Per-job status -------------------------------------------------


class JobStatus:
    """A job's progress fields plus its event log, behind one lock.

    Progress fields stay per-job (playlists vs files vs batches genuinely
    differ) and are declared as the defaults a reset() returns to."""

    def __init__(self, name, account_id=None, **default_fields):
        self._name = name
        self._account_id = account_id
        self._lock = threading.Lock()
        self._defaults = default_fields
        self._fields = self._fresh()
        self._log = []

    def _fresh(self):
        # Lists are copied, not shared: without this a reset() would hand
        # back the very list the previous run appended to.
        return {
            key: (list(value) if isinstance(value, list) else value)
            for key, value in self._defaults.items()
        }

    def set(self, **kwargs):
        with self._lock:
            self._fields.update(kwargs)

    def reset(self, **kwargs):
        with self._lock:
            self._fields = self._fresh()
            self._fields.update(kwargs)
            self._log = []

    def get(self):
        with self._lock:
            status = dict(self._fields)
            status["log"] = list(self._log)
        # Derived rather than stored, so there is exactly one source of truth
        # for whether the job is live. The terminal fields (phase,
        # finished_at, error, action) do stay in the dict, so a page that
        # reloads after a run still renders its outcome.
        status["running"] = active(self._account_id) == self._name
        return status

    def log(self, message):
        """Appends one short line to the live feed. A monitoring feed, not a
        debug log -- keep entries to one line each."""
        with self._lock:
            self._log.append({"ts": now_iso(), "message": message})
            del self._log[:-_LOG_LIMIT]

    def add(self, **deltas):
        """Increments running totals in place. Lets a job keep its counters in
        one place instead of tallying locally and mirroring them in."""
        with self._lock:
            for key, delta in deltas.items():
                self._fields[key] = self._fields.get(key, 0) + delta

    def count_request(self):
        self.add(requests=1)

    def append(self, field, value, limit=None):
        with self._lock:
            items = self._fields[field]
            items.append(value)
            if limit is not None:
                del items[:-limit]


class AccountStatus:
    """One JobStatus per account behind the same methods, so a job module keeps
    writing `_status.set(...)` and the thread's own account's record is the one it
    changes. A job's status page is for that account alone: nothing here can show
    one account another's progress, errors or event log."""

    def __init__(self, name, **default_fields):
        self._name = name
        self._defaults = default_fields
        self._by_account = {}
        self._guard = threading.Lock()

    def _current(self):
        account_id = api_log.current_account()
        with self._guard:
            status = self._by_account.get(account_id)
            if status is None:
                status = self._by_account[account_id] = JobStatus(
                    self._name, account_id, **self._defaults)
            return status

    def reset_all(self):
        with self._guard:
            self._by_account.clear()

    def set(self, **kwargs):
        self._current().set(**kwargs)

    def reset(self, **kwargs):
        self._current().reset(**kwargs)

    def get(self):
        return self._current().get()

    def log(self, message):
        self._current().log(message)

    def add(self, **deltas):
        self._current().add(**deltas)

    def count_request(self):
        self._current().count_request()

    def append(self, field, value, limit=None):
        self._current().append(field, value, limit)
