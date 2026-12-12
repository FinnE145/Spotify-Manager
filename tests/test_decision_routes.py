"""The routes that record, offer and recheck decisions (docs/specs/accounts-AB2.md
§9.3, §9.4): what the apply routes leave behind, the review toggle, the recheck of a
queue item, the settings switch, and the request-time hook that asks for a rebuild.

Account 1 is the signed-in `client`; `b` is a second account's connection.
"""

import pytest

import canonical
import canonical_detect
import db
import decisions
from test_canonical_detect_rules import make


@pytest.fixture
def b():
    connection = db.connect(2)
    yield connection
    connection.close()


def pair(conn, ids=("ta", "tb")):
    for t in ids:
        make(conn, t, "Same Title", isrc=None, album=f"Album {t}")
    return list(ids)


def labels(*ids):
    return {t: {tier: "one" for tier in canonical.TIER_ORDER} for t in ids}


def test_the_main_apply_records_one_own_decision_with_every_pair_and_shares_it(conn, client):
    # source: §9.1/§9.3 -- the apply route's labels and pairs are one decision, offered
    # to the shared list
    pair(conn)

    assert client.post("/api/canonical/apply",
                       json={"track_ids": ["ta", "tb"], "labels": labels("ta", "tb")}).status_code == 200

    assert [r[0] for r in conn.execute("SELECT track_id FROM grouping_decision_track ORDER BY track_id")] == ["ta", "tb"]
    assert [tuple(r) for r in conn.execute("SELECT track_id_a, track_id_b FROM grouping_decision_pair")] == [("ta", "tb")]
    assert conn.execute("SELECT COUNT(*) FROM shared_group_decision WHERE source = 'hand' AND account_id = 1"
                        ).fetchone()[0] == 1


def test_a_refused_apply_records_nothing(conn, client):
    # source: §9.1 -- only an accepted call is a decision; the route's 400 stays
    pair(conn)
    bad = labels("ta", "tb")
    del bad["tb"]["release"]

    assert client.post("/api/canonical/apply",
                       json={"track_ids": ["ta", "tb"], "labels": bad}).status_code == 400

    assert conn.execute("SELECT COUNT(*) FROM grouping_decision").fetchone()[0] == 0


def test_the_cross_apply_records_its_assignments_and_its_pairs(conn, client, advanced_on):
    # source: app.py's cross apply -- each assignment is an apply_partition call, and
    # the closing cross-component pairs are a decision of pairs alone
    for t, artist in (("ta", "ar-1"), ("tb", "ar-2")):
        make(conn, t, "Home", artists=(artist,), album=f"Album {t}")
    canonical.ensure_track_groups(conn)
    conn.commit()
    song = canonical.groups_for_track(conn, "ta")["song"]

    assert client.post("/api/canonical/cross/apply", json={
        "track_ids": ["ta", "tb"], "assignments": [{"song_id": song, "track_ids": ["tb"]}],
    }).status_code == 200

    assert conn.execute("SELECT COUNT(*) FROM grouping_decision").fetchone()[0] == 2
    assert [tuple(r) for r in conn.execute("SELECT track_id_a, track_id_b FROM grouping_decision_pair")] == [("ta", "tb")]
    assert canonical.groups_for_track(conn, "ta")["song"] == canonical.groups_for_track(conn, "tb")["song"]


def test_the_toggle_adds_what_others_decided_and_the_item_says_it_is_shared(conn, client, b, advanced_on):
    # source: §9.4 -- "on, it also holds every inherited hand decision you have no own
    # decision over, shown as it currently stands in the same editor"
    pair(conn)
    decisions.apply(b, labels("ta", "tb"), decisions.all_pairs(["ta", "tb"]))
    b.commit()
    decisions.build(conn)

    plain = client.get("/api/canonical/queue").get_json()
    others = client.get("/api/canonical/queue?others=1").get_json()

    assert plain["items"] == []
    assert [(i["track_ids"], i.get("shared")) for i in others["items"]] == [(["ta", "tb"], True)]
    assert "account" not in str(others).lower() and "\"2\"" not in str(others)


def test_saving_a_shared_item_unchanged_records_an_own_decision_and_clears_it(conn, client, b, advanced_on):
    # source: §9.4 -- "Saving, edited or not, records an own decision"
    pair(conn)
    decisions.apply(b, labels("ta", "tb"), decisions.all_pairs(["ta", "tb"]))
    b.commit()
    decisions.build(conn)
    item = client.get("/api/canonical/queue?others=1").get_json()["items"][0]

    client.post("/api/canonical/apply", json={"track_ids": item["track_ids"], "labels": item["labels"]})

    assert conn.execute("SELECT COUNT(*) FROM grouping_decision").fetchone()[0] == 1
    assert client.get("/api/canonical/queue?others=1").get_json()["items"] == []


