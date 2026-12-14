"""Advanced options and the pages the old /dev pages became
(docs/specs/advanced-mode-AF1.md): the switch and its gate, the navigation, the
home suggestions, the Playlists and Plays pages, v1's last_changed sort, and the
automatic round-trip."""

import json
import re
import threading
from datetime import timedelta

import pytest

import artists
import autorefresh
import builders
import db
import history_import
import jobs
import roundtrip
import routes_catalog
import snapshot
import suggestions
from conftest import FROZEN_NOW
from test_autorefresh import _connect, _iso
from test_routes import corpus, stub_jobs  # noqa: F401  (fixtures)

OFF_NOTE = "Advanced options are off."


def gated(resp):
    """Whether a response is the Advanced gate's own 404, not some other 404."""
    return resp.status_code == 404 and OFF_NOTE in resp.get_data(as_text=True)


# -- The switch (§2.2, §4) --------------------------------------------------------


def test_every_advanced_route_is_gated_while_the_switch_is_off(client, corpus, conn, stub_jobs):  # noqa: F811
    # source: advanced-mode-AF1.md §2.2 -- "Every Advanced page route and every endpoint
    # only Advanced pages use answers 404 while it is off"; the list is the route
    # catalog's `advanced` flag, not a second hand list. *Replaces the rule that every
    # /dev page was reachable by any signed-in account.*
    assert db.advanced_enabled(conn) is False
    cases = [c for c in routes_catalog.cases_for(conn) if c.advanced]
    assert len(cases) >= 30  # the catalog really carries the list

    for case in cases:
        assert gated(routes_catalog.issue(client, case)), case.slug


def test_the_normal_routes_are_never_gated_by_the_switch(client, corpus, conn, stub_jobs, fake_spotify):  # noqa: F811
    # source: advanced-mode-AF1.md §4 -- "a route not listed as Advanced is never gated
    # by it"; the Normal list read off the same catalog.
    normal = {
        "index", "playlists_page", "plays_page", "grouping_page", "grouping_review",
        "grouping_group_deep_link", "import_page", "refresh_snapshot", "snapshot_status",
        "import_history", "history_status", "api_canonical_queue", "api_canonical_queue_check",
        "api_canonical_apply", "api_canonical_pin", "alias_artists", "unmerge_artist",
        "alias_roundtrip_uris", "settings_advanced", "suggestions_dismiss",
    }
    cases = [c for c in routes_catalog.cases_for(conn) if c.endpoint in normal and not c.advanced]
    assert {c.endpoint for c in cases} == normal

    # Every case the catalog does not flag, not only the spec's named Normal list: a
    # gate added to some other route would otherwise 404 in the sweep unnoticed.
    for case in [c for c in routes_catalog.cases_for(conn) if not c.advanced]:
        assert not gated(routes_catalog.issue(client, case)), case.slug
        assert not db.advanced_enabled(conn), case.slug  # nothing in the sweep turned it on


def test_the_pages_render_with_the_switch_on(client, conn, advanced_on):
    # source: advanced-mode-AF1.md §2.2 -- "With it on, the Advanced pages render."
    for path in ("/advanced", "/advanced/library", "/advanced/grouping", "/advanced/import",
                 "/advanced/round-trip", "/advanced/scoring", "/advanced/grouping/cross",
                 "/advanced/grouping/review"):
        assert client.get(path).status_code == 200, path


def test_the_queue_endpoint_is_normal_with_tracks_and_advanced_without(client, corpus, conn):  # noqa: F811
    # source: advanced-mode-AF1.md §3.3 -- "/api/canonical/queue serves both: with
    # tracks= it is normal; without it, Advanced only."
    t1, t2 = corpus["tracks"]

    assert client.get(f"/api/canonical/queue?tracks={t1},{t2}").status_code == 200
    assert gated(client.get("/api/canonical/queue"))
    assert gated(client.get("/api/canonical/queue?queue=pending"))
    assert gated(client.get("/advanced/grouping/review"))
    # The ad-hoc screen answers without the switch, and refuses without tracks.
    assert client.get(f"/grouping/review?tracks={t1},{t2}").status_code == 200
    assert client.get("/grouping/review").status_code == 400


def test_a_review_screen_exits_to_the_page_it_came_from(client, corpus, advanced_on):  # noqa: F811
    # source: advanced-mode-AF1.md §3.3 -- "Exit links lead back to /grouping from the
    # ad-hoc screen and to /advanced/grouping from the queues."
    t1, t2 = corpus["tracks"]

    adhoc = client.get(f"/grouping/review?tracks={t1},{t2}").get_data(as_text=True)
    queue = client.get("/advanced/grouping/review").get_data(as_text=True)

    assert 'href="/grouping">&larr; Grouping and Aliases' in adhoc
    assert 'href="/advanced/grouping">&larr; Grouping' in queue


@pytest.mark.parametrize("path", [
    "/dev", "/dev/snapshot", "/dev/canonical", "/dev/canonical/review", "/dev/canonical/cross",
    "/dev/canonical/group/1", "/dev/artists", "/dev/import", "/dev/scrobble",
    "/dev/roundtrip", "/dev/scoring",
])
def test_the_old_dev_urls_no_longer_exist(client, advanced_on, path):
    # source: advanced-mode-AF1.md §3 -- "Every old /dev/... URL simply stops existing
    # (404, no redirects)." Asked with the switch on, so a 404 is not the gate's.
    resp = client.get(path)

    assert resp.status_code == 404
    assert OFF_NOTE not in resp.get_data(as_text=True)


# -- Where the switch is set (§2.1) -----------------------------------------------


def test_the_settings_post_turns_the_switch_on_and_off(client, conn):
    # source: advanced-mode-AF1.md §2.1 -- POST /settings/advanced saves the setting.
    assert db.advanced_enabled(conn) is False

    assert client.post("/settings/advanced", data={"advanced": ["0", "1"]}).status_code == 302
    assert db.advanced_enabled(conn) is True
    assert client.post("/settings/advanced", data={"advanced": ["0"]}).status_code == 302
    assert db.advanced_enabled(conn) is False


