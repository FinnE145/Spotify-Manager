"""home_view.py and the home page: the page's assembly and cache, its colours and its
markup (docs/specs/home-new-look-F.md §3, §6.4, §9.3, §15)."""

import pathlib
import re

import pytest

import conftest
import cover_colours
import covers
import db
import home_view
from builders import days_ago, make_artist, make_play, make_track
from home_fixtures import NOW, at, cover_all, play, track

A = conftest.TEST_ACCOUNT_ID
ROOT = pathlib.Path(__file__).resolve().parent.parent
HOSTILE = "<img src=x onerror=alert(1)>"


@pytest.fixture
def builds(monkeypatch):
    calls = []
    real = home_view.build_data
    monkeypatch.setattr(home_view, "build_data", lambda *a: calls.append(1) or real(*a))
    return calls


def load(conn, now=NOW):
    return home_view.cached_data(conn, A, now, "UTC")


# -- the cache ------------------------------------------------------------------------------


def test_the_cache_hits_after_a_request_is_logged(conn, builds):
    # source: home-new-look-F.md §15 -- "The cache ... hits after an api_request row is written"
    load(conn)
    conn.execute("INSERT INTO api_request (ts, context, method, host, path, status, duration_ms) "
                 "VALUES (?, 'x', 'GET', 'api.spotify.com', '/', 200, 1)", (at(6, 15),))
    conn.commit()
    load(conn)
    assert len(builds) == 1


@pytest.mark.parametrize("change", ["play", "hour", "grouping", "generations", "zone"])
def test_the_cache_misses_when_its_key_moves(conn, builds, change):
    # source: home-new-look-F.md §15 -- "The cache misses when a play is added, the hour turns or a
    # grouping changes"
    load(conn)
    if change == "play":
        play(conn, track(conn, "a"), at(6, 1))
    if change == "grouping":
        db.bump_shared_version(conn)
        conn.commit()
    if change == "generations":
        db.set_meta(conn, "generations_enabled", "0")
        conn.commit()
    if change == "zone":
        home_view.cached_data(conn, A, NOW, "Europe/Paris")
    else:
        load(conn, NOW + 3600 if change == "hour" else NOW)
    assert len(builds) == 2


# -- the page -------------------------------------------------------------------------------


def test_a_card_that_cannot_show_gives_its_slot_to_the_biggest_day_once(conn):
    # source: home-new-look-F.md §10 -- "A card that cannot show gives its place to the third
    # curiosity (the biggest day ever); after that a last row may be short"
    play(conn, track(conn, "a"), at(6, 10, 12), minutes=200)
    page, _ = home_view.build_page(conn, A, NOW)
    kinds = [s["kind"] for s in page["slots"]]
    assert kinds.count("biggest") == 1
    order = [s["slot"] for s in page["slots"]]
    assert order == [name for name in home_view.ORDER if name in order]
    assert "generation" not in kinds


def test_the_page_asks_for_the_hero_cover_first(conn, cover_requests):
    # source: home-new-look-F.md §6.2 -- "A page never waits on it"
    cover_all(conn)
    play(conn, track(conn, "a", album="ZZ"), at(6, 10), minutes=9)
    play(conn, track(conn, "b", album="AA"), at(6, 10, 2), minutes=1)
    home_view.build_page(conn, A, NOW)
    assert cover_requests[0] == "https://i.scdn.co/image/ZZ"
    assert "https://i.scdn.co/image/AA" in cover_requests


def test_a_stored_palette_colours_the_page_on_the_next_load(client, conn):
    # source: home-new-look-F.md §6.4 -- "written once in home's <head> as custom properties"
    make_play(conn, make_track(conn, "a", album_id="ZZ"), ts=days_ago(1))
    assert "--home-accent" not in client.get("/").get_data(as_text=True)
    conn.execute("INSERT INTO cover_palette (image_url, fetched_at, light_json, edge_light, edge_dark) "
                 "VALUES (?, '2026-06-15T00:00:00Z', ?, 0, 0)",
                 ("https://i.scdn.co/image/ZZ", '["#AA0000","#00AA00","#0000AA","#AA00AA","#444444"]'))
    conn.commit()
    page = client.get("/").get_data(as_text=True)
    assert re.search(r"<style>:root\{--home-accent:#AA0000;", page)
    assert page.count("<style") == 1


@pytest.mark.parametrize("bad", [
    None, [], ["#AA0000"] * 4, ["#AA0000"] * 4 + ["red"], ["#AA0000"] * 4 + ["#AA0000}</style>"],
    ["#aa0000"] * 5, ["#AA0000"] * 4 + [None]])
