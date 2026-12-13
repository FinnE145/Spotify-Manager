"""The per-account contribute switch (docs/specs/admin-portal-AF2.md §7), which replaces
AB2's D17, "contributing is always on".

Accounts are connections to their own files, as in test_decisions: account 1 is `conn`,
`b` is account 2. Off hides an account's shared hand decisions from every reader and
deletes none of them, so every test that turns it off turns it back on.
"""

from contextlib import closing

import artists
import db
import decisions
from auth import store
from test_artist_decisions import aliases, make_artists
from test_decisions import (  # noqa: F401  (fixtures)
    apart, b, c, cat, decide, same_song, together, tracks)

import admin


def switch(cat, account_id, on):
    """The switch as admin.set_contributing flips it, without the auth side."""
    assert db.set_contributing(cat, account_id, on) is True
    db.bump_shared_version(cat)
    cat.commit()


# -- Grouping ----------------------------------------------------------------------


def test_off_withdraws_the_accounts_grouping_decisions_and_on_brings_them_back(conn, b, cat):
    # source: admin-portal-AF2.md §7 -- "Off withdraws every shared hand decision ... from
    # other accounts' builds"; "On brings back all of them"
    tracks(conn, "t1", "t2")
    decide(b, together("t1", "t2"))
    decisions.build(conn)
    assert same_song(conn, "t1", "t2")

    switch(cat, 2, False)
    decisions.build(conn)
    assert not same_song(conn, "t1", "t2")

    switch(cat, 2, True)
    decisions.build(conn)
    assert same_song(conn, "t1", "t2")


def test_turning_it_off_hides_the_row_and_deletes_nothing(conn, b, cat):
    # source: admin-portal-AF2.md §7 -- "It does this by hiding the rows, not deleting them";
    # "with their original times: off then on is a full undo"
    tracks(conn, "t1", "t2")
    decide(b, together("t1", "t2"))
    before = [tuple(r) for r in cat.execute(
        "SELECT id, account_id, decided_at FROM shared_group_decision WHERE source = 'hand'")]

    switch(cat, 2, False)
    assert [tuple(r) for r in cat.execute(
        "SELECT id, account_id, decided_at FROM shared_group_decision WHERE source = 'hand'")] == before
    switch(cat, 2, True)

    assert [tuple(r) for r in cat.execute(
        "SELECT id, account_id, decided_at FROM shared_group_decision WHERE source = 'hand'")] == before
    assert len(before) == 1


def test_a_decision_made_while_off_is_recorded_hidden_and_shared_when_on(conn, b, cat):
    # source: admin-portal-AF2.md §7 -- "While off, the account's new decisions are still
    # recorded in the shared list, hidden the same way ... On brings back ... those made while off"
    tracks(conn, "t1", "t2")
    switch(cat, 2, False)

    decide(b, together("t1", "t2"))

    assert cat.execute("SELECT COUNT(*) FROM shared_group_decision WHERE source = 'hand'").fetchone()[0] == 1
    decisions.build(conn)
    assert not same_song(conn, "t1", "t2")
    switch(cat, 2, True)
    decisions.build(conn)
    assert same_song(conn, "t1", "t2")


def test_the_accounts_own_groups_do_not_change(b, cat):
    # source: admin-portal-AF2.md §7 -- "The account's own groups don't change: its own
    # decisions are its own either way"
    tracks(b, "t1", "t2")
    decide(b, together("t1", "t2"))
    switch(cat, 2, False)

    decisions.build(b)

    assert same_song(b, "t1", "t2")


def test_another_accounts_off_does_not_hide_a_third_accounts_decisions(conn, b, c, cat):
    # source: admin-portal-AF2.md §7 -- the switch is per account
    tracks(conn, "t1", "t2", "t3", "t4")
    decide(b, together("t1", "t2"))
    decide(c, together("t3", "t4"))

    switch(cat, 2, False)
    decisions.build(conn)

    assert not same_song(conn, "t1", "t2")
    assert same_song(conn, "t3", "t4")


def test_the_review_toggles_leave_out_a_hidden_decision(conn, b, cat):
    # source: admin-portal-AF2.md §7 -- hidden "from everywhere a shared hand decision
    # counts": the review queue's "Show others' decisions" is one of them
    tracks(conn, "t1", "t2")
    decide(b, together("t1", "t2"))
    assert decisions.inherited_items(conn) == [["t1", "t2"]]

    switch(cat, 2, False)

    assert decisions.inherited_items(conn) == []


def test_pruning_still_sees_a_hidden_decision(conn, b, cat):
    # source: admin-portal-AF2.md §7 -- "prune_shared_conflicts retires a hidden decision
    # that conflicts with a later auto-group run exactly as a visible one, so turning
    # contributing back on never revives a decision auto-group has since overruled"
    from test_decisions import put_auto
    tracks(conn, "t1", "t2")
    decide(b, apart("t1", "t2"))
    switch(cat, 2, False)
    put_auto(cat, {"t1": "auto:release:x", "t2": "auto:release:y"})

    assert decisions.prune_shared_conflicts(cat) == 1

    switch(cat, 2, True)
    assert cat.execute("SELECT COUNT(*) FROM shared_group_decision WHERE source = 'hand'").fetchone()[0] == 0


# -- Aliases -------------------------------------------------------------------------