def test_an_unknown_switch_value_is_a_400_and_changes_nothing(client, conn, advanced_on):
    # source: advanced-mode-AF1.md §2.1 -- "an unknown value is a 400".
    assert client.post("/settings/advanced", data={"advanced": "maybe"}).status_code == 400
    assert client.post("/settings/advanced", data={}).status_code == 400
    assert db.advanced_enabled(conn) is True


def test_a_stray_stored_value_is_off(conn):
    # source: advanced-mode-AF1.md §2.1 -- "'1' on; absent or anything else is off".
    assert db.advanced_enabled(conn) is False
    db.set_meta(conn, db.ADVANCED_KEY, "true")
    assert db.advanced_enabled(conn) is False


def test_the_settings_page_shows_the_switch_in_its_current_state(client, conn):
    # source: advanced-mode-AF1.md §2.1 -- the Advanced options card.
    off = client.get("/settings").get_data(as_text=True)
    db.set_advanced(conn, True)
    conn.commit()
    on = client.get("/settings").get_data(as_text=True)

    assert re.search(r'id="advanced"[^>]*checked', off) is None
    assert re.search(r'id="advanced"[^>]*checked', on) is not None


# -- What the switch shows (§2.2, §2.4) --------------------------------------------


def test_the_navbar_icon_exists_only_with_the_switch_on(client, conn):
    # source: advanced-mode-AF1.md §2.2 -- "The navbar's Advanced icon ... renders only
    # while it is on". *Replaces the always-present gear.*
    assert 'class="nav-dev dropdown"' not in client.get("/playlists").get_data(as_text=True)
    db.set_advanced(conn, True)
    conn.commit()
    assert 'class="nav-dev dropdown"' in client.get("/playlists").get_data(as_text=True)


def test_the_exclude_toggle_exists_only_with_the_switch_on(client, corpus, conn):  # noqa: F811
    # source: advanced-mode-AF1.md §2.2 -- "The playlist page's exclude toggle renders
    # only while it is on."
    page = f"/playlist/{corpus['playlist']}"
    assert 'id="exclude-toggle"' not in client.get(page).get_data(as_text=True)
    db.set_advanced(conn, True)
    conn.commit()
    assert 'id="exclude-toggle"' in client.get(page).get_data(as_text=True)


@pytest.mark.parametrize("page, link", [
    ("/playlists", "/advanced/library"),
    ("/grouping", "/advanced/grouping"),
    ("/import", "/advanced/import"),
    ("/import", "/advanced/round-trip"),
    ("/advanced/library", "/playlists"),
    ("/advanced/grouping", "/grouping"),
    ("/advanced/import", "/import"),
    ("/advanced/round-trip", "/import"),
    ("/advanced/round-trip", "/grouping"),
])
def test_cross_links_exist_only_with_the_switch_on(client, conn, page, link):
    # source: advanced-mode-AF1.md §2.4 -- the table of cross-links, "shown while
    # Advanced is on". An Advanced page is only reachable with it on, so its back
    # link is checked there.
    needle = f'class="advanced-link" href="{link}"'
    db.set_advanced(conn, True)
    conn.commit()
    assert needle in client.get(page).get_data(as_text=True)
    if not page.startswith("/advanced"):
        db.set_advanced(conn, False)
        conn.commit()
        assert needle not in client.get(page).get_data(as_text=True)


def test_scoring_has_no_back_link(client, advanced_on):
    # source: advanced-mode-AF1.md §2.4 -- "Scoring (no normal counterpart; no back link)".
    assert 'class="advanced-link"' not in client.get("/advanced/scoring").get_data(as_text=True)


def test_the_artist_page_always_links_to_manage_aliases(client, corpus, conn):  # noqa: F811
    # source: advanced-mode-AF1.md §2.4 -- the link "is shown whatever the switch".
    builders.make_artist(conn, "ar-x", name="Same Name")
    builders.make_artist(conn, "ar-y", name="Same Name")
    artists.mark_same(conn, "ar-x", "ar-y")
    conn.commit()
    canonical_id = conn.execute("SELECT canonical_artist_id FROM artist_alias").fetchone()[0]

    body = client.get(f"/artist/{canonical_id}").get_data(as_text=True)

    assert 'href="/grouping#artists">Manage aliases' in body


# -- Navigation (§5) --------------------------------------------------------------


def _hrefs(fragment):
    return re.findall(r'href="([^"]+)"', fragment)


def test_the_navbar_and_the_home_cards_come_from_one_list(client, corpus, conn):  # noqa: F811
    # source: advanced-mode-AF1.md §5 -- "Home's Jump to cards mirror the navbar links
    # exactly, Home itself excluded"; Generations in both only while on.
    body = client.get("/").get_data(as_text=True)
    nav = body.split('<ul class="navbar-nav')[1].split("</ul>")[0]
    cards = body.split('class="quick-links"')[1].split("</section>")[0]

    nav_links = [h for h in _hrefs(nav) if h != "/"]
    assert nav_links == ["/playlists", "/plays", "/grouping", "/import", "/canvas", "/generations"]
    assert _hrefs(cards) == nav_links


def test_generations_leaves_both_lists_when_off(client, corpus, conn):  # noqa: F811
    # source: advanced-mode-AF1.md §5 -- "Generations appears in both only while on."
    import generations

    generations.set_settings(conn, on=False)
    conn.commit()
    body = client.get("/").get_data(as_text=True)

    assert "/generations" not in body.split('class="quick-links"')[1]
    assert 'href="/generations"' not in body


# -- Playlists (§3.1, §8) ---------------------------------------------------------


