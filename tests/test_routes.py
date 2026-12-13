"""The permanent route sweep (P2_tests.md §4.6): every one of the 69 routes
returns non-5xx, plus semantic assertions on the pages where "returned 200"
would otherwise be the whole test.

`P2_tests.md` §1's warning for this session, verbatim: "the cheapest
possible non-observation is 'the page returned 200'. A route test that
never asserts what is on the page is the same defect as the unread `recent`
column, wearing a different hat." So most pages here assert their own
entity's name (or a related one) actually renders, not just that the
response came back.

Job-starting POSTs stub `jobs.try_start` to record the call and return True
without spawning a thread -- this sweep is about routes, not job bodies
(sessions 1 and 2's subject), and running a job body inline here would make
an unrelated job crash present as a route failure.
"""

import re

import pytest

import builders
import canonical
import db
import jobs
import routes_catalog
import scoring
import snapshot


@pytest.fixture
def corpus(conn):
    """The ~20-track / few-playlist shape P2_tests.md §4.2 describes --
    enough for every route in the catalog to resolve a real id and render
    something with real content, not an empty state.
    """
    artist = builders.make_artist(conn, "ar-corpus", name="Corpus Artist")
    album = builders.make_album(conn, "al-corpus", name="Corpus Album", artists=["ar-corpus"])
    t1 = builders.make_track(conn, "t-corpus-1", name="Corpus Track One", album_id=album, artists=["ar-corpus"])
    t2 = builders.make_track(conn, "t-corpus-2", name="Corpus Track Two", album_id=album, artists=["ar-corpus"])

    groups = builders.make_group(conn, [t1, t2])

    playlist = builders.make_playlist(conn, "p-corpus", name="Corpus Playlist")
    builders.make_membership(conn, playlist_id=playlist, track_id=t1, added_at=builders.days_ago(10))
    builders.make_membership(conn, playlist_id=playlist, track_id=t2, added_at=builders.days_ago(5))

    gen_playlist = builders.make_playlist(conn, "p-corpus-gen", name="v1.0.0")
    builders.make_generation(conn, ordinal=1, playlist_id=gen_playlist)
    builders.make_membership(conn, playlist_id=gen_playlist, track_id=t1, added_at=builders.days_ago(10))

    builders.make_play(conn, track_id=t1, ts=builders.days_ago(1))
    builders.make_play(conn, track_id=t2, ts=builders.days_ago(2))

    card = builders.make_card(conn, x=10, y=10, display_name="Corpus Card")
    label = builders.make_label(conn, x=0, y=0, text="Corpus Label")

    canonical.ensure_track_groups(conn)
    scoring.recompute(conn)
    conn.commit()

    return {
        "artist": artist,
        "album": album,
        "tracks": [t1, t2],
        "groups": groups,
        "playlist": playlist,
        "gen_playlist": gen_playlist,
        "card": card,
        "label": label,
    }


@pytest.fixture
def stub_jobs(monkeypatch):
    """jobs.try_start records the call and always succeeds -- no thread, no
    real job body. The sweep asserts routes respond; sessions 1-2 assert
    what the jobs actually do.
    """
    calls = []

    def _fake_try_start(name, target, *args):
        calls.append(name)
        return True

    monkeypatch.setattr(jobs, "try_start", _fake_try_start)
    return calls


# -- Catalog completeness --------------------------------------------------


def test_catalog_covers_every_registered_route(app):
    # source: P2_tests.md §4.6 -- "every one of the 69 routes returns
    # non-5xx." The catalog has to actually cover all of them, in both
    # directions, or a future route silently escapes the sweep.
    registered = routes_catalog.app_rules(app)
    catalog = routes_catalog.catalog_rules()

    assert registered - catalog == set(), "routes registered but not swept"
    assert catalog - registered == set(), "catalog cases naming a dead route"


def test_every_case_slug_is_unique():
    # source: Case.slug's own contract -- "unique across the catalog". The
    # slug is a snapshot filename, so a collision means one capture
    # overwrites another and compare() silently reports no diff for a route
    # it never compared. Two rules already share an endpoint+method
    # (roundtrip start/reconcile), which is what `variant` is for (P2-008).
    slugs = [case.slug for case in routes_catalog.CASES]

    assert len(slugs) == len(set(slugs)), "duplicate case slug(s): " + str(
        sorted({s for s in slugs if slugs.count(s) > 1})
    )


# -- The sweep --------------------------------------------------------------


def test_every_route_returns_non_5xx(client, corpus, conn, stub_jobs, fake_spotify):
    # source: P2_tests.md §4.6 -- the permanent layer: "every one of the 69
    # routes returns non-5xx".
    for case in routes_catalog.cases_for(conn):
        resp = routes_catalog.issue(client, case)
        assert resp.status_code < 500, f"{case.slug} ({case.method} {case.path}) -> {resp.status_code}"


# -- Semantic assertions: what P2_tests.md §1 says a bare 200 doesn't prove


def test_track_page_shows_track_and_artist_names(client, corpus):
    # source: P2_tests.md §1 -- a route test that never asserts what is *on*
    # the page is the same defect as an unread column.
    resp = client.get(f"/track/{corpus['tracks'][0]}")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Corpus Track One" in body
    assert "Corpus Artist" in body


def test_album_page_shows_album_and_track_names(client, corpus):
    # source: P2_tests.md §1 -- a route test that never asserts what is *on*
    # the page is the same defect as an unread column.
    resp = client.get(f"/album/{corpus['album']}")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Corpus Album" in body
    assert "Corpus Track One" in body


def test_artist_page_shows_artist_name(client, corpus):
    # source: P2_tests.md §1 -- as above; "returned 200" is not an observation.
    resp = client.get(f"/artist/{corpus['artist']}")
    assert resp.status_code == 200
    assert "Corpus Artist" in resp.get_data(as_text=True)


def test_playlist_page_shows_playlist_name(client, corpus):
    # source: P2_tests.md §1 -- as above; "returned 200" is not an observation.
    resp = client.get(f"/playlist/{corpus['playlist']}")
    assert resp.status_code == 200
    assert "Corpus Playlist" in resp.get_data(as_text=True)


def test_version_page_shows_a_member_track_name(client, corpus):
    # source: P2_tests.md §1 -- as above, and entity-pages-K.md: a group page
    # renders its members.
    resp = client.get(f"/version/{corpus['groups']['version']}")
    assert resp.status_code == 200
    assert "Corpus Track One" in resp.get_data(as_text=True)


def test_search_finds_a_matching_track_and_not_a_non_matching_one(client, corpus, conn):
    # The negative half is the discriminating one -- a search page that just
    # dumps every track would pass a positive-only assertion too.
    # source: P2_tests.md §4.6 -- "plus a handful of semantic assertions".
    builders.make_track(conn, "t-decoy", name="Totally Unrelated Song")
    conn.commit()

    resp = client.get("/search?q=Corpus")

    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "Corpus Track One" in body
    assert "Totally Unrelated Song" not in body


def test_the_navbar_box_carries_the_query_on_search_and_only_there(client, corpus, conn):
    # source: verify-phase change, 2026-08-30 -- /search has no search box of
    # its own any more; base.html fills the navbar one, which is the one with
    # the dropdown. Keyed on `request.endpoint`, not on `q` merely being
    # defined, and **that** is the half worth a test: /dev/canonical passes
    # its own unrelated `q` to its own template, so a condition written as
    # `{% if q %}` would put a canonical-groups filter into the site search
    # box. Only a route test sees this -- it is template wiring.
    # Scoped to the navbar input itself, not the whole body: /dev/canonical
    # has a filter box of its own that legitimately carries the same value,
    # and a body-wide `not in` passes for the wrong reason (or, as written
    # first, fails for one).
    def nav_value(body):
        tag = re.search(r"<input[^>]*id=\"nav-search-input\"[^>]*>", body, re.S).group(0)
        return re.search(r"value=\"([^\"]*)\"", tag).group(1)

    resp = client.get("/search?q=Corpus")

    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert nav_value(body) == "Corpus"
    assert body.count('name="q"') == 1  # the navbar's box, and no second one on the page

    other = client.get("/grouping?q=Corpus")

    assert other.status_code == 200
    assert nav_value(other.get_data(as_text=True)) == ""


def test_every_search_row_reserves_a_cover_cell_image_or_not(client, conn):
    # source: verify-phase change, 2026-08-30 (Finn: artist rows looked wrong
    # without an image, "then all the rows can appear the same height too",
    # then "can you add like a person icon or something?").
    #
    # _macros.html's cover_cell always emits a cell, which is what keeps the
    # rows one height: an <img> when there is an image_url, Bootstrap Icons'
    # person-fill when there is not *and* the kind is 'artist', and an empty
    # placeholder otherwise. Both artists below match, one with an image and
    # one without, and each appears twice (its Artists-section row and its
    # Most Relevant row).
    #
    # Asserted on the *icon* class, not the placeholder's container class: the
    # container is now shared by every glyph kind (ui-framework-W.md added a
    # heart for Liked Songs), so counting it would no longer tell a person
    # glyph from any other.
    #
    # The `kind` half is the discriminating one and the reason the album is
    # here: an implementation that drew one glyph for every missing image would
    # pass an artists-only assertion. Albums never lack an image in the real
    # library (0 of 6,291), so the glyph would be silently wrong rather than
    # visibly wrong. Each type now has its OWN glyph, so the assertions pin
    # person-for-artist and vinyl-for-album separately -- which also catches
    # the two rendering paths disagreeing, as they did when the Albums section
    # passed no kind while Most Relevant passed one.
    builders.make_artist(conn, name="Zzzcover Pictured", image_url="https://img/artist")
    builders.make_artist(conn, name="Zzzcover Bare")
    builders.make_album(conn, name="Zzzcover Record", image_url=None)
    # A coverless song is the case that matters most: its *link* kind is
    # "version" while its cover kind is "song", and one value feeding both was
    # the trap search._COMBINED_COVER_KIND exists to remove. Without this row
    # that dict could hand songs "version" again and nothing would fail.
    builders.make_track(
        conn, name="Zzzcover Tune", album_id=builders.make_album(conn, image_url=None)
    )
    conn.commit()

    resp = client.get("/search?q=zzzcover")

    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert body.count('<img class="cover" src="https://img/artist"') == 2
    assert body.count("bi-person-fill") == 2  # the imageless artist, twice
    # The imageless album gets its own glyph, not the artist's, in both the
    # Albums section and Most Relevant.
    assert body.count("bi-vinyl") == 2
    # And the coverless song its own, in the Songs section and Most Relevant --
    # counted with its closing quote so the playlist glyph's name can't match.
    assert body.count('bi-music-note"') == 2
    assert body.count("bi-music-note-beamed") == 0  # no playlist matched


