"""home_view.py and the home page: the page's assembly and cache, its colours and its
markup (docs/specs/home-new-look-F.md §3, §6.4, §9.3, §15)."""

import pathlib
import re

import freezegun
import pytest

import conftest
import cover_colours
import covers
import db
import home_view
import listening
from builders import days_ago, make_artist, make_generation, make_play, make_track
from home_fixtures import NOW, at, cover, cover_all, play, track

A = conftest.TEST_ACCOUNT_ID
ROOT = pathlib.Path(__file__).resolve().parent.parent
HOSTILE = "<img src=x onerror=alert(1)>"


@pytest.fixture
def builds(monkeypatch):
    """Counts the built-data caches made: one for each key the page has asked for."""
    calls = []
    real = home_view.Data

    class Counting(real):
        def __init__(self, *a):
            calls.append(1)
            super().__init__(*a)

    monkeypatch.setattr(home_view, "Data", Counting)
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


def test_the_cache_turns_with_the_local_hour(conn, builds):
    # source: home-new-look-F.md §9.3 -- "Key: the local hour". Kolkata is UTC+5:30, so its midnight
    # is 18:30 UTC, in the middle of a UTC hour
    midnight = listening.parse(at(6, 14, 18, 30))
    pages = [home_view.cached_data(conn, A, t, "Asia/Kolkata") for t in (midnight - 600, midnight + 600)]
    assert len(builds) == 2
    assert [p.lib(conn).clock.day(p.now).day for p in pages] == [14, 15]


def test_the_cache_tells_apart_the_hour_the_clocks_repeat(conn, builds, monkeypatch):
    # source: characterization. freezegun's datetime drops `fold`, which is all that differs here
    monkeypatch.setattr(home_view, "datetime", freezegun.api.real_datetime)
    first = listening.parse(at(11, 1, 5, 30))            # 1:30 am in Toronto, then again an hour later
    for t in (first, first + 3600):
        home_view.cached_data(conn, A, t, "America/Toronto")
    assert len(builds) == 2


@pytest.mark.parametrize("change", ["play", "hour", "grouping", "generations", "zone", "generation",
                                    "import", "scores"])
def test_the_cache_misses_when_its_key_moves(conn, builds, change, monkeypatch):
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
    if change == "generation":
        make_generation(conn, 1, "one")
    if change == "import":
        cover_all(conn)
    if change == "scores":
        monkeypatch.setattr(home_view.scoring, "recompute_status", lambda: {"finished_at": "later"})
    if change == "zone":
        home_view.cached_data(conn, A, NOW, "Europe/Paris")
    else:
        load(conn, NOW + 3600 if change == "hour" else NOW)
    assert len(builds) == 2


# -- the page -------------------------------------------------------------------------------


def test_a_band_one_card_that_cannot_show_gives_its_place_to_a_curiosity(conn):
    # source: home-rest-G1.md §3.1 -- "a fixed card that cannot show gives its place to a rotating card,
    # or in band 1 to a curiosity"
    for i in range(12):
        play(conn, track(conn, f"t{i}"), at(6, 10, 12, i))
    page, _, _ = home_view.build_page(conn, A, NOW)
    band = [s for s in page["slots"] if s["slot"] in home_view.BAND_ONE]
    kinds = {s["slot"]: s["kind"] for s in band}
    # No generation, and 70% of nothing but one day: those places are curiosities.
    assert kinds["generation"] == "_curiosity"
    assert kinds["strips"] == "strips"