def test_playlists_are_last_changed_first_with_never_changed_last(client, conn):
    # source: advanced-mode-AF1.md §3.1 -- "Sorted last changed first, then name; a
    # playlist that has never changed last"; unfollowed never listed, Liked Songs is.
    builders.make_playlist(conn, "p-old", name="Bravo", last_changed_at="2026-01-01T00:00:00Z")
    builders.make_playlist(conn, "p-new", name="Zulu", last_changed_at="2026-06-01T00:00:00Z")
    builders.make_playlist(conn, "p-tie", name="Alpha", last_changed_at="2026-01-01T00:00:00Z")
    builders.make_playlist(conn, "p-never", name="Aardvark", last_changed_at=None)
    builders.make_playlist(conn, "p-gone", name="Unfollowed", last_changed_at="2026-12-01T00:00:00Z",
                           unfollowed_at="2026-12-02T00:00:00Z")
    builders.make_playlist(conn, snapshot.LIKED_PLAYLIST_ID, name="Liked Songs",
                           last_changed_at="2026-03-01T00:00:00Z")
    conn.commit()

    body = client.get("/playlists").get_data(as_text=True)
    names = re.findall(r'href="/playlist/[^"]+">([^<]+)</a>', body)

    assert names == ["Zulu", "Liked Songs", "Alpha", "Bravo", "Aardvark"]


def test_playlists_page_two_holds_the_hundred_and_first(client, conn):
    # source: advanced-mode-AF1.md §3.1 -- "100 a page with page links when there are more".
    for i in range(101):
        builders.make_playlist(conn, f"p-{i:03d}", name=f"List {i:03d}",
                               last_changed_at=f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}Z")
    conn.commit()

    first = client.get("/playlists").get_data(as_text=True)
    second = client.get("/playlists?page=2").get_data(as_text=True)

    assert first.count('href="/playlist/') == 100 and "List 000" not in first
    assert second.count('href="/playlist/') == 1 and "List 000" in second
    assert 'href="/playlists?page=2"' in first


def test_v1_sorts_playlists_by_last_changed_and_carries_the_field(client, conn):
    # source: advanced-mode-AF1.md §8 -- "last_changed as a sort key for playlists
    # (descending puts the most recent first; a never-changed playlist sorts as oldest),
    # and playlist summaries gain last_changed_at." *Replaces the list of playlist sort
    # keys without it.*
    builders.make_playlist(conn, "p-mid", name="Mid", last_changed_at="2026-03-01T00:00:00Z")
    builders.make_playlist(conn, "p-new", name="New", last_changed_at="2026-09-01T00:00:00Z")
    builders.make_playlist(conn, "p-never", name="Never", last_changed_at=None)
    conn.commit()

    desc = client.get("/api/v1/playlists?sort=-last_changed").get_json()["items"]
    asc = client.get("/api/v1/playlists?sort=last_changed").get_json()["items"]

    assert [p["id"] for p in desc] == ["p-new", "p-mid", "p-never"]
    assert [p["id"] for p in asc] == ["p-never", "p-mid", "p-new"]
    assert desc[0]["last_changed_at"] == "2026-09-01T00:00:00Z"
    assert desc[2]["last_changed_at"] is None
    assert client.get("/api/v1/tracks?sort=last_changed").status_code == 400


def test_the_refresh_button_is_on_playlists_but_the_other_controls_are_not(client, conn):
    # source: advanced-mode-AF1.md §3.1 -- "Full pull, Backfill and Stop are not here."
    body = client.get("/playlists").get_data(as_text=True)

    assert 'id="refresh-btn"' in body
    for gone in ("pull-btn", "backfill-btn", "snapshot-stop-btn"):
        assert f'id="{gone}"' not in body


# -- Library pulls: the excluded section (§3.2) -----------------------------------


def test_excluded_playlists_are_listed_and_the_add_control_offers_only_the_rest(client, conn, advanced_on):
    # source: advanced-mode-AF1.md §3.2 -- a list with a Remove each, and a dropdown of
    # the followed, not-excluded playlists.
    builders.make_playlist(conn, "p-out", name="Left Out", excluded=1)
    builders.make_playlist(conn, "p-in", name="Counted")
    builders.make_playlist(conn, "p-gone", name="Dropped", unfollowed_at="2026-12-02T00:00:00Z")
    conn.commit()

    body = client.get("/advanced/library").get_data(as_text=True)
    listed = body.split('id="excluded-list"')[1].split("</ul>")[0]
    options = body.split('id="exclude-add-select"')[1].split("</select>")[0]

    assert "Left Out" in listed and 'data-exclude-set="0"' in listed
    assert "Counted" not in listed
    assert 'value="p-in"' in options
    assert 'value="p-out"' not in options and 'value="p-gone"' not in options


def test_the_add_control_is_absent_when_every_playlist_is_already_excluded(client, conn, advanced_on):
    # source: advanced-mode-AF1.md §3.2 -- "a dropdown of the followed, not-excluded playlists".
    builders.make_playlist(conn, "p-out", name="Left Out", excluded=1)
    conn.commit()

    body = client.get("/advanced/library").get_data(as_text=True)

    assert 'id="exclude-add-select"' not in body and "Left Out" in body


def test_adding_excludes_and_removing_includes_again(client, conn, advanced_on):
    # source: advanced-mode-AF1.md §3.2 -- "Both go through the existing POST
    # /api/snapshot/exclude."
    builders.make_playlist(conn, "p-x", name="X")
    conn.commit()

    client.post("/api/snapshot/exclude", json={"playlist_ids": ["p-x"], "excluded": True})
    assert conn.execute("SELECT excluded FROM snapshot WHERE playlist_id = 'p-x'").fetchone()[0] == 1
    client.post("/api/snapshot/exclude", json={"playlist_ids": ["p-x"], "excluded": False})
    assert conn.execute("SELECT excluded FROM snapshot WHERE playlist_id = 'p-x'").fetchone()[0] == 0