def test_the_palette_block_refuses_anything_that_is_not_five_hex_colours(bad):
    # source: home-new-look-F.md §15 -- "that block refuses a value that is not a hex colour"
    assert home_view.palette_css(bad) == ""


def test_the_palette_block_has_a_set_of_values_for_each_theme(conn):
    # source: home-new-look-F.md §4, §6.4 -- "Per-user colours carry both values"
    light = ["#AA0000", "#007700", "#0000AA", "#770077", "#444444"]
    css = home_view.palette_css(light)
    root, dark = css.split('[data-bs-theme="dark"]')
    assert "--home-p1:#AA0000;" in root
    for block, mode in ((root, "light"), (dark, "dark")):
        names = re.findall(r"(--home-[a-z0-9-]+):(#[0-9A-F]{6});", block)
        assert [n for n, _ in names] == ["--home-accent", "--home-accent-text", "--home-six",
                                         "--home-p1", "--home-p2", "--home-p3", "--home-p4", "--home-p5"]
        card = cover_colours.hex_lin(cover_colours.THEME_CARD[mode])
        values = dict(names)
        assert cover_colours.contrast(cover_colours.hex_lin(values["--home-accent-text"]), card) >= 4.5
        for i in range(1, 6):
            assert cover_colours.contrast(cover_colours.hex_lin(values[f"--home-p{i}"]), card) >= 3


# -- markup ---------------------------------------------------------------------------------


def test_a_hostile_name_renders_as_text_everywhere_on_the_page(client, conn):
    # source: home-new-look-F.md §15 -- "a song named <img onerror=...> renders as text in a card, a
    # tooltip attribute and the bell"
    make_artist(conn, "evil", HOSTILE)
    make_track(conn, "t", name=HOSTILE, artists=["evil"], album_id="al")
    conn.execute("UPDATE album SET name = ?", (HOSTILE,))
    for hour in range(30):
        make_play(conn, "t", ts=days_ago(1, hour % 20))
    page = client.get("/").get_data(as_text=True)
    assert HOSTILE not in page
    assert re.search(r'data-tip="[^"]*&lt;img src=x onerror', page)     # a tooltip attribute
    assert re.search(r'class="hero-name[^>]*>&lt;img src=x onerror', page)   # a card's own text


def test_a_hostile_playlist_name_renders_as_text_in_the_bell(client, conn):
    # source: home-new-look-F.md §15 -- "renders as text in ... the bell"
    from builders import make_generation, make_playlist
    make_generation(conn, 1, "one")
    make_playlist(conn, "new", name=f"v2.0.0 {HOSTILE}")
    db.set_meta(conn, "generation_pattern", "v*")
    conn.commit()
    html = client.get("/api/notifications").get_json()["html"]
    assert "&lt;img src=x" in html and HOSTILE not in html


NEW_TEMPLATES = sorted([*(ROOT / "templates/home").glob("*.html"), ROOT / "templates/home.html",
                        ROOT / "templates/_icons.html", ROOT / "templates/_bell.html",
                        ROOT / "templates/_navbar.html", ROOT / "templates/setup/time_zone.html",
                        ROOT / "auth/templates/auth/_notices.html"])


@pytest.mark.parametrize("template", NEW_TEMPLATES, ids=lambda p: p.name)
def test_the_new_templates_have_no_inline_style(template):
    # source: home-new-look-F.md §3.2 -- "No style= attribute and no inline <style>", bar home's block
    text = re.sub(r"\{#.*?#\}", "", template.read_text(), flags=re.S)
    assert "style=" not in text
    assert text.count("<style") == (1 if template.name == "home.html" else 0)


def test_the_navbar_under_the_account_policy_has_nothing_inline(client):
    # source: home-new-look-F.md §5, §15 -- "_navbar.html renders under it with nothing inline"
    response = client.get("/account")
    page = response.get_data(as_text=True)
    nav = page[page.index('<nav id="navbar"'):page.index("</nav>", page.index('<nav class="tabbar"'))]
    assert "style=" not in nav and "<script" not in nav and not re.search(r"\son[a-z]+=", nav)
    assert not re.search(r'(src|href)="https?:', nav)
    assert 'id="nav-search-form"' not in nav
    policy = response.headers["Content-Security-Policy"]
    assert "i.scdn.co" not in policy and "'unsafe-inline'" not in policy