def test_api_search_writes_nothing(client, conn):
    # source: better-search-L.md §5 -- "Neither async endpoint calls
    # canonical.ensure_track_groups ... a GET returning a listing has no
    # business taking a write lock -- and here it would be a write on every
    # keystroke." A track with no track_group row is the un-golden-able
    # case (mirrors test_the_album_page_allocates_groups... above): nothing
    # else in the suite would notice ensure_track_groups being quietly
    # added back to this route.
    builders.make_track(conn, "t-ungrouped", name="Ungrouped Track")
    conn.commit()
    assert conn.execute(
        "SELECT COUNT(*) FROM track_group WHERE track_id = 't-ungrouped'"
    ).fetchone()[0] == 0

    resp = client.get("/api/search?q=ungrouped")

    assert resp.status_code == 200
    assert conn.execute(
        "SELECT COUNT(*) FROM track_group WHERE track_id = 't-ungrouped'"
    ).fetchone()[0] == 0


def test_api_search_more_rejects_a_type_outside_the_whitelist(client, corpus):
    # source: better-search-L.md §5 -- "type is whitelisted, never
    # interpolated." A bad type must 400, not fall through to an f-string
    # template lookup that would 500 on a missing template file.
    resp = client.get("/api/search/more?q=ab&type=bogus")

    assert resp.status_code == 400


def test_generations_page_renders_generation_names(client, corpus):
    # source: generations-B.md '/generations -- the generation list'.
    resp = client.get("/generations")
    assert resp.status_code == 200
    assert "v1.0.0" in resp.get_data(as_text=True)


def test_large_counts_render_with_thousands_separators(client, conn, advanced_on):
    # source: CLAUDE.md's frontend rule -- "Any count that can exceed 999
    # renders with thousands separators, both halves of the path." Build
    # more than 999 plays so Advanced Data Import's coverage count crosses the
    # threshold; assert the comma form appears and the bare digit form does
    # not (a bug that formats one but not the other is the failure mode
    # named in CLAUDE.md).
    for i in range(1200):
        builders.make_play(conn, track_id="t-shared", ts=builders.days_ago(1), row_hash=f"hash-{i}")
    conn.commit()

    resp = client.get("/advanced/import")

    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "1,200" in body
    assert "1200" not in body.replace("1,200", "")


# -- P1-016's remaining two: route/template behaviour ------------------


def test_fully_backfilled_album_renders_no_first_n_note(client, conn, fake_spotify):
    # source: entity-pages-K.md §5.2 -- "Now: render whatever tracklist_json
    # holds, and only when that count is less than total_tracks note
    # 'first N of total'." A fully-backfilled album (stored count ==
    # total_tracks) must render no such note.
    import entities

    album = builders.make_album(conn, "al-full", name="Full Album", total_tracks=2)
    t1 = builders.make_track(conn, "tf1", album_id=album)
    t2 = builders.make_track(conn, "tf2", album_id=album)
    conn.commit()
    fake_spotify.add_album(
        {
            "id": album,
            "tracks": {
                "items": [
                    {"id": t1, "uri": "spotify:track:tf1", "name": "One", "artists": [], "track_number": 1, "disc_number": 1},
                    {"id": t2, "uri": "spotify:track:tf2", "name": "Two", "artists": [], "track_number": 2, "disc_number": 1},
                ]
            },
        }
    )
    entities.fetch_album_tracklist(conn, album)
    conn.commit()

    resp = client.get(f"/album/{album}")

    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    # The note's exact wording, from entity_album.html: "First {n} of
    # {total};". `A or B` where A implies B collapses to B, so state B.
    assert "first 2 of 2" not in body.lower()


def test_partially_fetched_album_renders_the_first_n_note(client, conn, fake_spotify):
    # Positive half of the same clause -- an album whose fetch only got the
    # first page of a larger total must show the note.
    # source: entity-pages-K.md, via P1-016 -- the "first N of total" note, and
    # entities.fetch_album_tracklist never pages past the first 50 items.
    import entities

    album = builders.make_album(conn, "al-partial", name="Partial Album", total_tracks=60)
    t1 = builders.make_track(conn, "tp1", album_id=album)
    conn.commit()
    fake_spotify.add_album(
        {
            "id": album,
            "tracks": {
                "items": [
                    {"id": t1, "uri": "spotify:track:tp1", "name": "One", "artists": [], "track_number": 1, "disc_number": 1},
                ]
            },
        }
    )
    entities.fetch_album_tracklist(conn, album)
    conn.commit()

    resp = client.get(f"/album/{album}")

    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "1 of 60" in body


def test_album_credit_under_alias_and_canonical_id_renders_once(client, conn, fake_spotify):
    # source: entity-pages-K.md -- "a credit under both an alias id and its
    # already-canonical id would render that artist's name twice" (P1-016,
    # fixed with a GROUP BY). Assert the count, not just presence.
    canonical_artist = builders.make_artist(conn, "ar-canon", name="Duplicated Artist")
    alias_artist = builders.make_artist(conn, "ar-alias", name="Duplicated Artist (alias)")
    conn.execute(
        "INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES (?, ?)",
        (alias_artist, canonical_artist),
    )
    album = builders.make_album(conn, "al-dup", name="Dup Album", artists=[])
    conn.execute(
        "INSERT INTO album_artist (album_id, artist_id, position) VALUES (?, ?, 0)",
        (album, canonical_artist),
    )
    conn.execute(
        "INSERT INTO album_artist (album_id, artist_id, position) VALUES (?, ?, 1)",
        (album, alias_artist),
    )
    conn.commit()

    resp = client.get(f"/album/{album}")

    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert body.count("Duplicated Artist</a>") == 1


def test_edit_link_resolves_through_the_deep_link_to_the_viewer(client, corpus):
    # source: entity-pages-K.md -- the Edit link on a group page resolves to
    # /grouping/group/<id>, which redirects into the viewer
    # (dev_canonical) deep-linked with ?expand= and a #group- fragment.
    version_id = corpus["groups"]["version"]

    resp = client.get(f"/grouping/group/{version_id}", follow_redirects=False)

    assert resp.status_code == 302
    assert "expand=" in resp.headers["Location"]
    assert f"#group-{version_id}" in resp.headers["Location"]

    followed = client.get(resp.headers["Location"])
    assert followed.status_code == 200


# -- The one-request-per-page-load ceiling, at the route level ----------
#
# entity-pages-K.md's hardest constraint is not that the fetch stores what
# it fetched -- test_entities.py has that -- but that the page spends AT
# MOST one Spotify request, on first view, ever. That ceiling lives in the
# `if album["tracklist_pulled_at"] is None:` guard, and nothing read it
# until session 4's Verify: deleting the guard, so every single page view
# spends a request, passed all 708 tests (P2-008). The stamp and the guard
# that reads it are two halves of one rule and neither is worth anything
# alone, so these drive the real route twice and count the calls.
#
# The guard moved from app.py's album_page into entities.album_detail in
# P3 session 2, and these tests did not change: they go through the route,
# which is the only thing that can show the route still reaches it. That is
# the half P2-008 was about, and it is why P3 was forbidden from touching
# them (P3_refactor.md §6).


def test_album_page_fetches_the_tracklist_only_on_the_first_view(client, conn, fake_spotify):
    # source: entity-pages-K.md §5.3 -- "On first view (tracklist_pulled_at
    # IS NULL only -- never re-fetched automatically)."
    album = builders.make_album(conn, "al-guarded", name="Guarded Album", total_tracks=1)
    conn.commit()
    fake_spotify.add_album(
        {
            "id": album,
            "tracks": {
                "items": [
                    {"id": "tg1", "uri": "spotify:track:tg1", "name": "One", "artists": [], "track_number": 1, "disc_number": 1},
                ]
            },
        }
    )

    client.get(f"/album/{album}")
    client.get(f"/album/{album}")

    assert len([c for c in fake_spotify.calls if c[0] == "album"]) == 1


def test_a_failed_album_fetch_does_not_retry_on_the_next_page_view(client, conn, fake_spotify):
    # source: entity-pages-K.md §5.3 (P1-016) -- "a failed attempt now also
    # stamps tracklist_pulled_at ... it simply stops re-spending a request
    # on every later visit." The end-to-end half of P2_tests.md §5's floor
    # item; test_entities.py asserts the stamp, this asserts the ceiling it
    # exists to enforce.
    album = builders.make_album(conn, "al-failing", name="Failing Album")
    conn.commit()
    fake_spotify.fail("album", Exception("429"))

    client.get(f"/album/{album}")
    client.get(f"/album/{album}")

    assert len([c for c in fake_spotify.calls if c[0] == "album"]) == 1