def test_library_pulls_has_no_generation_banner(client, conn, corpus, advanced_on):  # noqa: F811
    # source: advanced-mode-AF1.md §3.2 -- "The pending-generation banner ... is not here."
    builders.make_playlist(conn, "p-v2", name="v2.0.0")
    conn.commit()

    assert "looks like a new generation" not in client.get("/advanced/library").get_data(as_text=True)


# -- Plays (§3.7) -----------------------------------------------------------------


def _fifty_one_plays(conn):
    for i in range(51):
        builders.make_track(conn, f"pt-{i:02d}", name=f"Song {i:02d}")
        builders.make_play(conn, track_id=f"pt-{i:02d}", ts=builders.days_ago(i), row_hash=f"h-{i}")
    conn.commit()


def test_plays_are_newest_first_fifty_a_page(client, conn):
    # source: advanced-mode-AF1.md §3.7 -- "newest first, 50 a page with Newer / Older
    # links and the page number."
    _fifty_one_plays(conn)

    first = client.get("/plays").get_data(as_text=True)
    second = client.get("/plays?page=2").get_data(as_text=True)

    names = re.findall(r'href="/track/[^"]+">([^<]+)</a>', first)
    assert names[0] == "Song 00" and names[-1] == "Song 49" and len(names) == 50
    assert "Song 50" not in first and "Older" in first and "Newer" not in first
    assert re.findall(r'href="/track/[^"]+">([^<]+)</a>', second) == ["Song 50"]
    assert "Newer" in second and "Older" not in second
    assert "Page 2 of 2" in second


def test_an_unresolved_play_shows_the_reported_names_unlinked(client, conn):
    # source: advanced-mode-AF1.md §3.7 -- "A play that does not resolve to a track shows
    # the names the export reported for it, unlinked, with no cover image."
    builders.make_play(conn, uri="spotify:track:ghost", ts=builders.days_ago(0),
                       reported_track_name="Ghost Song", reported_artist_name="Ghost Band",
                       reported_album_name="Ghost Album")
    conn.commit()

    body = client.get("/plays").get_data(as_text=True)
    row = body.split('id="plays-table"')[1]

    assert "Ghost Song" in row and "Ghost Band" in row and "Ghost Album" in row
    assert 'href="/track/' not in row and "<img" not in row


def test_a_play_links_its_track_artist_album_and_context(client, conn):
    # source: advanced-mode-AF1.md §3.7 -- the columns; Played from through context_link.
    builders.make_playlist(conn, "p-ctx", name="Context List")
    builders.make_track(conn, "pt-1", name="Linked Song")
    builders.make_play(conn, track_id="pt-1", ts=builders.days_ago(0), context_uri="spotify:playlist:p-ctx")
    conn.commit()

    body = client.get("/plays").get_data(as_text=True)

    assert 'href="/track/pt-1">Linked Song' in body
    assert 'href="/playlist/p-ctx">Context List' in body
    assert re.search(r'href="/artist/[^"]+"', body) and re.search(r'href="/album/[^"]+"', body)


# -- Data Import (§3.4) -----------------------------------------------------------


def test_the_import_page_names_the_waiting_tracks_and_links_settings_only_without_a_playlist(client, conn):
    # source: advanced-mode-AF1.md §3.4 -- the round-trip's status line, with "a link to
    # /settings' round-trip card" only "when a round-trip playlist is not set and that
    # count is above zero".
    _no_loader(conn)
    link = 'href="/settings#round-trip"'
    assert link not in client.get("/import").get_data(as_text=True)  # nothing waiting

    builders.make_play(conn, uri="spotify:track:u1")
    builders.make_play(conn, uri="spotify:track:u2", row_hash="h2")
    conn.commit()
    without = client.get("/import").get_data(as_text=True)
    assert "2 tracks waiting to be looked up on Spotify" in without and link in without

    db.set_meta(conn, roundtrip.LOADER_META_KEY, "L" * 22)
    conn.commit()
    with_loader = client.get("/import").get_data(as_text=True)
    assert "2 tracks waiting to be looked up on Spotify" in with_loader and link not in with_loader


def test_the_import_page_has_no_reimport_button_and_the_advanced_page_has(client, conn, advanced_on):
    # source: advanced-mode-AF1.md §3.4 -- Re-import is Advanced's; the upload is the normal page's.
    normal = client.get("/import").get_data(as_text=True)
    advanced = client.get("/advanced/import").get_data(as_text=True)

    assert 'id="upload-form"' in normal and 'id="reimport-btn"' not in normal
    assert 'id="reimport-btn"' in advanced and 'id="upload-form"' not in advanced
    assert 'id="scrobble-poll-btn"' in advanced  # the Scrobble page merged in


# -- Suggestions (§6) -------------------------------------------------------------


def _suggested(client):
    body = client.get("/").get_data(as_text=True)
    return re.findall(r'data-suggestion="(\w+)"', body)


def _settled(client, conn):
    """The two cards onboarding added (onboarding-AD1.md §13) out of the way: an account
    with a recent import and its second-factor card dismissed. Every test below is about
    the AF1 kinds, and a fixture account would otherwise carry both."""
    stamp = FROZEN_NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "INSERT INTO play_import (kind, folder, files_parsed, rows_read, rows_inserted, range_start, range_end) "
        "VALUES ('upload', 'f', 1, 1, 1, ?, ?)", (stamp, stamp))
    conn.commit()
    client.post("/suggestions/dismiss", data={"kind": "second_factor"})


def _no_loader(conn):
    """The suite's account has a round-trip playlist set from the start; these tests
    are about an account that has not set one."""
    conn.execute("DELETE FROM meta WHERE key = ?", (roundtrip.LOADER_META_KEY,))
    conn.commit()


def _same_name_artists(conn, ids, name="Twin"):
    for artist_id in ids:
        builders.make_artist(conn, artist_id, name=name)
    conn.commit()


