"""The navbar's bell and banners (docs/specs/home-new-look-F.md §5.2, §5.3, §15). The kinds'
own rules are advanced-mode-AF1's and onboarding-AD1's tests; these are what F added."""

import json

import pytest

import autorefresh
import db
import scoring
import suggestions


def bell(client):
    response = client.get("/api/notifications")
    assert response.status_code == 200
    return response.get_json()


def poll(conn, started, error=None):
    conn.execute("INSERT INTO scrobble_poll (started_at, error) VALUES (?, ?)", (started, error))
    conn.commit()


def paused(conn, enabled="0"):
    db.set_meta(conn, "scrobble_enabled", enabled)
    conn.commit()


def row(conn, kind):
    rows = [r for r in suggestions.for_bell(conn) if r["kind"] == kind]
    conn.commit()
    return rows[0] if rows else None


def test_a_paused_and_failing_scrobbler_is_one_item_with_a_line_for_each(client, conn):
    # source: home-new-look-F.md §5.3 -- "scrobbling shows while the poller is paused or its last three
    # polls failed, with the last good poll's date and a line per state"
    poll(conn, "2026-06-01T00:00:00Z")
    for hour in (1, 2, 3):
        poll(conn, f"2026-06-02T0{hour}:00:00Z", "boom")
    paused(conn)
    assert suggestions.KINDS[0] == "scrobbling"
    found = row(conn, "scrobbling")
    assert (found["states"], found["last_good"]) == (["paused", "failing"], "2026-06-01T00:00:00Z")
    html = bell(client)["html"]
    assert "Scrobbling is paused." in html and "Scrobbling is failing." in html
    assert 'data-datetime="2026-06-01T00:00:00Z"' in html


def test_a_dismissed_scrobbling_item_returns_only_for_a_new_stop(client, conn):
    # source: home-new-look-F.md §5.3 -- "Its identity is the state plus that poll's id"
    poll(conn, "2026-06-01T00:00:00Z")
    paused(conn)
    client.post("/suggestions/dismiss", data={"kind": "scrobbling"})
    assert row(conn, "scrobbling") is None
    paused(conn, "1")
    paused(conn)
    assert row(conn, "scrobbling") is None          # the same stop
    poll(conn, "2026-06-03T00:00:00Z")
    assert row(conn, "scrobbling") is not None


def test_the_dot_is_new_until_opened_and_gone_when_nothing_is_left(client, conn):
    # source: home-new-look-F.md §5.3 -- "accent while any item holds an identity not yet seen, grey
    # once opened, gone when nothing is left"
    client.post("/suggestions/dismiss", data={"kind": "history"})
    client.post("/suggestions/dismiss", data={"kind": "second_factor"})
    assert bell(client)["dot"] == "none"
    paused(conn)
    assert bell(client)["dot"] == "new"
    assert client.post("/api/notifications/seen").get_json() == {"dot": "seen"}
    assert bell(client)["dot"] == "seen"
    poll(conn, "2026-06-03T00:00:00Z")               # a new identity
    assert bell(client)["dot"] == "new"
    paused(conn, "1")
    assert bell(client)["dot"] == "none"
    assert db.get_meta(conn, "bell_seen:scrobbling") is None    # deleted when it empties


def test_what_was_seen_comes_from_the_server_not_the_request(client, conn):
    # source: home-new-look-F.md §15 -- "a seen set comes from the server whatever the request says"
    paused(conn)
    client.post("/api/notifications/seen", data={"kind": "scrobbling", "members": "x"})
    assert json.loads(db.get_meta(conn, "bell_seen:scrobbling")) == ["paused:0"]


@pytest.mark.parametrize("item, present", [
    ({"kind": "generation", "name": "v2", "playlist_id": "p"}, 'action="/generations/confirm"'),
    ({"kind": "artists", "count": 2}, 'href="/grouping#artists"'),
    ({"kind": "aliases", "count": 1}, 'href="/grouping#aliases"'),
    ({"kind": "loader", "count": 1}, 'href="/settings#round-trip"'),
    ({"kind": "history", "reason": "none"}, 'href="/import"'),
    ({"kind": "second_factor"}, 'href="/account"'),
])
def test_each_kind_of_item_has_its_action_and_a_dismiss(client, monkeypatch, item, present):
    # source: home-new-look-F.md §15 -- "Each kind's row and action"
    monkeypatch.setattr(suggestions, "for_bell", lambda conn, extra=None: [{"new": True, "count": 1, **item}])
    html = bell(client)["html"]
    assert f'data-suggestion="{item["kind"]}"' in html and present in html
    assert 'action="/suggestions/dismiss"' in html and f'name="kind" value="{item["kind"]}"' in html