def test_the_recheck_says_whether_an_item_is_settled_for_this_account(conn, client, b):
    # source: §9.4 -- "Each queue item is rechecked just before it is shown; one now
    # settled for the account is skipped"; a shared item is settled by an own decision
    # only, since the inherited one has already marked its pairs reviewed
    pair(conn, ("ta", "tb", "tc"))
    open_ = client.get("/api/canonical/queue/check?tracks=ta,tb").get_json()
    assert open_ == {"settled": False}

    decisions.apply(b, labels("ta", "tb"), decisions.all_pairs(["ta", "tb"]))
    b.commit()
    decisions.build(conn)
    assert client.get("/api/canonical/queue/check?tracks=ta,tb").get_json() == {"settled": True}
    assert client.get("/api/canonical/queue/check?tracks=ta,tb&shared=1").get_json() == {"settled": False}
    assert client.get("/api/canonical/queue/check?tracks=ta,tc").get_json() == {"settled": False}
    assert client.get("/api/canonical/queue/check?tracks=ta").status_code == 400


def test_the_settings_switch_turns_inheriting_off_and_makes_this_account_rebuild(conn, client):
    # source: §9.4 -- "Flipping it bumps that account's build only"
    pair(conn)
    decisions.build(conn)
    assert not decisions.is_stale(conn)

    response = client.post("/settings/shared", data={"inherit": "0"})

    assert response.status_code == 302
    assert db.get_meta(conn, decisions.INHERIT_KEY) == "0"
    assert decisions.is_stale(conn)
    assert "Use other accounts" in client.get("/settings").get_data(as_text=True)
    assert 'id="inherit"' in client.get("/settings").get_data(as_text=True)
    client.post("/settings/shared", data={"inherit": "1"})
    assert decisions.inherits(conn)


def test_every_request_asks_for_a_build_while_the_account_is_stale(conn, client, build_calls):
    # source: §9.2 -- the `before_request` hook beside scoring.ensure_fresh
    pair(conn)
    canonical.ensure_track_groups(conn)
    conn.commit()
    assert decisions.is_stale(conn)

    client.get("/grouping")

    assert build_calls


def test_the_artists_toggle_lists_what_others_merged_and_not_before(conn, client, b):
    # source: §9.4 -- /grouping gets the same toggle for what others aliased by hand
    import artists
    import builders
    for a in ("ar-1", "ar-2"):
        builders.make_artist(conn, a, name="Same Name")
    artists.mark_same(b, "ar-1", "ar-2")
    decisions.build(conn)

    off = client.get("/grouping").get_data(as_text=True)
    on = client.get("/grouping?others=1").get_data(as_text=True)

    assert "<h3>Shared</h3>" not in off
    assert "<h3>Shared</h3>" in on and "Merged" in on
    assert 'data-artist-a="ar-1"' in on


def test_not_the_same_on_a_merged_pair_separates_it_first(conn, client, b):
    # source: app.py's alias route -- "Not the same" on a pair merged here by a shared
    # decision would otherwise only record a review and leave them merged
    import artists
    import builders
    for a in ("ar-1", "ar-2"):
        builders.make_artist(conn, a, name="Same Name")
    artists.mark_same(b, "ar-1", "ar-2")
    decisions.build(conn)
    assert conn.execute("SELECT COUNT(*) FROM artist_alias").fetchone()[0] == 1

    client.post("/api/artists/alias", json={"artist_id_a": "ar-1", "artist_id_b": "ar-2", "same": False})
    decisions.build(conn)

    assert conn.execute("SELECT COUNT(*) FROM artist_alias").fetchone()[0] == 0
    assert [r[0] for r in conn.execute("SELECT kind FROM alias_decision ORDER BY id")] == ["unmerge", "not_same"]


def test_the_canonical_page_shows_the_server_run_and_no_button(conn, client, advanced_on, cat_conn=None):
    # source: §9.5 -- "the grouping page (now /advanced/grouping) loses the auto-group button, preview and undo; it
    # shows the last server run's time and count instead"
    import canonical_autogroup
    pair(conn)
    body = client.get("/advanced/grouping").get_data(as_text=True)
    assert "has not run yet" in body

    cat = db.connect_catalog()
    try:
        canonical_autogroup.run(cat)
    finally:
        cat.close()
    body = client.get("/advanced/grouping").get_data(as_text=True)

    assert "Server auto-group last ran" in body
    assert "autogroup-preview-btn" not in body and "autogroup-undo-btn" not in body