def test_no_suggestions_section_when_there_is_nothing(client, conn):
    # source: advanced-mode-AF1.md §6 -- "absent when it has nothing to show".
    _settled(client, conn)
    body = client.get("/").get_data(as_text=True)

    assert "Suggestions" not in body and _suggested(client) == []


def test_the_artists_suggestion_shows_with_its_count_and_link(client, conn):
    # source: advanced-mode-AF1.md §6 -- the `artists` kind: "n possible duplicate artist
    # pairs to check" (n counts pairs: three same-named artists are three pairs), arrow to
    # /grouping#artists.
    _settled(client, conn)
    _same_name_artists(conn, ["ar-1", "ar-2", "ar-3", "ar-4"])

    body = client.get("/").get_data(as_text=True)

    assert _suggested(client) == ["artists"]
    assert "6 possible duplicate artist pairs to check" in body
    assert 'href="/grouping#artists"' in body


def test_the_aliases_suggestion_counts_uris_awaiting_an_alias(client, conn):
    # source: advanced-mode-AF1.md §6 -- the `aliases` kind.
    for i in (1, 2):
        builders.make_play(conn, uri=f"spotify:track:r{i}", row_hash=f"h{i}")
        conn.execute("INSERT INTO roundtrip_failed_uri (requested_uri, state) VALUES (?, 'needs_review')",
                     (f"spotify:track:r{i}",))
    conn.commit()

    body = client.get("/").get_data(as_text=True)

    assert "aliases" in _suggested(client)
    assert "2 tracks need a manual alias" in body and 'href="/grouping#aliases"' in body


def test_the_loader_suggestion_needs_waiting_tracks_and_no_playlist(client, conn):
    # source: advanced-mode-AF1.md §6 -- the `loader` kind: "no round-trip playlist is set
    # and remaining_uris is above zero".
    _no_loader(conn)
    assert "loader" not in _suggested(client)  # no playlist, nothing waiting

    builders.make_play(conn, uri="spotify:track:w1")
    conn.commit()
    body = client.get("/").get_data(as_text=True)
    assert "loader" in _suggested(client)
    assert "1 track can't be looked up without a round-trip playlist" in body
    assert 'href="/settings#round-trip"' in body

    db.set_meta(conn, roundtrip.LOADER_META_KEY, "L" * 22)
    conn.commit()
    assert "loader" not in _suggested(client)


def test_dismissing_hides_a_suggestion_and_only_that_one(client, conn):
    # source: advanced-mode-AF1.md §6 -- "Dismissing hides a suggestion until something
    # new arrives", per kind.
    _settled(client, conn)
    _no_loader(conn)
    _same_name_artists(conn, ["ar-1", "ar-2"])
    builders.make_play(conn, uri="spotify:track:w1")
    conn.commit()
    assert _suggested(client) == ["artists", "loader"]

    resp = client.post("/suggestions/dismiss", data={"kind": "artists"})

    assert resp.status_code == 302 and resp.headers["Location"] == "/"
    assert _suggested(client) == ["loader"]


def test_a_dismissed_suggestion_stays_hidden_while_its_set_only_shrinks_and_returns_with_one_new_member(client, conn):
    # source: advanced-mode-AF1.md §6 -- "A shrinking set therefore never brings one
    # back, and one new member does."
    _settled(client, conn)
    _same_name_artists(conn, ["ar-1", "ar-2", "ar-3"])
    client.post("/suggestions/dismiss", data={"kind": "artists"})
    assert _suggested(client) == []

    artists.mark_not_same(conn, "ar-1", "ar-2")  # one pair decided: the set shrinks
    conn.commit()
    assert _suggested(client) == []

    _same_name_artists(conn, ["ar-4"])  # a new artist: three new pairs
    assert _suggested(client) == ["artists"]


def test_the_stored_set_is_the_servers_not_the_requests(client, conn):
    # source: advanced-mode-AF1.md §6 -- "recomputes that set on the server, never
    # trusting the browser".
    _same_name_artists(conn, ["ar-1", "ar-2"])

    client.post("/suggestions/dismiss", data={"kind": "artists", "members": "[\"x|y\"]", "ids": "x|y"})

    assert json.loads(db.get_meta(conn, "suggestion_dismissed:artists")) == ["ar-1|ar-2"]


def test_an_unknown_kind_is_a_400_and_stores_nothing(client, conn):
    # source: advanced-mode-AF1.md §6 -- "a closed set; anything else is a 400".
    for kind in ("nope", "", "artists|loader"):
        assert client.post("/suggestions/dismiss", data={"kind": kind}).status_code == 400
    assert conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'suggestion_dismissed:%'").fetchone()[0] == 0


def test_the_generation_suggestion_posts_the_confirm_form_back_to_home(client, corpus, conn):  # noqa: F811
    # source: advanced-mode-AF1.md §6 -- Yes / No are "the existing /generations/confirm
    # form, returning to /". *Replaces /generations/confirm's return_to set*, which
    # named dev_snapshot.
    builders.make_playlist(conn, "p-v2", name="v2.0.0", last_changed_at=None)
    conn.commit()
    assert "generation" in _suggested(client)

    no = client.post("/generations/confirm",
                     data={"playlist_id": "p-v2", "decision": "no", "return_to": "index"})
    assert no.status_code == 302 and no.headers["Location"] == "/"
    assert "generation" not in _suggested(client)  # declining the playlist ends the prompt

    # The old name is no longer a destination: it falls back to /generations.
    stale = client.post("/generations/confirm",
                        data={"playlist_id": "p-v2", "decision": "no", "return_to": "dev_snapshot"})
    assert stale.headers["Location"].endswith("/generations")


