"""The error log onboarding keeps, and "Report a problem" (docs/specs/onboarding-AD1.md §14).

Owns `problem_log` in the catalog and nothing else: it is the one writer and the one
reader. No Flask, so every function is callable against a fixture catalog.

**`record` never raises**: it is called from a page that is already reporting a failure,
and from a background thread, and a second failure there would hide the first. It opens
its own short connection to the catalog rather than using the account's, so a write lock
held by the caller can neither be waited on nor held across.

**What is stored is ours, never theirs**: `describe` builds a message from an exception's
kind and Spotify's status number, never its text (a Spotify error's text is a response
body, and a library's can carry a token or a client secret). The one place a person's own
words are stored is a report's, capped in length, and nothing reads them back into a page
but the admin's.
"""

import logging
from contextlib import closing

import db
import jobs

log = logging.getLogger(__name__)

#: The closed set of kinds a row can have (§14.1). Some are not site errors at all: a rate
#: limit or a mistyped playlist is recorded too, so the admin sees where people get stuck.
KINDS = (
    "pull_failed", "rate_limited", "connect_failed", "import_failed",
    "loader_failed", "playlist_refused", "app_refused", "report",
)

MAX_REPORT_LENGTH = 2000
#: Reports per account in any 24 hours; the 11th is refused.
MAX_REPORTS_PER_DAY = 10
#: A report is tied to the account's last error only when it was this recent.
TIE_WINDOW_SECONDS = 3600
_MESSAGE_LIMIT = 300
PAGE_SIZE = 50


def describe(exc):
    """A short message for a row from an exception's kind and, for a Spotify error, the
    status it answered: never the exception's own text."""
    status = getattr(exc, "http_status", None) or getattr(exc, "status", None)
    if isinstance(status, int) and 100 <= status <= 599:
        return f"Spotify answered {status} ({type(exc).__name__})"
    return f"unexpected error ({type(exc).__name__})"


def record(account_id, step, kind, message):
    """Writes one row. Returns its id, or None when the write failed (logged, with no
    message in the log line). An unknown kind is a bug in the caller and raises, before
    anything is attempted."""
    if kind not in KINDS:
        raise ValueError(kind)
    try:
        with closing(db.connect_catalog()) as conn:
            cursor = conn.execute(
                "INSERT INTO problem_log (at, account_id, step, kind, message) VALUES (?, ?, ?, ?, ?)",
                (jobs.now_iso(), account_id, str(step)[:60], kind, str(message)[:_MESSAGE_LIMIT]),
            )
            conn.commit()
            return cursor.lastrowid
    except Exception as e:
        log.warning("could not record a %s problem: %s", kind, type(e).__name__)
        return None


def _seconds_ago(conn, seconds):
    """The ISO cutoff `seconds` before now, computed in SQL from the stored format."""
    return conn.execute(
        "SELECT strftime('%Y-%m-%dT%H:%M:%SZ', ?, ?)", (jobs.now_iso().replace("Z", ""), f"-{seconds} seconds")
    ).fetchone()[0]


def report(account_id, step, text):
    """Stores a person's report. Returns "sent", or "too_many" when the account has sent
    `MAX_REPORTS_PER_DAY` in the last day (nothing stored). Tied to the account's last
    error of the last hour, if any."""
    text = (text or "").strip()[:MAX_REPORT_LENGTH]
    with closing(db.connect_catalog()) as conn:
        day = _seconds_ago(conn, 24 * 3600)
        sent = conn.execute(
            "SELECT COUNT(*) FROM problem_log WHERE account_id = ? AND kind = 'report' AND at > ?",
            (account_id, day),
        ).fetchone()[0]
        if sent >= MAX_REPORTS_PER_DAY:
            return "too_many"
        hour = _seconds_ago(conn, TIE_WINDOW_SECONDS)
        last = conn.execute(
            "SELECT id FROM problem_log WHERE account_id = ? AND kind != 'report' AND at > ? "
            "ORDER BY id DESC LIMIT 1",
            (account_id, hour),
        ).fetchone()
        conn.execute(
            "INSERT INTO problem_log (at, account_id, step, kind, message, error_id) "
            "VALUES (?, ?, ?, 'report', ?, ?)",
            (jobs.now_iso(), account_id, str(step)[:60], text, last[0] if last else None),
        )
        conn.commit()
    return "sent"


def count(conn):
    """Rows the Errors page lists: every error, and a report with no error to sit under."""
    return conn.execute(
        "SELECT COUNT(*) FROM problem_log WHERE kind != 'report' OR error_id IS NULL"
    ).fetchone()[0]


def listing(conn, limit, offset):
    """Newest first. A report tied to an error is returned under it, in `reports`."""
    rows = [
        dict(r) for r in conn.execute(
            "SELECT id, at, account_id, step, kind, message, error_id FROM problem_log "
            "WHERE kind != 'report' OR error_id IS NULL ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
    ]
    ids = [r["id"] for r in rows]
    under = {i: [] for i in ids}
    if ids:
        marks = ",".join("?" * len(ids))
        for r in conn.execute(
            f"SELECT id, at, message, error_id FROM problem_log WHERE kind = 'report' "
            f"AND error_id IN ({marks}) ORDER BY id",
            ids,
        ):
            under[r["error_id"]].append(dict(r))
    for r in rows:
        r["reports"] = under[r["id"]]
    return rows