def test_artist_page_fetches_the_image_only_on_the_first_view(client, conn, fake_spotify):
    # source: entity-pages-K.md §7.1 -- "on first view (detail_pulled_at IS
    # NULL only)", the same rule and the same guard shape as the album page.
    artist = builders.make_artist(conn, "ar-guarded", name="Guarded Artist")
    conn.commit()
    fake_spotify.add_artist({"id": artist, "images": [{"url": "https://img/640", "width": 640}]})

    client.get(f"/artist/{artist}")
    client.get(f"/artist/{artist}")

    assert len([c for c in fake_spotify.calls if c[0] == "artist"]) == 1


def test_album_page_requeues_a_cleared_wanted_uri_on_every_view(client, conn, fake_spotify):
    # source: grouping-fixes-backfill-M.md §4.4/§0.5 -- queue_wanted_uris
    # runs on EVERY album-page view, not just the first, "which is what
    # makes clearing a queue a real undo instead of a trap, since a cleared
    # uri comes back the moment the page is revisited." The wiring, which
    # nothing read: moving the call under the first-view guard -- or
    # deleting it outright -- passed the whole suite (P2-008). It sits in
    # entities.album_detail since P3 session 2; this still drives the route.
    album = builders.make_album(conn, "al-requeue", name="Requeue Album")
    conn.commit()
    fake_spotify.add_album(
        {
            "id": album,
            "tracks": {
                "items": [
                    {"id": "t-unowned", "uri": "spotify:track:t-unowned", "name": "U", "artists": [], "track_number": 1, "disc_number": 1},
                ]
            },
        }
    )

    client.get(f"/album/{album}")
    assert conn.execute("SELECT COUNT(*) FROM wanted_uri").fetchone()[0] == 1

    conn.execute("DELETE FROM wanted_uri")
    conn.commit()

    client.get(f"/album/{album}")

    assert conn.execute("SELECT COUNT(*) FROM wanted_uri").fetchone()[0] == 1


def test_playlist_generation_view_renders_the_generation_split(client, corpus, conn):
    """The generation view is a whole alternate render path on an
    already-swept route (P2-008).

    **The assertions are the overlay column and its counts, because nothing
    else here discriminates.** This test used to assert a member track's
    name, which the *ordinary* playlist render also contains -- so
    `if False:` on the `?generation=1` branch passed it. Since
    ui-framework-W.md §9.19 the view is a column in the tracklist rather than
    two lists, so the column header and the carried/new summary are what only
    that branch produces.
    """
    # source: CLAUDE.md's route map -- "/playlist/<id> (?generation=1 renders
    # the generation view, ?tier= toggles it)"; generations-B.md's
    # carried/new split and its rollup tier.
    # A second generation holding a *different version of the same song* as
    # generation 1. That is the one shape where the tier changes the answer:
    # the version is new, the song was already there.
    tb = builders.make_track(conn, "t-gen-second", name="Second Version")
    builders.make_group(conn, [tb], song=corpus["groups"]["song"])
    gen2 = builders.make_playlist(conn, "p-corpus-gen2", name="v2.0.0")
    builders.make_generation(conn, ordinal=2, playlist_id=gen2)
    builders.make_membership(
        conn, playlist_id=gen2, track_id=tb, added_at=builders.days_ago(4)
    )
    canonical.ensure_track_groups(conn)
    conn.commit()

    plain = client.get(f"/playlist/{gen2}").get_data(as_text=True)
    assert "carried," not in plain
    assert "<th>Generation" not in plain

    at_version = client.get(f"/playlist/{gen2}?generation=1").get_data(as_text=True)
    assert "<th>Generation 2</th>" in at_version
    assert "0 carried, 1 new" in at_version
    assert "New</td>" in at_version

    # Same track, same generation, song tier: its song was in generation 1,
    # so it flips to carried. A route that ignored ?tier= gives the version
    # answer twice.
    at_song = client.get(f"/playlist/{gen2}?generation=1&tier=song").get_data(as_text=True)
    assert "1 carried, 0 new" in at_song
    assert "Carried forward</td>" in at_song


# -- Semantic assertions for the query-string variants ----------------------
#
# The catalog's variant cases (routes_catalog.py) prove those branches respond;
# these prove they respond with the right thing. Same split as the sweep above,
# and the same reason: a filter that ignored its own argument would return 200
# on every one of the catalog cases.


def test_the_canonical_groups_filter_actually_filters(client, corpus, conn):
    # source: P2_tests.md §4.6 -- the permanent layer is non-5xx "plus a
    # handful of semantic assertions". The negative half is the discriminating
    # one: `?q=` is a LIKE over the listing, and a page that ignored the
    # parameter would still contain the matching track.
    decoy = builders.make_track(conn, "t-filter-decoy", name="Totally Unrelated Song")
    builders.make_group(conn, [decoy, builders.make_track(conn, "t-filter-decoy-2",
                                                          name="Totally Unrelated Song (Live)")])
    canonical.ensure_track_groups(conn)
    conn.commit()

    body = client.get("/grouping?q=Corpus").get_data(as_text=True)

    assert "Corpus Track One" in body
    assert "Totally Unrelated Song" not in body


def test_the_ad_hoc_queue_serves_exactly_the_requested_tracks(client, corpus):
    # source: app.py's `?tracks=` arm -- "tracks= needs at least 2 track ids",
    # then one ad-hoc group over exactly those. Asserting the *ids* rather
    # than the item count is what separates it from the main queue, which
    # would also return one item here.
    t1, t2 = corpus["tracks"]

    resp = client.get(f"/api/canonical/queue?tracks={t1},{t2}")

    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["queue"] == "ad-hoc"
    assert len(payload["items"]) == 1
    assert payload["items"][0]["track_ids"] == sorted([t1, t2])


def test_the_ad_hoc_queue_refuses_a_single_track(client, corpus):
    # source: app.py -- a one-track ad-hoc group is a 400, not an empty queue.
    # Without this, the arm above could pass while `len(track_ids) < 2` was
    # never enforced.
    resp = client.get(f"/api/canonical/queue?tracks={corpus['tracks'][0]}")

    assert resp.status_code == 400
    assert set(resp.get_json()) == {"error", "detail"}


def test_the_ad_hoc_queue_refuses_an_unknown_track_id(client, corpus):
    # source: app.py -- "unknown track ids: ...". A queue built over an id with
    # no `track` row would render a group with a blank member.
    t1 = corpus["tracks"][0]

    resp = client.get(f"/api/canonical/queue?tracks={t1},no-such-track")

    assert resp.status_code == 400


def test_the_pending_queue_is_a_different_queue_from_the_main_one(client, corpus, advanced_on):
    # source: canonical_detect.pending_tier_items -- `?queue=pending` serves
    # the cross-artist assignments owing a tier pass. Naming the queue back is
    # what distinguishes it; the corpus has none pending, so the item list is
    # empty and only the label discriminates.
    resp = client.get("/api/canonical/queue?queue=pending")

    assert resp.status_code == 200
    assert resp.get_json()["queue"] == "pending"


def test_the_tenure_page_rejects_an_unwhitelisted_sort_instead_of_using_it(client, corpus):
    # source: app.py -- `sort` is looked up in _TENURE_SORT_KEYS and falls back
    # to "tenure", never interpolated into the ORDER BY. The assertion is that
    # a SQL fragment as `sort` renders the page rather than reaching SQLite.
    resp = client.get("/generations/tenure?sort=;drop table generation")

    assert resp.status_code == 200
    # The table is still there afterwards, which a successful injection would
    # have changed.
    assert client.get("/generations").status_code == 200


def test_the_tenure_page_clamps_page_zero_and_a_missing_page_to_one(client, conn, monkeypatch):
    # source: S_sweep.md §3.4 D -- app.py's
    # `request.args.get("page", 1, type=int) or 1`, which carries two separate
    # literals and needs both halves exercised. The trailing `or 1` only has
    # an effect when `?page=` resolves to the falsy int 0; the `1` inside
    # `get(...)` only has an effect when `page` is absent from the query
    # string entirely. P2-010's rule in practice: a query-string variant that
    # merely *responds* proves nothing, so this asserts the page the route
    # actually computed.
    import entities

    # 1 row per page, so two groups are enough to need two pages -- rather
    # than the 101 the real _TENURE_PAGE_SIZE would demand.
    monkeypatch.setattr(entities, "_TENURE_PAGE_SIZE", 1)
    builders.make_generation(conn, ordinal=1, playlist_id="gen-1")
    g1 = builders.make_group(conn, ["t-a"])
    g2 = builders.make_group(conn, ["t-b"])
    builders.make_membership(conn, playlist_id="gen-1", track_id="t-a")
    builders.make_membership(conn, playlist_id="gen-1", track_id="t-b")
    # sanity: both groups tie on tenure length (one generation each), so the
    # group_id tiebreak decides page order -- and g1 must sort first for the
    # assertions below to mean what they say.
    assert g1["version"] < g2["version"]

    assert "Page 1 of 2" in client.get("/generations/tenure?page=0").get_data(as_text=True)
    assert "Page 1 of 2" in client.get("/generations/tenure").get_data(as_text=True)


# -- The entity pages' 404 branches -----------------------------------------
#
# Each is three lines and individually dull; together they are the difference
# between "unknown id" and "500". The wrong-tier case is the one with real
# content: the four tier routes are four decorators on one view function, so
# nothing but this check stops /song/<id> rendering a release group.