def test_dismissing_the_generation_suggestion_leaves_the_playlist_pending(client, corpus, conn):  # noqa: F811
    # source: advanced-mode-AF1.md §6 -- "the X hides the suggestion and leaves the
    # playlist pending on /generations."
    import generations

    builders.make_playlist(conn, "p-v2", name="v2.0.0")
    conn.commit()

    client.post("/suggestions/dismiss", data={"kind": "generation"})

    assert "generation" not in _suggested(client)
    assert generations.pending_new_generation(conn)["playlist_id"] == "p-v2"


# -- The automatic round-trip (§7) ------------------------------------------------


@pytest.fixture
def auto(conn, monkeypatch):
    """A scheduler tick with every condition of §7 holding: the scheduler running in
    this process, automatic on, a playlist set, a pull an hour ago and no run since,
    and one played uri to look up. `calls` records each start; refresh is off so the
    tick offers the round-trip."""
    calls = []
    results = []

    def fake_start(reconcile_only=False):
        calls.append(reconcile_only)
        return results.pop(0) if results else True

    monkeypatch.setattr(roundtrip, "start", fake_start)
    monkeypatch.setattr(autorefresh, "account_ids", lambda: [1])
    monkeypatch.setattr(autorefresh, "_running", True)
    _connect(conn, last_refresh_ago=timedelta(hours=1), interval="off")
    db.set_meta(conn, roundtrip.LOADER_META_KEY, "L" * 22)
    builders.make_play(conn, uri="spotify:track:unknown1")
    conn.commit()
    fake_start.calls, fake_start.results = calls, results
    return fake_start


def tick():
    autorefresh.serve_due(FROZEN_NOW)


def test_it_starts_after_a_completed_pull_when_every_condition_holds(conn, auto):
    # source: advanced-mode-AF1.md §7, Start 1.
    tick()

    assert auto.calls == [False]


def test_it_does_not_start_with_the_setting_off(conn, auto):
    # source: advanced-mode-AF1.md §7 -- "Run automatically" off.
    roundtrip.set_auto(conn, False)
    conn.commit()

    tick()

    assert auto.calls == []


def test_the_setting_is_on_when_absent_and_a_stray_value_is_off(conn):
    # source: advanced-mode-AF1.md §7 -- "absent or '1' on, '0' off".
    assert roundtrip.auto_enabled(conn) is True
    db.set_meta(conn, roundtrip.AUTO_META_KEY, "1")
    assert roundtrip.auto_enabled(conn) is True
    db.set_meta(conn, roundtrip.AUTO_META_KEY, "0")
    assert roundtrip.auto_enabled(conn) is False
    db.set_meta(conn, roundtrip.AUTO_META_KEY, "yes")
    assert roundtrip.auto_enabled(conn) is False


def test_it_does_not_start_without_a_round_trip_playlist(conn, auto):
    # source: advanced-mode-AF1.md §7 -- "Must never: start without a round-trip playlist set".
    conn.execute("DELETE FROM meta WHERE key = ?", (roundtrip.LOADER_META_KEY,))
    conn.commit()

    tick()

    assert auto.calls == []


def test_it_does_not_start_into_a_standing_back_off_but_does_once_it_is_past(conn, auto):
    # source: advanced-mode-AF1.md §7 -- "no back-off stored or it is past".
    db.set_meta(conn, snapshot.AUTO_BACKOFF_KEY, _iso(FROZEN_NOW + timedelta(hours=1)))
    conn.commit()
    tick()
    assert auto.calls == []

    db.set_meta(conn, snapshot.AUTO_BACKOFF_KEY, _iso(FROZEN_NOW - timedelta(minutes=1)))
    conn.commit()
    tick()
    assert auto.calls == [False]


def test_it_does_not_start_with_nothing_queued(conn, auto):
    # source: advanced-mode-AF1.md §7 -- "remaining_uris is above zero".
    conn.execute("DELETE FROM play")
    conn.commit()

    tick()

    assert auto.calls == []


def test_it_does_not_start_before_any_pull_has_completed(conn, auto):
    # source: advanced-mode-AF1.md §7 -- "the account's latest completed pull ... is later
    # than its latest round-trip run".
    conn.execute("DELETE FROM meta WHERE key IN ('last_refresh_at', 'last_full_pull_at')")
    conn.commit()

    tick()

    assert auto.calls == []


def test_it_starts_at_most_once_per_completed_pull_whatever_the_outcome(conn, auto):
    # source: advanced-mode-AF1.md §7 -- "at most one automatic run per completed pull,
    # whatever the run's outcome, including a guard failure".
    conn.execute(
        "INSERT INTO roundtrip_run (started_at, outcome, error) VALUES (?, 'error', 'guard failed')",
        (_iso(FROZEN_NOW - timedelta(minutes=30)),),
    )
    conn.commit()
    tick()
    assert auto.calls == []  # a run started after the pull, and it failed: not again

    # A run from before the pull does not count: a newer pull is owed one.
    conn.execute("UPDATE roundtrip_run SET started_at = ?", (_iso(FROZEN_NOW - timedelta(hours=2)),))
    conn.commit()
    tick()
    assert auto.calls == [False]


def test_a_tick_that_started_a_refresh_offers_no_round_trip(conn, auto, monkeypatch):
    # source: advanced-mode-AF1.md §7 -- "for an account the scheduler did not start a
    # refresh for": a refresh just started has no completed pull to follow yet.
    _connect(conn, last_refresh_ago=timedelta(hours=13), interval="12h")
    started = []
    monkeypatch.setattr(snapshot, "start_refresh", lambda auto=False: started.append(auto) or True)

    tick()

    assert started == [True] and auto.calls == []


def test_a_refused_start_is_tried_again_on_the_next_tick(conn, auto):
    # source: advanced-mode-AF1.md §7 -- "A refused start (the slot is busy) is simply
    # tried again next tick."
    auto.results.append(False)

    tick()
    tick()

    assert auto.calls == [False, False]