def test_the_scrobbler_link_is_only_there_with_advanced_on(client, conn):
    # source: characterization
    paused(conn)
    assert 'href="/advanced/import"' not in bell(client)["html"]
    db.set_advanced(conn, True)
    conn.commit()
    assert 'href="/advanced/import"' in bell(client)["html"]


@pytest.mark.parametrize("target, lands", [
    ("/playlists?x=1", "/playlists?x=1"), ("https://evil.example/", "/"), ("//evil.example/", "/")])
def test_dismissing_returns_to_the_page_it_came_from_only_on_this_site(client, target, lands):
    # source: home-new-look-F.md §5.3 -- "return to the page they came from, through gate.safe_next"
    response = client.post("/suggestions/dismiss", data={"kind": "history", "next": target})
    assert response.headers["Location"] == lands


# -- banners ----------------------------------------------------------------------------------


def notices(page):
    start = page.index('id="notice-list"')
    return page[start:page.index('id="notice-more"', start)]


def test_the_notices_are_in_order_and_only_flashes_dismiss(client, monkeypatch):
    # source: home-new-look-F.md §5.2 -- "problem flashes, scoring failure, failed refresh, other
    # flashes, waiting refresh ... Flashes dismiss, conditions do not"
    monkeypatch.setattr(scoring, "recompute_status", lambda *a: {"outcome": "error", "error": "SCORING",
                                                                "finished_at": None})
    monkeypatch.setattr(autorefresh, "banner", lambda conn: {"kind": "failed", "reason": "REFRESH", "at": None})
    with client.session_transaction() as session:
        session["_flashes"] = [("message", "SAVED"), ("problem", "BROKE")]
    found = notices(client.get("/settings").get_data(as_text=True))
    order = [found.index(word) for word in ("BROKE", "SCORING", "REFRESH", "SAVED")]
    assert order == sorted(order)
    assert found.count("btn-close") == 2


def test_a_waiting_refresh_comes_last(client, monkeypatch):
    # source: home-new-look-F.md §5.2 -- "... other flashes, waiting refresh"
    monkeypatch.setattr(autorefresh, "banner", lambda conn: {"kind": "waiting"})
    with client.session_transaction() as session:
        session["_flashes"] = [("message", "SAVED")]
    found = notices(client.get("/settings").get_data(as_text=True))
    assert found.index("SAVED") < found.index("starts after your first library pull")
    assert found.count("btn-close") == 1


def test_a_page_with_no_navbar_still_shows_its_notices(anon_client):
    # source: home-new-look-F.md §5.2 -- "A page without a navbar (signed out) keeps the notices above
    # its form"
    with anon_client.session_transaction() as session:
        session["_flashes"] = [("message", "SIGNED OUT WORDS")]
    page = anon_client.get("/login").get_data(as_text=True)
    assert 'id="navbar"' not in page and "SIGNED OUT WORDS" in page


def test_a_dismissed_item_is_not_marked_as_seen(client, conn):
    # source: home-new-look-F.md §5.3 -- seen is what "the bell held when it was opened"
    client.post("/suggestions/dismiss", data={"kind": "history"})
    client.post("/api/notifications/seen")
    assert db.get_meta(conn, "bell_seen:history") is None
    assert db.get_meta(conn, "bell_seen:second_factor") is not None


def test_the_bell_answers_with_no_spotify_connection(client, monkeypatch):
    # source: home-new-look-F.md §5.3 -- it reads only the library's own files
    import app as app_module
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)
    assert client.get("/api/snapshot/status").status_code == 503
    assert client.get("/api/notifications").status_code == 200
    assert client.post("/api/notifications/seen").status_code == 200