def test_an_unknown_id_is_a_404_on_every_entity_page(client, corpus):
    # source: app.py's four `abort(404, ...)` guards. A missing row must not
    # reach the render and raise.
    for path in ("/track/nope", "/album/nope", "/artist/nope", "/playlist/nope"):
        assert client.get(path).status_code == 404, path


def test_a_group_id_of_the_wrong_tier_is_a_404_not_someone_elses_page(client, corpus):
    """The four tier routes are four decorators on one view function, so this
    is what keeps /song/<id> from rendering a release group.

    **The status code alone cannot discriminate here, and the message is why
    this test asserts one** (P2-009). `canonical_group.id` is globally unique
    across tiers, so a release-tier id can never appear in
    `track_group.song_id` -- deleting the `row["tier"] != tier` clause still
    404s, one guard later, on "Group has no members". The description is the
    only observable difference, so asserting the status code would be a test
    that cannot fail.
    """
    # source: app.py -- `if row is None or row["tier"] != tier: abort(404,
    # description="No such group.")`, and the four-decorators-one-view
    # structure in CLAUDE.md's codebase map.
    release_id = corpus["groups"]["release"]

    assert client.get(f"/release/{release_id}").status_code == 200

    resp = client.get(f"/song/{release_id}")
    assert resp.status_code == 404
    assert "No such group." in resp.get_data(as_text=True)
    assert "Group has no members." not in resp.get_data(as_text=True)


def test_an_unknown_group_id_is_a_404(client, corpus):
    # source: app.py -- the `row is None` half of the same guard.
    assert client.get("/song/999999").status_code == 404


# -- The route half of the seams P3 session 2 created (P3-005) -------------
#
# Extraction moved these views' work into entities.py, and the unit tests
# beside it pin what the extracted function *returns*. These three pin what
# the route does with it -- the half that cannot enforce the rule alone.
# All three were verified by deleting the line each names: every one passed
# the full suite and the golden compare both.


def test_a_group_with_no_members_is_a_404_and_not_a_500(client, corpus, conn):
    """The second of group_page's two 404s, and the half that stayed in the
    route when P3 session 2 split this guard across a module boundary.

    `entities.group_detail` signals it by returning `{"track_count": 0}` and
    nothing else; test_entities.py pins that shape. Deleting the route's
    `if not data["track_count"]` renders the template with a payload missing
    every other key -- a 500, not a 404 -- and passed everything.
    """
    # source: app.py's group_page -- `abort(404, description="Group has no
    # members.")`, plus P3_refactor.md's Tests section: "where a rule is
    # split across a function and its call site, the test has to cross the
    # seam." The negative assertion separates this guard from the tier
    # guard above it, which 404s with a different description (P2-009).
    empty_id = conn.execute(
        "INSERT INTO canonical_group (tier, representative_track_id) VALUES ('version', NULL)"
    ).lastrowid
    conn.commit()

    resp = client.get(f"/version/{empty_id}")

    assert resp.status_code == 404
    body = resp.get_data(as_text=True)
    assert "Group has no members." in body
    assert "No such group." not in body


def test_the_album_page_allocates_groups_so_its_tracks_link_to_their_versions(client, conn):
    """`canonical.ensure_track_groups(conn); conn.commit()` stays in the
    route (P3_refactor.md §2 -- canonical.py never commits), which makes it
    route wiring that only a route test can see.

    Deleting it passes the whole suite *and* the golden compare, because a
    library whose tracks all have groups renders identically either way.
    So the fixture is the un-golden-able case: a track with no track_group
    row at all, whose version link exists only if the page allocated one.
    """
    # source: app.py's album_page, and CLAUDE.md's note that
    # ensure_track_groups "writes on a plain GET". tracklist_pulled_at is
    # pre-stamped so this spends no Spotify request -- the fetch ceiling is
    # a different rule, tested above.
    builders.make_album(
        conn, "al-ungrouped", name="Ungrouped Album", tracklist_pulled_at=builders.days_ago(1)
    )
    builders.make_track(conn, "t-ungrouped", name="Ungrouped Track", album_id="al-ungrouped")
    conn.commit()
    assert conn.execute(
        "SELECT COUNT(*) FROM track_group WHERE track_id = 't-ungrouped'"
    ).fetchone()[0] == 0

    resp = client.get("/album/al-ungrouped")

    assert resp.status_code == 200
    row = conn.execute(
        "SELECT version_id FROM track_group WHERE track_id = ?", ("t-ungrouped",)
    ).fetchone()
    assert row is not None, "the page did not allocate a group for its own track"
    assert f"/version/{row['version_id']}" in resp.get_data(as_text=True)


def test_an_empty_search_allocates_nothing_but_a_real_one_does(client, corpus, monkeypatch):
    """A plain GET that writes is exactly what P3's golden harness had to
    neutralise, and `search_page`'s `if q:` is what keeps the bare page out
    of that set.

    Nothing read it. Deleting the guard passes the full suite and the
    golden compare, because `routes_catalog` carries `/search?q=a` and
    `?q=ab` but not the bare path, and the url_map completeness check keys
    on `(endpoint, method)` -- a query string is neither (P2 session 5). The
    positive half is what makes this discriminating: a spy that simply
    never fires would pass against a route that had stopped calling it.

    The guard is `search.is_searchable(q)`, not `if q:` -- a query below
    MIN_QUERY_LEN returns nothing whichever way it is routed, so taking a
    write lock for it is pure cost. The companion test below is the half
    that can fail for that distinction; this one would pass against either
    guard, since "Corpus" clears both.
    """
    # source: app.py's search_page -- "ensure_track_groups only when there
    # is something to search for, exactly as before: an empty /search
    # writes nothing."
    calls = []
    monkeypatch.setattr(canonical, "ensure_track_groups", lambda conn: calls.append(1))

    assert client.get("/search").status_code == 200
    assert calls == []

    assert client.get("/search?q=Corpus").status_code == 200
    assert calls == [1]


def test_a_sub_min_query_len_search_takes_no_write_lock(client, corpus, monkeypatch):
    """The half above cannot see: "a" is non-empty, so a `if q:` guard calls
    ensure_track_groups for a query the matcher then refuses to run at all.
    Only a query that is truthy *and* below MIN_QUERY_LEN separates the two
    guards, which is why this is its own test rather than an extra assertion
    up there."""
    # source: better-search-L.md §4.1/§4.6 (MIN_QUERY_LEN=2) and §5's rule
    # that a GET returning a listing has no business taking a write lock.
    calls = []
    monkeypatch.setattr(canonical, "ensure_track_groups", lambda conn: calls.append(1))

    assert client.get("/search?q=a").status_code == 200
    assert calls == []

    # "%" is the sharper case: non-empty and two characters wide once
    # stripped is still nothing after base_string deletes punctuation.
    assert client.get("/search?q=%25").status_code == 200
    assert calls == []


def test_an_aliased_artist_id_redirects_to_the_canonical_artist(client, corpus, conn):
    """Artist identity is many-ids-to-one (`artist_alias`), so a link built
    from a track credit can name an id that has no page of its own."""
    # source: app.py's artist_page alias branch, and the artist-identity rule
    # that every artist-level page resolves through `artist_alias`.
    builders.make_artist(conn, "ar-dupe", name="Corpus Artist (dupe)")
    conn.execute(
        "INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES (?, ?)",
        ("ar-dupe", corpus["artist"]),
    )
    conn.commit()

    resp = client.get("/artist/ar-dupe")

    assert resp.status_code == 302
    assert resp.headers["Location"].endswith(f"/artist/{corpus['artist']}")


# -- Job-start routes reject a second start ---------------------------------


def _zip_upload():
    """The multipart body `/api/history/import` needs to get past its two
    format guards. Never opened -- the slot is refused first."""
    import io

    return {
        "data": {"file": (io.BytesIO(b"not really a zip"), "export.zip")},
        "content_type": "multipart/form-data",
    }


def test_every_job_start_route_reports_the_slot_is_taken(client, corpus, conn, monkeypatch, advanced_on):
    """One job slot, four jobs, **eight** start routes. Each must refuse
    cleanly with a 409 rather than starting a second job or 500ing.

    `jobs.try_start` is stubbed to *fail*, which is what a claimed slot looks
    like to a route -- the slot mechanics themselves are session 1's.
    """
    # source: async-recompute-N.md's premise and jobs.py -- a single module
    # lock guards a single `_active` job name, so a second start cannot
    # succeed; app.py answers `api_error("already_running", 409)`.
    monkeypatch.setattr(jobs, "try_start", lambda *a, **k: False)
    # /api/history/reimport checks it has something to re-read *before* the
    # slot, so without a usable upload row it 400s and never reaches the 409.
    conn.execute(
        "INSERT INTO play_import (kind, folder, original_name, files_parsed) "
        "VALUES ('upload', '/tmp/nonexistent-export', 'export.zip', 1)"
    )
    conn.commit()

    starts = [
        ("/api/snapshot/pull", {}),
        ("/api/snapshot/refresh", {}),
        ("/api/snapshot/backfill", {}),
        ("/api/roundtrip/start", {}),
        ("/api/roundtrip/reconcile", {}),
        ("/api/backfill/start", {"json": {"generations": 2}}),
        ("/api/history/reimport", {}),
        # The eighth, and the one an endpoint-keyed list keeps losing: it
        # needs a body to reach its slot check at all.
        ("/api/history/import", _zip_upload()),
    ]
    for path, kwargs in starts:
        resp = client.post(path, **kwargs)
        assert resp.status_code == 409, f"{path} -> {resp.status_code}"
        assert set(resp.get_json()) == {"error", "detail"}, path
        assert resp.get_json()["error"] == "already_running", path