def test_it_never_starts_in_a_process_the_scheduler_is_not_running_in(conn, auto, monkeypatch):
    # source: advanced-mode-AF1.md §7 -- "Production only"; `create_app()` alone starts nothing.
    monkeypatch.setattr(autorefresh, "_running", False)

    tick()
    assert roundtrip.maybe_auto_start(conn, FROZEN_NOW) is False
    assert roundtrip.maybe_auto_start(conn, FROZEN_NOW, after_import=True) is False

    assert auto.calls == []


def test_an_import_that_succeeds_starts_it_without_a_pull_after_it(conn, auto):
    # source: advanced-mode-AF1.md §7, Start 2 -- "under the same conditions minus the
    # pull ordering". A run since the pull would stop Start 1; the import still starts one.
    conn.execute("INSERT INTO roundtrip_run (started_at, outcome) VALUES (?, 'completed')",
                 (_iso(FROZEN_NOW - timedelta(minutes=5)),))
    conn.commit()

    history_import._after_import(True)

    assert auto.calls == [False]


def test_an_import_that_failed_starts_nothing_and_the_other_conditions_still_hold(conn, auto):
    # source: advanced-mode-AF1.md §7, Start 2 -- "when an import job finishes successfully".
    history_import._after_import(False)
    assert auto.calls == []

    roundtrip.set_auto(conn, False)
    conn.commit()
    history_import._after_import(True)
    assert auto.calls == []


def test_a_rate_limited_run_stores_the_back_off_for_every_starter(conn, monkeypatch):
    # source: advanced-mode-AF1.md §7 -- "A round-trip that ends RateLimited stores
    # snapshot.AUTO_BACKOFF_KEY from its Retry-After, whoever started it".
    builders.make_play(conn, uri="spotify:track:u0")
    conn.commit()
    monkeypatch.setattr(roundtrip, "_guard", lambda c, sp: 0)
    monkeypatch.setattr(roundtrip, "get_spotify_client", lambda account_id=None: object())

    def blocked(*args):
        raise jobs.RateLimited(3600)

    monkeypatch.setattr(roundtrip, "_run_batch", blocked)

    roundtrip._run()

    stored = db.get_meta(conn, snapshot.AUTO_BACKOFF_KEY)
    assert stored == roundtrip._status.get()["retry_at"] and stored > _iso(FROZEN_NOW)


def test_the_after_hook_runs_once_the_slot_is_free_and_only_on_success(monkeypatch):
    # source: advanced-mode-AF1.md §7 -- "jobs.py holds the slot until the job function
    # returns, so the start has to happen after the slot is released".
    seen = []
    crashed = []
    monkeypatch.setattr(threading, "excepthook", lambda args: crashed.append(args.exc_type))

    def run(target, **kw):
        done = threading.Event()

        def after(result):
            seen.append((result, jobs.active()))
            done.set()

        assert jobs.try_start("history_import", target, after=after, **kw)
        return done

    assert run(lambda: "ok").wait(5)
    assert seen == [("ok", None)]  # the slot was already free inside the hook

    def boom():
        raise RuntimeError("job crashed")

    finished = threading.Event()

    def crash():
        try:
            boom()
        finally:
            finished.set()

    jobs.try_start("history_import", crash, after=lambda r: seen.append("bad"))
    assert finished.wait(5)
    jobs.drain()
    assert seen == [("ok", None)]  # a job that raised never reaches its hook
    assert crashed == [RuntimeError]


def test_the_scheduler_is_still_the_only_thing_that_starts_a_round_trip_unasked():
    # source: advanced-mode-AF1.md §7 -- "Must never: start in a process serve.py did not
    # start". Both automatic starts go through maybe_auto_start, which checks the thread.
    import inspect

    assert "running_here()" in inspect.getsource(roundtrip.maybe_auto_start)


# -- Added at verify, from the mutants the tests above let through -----------------


def test_a_suggestion_back_after_a_dismissal_counts_its_whole_set(client, conn):
    # source: advanced-mode-AF1.md §6 -- "n possible duplicate artist pairs to check": n is what is
    # there to check now, not only what arrived since the dismissal.
    _same_name_artists(conn, ["ar-1", "ar-2"])
    client.post("/suggestions/dismiss", data={"kind": "artists"})

    _same_name_artists(conn, ["ar-3"])  # two new pairs beside the dismissed one

    assert "3 possible duplicate artist pairs to check" in client.get("/").get_data(as_text=True)


def test_a_run_started_in_the_same_second_the_pull_completed_counts_as_after_it(conn, auto):
    # source: advanced-mode-AF1.md §7 -- the pull must be "later than its latest
    # round-trip run's started_at": equal is not later.
    conn.execute("INSERT INTO roundtrip_run (started_at, outcome) VALUES (?, 'completed')",
                 (db.get_meta(conn, "last_refresh_at"),))
    conn.commit()

    tick()

    assert auto.calls == []


def test_an_import_starts_nothing_for_an_account_with_no_spotify_connection(conn, auto):
    # source: advanced-mode-AF1.md "Where the implementation departed" -- the tick only
    # visits connected accounts, so the import's start checks the connection itself.
    conn.execute("UPDATE spotify_app SET token_enc = NULL WHERE id = 1")
    conn.commit()

    history_import._after_import(True)

    assert auto.calls == []


def test_an_import_reports_whether_it_succeeded_to_its_after_hook(conn, tmp_path):
    # source: advanced-mode-AF1.md §7, Start 2 -- "when an import job finishes
    # successfully": _run_import's return value is what _after_import is told.
    good = tmp_path / "good"
    good.mkdir()
    assert history_import._run_import("reimport", str(good), "export.zip") is True

    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "Streaming_History_Audio_2024.json").write_text("not valid json{", encoding="utf-8")
    assert history_import._run_import("reimport", str(bad), "export.zip") is False


