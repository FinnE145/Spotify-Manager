"""The admin portal's read paths and writes (docs/specs/admin-portal-AF2.md).

Invariants: no Flask, like entities.py -- no `abort`, no `request`, no
`render_template` -- so every function is callable against fixture databases. A
miss is `None` or a status string and the route supplies the response. Only
app.py imports it.

It owns no data. What it writes belongs to the module that owns it: the shared
lists to `db`, the auth tables to `auth.store`, a run to `canonical_autogroup`.
Every write takes the auth connection and the acting `Actor` and records its row
in the admin log (§8) *after* the action succeeded, so a refused or failed action
leaves no row; a failed log write is raised, never swallowed.

Reading an account's figures opens that account's file read-only in spirit and
never creates one: an account with no file yet reads as `None`.
"""

import os
from collections import namedtuple
from contextlib import closing

import api_log
import canonical_autogroup
import db
import decisions
import problems
import spotify_client
from auth import accounts as auth_accounts
from auth import store

PAGE_SIZE = 50

#: Who acted: the account (for the dev sign-in, the lowest-id admin it acts as) and
#: whether it was the dev sign-in.
Actor = namedtuple("Actor", "account_id dev")


def page_bounds(page, total):
    """(page clamped into 1..last, offset) for a 1-based page number over `total` rows."""
    last = max(1, -(-total // PAGE_SIZE))
    page = min(max(page, 1), last)
    return page, (page - 1) * PAGE_SIZE, last


def log(auth_conn, actor, action, target_id=None, detail=""):
    store.log_admin(auth_conn, actor.account_id, actor.dev, action, target_id, detail)


# -- an account's figures -------------------------------------------------------


def library_track_count(conn):
    """Distinct tracks in the library as the rest of Symr counts it: the live rows of
    `counted_membership`. The portal and Symr Stats show this one figure."""
    return conn.execute(
        "SELECT COUNT(DISTINCT track_id) FROM counted_membership WHERE removed_at IS NULL"
    ).fetchone()[0]


def _figures(conn):
    app = spotify_client.app_status(conn)
    pulls = [t for t in (db.get_meta(conn, "last_refresh_at"), db.get_meta(conn, "last_full_pull_at")) if t]
    poll = conn.execute(
        "SELECT started_at, error FROM scrobble_poll ORDER BY id DESC LIMIT 1"
    ).fetchone()
    failed_at = db.get_meta(conn, "autorefresh_failed_at")
    return {
        "spotify_connected": app["connected"],
        "tracks": library_track_count(conn),
        "last_pull": max(pulls) if pulls else None,
        "scrobbler": dict(poll) if poll else None,
        "refresh_failure": (
            {"at": failed_at, "error": db.get_meta(conn, "autorefresh_error")} if failed_at else None
        ),
        "requests": api_log.request_counts(conn),
    }


def account_figures(account_id):
    """One account's library figures, or None when it has no file yet."""
    if not os.path.exists(db.account_path(account_id)):
        return None
    with closing(db.connect(account_id)) as conn:
        return _figures(conn)


def _row(account, cat_conn):
    return {
        "id": account["id"],
        "email": account["email"],
        "is_admin": bool(account["is_admin"]),
        "suspended_at": account["suspended_at"],
        "created_at": account["created_at"],
        "last_sign_in": account["last_sign_in"] if "last_sign_in" in account.keys() else None,
        "contributing": db.contributing(cat_conn, account["id"]),
        "figures": account_figures(account["id"]),
    }


def accounts_overview(auth_conn, cat_conn):
    return [_row(a, cat_conn) for a in store.list_accounts(auth_conn)]


def account_detail(auth_conn, cat_conn, account_id):
    for account in store.list_accounts(auth_conn):
        if account["id"] == account_id:
            return _row(account, cat_conn)
    return None


# -- suspension and contributing ---------------------------------------------------


def suspend(auth_conn, actor, account_id, on):
    """Suspends or unsuspends. Returns "unknown", "admin" (an admin account is never
    suspended, so no one can lock out the portal -- nothing written), "unchanged" or
    "changed"."""
    account = store.get_account(auth_conn, account_id)
    if account is None:
        return "unknown"
    if on and account["is_admin"]:
        return "admin"
    if not store.set_suspended(auth_conn, account_id, on):
        return "unchanged"
    log(auth_conn, actor, "suspended" if on else "unsuspended", account_id)
    return "changed"


def set_contributing(auth_conn, cat_conn, actor, account_id, on):
    """Switches the account's contributing (§7). Returns "unknown", "unchanged" or
    "changed". A change bumps the shared version, so every account rebuilds, and asks
    for an auto-group run, since its alias input moved: commit first, then ask."""
    if store.get_account(auth_conn, account_id) is None:
        return "unknown"
    if not db.set_contributing(cat_conn, account_id, on):
        cat_conn.rollback()
        return "unchanged"
    db.bump_shared_version(cat_conn)
    cat_conn.commit()
    canonical_autogroup.request_run()
    log(auth_conn, actor, "contribute_on" if on else "contribute_off", account_id)
    return "changed"


# -- invites ------------------------------------------------------------------------


def open_invites(auth_conn):
    return [dict(i) for i in store.list_open_invites(auth_conn)]


def make_invite(auth_conn, actor):
    """A new invite made by the acting admin; returns the raw code, to be shown once.
    The log holds the invite's id and never the code."""
    raw, invite_id = auth_accounts.make_invite(auth_conn, actor.account_id)
    log(auth_conn, actor, "invite_made", detail=invite_id)
    return raw


def revoke_invite(auth_conn, actor, invite_id):
    """True if the invite was open, whoever made it."""
    if not store.revoke_invite(auth_conn, invite_id):
        return False
    log(auth_conn, actor, "invite_revoked", detail=invite_id)
    return True


# -- auto-group -----------------------------------------------------------------------


def request_autogroup_run(auth_conn, actor):
    canonical_autogroup.request_run()
    log(auth_conn, actor, "autogroup_run")


def autogroup_page(cat_conn, page):
    rows = {
        r["certain"]: r["n"]
        for r in cat_conn.execute(
            "SELECT certain, COUNT(*) AS n FROM shared_group_decision WHERE source = 'auto' "
            "GROUP BY certain"
        )
    }
    total = cat_conn.execute("SELECT COUNT(*) FROM auto_group_run").fetchone()[0]
    page, offset, last = page_bounds(page, total)
    runs = [
        dict(r)
        for r in cat_conn.execute(
            "SELECT * FROM auto_group_run ORDER BY id DESC LIMIT ? OFFSET ?", (PAGE_SIZE, offset)
        )
    ]
    return {
        "running": canonical_autogroup.running(),
        "certain": rows.get(1, 0),
        "guessed": rows.get(0, 0),
        "runs": runs, "page": page, "last": last, "total": total,
    }


# -- catalog exceptions ----------------------------------------------------------------

#: What "Settle incomplete ISRCs" marks: every catalog track with a uri and no ISRC that
#: is not settled already. On the catalog's own connection, so no account's visibility
#: narrows it.
_INCOMPLETE = (
    "FROM track t WHERE t.isrc IS NULL AND t.uri IS NOT NULL "
    "AND t.track_id NOT IN (SELECT track_id FROM track_isrc_absent)"
)


def incomplete_isrc_count(cat_conn):
    return cat_conn.execute(f"SELECT COUNT(*) {_INCOMPLETE}").fetchone()[0]


def exceptions_page(cat_conn, failed_page, isrc_page):
    failed_total = cat_conn.execute("SELECT COUNT(*) FROM roundtrip_failed_uri").fetchone()[0]
    failed_page, offset, failed_last = page_bounds(failed_page, failed_total)
    failed = [
        dict(r)
        for r in cat_conn.execute(
            "SELECT * FROM roundtrip_failed_uri ORDER BY failed_at DESC, requested_uri "
            "LIMIT ? OFFSET ?", (PAGE_SIZE, offset)
        )
    ]
    isrc_total = cat_conn.execute("SELECT COUNT(*) FROM track_isrc_absent").fetchone()[0]
    isrc_page, offset, isrc_last = page_bounds(isrc_page, isrc_total)
    # Name and artists straight off the catalog tables: this is the admin's view of
    # the whole catalog, past every account's visibility.
    absent = [
        dict(r)
        for r in cat_conn.execute(
            "SELECT a.track_id, a.confirmed_at, t.name, "
            "(SELECT GROUP_CONCAT(name, ', ') FROM (SELECT ar.name FROM track_artist ta "
            " JOIN artist ar ON ar.artist_id = ta.artist_id WHERE ta.track_id = a.track_id "
            " ORDER BY ta.position)) AS artists "
            "FROM track_isrc_absent a LEFT JOIN track t ON t.track_id = a.track_id "
            "ORDER BY a.confirmed_at DESC, a.track_id LIMIT ? OFFSET ?", (PAGE_SIZE, offset)
        )
    ]
    return {
        "failed": failed, "failed_total": failed_total,
        "failed_page": failed_page, "failed_last": failed_last,
        "absent": absent, "absent_total": isrc_total,
        "absent_page": isrc_page, "absent_last": isrc_last,
        "incomplete": incomplete_isrc_count(cat_conn),
    }


def clear_failed_uri(auth_conn, cat_conn, actor, uri):
    """True if the uri was listed. It goes back into every account's work list."""
    if cat_conn.execute("DELETE FROM roundtrip_failed_uri WHERE requested_uri = ?", (uri,)).rowcount != 1:
        cat_conn.rollback()
        return False
    cat_conn.commit()
    log(auth_conn, actor, "failed_uri_cleared", detail=uri)
    return True


def clear_all_failed_uris(auth_conn, cat_conn, actor):
    count = cat_conn.execute("DELETE FROM roundtrip_failed_uri").rowcount
    cat_conn.commit()
    log(auth_conn, actor, "failed_uris_cleared_all", detail=count)
    return count


def clear_isrc_absent(auth_conn, cat_conn, actor, track_id):
    """True if the track was settled. It goes back onto the ISRC arm of every account
    that played it."""
    if cat_conn.execute("DELETE FROM track_isrc_absent WHERE track_id = ?", (track_id,)).rowcount != 1:
        cat_conn.rollback()
        return False
    cat_conn.commit()
    log(auth_conn, actor, "isrc_absent_cleared", detail=track_id)
    return True


def clear_all_isrc_absent(auth_conn, cat_conn, actor):
    count = cat_conn.execute("DELETE FROM track_isrc_absent").rowcount
    cat_conn.commit()
    log(auth_conn, actor, "isrc_absent_cleared_all", detail=count)
    return count


def settle_incomplete_isrc(auth_conn, cat_conn, actor):
    """Marks every catalog track with a uri and no ISRC as having none; returns how
    many. Not reversible in one step (there is nothing to re-add): Clear all on the
    same page is the way back."""
    count = cat_conn.execute(
        f"INSERT OR IGNORE INTO track_isrc_absent (track_id) SELECT t.track_id {_INCOMPLETE}"
    ).rowcount
    cat_conn.commit()
    log(auth_conn, actor, "isrc_settled_all", detail=count)
    return count


# -- the log ------------------------------------------------------------------------------

#: The actions in words (§8), for the Log page. A closed table: the page never prints
#: a slug it does not know.
ACTION_WORDS = {
    "visual_move": "Moved a visual in the queue",
    "visual_finished": "Set a visual's Finished switch",
    "visual_weekly": "Switched weekly visuals",
    "request_done": "Set a visual request's Done switch",
    "invite_made": "Made an invite",
    "invite_revoked": "Revoked an invite",
    "autogroup_run": "Asked for an auto-group run",
    "contribute_off": "Turned contributing off",
    "contribute_on": "Turned contributing on",
    "suspended": "Suspended an account",
    "unsuspended": "Unsuspended an account",
    "failed_uri_cleared": "Cleared a failed URI",
    "failed_uris_cleared_all": "Cleared all failed URIs",
    "isrc_absent_cleared": "Cleared a no-ISRC track",
    "isrc_absent_cleared_all": "Cleared all no-ISRC tracks",
    "isrc_settled_all": "Settled incomplete ISRCs",
}


def log_page(auth_conn, page):
    total = store.count_admin_log(auth_conn)
    page, offset, last = page_bounds(page, total)
    rows = [
        dict(r, words=ACTION_WORDS.get(r["action"], r["action"]))
        for r in store.list_admin_log(auth_conn, PAGE_SIZE, offset)
    ]
    return {"rows": rows, "page": page, "last": last, "total": total}


def errors_page(auth_conn, cat_conn, page):
    """The Errors page (onboarding-AD1.md §14.2): newest first, a report under its error.
    The account is shown by address where it still exists, else as its id."""
    total = problems.count(cat_conn)
    page, offset, last = page_bounds(page, total)
    rows = problems.listing(cat_conn, PAGE_SIZE, offset)
    emails = {}
    for row in rows:
        account_id = row["account_id"]
        if account_id not in emails:
            account = store.get_account(auth_conn, account_id)
            emails[account_id] = account["email"] if account else None
        row["email"] = emails[account_id]
    return {"rows": rows, "page": page, "last": last, "total": total}


# -- Symr Stats (§9) ----------------------------------------------------------------------


def stats(conn):
    """Symr Stats' whole read path, on the account's own connection. The catalog totals
    read `catalog.<table>`, past the visibility views: totals reveal no id or name."""
    account_id = conn.account_id
    one = lambda sql, *args: conn.execute(sql, args).fetchone()[0]  # noqa: E731
    shared_hand = one(
        f"SELECT COUNT(*) FROM shared_group_decision WHERE source = 'hand' AND {decisions.NOT_HIDDEN}"
    )
    alias_hand = one(
        "SELECT COUNT(*) FROM shared_alias_decision WHERE account_id NOT IN "
        "(SELECT account_id FROM contribution_off)"
    )
    contributing = db.contributing(conn, account_id)
    inheriting = decisions.inherits(conn)
    others_groups = one(
        "SELECT COUNT(*) FROM shared_group_decision WHERE source = 'hand' AND account_id != ? "
        f"AND {decisions.NOT_HIDDEN}", account_id
    )
    others_aliases = one(
        "SELECT COUNT(*) FROM shared_alias_decision WHERE account_id != ? AND account_id NOT IN "
        "(SELECT account_id FROM contribution_off)", account_id
    )
    return {
        "catalog": {
            "tracks": one("SELECT COUNT(*) FROM catalog.track"),
            "albums": one("SELECT COUNT(*) FROM catalog.album"),
            "artists": one("SELECT COUNT(*) FROM catalog.artist"),
            "auto_certain": one(
                "SELECT COUNT(*) FROM shared_group_decision WHERE source = 'auto' AND certain = 1"
            ),
            "auto_guessed": one(
                "SELECT COUNT(*) FROM shared_group_decision WHERE source = 'auto' AND certain = 0"
            ),
            "hand_groupings": shared_hand,
            "hand_aliases": alias_hand,
        },
        "account": {
            "playlists": one(
                "SELECT COUNT(*) FROM snapshot WHERE unfollowed_at IS NULL AND playlist_id != '__liked__'"
            ),
            "tracks": library_track_count(conn),
            "plays": one("SELECT COUNT(*) FROM play"),
            "song_groups": one("SELECT COUNT(*) FROM canonical_group WHERE tier = 'song'"),
            "requests": api_log.request_counts(conn),
            "own_groupings": one("SELECT COUNT(*) FROM grouping_decision"),
            "own_aliases": one("SELECT COUNT(*) FROM alias_decision"),
            "contributed": (
                one("SELECT COUNT(*) FROM shared_group_decision WHERE source = 'hand' AND account_id = ?",
                    account_id)
                + one("SELECT COUNT(*) FROM shared_alias_decision WHERE account_id = ?", account_id)
                if contributing else None
            ),
            "inherited": others_groups + others_aliases if inheriting else None,
        },
    }