def test_the_upload_route_refuses_a_taken_slot_before_it_saves_the_body(
    client, conn, monkeypatch
):
    """`/api/history/import`'s *first* 409 arm, and the reason it is first.

    `history_import.busy()` is checked before `save_upload`, so a rejected
    import never copies a ~66 MB export to disk. Move the check below the save
    and the response is still an identical 409 -- **the discriminating
    assertion is that no upload folder appeared**, which is the only thing the
    ordering changes.
    """
    # source: app.py's own comment on that guard -- "Checked before the file
    # is copied anywhere, so a rejected import doesn't leave a ~66 MB orphan
    # folder behind", and history_import.busy()'s docstring.
    #
    # **Asserted on the call, not on the filesystem**, which was the first
    # attempt and could not fail: `save_upload` names its folder from the
    # clock, `UPLOAD_ROOT` is redirected once for the whole session, and the
    # autouse freezegun clock never moves -- so every upload in the run lands
    # on one constant path and `os.makedirs(exist_ok=True)` reuses it. A
    # before/after listing is therefore identical whether or not this request
    # saved anything.
    import history_import

    monkeypatch.setattr(jobs, "active", lambda account_id=None: "snapshot")
    saves = []
    monkeypatch.setattr(
        history_import, "save_upload", lambda upload: saves.append(upload.filename)
    )

    resp = client.post("/api/history/import", **_zip_upload())

    assert resp.status_code == 409
    assert resp.get_json()["error"] == "already_running"
    assert saves == [], "the body was saved before the slot was checked"


# -- The OAuth callback ------------------------------------------------------
#
# `/callback` is the one route where P2's "would this notice a wrong answer?"
# question has a security answer, and where the status code cannot supply it.
# Every refusal here is a 400 and so is the guard *after* it, so deleting the
# state check outright still returns 400 -- on "Missing authorization code",
# one guard later. The catalog's two variant cases assert non-5xx and
# therefore cannot fail. What discriminates is the description, and whether
# the token exchange was reached at all.


@pytest.fixture
def auth_spy(monkeypatch):
    """Records every token exchange, and performs none.

    Also load-bearing as a *negative* signal: the real exchange is a network
    call that conftest blocks outright, so without this a guard that wrongly
    let a request through would surface as a connection error -- which reads
    like a refusal and would let a broken guard pass.
    """
    exchanges = []

    class _AuthManager:
        def get_access_token(self, code, as_dict=False):
            exchanges.append(code)
            return "an-access-token"

    import app as app_module

    monkeypatch.setattr(app_module, "get_auth_manager", lambda account_id=None: _AuthManager())
    return exchanges


def test_a_matching_state_completes_the_exchange(client, auth_spy):
    # source: app.py's callback -- the state set by /spotify/login is compared, then
    # `auth_manager.get_access_token(code)` and a redirect home. The positive
    # control: without it every assertion below is satisfied by a route that
    # refuses everything.
    with client.session_transaction() as sess:
        sess["oauth_state"] = "the-real-state"

    resp = client.get("/callback?state=the-real-state&code=an-auth-code")

    assert resp.status_code == 302
    assert auth_spy == ["an-auth-code"]


def test_a_forged_state_is_refused_before_the_token_exchange(client, auth_spy):
    """CSRF protection on the OAuth flow: a callback the app did not initiate
    must not be exchanged for a token.

    The `code` is supplied deliberately, so that removing the state check
    doesn't merely change which 400 is returned -- it completes the flow. That
    is what `auth_spy` is asserting on.
    """
    # source: app.py -- `if request.args.get("state") != expected:
    # abort(400, description="The OAuth state did not match.")` (T1,
    # small-fixes-T.md §1.4), and CLAUDE.md's rule that auth and session
    # handling are done fully.
    with client.session_transaction() as sess:
        sess["oauth_state"] = "the-real-state"

    resp = client.get("/callback?state=forged&code=an-auth-code")

    assert resp.status_code == 400
    assert "The OAuth state did not match." in resp.get_data(as_text=True)
    assert auth_spy == []


def test_a_callback_carrying_no_state_at_all_is_refused(client, auth_spy):
    """The `not expected` half of the same guard, and the only fixture that
    reaches it.

    With no `oauth_state` in the session and no `state` argument, the
    comparison is `None != None` -- which is False. So the second half of the
    condition *passes a forged callback*, and only `not expected` refuses it.
    A mismatched-state test cannot show this: there the comparison already
    fails on its own.
    """
    # source: app.py -- the `not expected` branch, `abort(400,
    # description="This session carried no OAuth state.")` (T1,
    # small-fixes-T.md §1.4); an unsolicited callback is one that names no
    # state at all.
    resp = client.get("/callback?code=an-auth-code")

    assert resp.status_code == 400
    assert "This session carried no OAuth state." in resp.get_data(as_text=True)
    assert auth_spy == []


def test_the_two_callback_refusals_say_different_things(client, auth_spy):
    """T1 (small-fixes-T.md §1.4/§5.1): splitting the guard into two `if`
    statements is the point only if the two branches actually say different
    things. A test that checks each message individually, where both happen
    to be equal, would pass against an implementation that split the branches
    but left their text identical.
    """
    # source: app.py's callback -- the `not expected` and the mismatch
    # branches now abort with distinct descriptions.
    no_state = client.get("/callback?code=x").get_data(as_text=True)

    with client.session_transaction() as sess:
        sess["oauth_state"] = "the-real-state"
    mismatched = client.get("/callback?state=forged&code=x").get_data(as_text=True)

    assert "This session carried no OAuth state." in no_state
    assert "The OAuth state did not match." in mismatched
    assert "The OAuth state did not match." not in no_state
    assert "This session carried no OAuth state." not in mismatched


def test_the_state_is_single_use_so_a_replayed_callback_is_refused(client, auth_spy):
    # source: app.py -- `session.pop("oauth_state", None)`. A pop, not a get:
    # a captured callback url must not be replayable against a live session.
    # The replay carries a (now-stale) state argument but the session has
    # nothing left to compare it to, so it lands on the `not expected` branch
    # (T1, small-fixes-T.md §1.4) -- "This session carried no OAuth state.",
    # not the mismatch message.
    with client.session_transaction() as sess:
        sess["oauth_state"] = "the-real-state"

    assert client.get("/callback?state=the-real-state&code=first").status_code == 302
    replay = client.get("/callback?state=the-real-state&code=second")

    assert replay.status_code == 400
    assert "This session carried no OAuth state." in replay.get_data(as_text=True)
    assert auth_spy == ["first"]


def test_an_authorization_error_is_reported_and_stops_the_flow(client, auth_spy):
    """Spotify's own refusal, checked before anything else.

    The session state matches and a `code` is present, so without this arm the
    request would run to a completed exchange rather than to a different 400.
    """
    # source: app.py -- `abort(400, description=f"Spotify authorization
    # failed: {error}")`, the first guard in the route.
    with client.session_transaction() as sess:
        sess["oauth_state"] = "the-real-state"

    resp = client.get("/callback?error=access_denied&state=the-real-state&code=an-auth-code")

    assert resp.status_code == 400
    assert "access_denied" in resp.get_data(as_text=True)
    assert auth_spy == []


def test_a_missing_code_is_refused_after_the_state_check_passes(client, auth_spy):
    # source: app.py -- `if not code: abort(400, description="Missing
    # authorization code.")`. The description is what separates this from the
    # state refusal, which is the whole reason those tests assert on it.
    with client.session_transaction() as sess:
        sess["oauth_state"] = "the-real-state"

    resp = client.get("/callback?state=the-real-state")

    assert resp.status_code == 400
    assert "Missing authorization code." in resp.get_data(as_text=True)
    assert auth_spy == []


# -- The remaining query-string variants, made observable --------------------
#
# The catalog's variant cases prove these branches respond. Eight of them
# could ignore their own argument entirely and no test would notice, which is
# `P2_tests.md` §1's cheapest non-observation wearing the newest hat. Two are
# P2-008's seam exactly: `include_singletons` and `render_export_text`'s
# `cutoff` are both well tested as functions, and only the route's *wiring*
# of the parameter was unobserved.


def test_singleton_groups_are_hidden_until_asked_for(client, corpus, conn):
    # source: canonical.song_group_rows' `include_singletons` -- a group of one
    # is a track the engine has not grouped with anything, not a grouping
    # decision, so the listing omits it unless `?singletons=1` asks.
    solo = builders.make_track(conn, "t-solo", name="Solo Singleton Track")
    builders.make_group(conn, [solo])
    canonical.ensure_track_groups(conn)
    conn.commit()

    assert "Solo Singleton Track" not in client.get("/grouping").get_data(as_text=True)
    assert "Solo Singleton Track" in client.get(
        "/grouping?singletons=1"
    ).get_data(as_text=True)


def test_the_canonical_search_box_finds_a_track_the_listing_omits(client, corpus, conn):
    """`?search=` is a track search beside the group listing, not a filter on
    it. The target is a singleton *on purpose*: the listing can never render
    it, so only the search block can, and the two cannot be confused.
    """
    # source: app.py's dev_canonical -- `search_q` builds `search_results`,
    # a LIKE over track and artist names, separately from the group listing.
    solo = builders.make_track(conn, "t-searchable", name="Solo Searchable Track")
    builders.make_group(conn, [solo])
    canonical.ensure_track_groups(conn)
    conn.commit()

    assert "Solo Searchable Track" not in client.get("/grouping").get_data(as_text=True)
    assert "Solo Searchable Track" in client.get(
        "/grouping?search=Searchable"
    ).get_data(as_text=True)