def test_a_two_row_card_that_cannot_show_gives_its_place_to_one_curiosity(conn):
    # source: home-rest-G1.md §3.1 -- "in band 1 to a curiosity"; two in a slot two rows tall left holes
    cover(conn, at(6, 13), at(6, 15, 12))
    for i in range(12):
        play(conn, track(conn, f"t{i}"), at(6, 14, 12, i))
    page, _, _ = home_view.build_page(conn, A, NOW)
    names = [s["slot"] for s in page["slots"]]
    assert dict((s["slot"], s["kind"]) for s in page["slots"])["grid"] == "_curiosity"
    assert len(names) == len(set(names))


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
        assert [n for n, _ in names] == ["--home-accent", "--home-accent-text", "--home-ridge", "--home-six",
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
    from builders import make_playlist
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


@pytest.mark.parametrize("name, shown", [("Some Name", "Some Name"), (None, None)])
def test_the_account_menu_is_headed_by_the_spotify_name_else_the_email(client, conn, spotify_app, name, shown):
    # source: home-new-look-F.md §5.4, implementation departures -- "the Spotify display name, else the
    # email"; the button's letter is the email's
    conn.execute("UPDATE spotify_app SET spotify_user_name = ?", (name,))
    conn.commit()
    page = client.get("/privacy-does-not-exist").get_data(as_text=True)
    head = re.search(r"<strong>([^<]*)</strong>\s*<span>Spotify", page).group(1)
    assert head == (shown or "owner@example.test")
    letter = re.search(r'data-menu="account-menu".*?>\s*(\w)\s*<', page, re.S).group(1)
    assert letter == "O"


def test_nothing_the_phone_bar_draws_keeps_its_light_colour_in_the_dark():
    # source: home-new-look-F.md §4 -- "every colour is a CSS custom property with a value per theme"
    css = (ROOT / "static/css/style.css").read_text()
    rules = re.findall(r"\.tabbar[^{}]*\{([^}]*)\}", css)
    assert len(rules) >= 5
    assert not [r for r in rules if re.search(r"#[0-9A-Fa-f]{3,6}\b|rgba?\(", r)]


def test_the_tile_that_opened_a_top_five_can_keep_its_focus():
    # source: owner, F's verify -- a hidden tile loses focus, which closed the list it had opened
    css = (ROOT / "static/css/home.css").read_text()
    rule = re.search(r"\.hero\.listing \.hero-tiles \{([^}]*)\}", css).group(1)
    assert "opacity: 0" in rule and "visibility" not in rule and "display" not in rule


def test_what_is_in_use_in_the_navbar_has_one_look(client):
    # source: owner, F's second look -- the search and the menus' buttons alike: a shadow, and "match their respective popups"
    # Above the first @media, or the phone's .menu stands in for the real one.
    rules = _rules((ROOT / "static/css/style.css").read_text().split("@media")[0])
    used = ('.search-field:focus', '.round-button[aria-expanded="true"]')
    assert "box-shadow: var(--nav-active-shadow)" in rules[", ".join(used)]
    assert "background: var(--menu-bg)" in rules[", ".join(used)] and "background: var(--menu-bg)" in rules[".menu"]
    assert "outline: none" in rules[".search-field:focus"]
    tokens = (ROOT / "static/css/tokens.css").read_text()
    shadows = re.findall(r"^  --nav-active-shadow: (.*);", tokens, re.M)
    assert len(shadows) == 2 and "none" not in shadows
    # The attribute navbar.js sets is on both menus' buttons.
    page = client.get("/playlists").get_data(as_text=True)
    for menu in ("bell-menu", "account-menu"):
        button = re.search(r'<button[^>]*data-menu="' + menu + r'"[^>]*>', page)[0]
        assert "round-button" in button and "aria-expanded" in button


def test_the_page_dims_behind_the_search_as_behind_a_menu():
    # source: owner, F's second look -- "search doesnt dim the background like the other popup menus do"
    script = (ROOT / "static/js/navbar.js").read_text()
    assert 'scrim.hidden = !open && !nav.classList.contains("search-open")' in script
    search = script[script.index("const search = (now)"):]
    assert "dim();" in search[:search.index("};")]


def test_the_heros_name_shows_that_it_opens_a_list(client):
    # source: owner, F's second look -- "an invisible rounded box that gains a shadow on hover"
    rules = _rules((ROOT / "static/css/home.css").read_text())
    lit = rules[".hero .hero-name:hover, .hero .hero-name.open"]
    assert "box-shadow" in lit and "background" in lit
    # Lit without moving: nothing that takes room changes.
    assert not re.search(r"padding|margin|border|font", lit)
    script = (ROOT / "static/js/home.js").read_text()
    assert 'name.classList.toggle("open"' in script and 'name.classList.remove("open")' in script


def test_a_heros_list_waits_to_close_only_when_the_name_is_left():
    # source: owner, F's second look -- the lists "take a moment to disappear after you stop hovering"
    script = (ROOT / "static/js/home.js").read_text()
    assert re.search(r'side\.addEventListener\("pointerleave",[^;]*\bclose\(\);', script)
    assert 'node.addEventListener("pointerleave", leave)' in script


def test_the_wait_to_reach_a_heros_list_grows_with_the_page_up_to_a_second():
    # source: owner, F's second look -- more on a wider page, with an absolute cap; then "lets raise the limits", for
    # "people slow with their mice"
    script = (ROOT / "static/js/home.js").read_text()
    most, least, less = map(int, re.search(
        r"const cap = \(\) => Math\.min\((\d+), Math\.max\((\d+), "
        r"document\.documentElement\.clientWidth - (\d+)\)\);", script).groups())
    waits = [min(most, max(least, width - less)) for width in (1000, 1440, 1840, 3840)]
    assert waits == [500, 600, 1000, 1000]


def test_a_heros_top_five_is_exactly_as_tall_as_its_three_tiles():
    # source: owner, F's second look -- the lists ran out of the bottom of the hero
    css = (ROOT / "static/css/home.css").read_text()

    def px(selector, name):
        bodies = re.findall(r"^" + re.escape(selector) + r" \{([^}]*)\}", css, re.M)
        return next(int(m[1]) for b in bodies if (m := re.search(r"(?:^|[ ;])" + name + r": (\d+)px", b)))

    tiles = 3 * px(".hero-tile", "height") + 2 * px(".hero-tiles", "gap")
    inside = px(".hero-list header", "height") + 5 * px(".hero-row", "height") + 5 * px(".hero-list", "gap")
    assert tiles == px(".hero-side", "min-height") == 2 + 2 * px(".hero-list", "padding") + inside
    assert px(".hero-list .thumb", "height") <= px(".hero-row", "height")


def test_a_heros_top_five_is_the_tiles_own_material():
    # source: owner, F's second look -- "the same material as the hero cards"
    css = (ROOT / "static/css/home.css").read_text()
    shared = re.search(r"^\.hero-tile, \.hero-list \{([^}]*)\}", css, re.M)[1]
    assert all(p in shared for p in ("background", "backdrop-filter", "border:", "box-shadow", "border-radius"))
    own = re.search(r"^\.hero-list \{([^}]*)\}", css, re.M)[1]
    assert not re.search(r"background|backdrop|box-shadow|border", own) and "inset: 0" in own


def test_every_icon_a_template_asks_for_is_drawn():
    # source: owner, F's verify -- the Plays tab had no icon: Jinja renders an unknown name as nothing
    known = set(re.findall(r"^  '([a-z-]+)': '<", (ROOT / "templates/_icons.html").read_text(), re.M))
    used = set()
    for template in (ROOT / "templates").rglob("*.html"):
        text = template.read_text()
        used |= set(re.findall(r"""\bicon\(\s*['"]([a-z-]+)['"]""", text))
    navbar = (ROOT / "templates/_navbar.html").read_text()
    used |= set(re.findall(r"""\('\w+', '\w+', '\w+', '([a-z-]+)'\)""", navbar))
    assert {"history", "triangle-alert", "house", "bell"} <= used
    assert used - known == set()


def test_every_tab_of_the_phone_bar_has_a_drawn_icon(client):
    # source: home-new-look-F.md §5.1 -- "Home, Playlists, Plays, Grouping, More"
    page = client.get("/").get_data(as_text=True)
    bar = page[page.index('<nav class="tabbar"'):]
    icons = re.findall(r'<svg class="icon"[^>]*>(.*?)</svg>', bar[:bar.index("</nav>")], re.S)
    assert len(icons) == 5 and all("<" in drawn for drawn in icons)


def test_the_hero_is_as_wide_as_the_cards_at_every_layout():
    # source: owner, F's verify -- the hero ran past the cards; --home-width is the grid's own width
    css = (ROOT / "static/css/home.css").read_text()
    assert "width: min(var(--home-width), 100% - 24px)" in re.search(r"\n\.hero \{([^}]*)\}", css).group(1)
    widths = [int(w) for w in re.findall(r"--home-width: (\d+)px", css)]
    columns = [int(c) for c in re.findall(r"grid-template-columns: repeat\((\d), 204px\)", css)]
    assert columns == [8, 6, 4]
    assert widths[:3] == [c * 204 + (c - 1) * 16 for c in columns]
    # One across the column is 424 px scaled up, but never to a tablet's whole width.
    assert len(widths) == 4 and 424 < widths[3] <= 540


def test_the_hero_tiles_stay_beside_the_name_until_one_across():
    # source: owner, F's verify -- "still space for the hero cards to be on the right ... they should move down later"
    css = (ROOT / "static/css/home.css").read_text()
    two, one = (css[css.index(f"@media (max-width: {w}px)"):].split("\n}\n")[0] for w in ("1339.98", "919.98"))
    assert "wrap" not in two and ".hero-side" not in two and ".hero-tiles" not in two
    assert ".hero { flex-wrap: wrap; }" in one and ".hero-side { width: 100%; }" in one


def test_the_stacked_hero_is_centred_and_starts_where_the_column_stops_being_full():
    # source: owner, F's verify -- "when the hero moves to the stacked cover and name, center them"
    css = (ROOT / "static/css/home.css").read_text()
    full = int(re.findall(r"--home-width: (\d+)px", css)[-1])
    stacked = css[css.index(f"@media (max-width: {full + 23}.98px)"):].split("\n}\n")[0]
    rules = dict(re.findall(r"\n  (\.[^{]+) \{([^}]*)\}", stacked))
    assert "flex-direction: column" in rules[".hero"] and "align-items: center" in rules[".hero"]
    assert "text-align: center" in rules[".hero-text"] and "align-items: center" in rules[".hero-text"]
    assert "align-self: center" in rules[".hero .hero-name"]
    assert "justify-content: center" in rules[".hero-numbers"]
    assert f"max-width: {full}px;\n    height: 60px" in (ROOT / "static/css/style.css").read_text()


@pytest.mark.parametrize("path, fonts", [
    ("/", {"rethink-sans-latin", "besley-600-latin", "roboto-serif-600-latin"}),
    ("/account", {"rethink-sans-latin", "besley-600-latin"}),
])
def test_a_page_asks_for_its_fonts_early_and_keeps_them(client, path, fonts):
    # source: owner, F's verify -- "the fonts seem to start large and then get a bit smaller as the pages load"
    page = client.get(path).get_data(as_text=True)
    asked = re.findall(r'<link rel="preload" href="(/static/fonts/([^"]+)\.woff2)" as="font" type="font/woff2" crossorigin>', page)
    assert {name for _, name in asked} == fonts and len(asked) == len(fonts)
    assert page.index('rel="preload"') < page.index('rel="stylesheet"')
    for url, _ in asked:
        kept = client.get(url)
        assert kept.status_code == 200 and kept.cache_control.max_age == 31536000 and not kept.cache_control.no_cache
    # Only fonts: a deploy changes a stylesheet under the same name.
    assert client.get("/static/css/style.css").cache_control.no_cache


def _rules(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return {re.sub(r"\s+", " ", k.strip()): v for k, v in re.findall(r"([^{}]+)\{([^{}]*)\}", css)}


def _at(css, width):
    """The rules inside one max-width block."""
    return _rules(css.split(f"@media (max-width: {width}px) {{")[1].split("\n}\n")[0])


def test_the_menus_span_the_screen_only_where_the_hero_stacks():
    # source: owner, F's verify -- "920 is too wide. when the hero unstacks, switch to the old hovers"
    css = (ROOT / "static/css/style.css").read_text()
    assert "@media (max-width: 503.98px)" in (ROOT / "static/css/home.css").read_text()
    sheets, tablet = _at(css, "503.98"), _at(css, "919.98")
    # Floating like the search, at the same place; only More is a sheet joined to its bar.
    top, search = sheets[".menu"], _at(css, "1199.98")["#navbar.search-open .nav-search"]
    assert "left: 16px" in top and "right: 16px" in top and "width: auto" in top
    where = "top: calc(var(--nav-height) + 2px)"
    assert where in top and where in search and "border" not in top
    assert "border: 0" in sheets[".more-menu"] and "sheet-open" not in css
    # The bars are what the sheets are placed from, so nothing between may be.
    assert "position: static" in sheets[".menu-anchor"]
    assert "100vw" in sheets[".more-menu"] and "position: fixed" in sheets[".menu-scrim"]
    assert not {".menu", ".menu-anchor", ".menu-scrim"} & set(tablet) and css.count(".menu-scrim {") == 1
    assert "100% + 16px" in tablet[".more-menu"]


def test_the_search_floats_inside_the_page_with_its_results_as_a_menu_card():
    # source: owner, F's verify -- "a floating search bar with results appearing in a floating card just below",
    # "update the current search bar card for wider screens to match the other menu popups"
    css = (ROOT / "static/css/style.css").read_text()
    small, phone = _at(css, "1199.98"), _at(css, "503.98")
    # By the bar's id: the card's own rule is later in the file.
    # The field fills its box, and the box is held by both edges: a wider field ran off the page.
    assert "width: 100%" in small["#navbar.search-open .search-field"] and "width: 100%" in small["#navbar .search-dropdown"]
    assert "left: 16px" in phone["#navbar.search-open .nav-search"]
    base = _rules(css.split("@media")[0])
    card = re.search(r"\n\.search-dropdown \{([^}]*)\}", css).group(1)
    for look in ("padding", "border", "border-radius", "background", "box-shadow"):
        said = re.compile(rf"\n  {look}: ([^;]+);")
        assert said.search(card).group(1) == said.search(base[".menu"]).group(1), look


def test_a_flat_page_underlines_its_tab_and_sets_its_buttons_off(client):
    # source: owner, F's verify -- "a menu underline rather than pill ... on pages that dont have the blurred background"
    rules = _rules((ROOT / "static/css/style.css").read_text())
    flat = "body:not(:has(.home-blur))"
    assert "background: none" in rules[f"{flat} .tab.active"]
    assert "var(--brand)" in rules[f"{flat} .tab.active::after"]
    named = set(re.findall(r"var\((--flat-[a-z-]+)\)", rules[flat]))
    tokens = (ROOT / "static/css/tokens.css").read_text()
    # Each with a value in both themes (§3).
    assert len(named) == 3 and all(tokens.count(f"  {name}: ") == 2 for name in named)
    assert "home-blur" not in client.get("/playlists").get_data(as_text=True)


class _Page:
    """What `pick_spotlights` reads of the page: whether a card can show."""

    def __init__(self, *shown):
        self.shows = lambda key: key in shown


class _Choices:
    def __init__(self, **states):
        self.state = states.get


def _week(key, scheduled=True, ended=()):
    return home_view.visuals.Week("2026-06-15", key, scheduled, list(ended))


@pytest.fixture
def three_spotlights(monkeypatch):
    """Two more cards that may be a spotlight, so there is something to choose from."""
    monkeypatch.setattr(home_view, "SPOTLIGHTS", ("oddall", "every", "x", "y"))


def test_a_weeks_visual_that_can_show_is_the_upper_spotlight(three_spotlights):
    # source: home-rest-G1.md §9.3 -- the week's visual is the upper spotlight, and 33 the lower
    assert home_view.pick_spotlights(_Page("oddall", "every", "x"), 1, _week("oddall", ended=["x"]), _Choices()) == (
        {"key": "oddall", "scheduled": True, "replaced": False}, {"key": "every", "replaced": False})


def test_a_weeks_visual_that_cannot_show_is_replaced_by_an_ended_one(three_spotlights):
    # source: home-rest-G1.md §9.3, §9.4 -- the stand-in comes from ended visuals, never a hidden card or the lower
    # spotlight's
    pick = home_view.pick_spotlights(_Page("every", "x", "y"), 1, _week("oddall", ended=["every", "x", "y"]),
                                     _Choices(x="hidden"))
    assert pick == ({"key": "y", "scheduled": False, "replaced": True}, {"key": "every", "replaced": False})


def test_with_no_visual_and_none_to_stand_in_there_is_no_upper_spotlight(three_spotlights):
    # source: home-rest-G1.md §9.3 -- none finished, none shown; a card not offered as a spotlight never stands in
    assert home_view.pick_spotlights(_Page("every", "albums", "x"), 1, _week(None, False, ["albums"]),
                                     _Choices())[0] is None


def test_the_lower_spotlight_has_a_stand_in_that_is_not_the_upper_one(three_spotlights):
    # source: home-rest-G1.md §8, §9.4 -- 33 can't show for a small library
    for account in range(8):
        upper, lower = home_view.pick_spotlights(_Page("oddall", "x"), account,
                                                 _week("oddall", ended=["oddall", "x"]), _Choices())
        assert (upper["key"], lower) == ("oddall", {"key": "x", "replaced": False})


def test_the_menu_offers_only_the_speeds_left():
    # source: home-rest-G1.md §5.5 -- Show more often and Show less often stop at the ends
    class Chosen(_Choices):
        def __init__(self, speed):
            super().__init__()
            self.speed = lambda key: speed

    layout = home_view.home_layout
    menus = [home_view._menu("night", Chosen(s)) for s in (layout.SLOW, layout.SLOW + 1, layout.FAST)]
    assert [(m["more"], m["less"]) for m in menus] == [(True, False), (True, True), (False, True)]
    assert home_view._menu("sessions", Chosen(layout.SLOW)) is None


@pytest.mark.parametrize("mode, lightness", [("light", 0.82), ("dark", 0.33)])
@pytest.mark.parametrize("colour", ["#125CF8", "#000000", "#FFFF00", "#FFFFFF", "#007D58"])
def test_ridgelines_are_one_lightness_whatever_the_cover(colour, mode, lightness):
    # source: home-rest-G1.md §8.2 -- "always at OKLCH lightness 0.82 (light) or 0.33 (dark)"
    line = cover_colours.ridge_line(colour, mode)
    assert re.fullmatch("#[0-9A-F]{6}", line)
    assert cover_colours.lin_to_oklab(cover_colours.hex_lin(line))[0] == pytest.approx(lightness, abs=0.006)


def test_the_spotlights_ridgelines_are_plain_colours_for_both_themes():
    # source: home-rest-G1.md §8.2 -- worked out in Python, so any browser draws them
    css = home_view.colour_css((), [{"place": "upper", "ridge": "#125cf8"}])
    light, dark = cover_colours.ridge_line("#125CF8", "light"), cover_colours.ridge_line(
        cover_colours.lift("#125CF8", 4.0), "dark")
    assert css == (f".spot-upper{{--ridge-line:{light}}}"
                   f'[data-bs-theme="dark"] .spot-upper{{--ridge-line:{dark}}}')


def test_the_brands_ridgeline_tokens_are_what_the_function_gives():
    # source: home-rest-G1.md §8.2 -- the lower spotlight's are the brand colour's
    from pathlib import Path
    tokens = (Path(home_view.__file__).parent / "static/css/tokens.css").read_text()
    assert re.findall(r"--ridge-brand: (#\w+);", tokens) == [
        cover_colours.ridge_line("#007D58", "light"), cover_colours.ridge_line("#22A97A", "dark")]
