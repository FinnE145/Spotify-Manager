"""Generations as a per-account choice (docs/specs/everyone-settings-AE1.md §3):
the routes that write them, and every surface that disappears when the switch is off.

The fixture has a generation whose tracks also sit in a plain playlist, a pending
suggestion (a playlist named v2.0.0) and a version group present in the generation,
so each surface has something to show when the switch is on and the same data when it
is off -- a page that "hid" generations by having none would pass otherwise."""

import pytest

import builders
import canonical
import db
import generations
import scoring
from api_lib import build


@pytest.fixture
def lib(conn):
    t1 = builders.make_track(conn, "t-1", name="Track One")
    t2 = builders.make_track(conn, "t-2", name="Track Two")
    groups = builders.make_group(conn, [t1])
    builders.make_group(conn, [t2])
    gen = builders.make_playlist(conn, "p-gen", name="v1.0.0")
    builders.make_generation(conn, ordinal=1, playlist_id=gen)
    builders.make_membership(conn, gen, t1, added_at=builders.days_ago(40))
    builders.make_playlist(conn, "p-next", name="v2.0.0")
    builders.make_membership(conn, "p-next", t2, added_at=builders.days_ago(5))
    builders.make_play(conn, t1, ts=builders.days_ago(2))
    canonical.ensure_track_groups(conn)
    scoring.recompute(conn)
    conn.commit()
    return {"groups": groups, "gen": gen}


def switch(conn, on):
    generations.set_settings(conn, on=on)
    conn.commit()


# -- the routes ---------------------------------------------------------------------------


def test_the_generations_page_lists_adds_and_offers_the_pending_one(client, lib):
    # source: everyone-settings-AE1.md §3.5 -- /generations replaces
    # /dev/generations; it keeps the table and adds the controls and the banner.
    body = client.get("/generations").get_data(as_text=True)

    assert "v1.0.0" in body and "Add a generation" in body
    assert "looks like a new generation" in body and "v2.0.0" in body
    assert 'href="/generations"' in client.get("/").get_data(as_text=True)
    assert client.get("/dev/generations").status_code == 404
    assert client.get("/dev/generations/tenure").status_code == 404


def test_the_add_control_lists_every_playlist_that_is_not_a_generation(client, conn, lib):
    # source: everyone-settings-AE1.md §3.5 -- a select of every playlist not
    # already a generation, unfollowed ones included, labelled with name and date.
    builders.make_playlist(conn, "p-gone", name="Old Faves", unfollowed_at="2026-01-01T00:00:00Z")
    builders.make_membership(conn, "p-gone", "t-1", added_at="2025-06-01T00:00:00Z", removed_at="2026-01-01T00:00:00Z")

    body = client.get("/generations").get_data(as_text=True)

    assert "Old Faves (2025-06-01, unfollowed)" in body
    assert 'value="p-gen"' not in body.split("add-generation")[1]  # already a generation