def test_a_deep_linked_group_is_shown_even_when_the_cap_excludes_it(client, corpus, monkeypatch):
    """`?expand=` must survive the listing cap, or a deep link to a group past
    it lands on a page that doesn't contain it.

    The cap is set to zero rather than to a number just below the fixture's
    size: what is under test is that `expand` re-adds a group the cap dropped,
    and zero makes "the cap dropped it" unconditional instead of dependent on
    where the fixture happens to rank.
    """
    # source: app.py -- "A deep link to a group past the cap would otherwise
    # land on a page that doesn't contain it", and CLAUDE.md's `_LISTING_CAP`
    # note that an unfiltered load renders 50 rows.
    import app as app_module

    monkeypatch.setattr(app_module, "_LISTING_CAP", 0)
    song_id = corpus["groups"]["song"]

    assert "Corpus Track One" not in client.get("/grouping").get_data(as_text=True)
    assert "Corpus Track One" in client.get(
        f"/grouping?expand={song_id}"
    ).get_data(as_text=True)


def _one_generation_with_two_versions_of_one_song(conn):
    """Two version groups, one song group, both present in generation 1 --
    the smallest fixture on which the two tiers disagree."""
    ta = builders.make_track(conn, "t-tier-a", name="Tier Version A")
    tb = builders.make_track(conn, "t-tier-b", name="Tier Version B")
    groups = builders.make_group(conn, [ta])
    builders.make_group(conn, [tb], song=groups["song"])
    playlist = builders.make_playlist(conn, "p-tier-gen", name="v1.0.0")
    builders.make_generation(conn, ordinal=1, playlist_id=playlist)
    for track_id in (ta, tb):
        builders.make_membership(conn, playlist_id=playlist, track_id=track_id)
    canonical.ensure_track_groups(conn)
    conn.commit()


def test_the_tenure_tier_toggle_rolls_two_versions_into_one_song(client, conn):
    # source: generations-B.md 'Rollup tier' -- tenure is reported at version
    # or song tier, and two versions of one song collapse to a single song
    # row. The rendered total is what the toggle changes.
    _one_generation_with_two_versions_of_one_song(conn)

    version = client.get("/generations/tenure?tier=version").get_data(as_text=True)
    song = client.get("/generations/tenure?tier=song").get_data(as_text=True)

    # The count moved into the pager line when the intro copy was deleted
    # (ui-framework-W.md); it is still the one thing on the page the toggle
    # changes, so it is still what this asserts. Read back by regex rather
    # than by substring: "1 group" is a substring of "21 groups".
    def total_shown(body):
        return re.search(r"of \d+ &middot;\s*([\d,]+) group", body).group(1)

    assert total_shown(version) == "2"
    assert total_shown(song) == "1"


def test_the_generations_list_tier_toggle_counts_songs_not_versions(client, conn):
    # source: generations-B.md 'Rollup tier' -- the same parameter, on the
    # other page that reads `_generations_tier_arg`. Both routes share one
    # helper, so this is what stops the list page's half going unobserved.
    _one_generation_with_two_versions_of_one_song(conn)

    version = client.get("/generations?tier=version").get_data(as_text=True)
    song = client.get("/generations?tier=song").get_data(as_text=True)

    assert version != song


def test_the_tenure_sort_actually_reorders_the_table(client, conn):
    """`?sort=` is a whitelist lookup, and the existing test only proves an
    unrecognised value is refused. This is the other half: a recognised one
    changes the order.

    The fixture is built so tenure and score *disagree* -- the long-tenured
    group has no plays and the newcomer has many -- so an implementation
    ignoring `sort` puts the same row first both times.
    """
    # source: app.py -- `sort_key = _TENURE_SORT_KEYS[sort]` then
    # `all_tenures.sort(...)`, which scoring-H.md §11.1 requires to run before
    # pagination.
    veteran = builders.make_track(conn, "t-veteran", name="Veteran Track")
    newcomer = builders.make_track(conn, "t-newcomer", name="Newcomer Track")
    builders.make_group(conn, [veteran])
    builders.make_group(conn, [newcomer])
    for ordinal in (1, 2, 3):
        playlist = builders.make_playlist(conn, f"p-sort-{ordinal}", name=f"v{ordinal}.0.0")
        builders.make_generation(conn, ordinal=ordinal, playlist_id=playlist)
        builders.make_membership(conn, playlist_id=playlist, track_id=veteran)
        if ordinal == 3:
            builders.make_membership(conn, playlist_id=playlist, track_id=newcomer)
    for _ in range(40):
        builders.make_play(conn, track_id=newcomer, ts=builders.days_ago(1))
    canonical.ensure_track_groups(conn)
    scoring.recompute(conn)
    conn.commit()

    by_tenure = client.get("/generations/tenure?sort=tenure").get_data(as_text=True)
    by_score = client.get("/generations/tenure?sort=score").get_data(as_text=True)

    assert by_tenure.index("Veteran Track") < by_tenure.index("Newcomer Track")
    assert by_score.index("Newcomer Track") < by_score.index("Veteran Track")


def test_the_tenure_page_paginates_at_a_hundred_rows(client, conn):
    """`?page=` is only observable past `_TENURE_PAGE_SIZE`, which is a
    closure local and so cannot be lowered from a test -- the fixture has to
    be genuinely bigger than a page.

    Every group scores 0, so the sort falls through to its `group_id`
    tiebreak, which is what makes "the last one" a fixed, nameable row rather
    than whichever way the scores happened to land.
    """
    # source: app.py -- `_TENURE_PAGE_SIZE = 100`, `page_slice = all_tenures[
    # start : start + _TENURE_PAGE_SIZE]`, and the "group_id as the tiebreak
    # keeps paging stable across requests" comment above the sort.
    playlist = builders.make_playlist(conn, "p-paged", name="v1.0.0")
    builders.make_generation(conn, ordinal=1, playlist_id=playlist)
    for n in range(101):
        track_id = builders.make_track(conn, f"t-paged-{n:03d}", name=f"Paged Track {n:03d}")
        builders.make_group(conn, [track_id])
        builders.make_membership(conn, playlist_id=playlist, track_id=track_id)
    canonical.ensure_track_groups(conn)
    conn.commit()

    page1 = client.get("/generations/tenure?page=1").get_data(as_text=True)
    page2 = client.get("/generations/tenure?page=2").get_data(as_text=True)

    assert "Page 1 of 2" in page1
    assert "Paged Track 000" in page1
    assert "Paged Track 100" not in page1
    assert "Paged Track 100" in page2


def _export_section_of(text, card_name):
    """Which `## heading` a card is listed under in the export text."""
    section = None
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:]
        elif card_name in line:
            return section
    return None


def test_the_export_cutoff_decides_what_groups_under_a_label(client, conn):
    # source: app.py -- `cutoff = float(request.args.get("cutoff", 300))`,
    # passed straight into grouping.render_export_text. The function is
    # covered; this is the route's wiring of the argument (P2-008's seam).
    builders.make_label(conn, x=0.0, y=0.0, text="Cutoff Label")
    builders.make_card(conn, x=200.0, y=0.0, display_name="Distant Card")
    conn.commit()

    wide = client.get("/api/export?cutoff=300").get_json()["text"]
    narrow = client.get("/api/export?cutoff=100").get_json()["text"]

    assert _export_section_of(wide, "Distant Card").startswith("Cutoff Label")
    assert _export_section_of(narrow, "Distant Card") == "Ungrouped"


# -- P3 session 3's seams: the three dev pages ------------------------------
#
# Same shape as the section above, one extraction later. Session 3's mutation
# sweep (P3-007) ran every one of these as a one-line change and found each
# observable only by the golden baseline, or by nothing at all. They are route
# tests rather than unit tests because each is P2-008's seam exactly: the
# extracted function does the work, and app.py decides what to hand it or what
# to render beside it -- neither half can be tested from the other side.


def test_a_search_lifts_the_listing_cap(client, corpus, monkeypatch):
    """`?q=` is taken as asking for *all* of its matches, so the cap does not
    apply to a filtered listing.

    The cap is monkeypatched to zero for the same reason the `?expand=` test
    above does it: it makes "the cap would have dropped this" unconditional.
    It is also why nothing was catching this -- every `?q=` case in the
    catalog matches far fewer rows than the real cap of 50, so capping a
    search and not capping it render identically.
    """
    # source: app.py's _cap_listing comment -- "a search is taken as asking
    # for all of its matches, so `%` (a LIKE wildcard in both filters) still
    # gets you everything". Since P3 the groups half of that rule is the
    # route's `cap=None if q else _LISTING_CAP`, handed to
    # canonical_detect.index_data, so only the route can decide it.
    import app as app_module

    monkeypatch.setattr(app_module, "_LISTING_CAP", 0)

    assert "Corpus Track One" not in client.get("/grouping").get_data(as_text=True)
    assert "Corpus Track One" in client.get("/grouping?q=Corpus").get_data(as_text=True)


def test_the_canonical_filter_boxes_keep_what_was_searched_for(client, corpus, advanced_on):
    # source: canonical.html:101 and :181 -- the Groups and cross-artist
    # filter inputs render `value="{{ q }}"` / `value="{{ cross_q }}"` from
    # the route's echo. Losing an echo empties the box on every result page
    # while the rows stay correctly filtered, so nothing about the listing
    # looks wrong -- which is why only a byte-exact baseline saw it.
    # The cross-artist filter moved to Advanced Grouping with its listing (AF1 §3.3).
    body = client.get("/grouping?q=Corpus").get_data(as_text=True)
    assert 'name="q" value="Corpus"' in body
    cross = client.get("/advanced/grouping?cross=Zzz").get_data(as_text=True)
    assert 'name="cross" id="cross-input" value="Zzz"' in cross


