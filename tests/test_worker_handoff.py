"""The coalescing workers' exit window (accounts-AB2.md Verify).

Each of the three background workers -- scoring's recompute, decisions' build and the
server's auto-group -- decides to exit under its lock and used to lower its `alive`
flag only later, in a `finally` that also cleared `pending`. An ask landing between
the two saw a live worker, left its flag for it, and had the `finally` clear it: work
asked for and never done. Nothing re-asks for an auto-group run, so for it the loss
lasted until the next job ended.

Timing can't be relied on to hit that window, so each test puts the ask in it: the
worker's lock is wrapped so the ask runs right after the release that follows the
exit decision. Thread starts are recorded, never run.
"""

import threading

import pytest

import api_log
import canonical_autogroup
import conftest
import decisions
import scoring

A = conftest.TEST_ACCOUNT_ID


class _AskOnFirstRelease:
    """A lock that runs `ask` once, just after its first release."""

    def __init__(self, ask):
        self._lock = threading.Lock()
        self._ask = ask

    def __enter__(self):
        self._lock.acquire()
        return self

    def __exit__(self, *exc):
        self._lock.release()
        ask, self._ask = self._ask, None
        if ask is not None:
            ask()
        return False

    def acquire(self, *a, **k):
        return self._lock.acquire(*a, **k)

    def release(self):
        self.__exit__()


@pytest.fixture
def spawned(monkeypatch):
    started = []

    class RecordingThread:
        def __init__(self, target=None, args=(), daemon=None):
            self.target = target

        def start(self):
            started.append(self.target)

    for module in (canonical_autogroup, decisions, scoring):
        monkeypatch.setattr(module.threading, "Thread", RecordingThread)
    return started


def test_an_auto_group_ask_in_the_exit_window_starts_a_worker(monkeypatch, spawned):
    # source: accounts-AB2.md §9.5 -- every ask after new tracks gets a run
    monkeypatch.setattr(canonical_autogroup, "request_run", conftest.REAL_REQUEST_RUN)
    monkeypatch.setattr(canonical_autogroup, "_lock", _AskOnFirstRelease(canonical_autogroup.request_run))
    canonical_autogroup._alive, canonical_autogroup._pending = True, False  # a worker about to find nothing

    canonical_autogroup._worker()

    assert spawned == [canonical_autogroup._worker]
    assert canonical_autogroup._pending is True and canonical_autogroup._alive is True


def test_a_build_ask_in_the_exit_window_starts_a_worker(conn, monkeypatch, spawned):
    # source: accounts-AB2.md §9.2 -- an account whose built version is behind rebuilds
    monkeypatch.setattr(decisions, "request_build", conftest.REAL_REQUEST_BUILD)
    state = decisions._state(A)

    def ask():
        with api_log.as_account(A):
            decisions.request_build()

    state.lock = _AskOnFirstRelease(ask)
    state.alive, state.pending = True, False

    decisions._worker(A)

    assert spawned == [decisions._worker]
    assert state.pending is True and state.alive is True
    state.pending = state.alive = False  # the recorded thread never ran


def test_a_recompute_ask_in_the_exit_window_starts_a_worker(conn, monkeypatch, spawned):
    # source: async-recompute-N.md §3.4 -- a commit during a pass is absorbed by one
    # more pass, never dropped
    monkeypatch.setattr(scoring, "request_recompute", conftest.REAL_REQUEST_RECOMPUTE)
    state = scoring._state(A)

    def ask():
        with api_log.as_account(A):
            scoring.request_recompute()

    state.worker_lock = _AskOnFirstRelease(ask)
    state.worker_alive, state.worker_pending = True, False

    scoring._worker(A)

    assert spawned == [scoring._worker]
    assert state.worker_pending is True and state.worker_alive is True
    state.worker_pending = state.worker_alive = False  # the recorded thread never ran