def test_adding_a_generation_places_it_and_recomputes_scores(client, conn, lib, monkeypatch):
    # source: everyone-settings-AE1.md §3.1/§3.3 -- adding changes a scoring input,
    # so the write recomputes (inline: the owner clicked and waits, N §4.1); the new
    # generation is placed by its start date, not appended.
    calls = []
    monkeypatch.setattr(scoring, "recompute", lambda c: calls.append("recompute"))
    builders.make_playlist(conn, "p-early", name="Early")
    builders.make_membership(conn, "p-early", "t-2", added_at=builders.days_ago(400))

    resp = client.post("/generations/add", data={"playlist_id": "p-early"})

    assert resp.status_code == 302 and calls == ["recompute"]
    order = [r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation ORDER BY ordinal")]
    assert order == ["p-early", "p-gen"]


def test_remove_and_move_recompute_and_move_goes_the_direction_asked(client, conn, lib, monkeypatch):
    # source: everyone-settings-AE1.md §3.3 -- two buttons per row swap two
    # ordinals; remove closes the gap. Both are scoring inputs.
    builders.make_generation(conn, ordinal=2, playlist_id="p-two")
    builders.make_membership(conn, "p-two", "t-2", added_at=builders.days_ago(10))
    calls = []
    real = scoring.recompute
    monkeypatch.setattr(scoring, "recompute", lambda c: (calls.append(1), real(c)))

    client.post("/generations/move", data={"playlist_id": "p-two", "direction": "earlier"})
    order = lambda: [r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation ORDER BY ordinal")]
    assert order() == ["p-two", "p-gen"]
    assert client.post("/generations/move", data={"playlist_id": "p-two", "direction": "sideways"}).status_code == 400

    client.post("/generations/remove", data={"playlist_id": "p-two"})
    assert order() == ["p-gen"]
    assert len(calls) == 2


def test_confirming_the_suggestion_adds_it_and_declining_only_mutes_it(client, conn, lib, monkeypatch):
    # source: everyone-settings-AE1.md §3.4 -- yes inserts by start date and
    # recomputes; no marks it declined and touches nothing scoring reads.
    calls = []
    monkeypatch.setattr(scoring, "recompute", lambda c: calls.append(1))

    client.post("/generations/confirm", data={"playlist_id": "p-next", "decision": "no", "return_to": "generations_page"})
    assert calls == [] and generations.pending_new_generation(conn) is None

    conn.execute("UPDATE snapshot SET generation_declined = 0")
    conn.commit()
    resp = client.post("/generations/confirm", data={"playlist_id": "p-next", "decision": "yes", "return_to": "dev_snapshot"})
    assert resp.headers["Location"].endswith("/dev/snapshot") and calls == [1]
    assert conn.execute("SELECT COUNT(*) FROM generation").fetchone()[0] == 2


# -- off: every surface of §3.6 ---------------------------------------------------------------


def test_off_the_pages_answer_404_and_the_navbar_link_goes(client, conn, lib):
    # source: everyone-settings-AE1.md §3.6 -- no navbar link, and /generations and
    # its sub-pages answer 404; the writes too.
    switch(conn, False)

    assert 'href="/generations"' not in client.get("/").get_data(as_text=True)
    assert client.get("/generations").status_code == 404
    assert client.get("/generations/tenure").status_code == 404
    for path, data in (
        ("/generations/add", {"playlist_id": "p-next"}),
        ("/generations/remove", {"playlist_id": "p-gen"}),
        ("/generations/move", {"playlist_id": "p-gen", "direction": "later"}),
        ("/generations/confirm", {"playlist_id": "p-next", "decision": "yes"}),
    ):
        assert client.post(path, data=data).status_code == 404, path
    assert conn.execute("SELECT COUNT(*) FROM generation").fetchone()[0] == 1


def test_off_no_strip_no_playlist_view_no_banner(client, conn, lib):
    # source: everyone-settings-AE1.md §3.6 -- no strip on any entity page, no
    # ?generation=1 view on the playlist page (the parameter is ignored), no confirm
    # banner on /dev/snapshot.
    group = lib["groups"]
    assert "<h2>Generations</h2>" in client.get(f"/version/{group['version']}").get_data(as_text=True)
    assert "Show generation 1" in client.get("/playlist/p-gen").get_data(as_text=True)
    assert "looks like a new generation" in client.get("/dev/snapshot").get_data(as_text=True)

    switch(conn, False)

    assert "<h2>Generations</h2>" not in client.get(f"/version/{group['version']}").get_data(as_text=True)
    assert "<h2>Generations</h2>" not in client.get("/artist/ar-none").get_data(as_text=True)
    page = client.get("/playlist/p-gen?generation=1").get_data(as_text=True)
    assert "Show generation" not in page and "Generation 1 on" not in page and "survived into the next" not in page
    assert "looks like a new generation" not in client.get("/dev/snapshot").get_data(as_text=True)


def test_off_the_artist_page_has_no_strip_either(client, conn):
    # source: everyone-settings-AE1.md §3.6 -- the artist page's strip is one of
    # "every entity page", and it is built from different code than the group page's.
    builders.make_artist(conn, "ar-1", name="Artist One")
    builders.make_track(conn, "t-a", artists=["ar-1"])
    builders.make_group(conn, ["t-a"])
    builders.make_generation(conn, ordinal=1, playlist_id="p-g")
    builders.make_membership(conn, "p-g", "t-a")
    canonical.ensure_track_groups(conn)
    conn.commit()
    assert "<h2>Generations</h2>" in client.get("/artist/ar-1").get_data(as_text=True)

    switch(conn, False)

    assert "<h2>Generations</h2>" not in client.get("/artist/ar-1").get_data(as_text=True)


def test_off_v1_answers_404_and_400_with_generations_off(client, conn):
    # source: everyone-settings-AE1.md §3.6 -- /generations, /generations/pending
    # and /generations/<n> answer 404 generations_off; the generation filter and the
    # generations/tenure sort keys answer 400 generations_off; detail representations
    # omit `generations`, and a playlist's `generation` is null.
    lib_ = build(conn)
    builders.make_generation(conn, ordinal=1, playlist_id="gp")
    builders.make_membership(conn, "gp", "t-aard")
    canonical.ensure_track_groups(conn)
    conn.commit()
    assert client.get("/api/v1/generations").status_code == 200
    assert "generations" in client.get("/api/v1/tracks/t-aard").get_json()
    assert client.get("/api/v1/playlists/gp").get_json()["generation"]["ordinal"] == 1

    switch(conn, False)

    for path in ("/api/v1/generations", "/api/v1/generations/pending", "/api/v1/generations/1"):
        resp = client.get(path)
        assert (resp.status_code, resp.get_json()["error"]) == (404, "generations_off"), path
    for path in ("/api/v1/tracks?generation=1", "/api/v1/tracks?sort=-generations", "/api/v1/songs?sort=tenure"):
        resp = client.get(path)
        assert (resp.status_code, resp.get_json()["error"]) == (400, "generations_off"), path
    for path in ("/generations/pending/confirm", "/generations/pending/decline"):
        resp = client.post("/api/v1" + path, json={"playlist_id": "gp"})
        assert (resp.status_code, resp.get_json()["error"]) == (404, "generations_off"), path
    detail = client.get("/api/v1/tracks/t-aard").get_json()
    assert "generations" not in detail
    listed = client.get("/api/v1/tracks?per_page=1").get_json()["items"][0]["metrics"]
    assert "generations" not in listed and "tenure" not in listed and "memberships" in listed
    assert client.get("/api/v1/playlists/gp").get_json()["generation"] is None
    assert client.get("/api/v1/status").get_json()["pending_generation"] is None
    assert client.get("/api/v1/status").get_json()["library"]["generations"] is None


def test_off_and_back_on_restores_the_same_rows(client, conn, lib):
    # source: everyone-settings-AE1.md §3.6 -- "Kept: the generation rows,
    # generation_declined flags and the three settings. Turning the switch on
    # again restores every page and the score inputs exactly."
    generations.set_settings(conn, suggest=False, pattern="V#")
    conn.execute("UPDATE snapshot SET generation_declined = 1 WHERE playlist_id = 'p-next'")
    conn.commit()
    before = (
        [tuple(r) for r in conn.execute("SELECT ordinal, playlist_id FROM generation")],
        [tuple(r) for r in conn.execute("SELECT playlist_id, generation_declined FROM snapshot ORDER BY 1")],
    )
    page_on = client.get("/generations").get_data(as_text=True)

    switch(conn, False)
    switch(conn, True)

    after = (
        [tuple(r) for r in conn.execute("SELECT ordinal, playlist_id FROM generation")],
        [tuple(r) for r in conn.execute("SELECT playlist_id, generation_declined FROM snapshot ORDER BY 1")],
    )
    assert after == before
    assert (generations.suggesting(conn), generations.current_pattern(conn)) == (False, "V#")
    assert client.get("/generations").get_data(as_text=True) == page_on


# -- the settings page --------------------------------------------------------------------------


def test_the_settings_form_writes_the_three_settings_and_recomputes_on_the_switch(client, conn, lib, monkeypatch):
    # source: everyone-settings-AE1.md §3.1 -- three per-account settings on a
    # Generations card; changing the switch recomputes scores, changing only the
    # pattern or suggestions does not.
    calls = []
    monkeypatch.setattr(scoring, "recompute", lambda c: calls.append(1))

    client.post("/settings/generations", data={"generations": ["0", "1"], "suggest": ["0"], "pattern": "Fav *"})
    assert (generations.suggesting(conn), generations.current_pattern(conn), calls) == (False, "Fav *", [])

    client.post("/settings/generations", data={"generations": "0"})
    assert (generations.enabled(conn), calls) == (False, [1])
    body = client.get("/settings").get_data(as_text=True)
    assert 'name="pattern"' not in body  # shown only while generations are on
    assert 'name="generations"' in body


def test_a_bad_pattern_is_refused_with_a_message_and_nothing_is_saved(client, conn):
    # source: everyone-settings-AE1.md §3.2 -- empty or over 100 characters is
    # refused on save with a message.
    resp = client.post("/settings/generations", data={"generations": "1", "pattern": "x" * 101}, follow_redirects=True)

    assert "The pattern must be 1 to 100 characters." in resp.get_data(as_text=True)
    assert generations.current_pattern(conn) == "v#.#.#"


def test_settings_are_per_account(app, client, conn):
    # source: everyone-settings-AE1.md §11 -- "one account's settings reaching
    # another's": every setting lives in the account's own file.
    client.post("/settings/generations", data={"generations": "0", "pattern": "x"})
    other = db.connect(2)
    try:
        assert generations.enabled(other) is True
        assert generations.current_pattern(other) == "v#.#.#"
    finally:
        other.close()


def test_the_library_switch_writes_and_recomputes(client, conn, monkeypatch):
    # source: everyone-settings-AE1.md §4.1 -- off by default; flipping it is a
    # scoring input.
    calls = []
    monkeypatch.setattr(scoring, "recompute", lambda c: calls.append(1))

    client.post("/settings/library", data={"count_others": ["0", "1"]})
    assert (db.count_others(conn), calls) == (True, [1])
    client.post("/settings/library", data={"count_others": ["0", "1"]})
    assert calls == [1]  # unchanged value, no recompute
    client.post("/settings/library", data={"count_others": "0"})
    assert (db.count_others(conn), calls) == (False, [1, 1])