def test_the_singletons_checkbox_stays_ticked_after_it_is_used(client, corpus):
    # source: canonical.html:104 -- `{{ "checked" if show_singletons }}`.
    # The listing test above proves `?singletons=1` changes the rows; this is
    # the other half, that the control reporting the state agrees with it. A
    # page whose rows include singletons but whose box is unticked invites
    # exactly one wrong click.
    assert "checked" not in client.get("/grouping").get_data(as_text=True)
    assert "checked" in client.get("/grouping?singletons=1").get_data(as_text=True)


def test_a_deep_linked_group_is_rendered_already_open(client, corpus):
    # source: canonical.html:117 -- `{{ "open" if g.song_id == expand_song_id }}`
    # on the <details>. Distinct from the cap test above, which proves the
    # group is *present*: a deep link that lands on a collapsed group has
    # arrived at the right page and shown nothing.
    song_id = corpus["groups"]["song"]

    body = client.get(f"/grouping?expand={song_id}").get_data(as_text=True)

    assert f'id="song-{song_id}" open' in body
    assert f'id="song-{song_id}" open' not in client.get("/grouping").get_data(as_text=True)


def test_the_auto_group_status_line_and_badge_come_from_the_run_record(client, corpus, conn, advanced_on):
    # source: canonical.html:78-83 and its auto_badge macro. Both values stay
    # in the route rather than moving into index_data, because
    # canonical_autogroup imports canonical_detect and reaching for them there
    # would be a new cycle (P3_refactor.md §4.1.1) -- so this is the only
    # place the wiring is visible at all.
    conn.execute(
        "INSERT INTO auto_group_run (id, started_at, finished_at, groups, tracks, changed) "
        "VALUES (7, '2026-08-01T00:00:00Z', '2026-08-01T00:01:00Z', 3, 9, 1)"
    )
    conn.execute(
        "UPDATE canonical_group SET auto_run_id = 7 WHERE id = ?", (corpus["groups"]["song"],)
    )
    conn.commit()

    body = client.get("/advanced/grouping").get_data(as_text=True)

    # Asserted as two fragments because the template breaks the line between
    # them; both numbers come from last_auto_run, so a missing echo takes
    # both with it.
    assert "3 groups," in body
    assert "9 tracks" in body
    # The badge is on the track listing, which is the normal page (AF1 §3.3).
    assert 'title="Created by an auto-group run"' in client.get("/grouping").get_data(as_text=True)


def test_the_home_page_offers_an_undeclared_generation(client, corpus, conn):
    # source: advanced-mode-AF1.md §6 -- the `generation` suggestion, which
    # replaces the banner /dev/snapshot carried. generations.py's value is
    # fetched by suggestions.py, so the route is where it can be observed.
    builders.make_playlist(conn, "p-v2", name="v2.0.0")
    conn.commit()

    body = client.get("/").get_data(as_text=True)

    assert 'data-suggestion="generation"' in body
    assert "v2.0.0" in body
    assert 'name="return_to" value="index"' in body



def test_liked_songs_is_the_one_row_that_draws_a_heart(client, conn):
    # source: ui-framework-W.md 9d -- "Liked Songs is identified by a flag, not
    # an id": index_data computes is_liked and the template picks 'liked' or
    # 'playlist' on it. The column test beside index_data only asserts the key
    # exists, so an is_liked that was always false rendered every coverless
    # row with the playlist glyph and passed (surviving mutant, W verify).
    # Both rows are coverless, since cover_cell only draws a glyph then.
    builders.make_playlist(conn, snapshot.LIKED_PLAYLIST_ID, name="Liked Songs", image_url=None)
    builders.make_playlist(conn, "p-plain", name="Plain", image_url=None)
    conn.commit()

    body = client.get("/playlists").get_data(as_text=True)

    assert body.count("bi-heart-fill") == 1
    assert body.count("bi-music-note-beamed") == 1


# -- Scrobbling (docs/specs/scrobbling-R.md) ---------------------------------


def test_the_scrobble_page_shows_a_stored_scrobble(client, corpus, conn, advanced_on):
    # source: scrobbling-R.md §7 -- "The last 50 plays ... each linked
    # through the entity_link macro." The catalog's advanced_import case only
    # proves the page responds (P2-010); this proves a real play renders on
    # it rather than an empty state.
    builders.make_play(
        conn, track_id=corpus["tracks"][0], source="scrobble", ts=builders.days_ago(0)
    )

    body = client.get("/advanced/import").get_data(as_text=True)

    assert "Corpus Track One" in body


def test_the_scrobble_toggle_flips_the_meta_key_in_both_directions(client, corpus, conn, advanced_on):
    # source: scrobbling-R.md Tests clause 14 -- "/api/scrobble/toggle flips
    # the meta key in both directions."
    resp = client.post("/api/scrobble/toggle", json={"enabled": False})
    assert resp.status_code == 200
    assert db.get_meta(conn, "scrobble_enabled") == "0"

    resp = client.post("/api/scrobble/toggle", json={"enabled": True})
    assert resp.status_code == 200
    assert db.get_meta(conn, "scrobble_enabled") == "1"


# -- The two app-wide hooks, and the OAuth pair (S sweep, app.py 80/95/741/761)


def test_the_scoring_backstop_runs_on_authenticated_requests_but_not_public_ones(
    client, monkeypatch
):
    """app.py's second `before_request` guards on the same
    `_PUBLIC_ENDPOINTS` set as the login guard above it, and the two are
    easy to confuse: inverting *this* one is not an auth hole, it silently
    stops the scoring backstop ever running on a real request.
    """
    # source: S_sweep.md §3 -- in at app.py:80
    calls = []
    monkeypatch.setattr(scoring, "ensure_fresh", lambda: calls.append(True))

    # The test client's default host is "localhost", which is also the
    # canonical host conftest sets SPOTIFY_REDIRECT_URI to -- so this
    # deliberately exercises T1's pass-through path (small-fixes-T.md §5.1),
    # not the host-redirect branch, which is covered separately below.
    client.get("/spotify/login")
    assert calls == [], "the backstop must not run on the Spotify connection's own endpoints"

    client.get("/")
    assert calls == [True], "the backstop must run on an authenticated request"


def test_the_scoring_banner_shows_only_when_the_last_recompute_failed(
    client, monkeypatch
):
    """async-recompute-N.md §7.1: a background recompute failure has no
    request to 500, so this banner is its only visible signal. Both
    directions are asserted -- a banner that is always on is as useless as
    one that never appears, and nothing else in the suite reads
    `scoring_failed` at all.
    """
    # source: S_sweep.md §3 -- eq at app.py:95
    monkeypatch.setattr(
        scoring,
        "recompute_status",
        lambda: {"outcome": "error", "error": "a broken recompute"},
    )

    body = client.get("/").get_data(as_text=True)

    assert "Background score recompute is failing" in body
    assert "a broken recompute" in body

    monkeypatch.setattr(
        scoring,
        "recompute_status",
        lambda: {"outcome": "ok", "error": None},
    )

    body = client.get("/").get_data(as_text=True)

    assert "Background score recompute is failing" not in body


def test_the_oauth_state_carries_at_least_the_entropy_login_asks_for(client, spotify_app):
    """The `num` mutant at app.py:741 -- `token_urlsafe(32)` to `(33)` -- is
    **equivalent**: a longer state is strictly more entropy and nothing
    observes its length. This test does not kill that mutant and is not
    meant to. It pins the floor instead, which is the half worth having
    (mutation-sweep-S.md §5's carve-out: record the equivalent, and test the
    boundary's answer where that answer is itself worth pinning). Recorded
    here so the next sweep does not re-derive the same verdict.
    """
    # source: S_sweep.md §3 -- num at app.py:741
    # Same host note as above: the client's default host is the canonical
    # one, so this is the pass-through path, deliberately (small-fixes-T.md
    # §5.1).
    client.get("/spotify/login")

    with client.session_transaction() as sess:
        state = sess["oauth_state"]

    # token_urlsafe(n) base64url-encodes n random bytes, so 32 -> 43 chars.
    assert len(state) >= 43


def test_the_token_exchange_uses_spotipys_non_deprecated_form(client, monkeypatch):
    """`get_access_token`'s return value is discarded at the call site, so
    `as_dict` changes nothing Symr observes but spotipy's own
    DeprecationWarning -- which a spy cannot raise. The argument is the only
    observable left, so it is what this pins. The spy defaults it to `True`,
    matching spotipy's real signature, so dropping the argument entirely
    fails here too rather than silently passing.
    """
    # source: S_sweep.md §3 -- false at app.py:761
    seen = {}

    class _AuthManager:
        def get_access_token(self, code, as_dict=True, check_cache=True):
            seen["as_dict"] = as_dict
            return "an-access-token"

    import app as app_module

    monkeypatch.setattr(app_module, "get_auth_manager", lambda account_id=None: _AuthManager())

    with client.session_transaction() as sess:
        sess["oauth_state"] = "the-real-state"

    resp = client.get("/callback?state=the-real-state&code=an-auth-code")

    assert resp.status_code == 302
    assert seen["as_dict"] is False


# -- T1: the OAuth host-canonicalization redirect (small-fixes-T.md §1) -----
#
# conftest sets SPOTIFY_REDIRECT_URI = "http://localhost:45660/callback", and
# the test client's default host is also "localhost" -- they agree, so the
# redirect branch fires in no test above. Every test below deliberately
# issues its request from a non-canonical host via base_url= to reach it.