def test_a_play_from_a_context_symr_does_not_hold_links_out_to_spotify(client, conn):
    # source: advanced-mode-AF1.md §3.7 -- Played from through `context_link`, which links
    # into Symr only when Symr has the entity.
    builders.make_track(conn, "pt-1", name="Linked Song")
    builders.make_play(conn, track_id="pt-1", ts=builders.days_ago(0),
                       context_uri="spotify:playlist:notmineatall0000000000")
    conn.commit()

    row = client.get("/plays").get_data(as_text=True).split('id="plays-table"')[1]

    assert "open.spotify.com/playlist/notmineatall0000000000" in row
    assert 'href="/playlist/notmineatall0000000000"' not in row


def test_a_switch_value_after_the_hidden_zero_must_be_zero_or_one(client, conn, advanced_on):
    # source: advanced-mode-AF1.md §2.1 -- "an unknown value is a 400", including the
    # checkbox's own value behind the form's hidden "0".
    assert client.post("/settings/advanced", data={"advanced": ["0", "maybe"]}).status_code == 400
    assert db.advanced_enabled(conn) is True


def test_the_run_automatically_switch_saves_both_ways(client, conn):
    # source: advanced-mode-AF1.md §7 -- "/settings' Round-trip playlist card gains a Run
    # automatically switch, saved by its own form post." On by default.
    assert roundtrip.auto_enabled(conn) is True

    assert client.post("/settings/roundtrip-auto", data={"roundtrip_auto": ["0"]}).status_code == 302
    assert roundtrip.auto_enabled(conn) is False
    assert client.post("/settings/roundtrip-auto", data={"roundtrip_auto": ["0", "1"]}).status_code == 302
    assert roundtrip.auto_enabled(conn) is True
    assert client.post("/settings/roundtrip-auto", data={"roundtrip_auto": "maybe"}).status_code == 400
    assert roundtrip.auto_enabled(conn) is True


@pytest.mark.parametrize("arg", ["0", "-3", "x"])
def test_an_unreadable_page_number_is_page_one(client, conn, arg):
    # source: characterization -- _page_arg's "anything unreadable or below 1 is page 1".
    _fifty_one_plays(conn)

    body = client.get(f"/plays?page={arg}").get_data(as_text=True)

    assert "Page 1 of 2" in body and "Song 00" in body


def test_every_route_returns_non_5xx_with_the_switch_on(client, corpus, conn, stub_jobs, fake_spotify, advanced_on):  # noqa: F811
    # source: P2_tests.md §4.6 -- the permanent non-5xx sweep. test_routes' sweep runs
    # with Advanced off (the suite's default), where every Advanced route is the gate's
    # 404 and its body never runs; this is the same sweep past the gate. The catalog's
    # own settings_advanced case turns the switch off, so it is put back after each.
    for case in routes_catalog.cases_for(conn):
        resp = routes_catalog.issue(client, case)
        db.set_advanced(conn, True)
        conn.commit()
        assert resp.status_code < 500, f"{case.slug} ({case.method} {case.path}) -> {resp.status_code}"
        if case.advanced:
            assert not gated(resp), case.slug


def test_the_artists_section_links_each_sample_track(client, conn):
    # source: advanced-mode-AF1.md verify (owner's call) -- the sample tracks link like
    # the artist names beside them.
    builders.make_artist(conn, "ar-1", name="Twin")
    builders.make_artist(conn, "ar-2", name="Twin")
    builders.make_track(conn, "t-one", name="First Song", artists=["ar-1"])
    builders.make_track(conn, "t-two", name="Second Song", artists=["ar-2"])
    conn.commit()

    body = client.get("/grouping").get_data(as_text=True).split('id="artists"')[1]

    assert 'href="/track/t-one">First Song' in body and 'href="/track/t-two">Second Song' in body


def _artists_row(client):
    body = client.get("/").get_data(as_text=True)
    m = re.search(r'data-suggestion="artists".*?(\d+) possible duplicate', body, re.S)
    return int(m.group(1)) if m else None


def test_a_suggestion_that_came_back_stays_until_dismissed_or_empty(client, conn):
    # source: advanced-mode-AF1.md §6 (owner's call at verify) -- once back it stays
    # until it is dismissed again or its set empties, even when only pairs from before
    # the dismissal are left.
    _same_name_artists(conn, ["ar-1", "ar-2"])
    client.post("/suggestions/dismiss", data={"kind": "artists"})
    assert _artists_row(client) is None

    _same_name_artists(conn, ["ar-3"])  # two new pairs: it comes back
    assert _artists_row(client) == 3

    artists.mark_not_same(conn, "ar-1", "ar-3")
    artists.mark_not_same(conn, "ar-2", "ar-3")  # both new pairs decided
    conn.commit()
    assert _artists_row(client) == 1  # the pair from before the dismissal still waits

    artists.mark_not_same(conn, "ar-1", "ar-2")
    conn.commit()
    assert _artists_row(client) is None  # empty

    _same_name_artists(conn, ["ar-x", "ar-y"], name="Other")
    assert _artists_row(client) == 1  # nothing dismissed any more: shown at once

    client.post("/suggestions/dismiss", data={"kind": "artists"})
    assert _artists_row(client) is None  # a fresh dismissal hides it again


def test_a_dismissed_suggestion_comes_back_below_the_count_it_was_dismissed_at(client, conn):
    # source: advanced-mode-AF1.md §6 (owner's call at verify) -- dismissed at 3, down to
    # 1, then one new pair: back at 2, not held until the total passes 3 again.
    _same_name_artists(conn, ["ar-1", "ar-2", "ar-3"])
    client.post("/suggestions/dismiss", data={"kind": "artists"})
    artists.mark_not_same(conn, "ar-1", "ar-2")
    artists.mark_not_same(conn, "ar-1", "ar-3")
    conn.commit()
    assert _artists_row(client) is None

    _same_name_artists(conn, ["ar-x", "ar-y"], name="Other")

    assert _artists_row(client) == 2