def test_off_withdraws_alias_decisions_from_every_reader_and_on_restores_them(conn, b, cat):
    # source: admin-portal-AF2.md §7 -- the alias readers (artists.shared_decisions,
    # decisions.inherited_alias_pairs) and auto-group's alias input (shared_alias_state)
    make_artists(conn, "a1", "a2")
    artists.mark_same(b, "a1", "a2")
    b.commit()
    assert aliases(artists.shared_alias_state(cat)) == {"a2": "a1"}
    assert [(p["artist_id_a"], p["artist_id_b"]) for p in decisions.inherited_alias_pairs(conn)] == [("a1", "a2")]

    switch(cat, 2, False)

    assert aliases(artists.shared_alias_state(cat)) == {}
    assert decisions.inherited_alias_pairs(conn) == []
    artists.rebuild(conn, inherit=True)
    assert artists.load_state(conn)["aliases"] == {}

    switch(cat, 2, True)

    assert aliases(artists.shared_alias_state(cat)) == {"a2": "a1"}
    artists.rebuild(conn, inherit=True)
    assert aliases(artists.load_state(conn)) == {"a2": "a1"}


def test_an_unmerge_withdraws_a_hidden_merge_too(conn, b, cat):
    # source: admin-portal-AF2.md §7 -- "An unmerge still withdraws its author's `same`
    # rows, hidden or not"
    make_artists(b, "a1", "a2")
    artists.mark_same(b, "a1", "a2")
    switch(cat, 2, False)

    artists.unmerge(b, "a2")
    switch(cat, 2, True)

    assert cat.execute("SELECT COUNT(*) FROM shared_alias_decision").fetchone()[0] == 0


# -- admin.set_contributing -----------------------------------------------------------


def _auth(app):
    return closing(store.connect(app.extensions["auth"].settings.db_path))


def test_each_toggle_bumps_the_shared_version_asks_for_a_run_and_logs_once(
        app, admin_account, cat, autogroup_calls):
    # source: admin-portal-AF2.md §7 -- "Either direction bumps catalog_meta.shared_version
    # ... and asks for an auto-group run"; §8 one row per action
    actor = admin.Actor(admin_account, False)
    with _auth(app) as auth_conn:
        before = db.shared_version(cat)

        assert admin.set_contributing(auth_conn, cat, actor, admin_account, False) == "changed"
        assert db.shared_version(cat) == before + 1
        assert db.contributing(cat, admin_account) is False
        assert autogroup_calls == [True]

        assert admin.set_contributing(auth_conn, cat, actor, admin_account, True) == "changed"
        assert db.shared_version(cat) == before + 2
        assert db.contributing(cat, admin_account) is True
        assert autogroup_calls == [True, True]

        rows = [tuple(r) for r in auth_conn.execute(
            "SELECT action, actor_id, dev, target_id, detail FROM auth_admin_log ORDER BY id")]
        assert rows == [("contribute_off", 1, 0, 1, ""), ("contribute_on", 1, 0, 1, "")]


def test_switching_to_the_state_it_is_already_in_changes_nothing(app, admin_account, cat, autogroup_calls):
    # source: admin-portal-AF2.md §7/§8 -- a repeated click is not an action: no bump,
    # no run, no log row
    actor = admin.Actor(admin_account, False)
    with _auth(app) as auth_conn:
        before = db.shared_version(cat)

        assert admin.set_contributing(auth_conn, cat, actor, admin_account, True) == "unchanged"

        assert db.shared_version(cat) == before
        assert autogroup_calls == []
        assert auth_conn.execute("SELECT COUNT(*) FROM auth_admin_log").fetchone()[0] == 0

        # The same from off: the second click is not an action either.
        assert admin.set_contributing(auth_conn, cat, actor, admin_account, False) == "changed"
        after_off = db.shared_version(cat)
        assert admin.set_contributing(auth_conn, cat, actor, admin_account, False) == "unchanged"
        assert db.shared_version(cat) == after_off
        assert len(autogroup_calls) == 1
        assert auth_conn.execute("SELECT COUNT(*) FROM auth_admin_log").fetchone()[0] == 1


def test_an_unknown_account_is_refused_and_nothing_is_written(app, admin_account, cat, autogroup_calls):
    # source: admin-portal-AF2.md §3 table -- an unknown id is a 404 and writes nothing
    with _auth(app) as auth_conn:
        assert admin.set_contributing(auth_conn, cat, admin.Actor(1, False), 99, False) == "unknown"
        assert cat.execute("SELECT COUNT(*) FROM contribution_off").fetchone()[0] == 0
        assert auth_conn.execute("SELECT COUNT(*) FROM auth_admin_log").fetchone()[0] == 0


# -- /settings -----------------------------------------------------------------------


def test_settings_says_so_only_while_contributing_is_off(client, cat):
    # source: admin-portal-AF2.md §7 -- "/settings shows `Contributing groupings is off for
    # your account.` beside the inherit switch while it is off ... Nothing shows while on."
    line = "Contributing groupings is off for your account."
    assert line not in client.get("/settings").get_data(as_text=True)

    switch(cat, 1, False)
    assert line in client.get("/settings").get_data(as_text=True)

    switch(cat, 1, True)
    assert line not in client.get("/settings").get_data(as_text=True)


def test_it_is_on_by_default_for_every_account(cat):
    # source: admin-portal-AF2.md §7 -- "Default on, for new accounts too"
    assert db.contributing(cat, 1) is True
    assert db.contributing(cat, 12345) is True