def test_login_from_a_non_canonical_host_redirects_before_touching_the_session(
    client,
):
    """§1.1's bug: reaching /login from a host other than the canonical one
    must redirect there *before* session["oauth_state"] is set -- otherwise
    the state cookie is scoped to the wrong host and /callback always 400s.
    Both halves are asserted: a redirect that fires after setting the cookie
    fixes nothing.
    """
    # source: small-fixes-T.md §1.2/§5.1 -- "the redirect fires... and sets
    # no oauth_state. Both halves: a test that only checks the 302 passes
    # against an implementation that redirects after setting the cookie."
    import config

    resp = client.get("/spotify/login", base_url="http://127.0.0.1:45660")

    assert resp.status_code == 302
    assert resp.headers["Location"] == config.SPOTIFY_CANONICAL_ORIGIN + "/spotify/login?canonical=1"
    # Same host as the request above -- Werkzeug's test cookie jar, like a
    # real browser, keys cookies by hostname (see _update_cookies_from_response's
    # host.partition(":")[0]), so reading the session back needs the matching
    # base_url too.
    with client.session_transaction(base_url="http://127.0.0.1:45660") as sess:
        assert "oauth_state" not in sess


def test_the_canonical_marker_suppresses_the_redirect(client, spotify_app):
    """§1.3's loop bound: the redirect is one-shot. The second request --
    the one carrying ?canonical=1 -- must proceed and actually set the
    session state, even from the very same non-canonical host, or the marker
    does not bound anything.
    """
    # source: small-fixes-T.md §1.3/§5.1 -- "The marker suppresses it.
    # /login?canonical=1 from a non-canonical host proceeds and sets
    # oauth_state. Without this, §1.3's whole loop bound is untested."
    import config

    # The sign-in cookie is per host exactly as the session is: the fixture's is
    # for "localhost", so the other host needs its own, or the gate (rightly)
    # answers a stranger and never reaches the redirect branch under test.
    cookie = client.get_cookie("symr_session")
    client.set_cookie("symr_session", cookie.value, domain="127.0.0.1")
    resp = client.get("/spotify/login?canonical=1", base_url="http://127.0.0.1:45660")

    assert resp.status_code == 302
    # Proceeded past the redirect branch rather than looping back through it.
    assert not resp.headers["Location"].startswith(
        config.SPOTIFY_CANONICAL_ORIGIN + "/spotify/login"
    )
    with client.session_transaction(base_url="http://127.0.0.1:45660") as sess:
        assert "oauth_state" in sess


def test_the_comparison_is_hostname_only_not_full_origin(client, spotify_app):
    """§1.2's load-bearing clause: comparing scheme or port instead of just
    hostname would guarantee a redirect loop on fe-pro, where tailscale
    serve terminates TLS on the host and the container sees a different
    scheme/port than the canonical redirect URI names. A request from the
    canonical *hostname* on a different port must pass straight through,
    unredirected -- this is the test that stops someone "tightening" the
    comparison into a full-origin one.
    """
    # source: small-fixes-T.md §1.2/§5.1 -- "The comparison is hostname-only.
    # A request from the canonical hostname on a different port does not
    # redirect."
    resp = client.get("/spotify/login", base_url="http://localhost:9999")

    assert resp.status_code == 302
    with client.session_transaction(base_url="http://localhost:9999") as sess:
        assert "oauth_state" in sess


# -- error.html's two boxes (ui-framework-W.md 9.21) -------------------------


def test_a_404_renders_its_detail_as_an_alert_and_no_exception_box(client):
    # source: ui-framework-W.md 9.21 -- the detail is information and gets a
    # neutral alert; the exception box exists only on a 500. A template that
    # rendered both boxes unconditionally, or swapped their classes, passes
    # the non-5xx sweep.
    body = client.get("/album/does-not-exist").get_data(as_text=True)

    assert "<h1>404 Not Found</h1>" in body
    assert 'class="alert alert-secondary"' in body
    assert "Album not found." in body
    assert "alert-danger" not in body


def test_a_500_renders_the_exception_in_a_danger_alert(app, client):
    # source: ui-framework-W.md 9.21 -- the 500 branch cannot be reached from
    # any real route without breaking something, so a throwaway route raises
    # on purpose. The app fixture deliberately leaves TESTING off, which is
    # what lets app.py's own handler run here instead of the exception
    # propagating into the test.
    @app.route("/__boom")
    def boom():
        raise RuntimeError("kaboom")

    resp = client.get("/__boom")

    assert resp.status_code == 500
    body = resp.get_data(as_text=True)
    assert "<h1>500 Internal Server Error</h1>" in body
    assert 'class="alert alert-danger"' in body
    assert "RuntimeError: kaboom" in body


def test_the_four_stub_pages_are_gone_and_the_navbar_no_longer_links_them(client):
    # source: everyone-settings-AE1.md §8 -- Audit, Cover Library, Folder
    # Structure and Analytics leave the navbar, and their routes are deleted.
    nav = client.get("/").get_data(as_text=True)

    for path in ("/audit", "/covers", "/folders", "/analytics"):
        assert client.get(path).status_code == 404, path
        assert f'href="{path}"' not in nav, path


# -- Cover cells and the dev index (ui-framework-W.md 9.11, 9.18, 9.19, gear) --
#
# Each of these pins a value the branch added that nothing else read: a
# `LEFT JOIN` that feeds only a cover_cell, or a list that feeds only markup.
# Every one survived a mutant that nulled it (W verify) -- the page rendered a
# plausible glyph on every row, and the suite stayed green.


def _one_with_and_one_without_playlist_cover(conn, track_id):
    with_art = builders.make_playlist(conn, name="Pictured", image_url="https://img/pl")
    without = builders.make_playlist(conn, name="Bare", image_url=None)
    builders.make_membership(conn, with_art, track_id)
    builders.make_membership(conn, without, track_id)
    conn.commit()


def test_a_tracks_membership_history_draws_each_playlists_cover(client, conn):
    # source: ui-framework-W.md 9.18 -- track_detail's memberships query
    # carries s.image_url as playlist_image_url for cover_cell(..., 'playlist').
    track = builders.make_track(conn)
    _one_with_and_one_without_playlist_cover(conn, track)

    body = client.get(f"/track/{track}").get_data(as_text=True)

    assert body.count('<img class="cover" src="https://img/pl"') == 1
    assert body.count("bi-music-note-beamed") == 1


def test_the_group_pages_playlist_rollup_draws_each_playlists_cover(client, conn):
    # source: ui-framework-W.md 9.18 -- playlists_for_tracks is the rollup the
    # group, album and artist pages share; the song page stands for all three.
    track = builders.make_track(conn)
    groups = builders.make_group(conn, [track])
    _one_with_and_one_without_playlist_cover(conn, track)

    body = client.get(f"/song/{groups['song']}").get_data(as_text=True)

    assert body.count('<img class="cover" src="https://img/pl"') == 1
    assert body.count("bi-music-note-beamed") == 1


def test_the_playlist_page_draws_each_tracks_album_cover(client, conn):
    # source: ui-framework-W.md 9.19 ("Also found") -- playlist_detail's row
    # query never selected the album image, so every cover fell to the glyph
    # the moment cover_cell was added. The playlist's own header cover is a
    # 'playlist' glyph, so the song glyph is counted by its closing quote.
    playlist = builders.make_playlist(conn, image_url=None)
    pictured = builders.make_track(
        conn, album_id=builders.make_album(conn, image_url="https://img/album")
    )
    bare = builders.make_track(conn, album_id=builders.make_album(conn, image_url=None))
    builders.make_membership(conn, playlist, pictured)
    builders.make_membership(conn, playlist, bare)
    conn.commit()

    body = client.get(f"/playlist/{playlist}").get_data(as_text=True)

    assert body.count('<img class="cover" src="https://img/album"') == 1
    assert body.count('bi-music-note"') == 1


def test_the_generations_page_draws_each_playlists_cover(client, conn):
    # source: ui-framework-W.md 9.11 -- generation_spans picks up s.image_url
    # and generations() passes it through for cover_cell(g.image_url,
    # 'playlist').
    pictured = builders.make_playlist(conn, name="v1.0.0", image_url="https://img/gen")
    bare = builders.make_playlist(conn, name="v2.0.0", image_url=None)
    builders.make_generation(conn, ordinal=1, playlist_id=pictured)
    builders.make_generation(conn, ordinal=2, playlist_id=bare)

    body = client.get("/generations").get_data(as_text=True)

    assert body.count('<img class="cover" src="https://img/gen"') == 1
    assert body.count("bi-music-note-beamed") == 1


def test_the_advanced_index_the_sidebar_and_the_gear_menu_list_every_advanced_page(
    client, app, advanced_on
):
    # source: advanced-mode-AF1.md §2.3 -- _ADVANCED_PAGES is the one list the
    # index, the sidebar and the gear's hover menu all render from. Emptying it
    # blanks all three and fails nothing else; here every Advanced endpoint's href
    # must appear three times, once per surface.
    body = client.get("/advanced").get_data(as_text=True)

    with app.test_request_context():
        from flask import url_for

        hrefs = [
            url_for(endpoint)
            for endpoint in (
                "advanced_library", "advanced_grouping", "advanced_import",
                "advanced_roundtrip", "advanced_scoring", "advanced_stats",
            )
        ]
    for href in hrefs:
        assert body.count(f'href="{href}"') == 3, href
    # Only the gear's menu: the account menu beside it has dropdown items of its own.
    gear = body.split('class="nav-dev dropdown"')[1].split("</ul>")[0]
    assert gear.count('class="dropdown-item') == 6
