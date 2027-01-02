"""Home's cards through the routes (docs/specs/home-rest-G1.md §11 to §14, §17). The clock
is Monday 2026-06-15 12:00 UTC, and every account here has the plays of `listened`."""

import json
import logging

import pytest
from markupsafe import escape

import app as app_module
import conftest
import db
import entities
import home_layout
import home_view
import visuals
from builders import make_album
from home_fixtures import at, cover, cover_all, play, track
from test_admin import log_rows


@pytest.fixture
def listened(conn):
    """A month of plays, enough for the fixed cards and some rotating ones."""
    cover_all(conn)
    for n in range(20):
        track(conn, f"s{n:02d}")
        for day in range(1, 8):
            play(conn, f"s{n:02d}", at(6, day, n, 10))
        play(conn, f"s{n:02d}", at(3, 1, n))


def home(client):
    response = client.get("/")
    assert response.status_code == 200
    return response.get_data(as_text=True)


def rotating(conn):
    row = conn.execute("SELECT layout_json FROM home_day ORDER BY day DESC").fetchone()
    return json.loads(row[0])["flow"]


def card_state(conn, key):
    row = conn.execute("SELECT state FROM home_card WHERE card_key = ?", (key,)).fetchone()
    return row and row[0]


def act(client, key, action):
    return client.post(f"/api/home/card/{key}", json={"action": action})


# -- the card menu, the hidden list and the bar ------------------------------------------------


def test_the_page_draws_rotating_cards_with_a_menu_and_counts_them(client, conn, listened):
    # source: home-rest-G1.md §7 -- "n kept, m rotating cards remaining"
    body = home(client)
    flow = rotating(conn)
    assert flow
    assert body.count("data-rotating>") == len(flow)
    assert f"0 kept, {len(flow)} rotating cards remaining" in body
    assert "Hidden cards (0)" in body
    kept = act(client, flow[0], "keep").get_json()
    # Its pin and menu as the page would draw them, since the page doesn't load again.
    assert kept["ok"] and "kept-pill" in kept["menu"] and 'data-action="rotate"' in kept["menu"]
    body = home(client)
    assert f"1 kept, {len(flow) - 1} rotating cards remaining" in body and kept["menu"] in body
    back = act(client, flow[0], "rotate").get_json()["menu"]
    assert "pin-badge" in back and 'data-action="keep"' in back and back in home(client)


def test_the_bar_counts_the_cards_held_back_by_missing_data(client, conn):
    # source: home-rest-G1.md §7.2 -- "(n missing data)" after the count: under 70% covered, not hidden, none at zero
    cover(conn, at(1, 1, year=2024), at(5, 25, 12))
    track(conn, "a")
    play(conn, "a", at(5, 1, 9))
    # The ten with a 30 day window; 90 and 91 days are still over 70% covered.
    assert "rotating cards remaining</span> (10 missing data)</span>" in home(client)
    act(client, "night", "hide")
    assert act(client, "slope", "less").status_code == 200
    conn.execute("INSERT INTO home_card (card_key, state) VALUES ('life1', 'hidden')")
    conn.commit()
    hidden = conn.execute("SELECT COUNT(*) FROM home_card WHERE state = 'hidden'").fetchone()[0]
    assert f"({10 - hidden} missing data)" in home(client)
    cover(conn, at(5, 25, 12), at(6, 15, 12))
    assert "missing data)" not in home(client)


def test_a_hidden_card_is_listed_drawn_and_can_come_back(client, conn, listened):
    # source: home-rest-G1.md §7.1 -- the hidden cards, drawn when asked for, each with Bring back
    home(client)
    key = rotating(conn)[0]
    act(client, key, "hide")
    assert card_state(conn, key) == "hidden"
    assert "Hidden cards (1)" in home(client)
    found = client.get("/api/home/hidden").get_json()
    assert f'data-card="{key}"' in found["html"] and "Bring back" in found["html"]
    # Escaped as the page writes it: which card this is varies, and one title has an apostrophe.
    assert str(escape(home_layout.CARDS[key].title)) in found["html"]
    act(client, key, "back")
    assert card_state(conn, key) is None and key in rotating(conn)


def test_a_change_of_speed_answers_what_the_menu_offers_now(client, conn, listened):
    # source: home-rest-G1.md §5.5 -- the page doesn't change, so the open menu learns from the answer
    home(client)
    key = rotating(conn)[0]
    while home_layout.Chosen(conn).speed(key) > home_layout.SLOW + 1:
        act(client, key, "less")
    if home_layout.Chosen(conn).speed(key) == home_layout.SLOW:
        act(client, key, "more")
    assert act(client, key, "less").get_json() == {"ok": True, "more": True, "less": False}
    menu = home(client).split(f'data-card="{key}"', 1)[1].split('class="menu-note"', 1)[0]
    assert 'data-action="less" hidden>' in menu and 'data-action="more">' in menu
    assert act(client, key, "more").get_json() == {"ok": True, "more": True, "less": True}


@pytest.mark.parametrize("key, body, status, error", [
    ("nope", {"action": "hide"}, 400, "unknown_card"), ("night", {"action": "nope"}, 400, None),
    ("night", {}, 400, None), ("sessions", {"action": "hide"}, 409, "fixed_card")])
def test_a_refused_card_action_says_why(client, conn, listened, key, body, status, error):
    # source: home-rest-G1.md §13 -- "An unknown key or action is a 400. An action that doesn't apply ... is a 409"
    home(client)
    response = client.post(f"/api/home/card/{key}", json=body)
    assert response.status_code == status
    if error:
        assert response.get_json()["error"] == error
    assert conn.execute("SELECT COUNT(*) FROM home_card").fetchone()[0] == 0


@pytest.mark.parametrize("path, body", [("/api/home/card/night", ["a"]), ("/api/home/move", "x"),
                                        ("/api/home/move", {"card": 1, "before": None, "segment": "A"}),
                                        ("/api/home/request", {"text": 1})])
def test_a_body_of_the_wrong_shape_is_a_400(client, listened, path, body):
    # source: home-rest-G1.md §13 -- a JSON object with strings
    assert client.post(path, json=body).status_code == 400


def test_a_drop_asks_to_keep_a_rotating_card_until_told_not_to(client, conn, listened):
    # source: home-rest-G1.md §6 -- "Always show this card?" after moving a rotating card; the setting stops it
    home(client)
    key = rotating(conn)[-1]
    moved = {"card": key, "before": None, "segment": "A"}
    assert client.post("/api/home/move", json=moved).get_json() == {"ok": True, "ask": True}
    assert client.post("/settings/home", data={"ask_keep": "0"}).status_code == 302
    assert client.post("/api/home/move", json=moved).get_json() == {"ok": True, "ask": False}
    client.post("/settings/home", data={"ask_keep": ["0", "1"]})
    assert client.post("/api/home/move", json=moved).get_json() == {"ok": True, "ask": True}
    assert client.post("/settings/home", data={"ask_keep": "yes"}).status_code == 400


def test_a_fixed_card_never_asks_and_reset_puts_it_back(client, conn, listened):
    # source: home-rest-G1.md §6, §7.2 -- fixed cards never ask; Reset layout
    home(client)
    response = client.post("/api/home/move", json={"card": "sessions", "before": None, "segment": "B"})
    assert response.get_json() == {"ok": True, "ask": False}
    assert conn.execute("SELECT segment FROM home_card WHERE card_key = 'sessions'").fetchone()[0] == "B"
    assert client.post("/api/home/reset", json={}).get_json() == {"ok": True}
    assert conn.execute("SELECT segment FROM home_card WHERE card_key = 'sessions'").fetchone()[0] is None
    assert client.post("/api/home/move", json={"card": "nope", "before": None,
                                                "segment": "A"}).status_code == 400


# -- requests (§11) ----------------------------------------------------------------------------


class Now:
    """A thread that runs when started, so a test sees what it did."""

    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


@pytest.fixture
def mail(app, monkeypatch):
    sent = []

    class Mailer:
        ok = True

        def send(self, to, subject, body):
            sent.append((to, subject, body))
            return self.ok

    mailer = Mailer()
    monkeypatch.setattr(app.extensions["auth"], "mailer", mailer)
    monkeypatch.setattr(app_module.threading, "Thread", Now)
    mailer.sent = sent
    return mailer


def requests():
    with db.connect_catalog() as cat:
        return visuals.requests(cat)


def test_a_request_is_stored_for_the_signed_in_account_and_mailed_to_the_admin(client, mail):
    # source: home-rest-G1.md §17 -- "the account comes from the sign-in whatever the body says"
    response = client.post("/api/home/request",
                           json={"text": " a chart ", "card": "oddall", "account_id": 77})
    assert response.get_json() == {"ok": True}
    assert [(r["account_id"], r["text"], r["card_key"]) for r in requests()] == [
        (conftest.TEST_ACCOUNT_ID, "a chart", "oddall")]
    (to, subject, body), = mail.sent
    assert subject == "Symr visual request" and "a chart" in body and "Songs out of their usual hours" in body


def test_a_failing_mail_still_stores_the_request_and_logs_no_text(client, mail, caplog):
    # source: home-rest-G1.md §17 -- "a failing mailer still stores it; ... no body in the log"
    mail.ok = False
    with caplog.at_level(logging.DEBUG):
        assert client.post("/api/home/request", json={"text": "secret wish"}).status_code == 200
    assert len(requests()) == 1
    assert "visual request mail failed" in caplog.text and "secret wish" not in caplog.text


def test_the_request_limit_and_an_empty_one_are_refused(client, mail):
    # source: home-rest-G1.md §11 -- 3 a day; an empty request is refused
    assert client.post("/api/home/request", json={"text": " "}).status_code == 400
    codes = [client.post("/api/home/request", json={"text": "x"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert len(mail.sent) == 3


def test_markup_in_a_request_renders_as_text(client, mail):
    # source: home-rest-G1.md §17 -- "markup in the text renders as text"
    client.post("/api/home/request", json={"text": "<b>bold</b>"})
    body = client.get("/admin/requests").get_data(as_text=True)
    assert "&lt;b&gt;bold&lt;/b&gt;" in body and "<b>bold</b>" not in body


# -- gates (§13) -------------------------------------------------------------------------------


def test_a_key_is_forbidden_on_every_home_route(app, anon_client, admin_account):
    # source: home-rest-G1.md §17 -- "A key gets 403 on every /api/home/ route"
    raw = conftest.make_api_key(app, admin_account, write=True, spend=True)
    rules = [r for r in app.url_map.iter_rules() if r.rule.startswith("/api/home/")]
    assert len(rules) == 5
    for rule in rules:
        path = rule.rule.replace("<key>", "night")
        method = "GET" if "GET" in rule.methods else "POST"
        response = anon_client.open(path, method=method, headers=conftest.bearer(raw), json={})
        assert response.status_code == 403, path


def test_the_admins_card_page_names_cards_by_title_and_whose_plays_they_are(conn, client, listened):
    # source: home-rest-G1.md §13 -- each named by its title, the spotlights also by their layout
    for n, hour in enumerate((13, 14, 18, 19, 22, 23)):  # two songs in each of three parts of the day, in Toronto
        track(conn, f"odd{n}")
        for minute in range(30):
            play(conn, f"odd{n}", at(5, 10 + n, hour, minute))
    conn.commit()
    body = client.get("/admin/home-cards").get_data(as_text=True)
    assert "Drawn from your account's plays." in body
    for layout in ("3 or 4 cards across", "2 cards across", "1 card across"):
        assert f"Songs out of their usual hours, {layout}</h3>" in body
    assert "you&#39;ve loved: not enough in your plays. Needs" in body
    assert "<code>" not in body and "oddall at" not in body


def test_the_admin_pages_answer_and_record_what_is_changed(app, client, listened):
    # source: home-rest-G1.md §9.2, §13 -- the admin's pages; every change is logged
    for path in ("/admin/visuals", "/admin/visuals/oddall/preview", "/admin/requests", "/admin/home-cards"):
        assert client.get(path).status_code == 200, path
    assert client.get("/admin/visuals/nope/preview").status_code == 404
    assert client.post("/admin/visuals/finished", data={"key": "oddall", "finished": "0"}).status_code == 302
    assert client.post("/admin/visuals/finished", data={"key": "nope", "finished": "1"}).status_code == 409
    assert client.post("/admin/visuals/weekly", data={"weekly": "1"}).status_code == 302
    assert client.post("/admin/visuals/weekly", data={"weekly": "1"}).status_code == 302
    assert client.post("/admin/visuals/move", data={"key": "oddall", "direction": "sideways"}).status_code == 400
    assert client.post("/admin/requests/done", data={"id": "999", "done": "1"}).status_code == 404
    assert [(r[0], r[4]) for r in log_rows(app)] == [("visual_finished", "oddall off"), ("visual_weekly", "on")]


# -- markup and cost (§14, §17) ------------------------------------------------------------------


def test_the_page_has_no_style_attribute(client, listened):
    # source: home-rest-G1.md §17 -- "No style=."
    assert "style=" not in home(client)


@pytest.mark.parametrize("key, order", [("curio-A0}body{x", 1), ("nope", 1), ("night", "1}x")])
def test_the_style_block_refuses_an_unknown_key_or_an_order_that_is_not_an_integer(key, order):
    # source: home-rest-G1.md §17 -- "The <style> block refuses an order that isn't an integer and a key not in
    # the registry"
    plans = {across: {key: home_layout.Placed(key, order)} for _, across in home_view.BREAKPOINTS}
    with pytest.raises(ValueError):
        home_view.layout_css(plans, {})


def test_a_second_load_and_a_keep_build_nothing(client, conn, listened, monkeypatch):
    # source: home-rest-G1.md §17 -- "A warm load builds nothing; keeping a card builds nothing"
    built = []
    for name, builder in list(home_view.BUILDERS.items()):
        monkeypatch.setitem(home_view.BUILDERS, name,
                            lambda *a, _n=name, _b=builder, **k: (built.append(_n), _b(*a, **k))[1])
    home(client)
    assert built
    del built[:]
    home(client)
    act(client, rotating(conn)[0], "keep")
    assert built == []


def test_a_full_page_asks_only_about_the_cards_on_it(conn):
    # source: home-rest-G1.md §14, §17 -- "only cards on the page are built": asking whether a card can show
    # is what builds it
    asked = []

    def can_show(key):
        asked.append(key)
        return True

    now = conftest.FROZEN_NOW.timestamp()
    flow, _ = home_layout.Day(conn, now, "UTC", can_show).layout()
    del asked[:]
    home_layout.Day(conn, now, "UTC", can_show).layout()
    assert set(asked) == set(flow) | set(home_layout.FIXED)


def test_the_ridgelines_are_on_the_page_once(client, conn, listened, monkeypatch):
    # source: home-rest-G1.md §17 -- "the ridgelines' paths are in the page once"
    for n in range(50):
        track(conn, f"e{n:02d}")
        for i in range(10):
            play(conn, f"e{n:02d}", at(5, 1 + i, n % 24, n % 60))
    body = home(client)
    assert "data-spot" in body or "spot-" in body
    assert body.count('<symbol id="ridges"') == 1


def test_loading_home_makes_no_spotify_request_before_the_page_is_sent(client, conn, listened, monkeypatch):
    # source: home-rest-G1.md §17 -- "No Spotify request is made during a page load"
    fetched = []
    monkeypatch.setattr(entities, "fetch_album_tracklist", lambda *a: fetched.append(a))
    home(client)
    assert fetched == []
    assert conn.execute("SELECT COUNT(*) FROM api_request").fetchone()[0] == 0


class Fetched:
    outcome = "fetched"


def test_the_albums_tracklists_are_fetched_at_most_three_a_day_and_never_twice(conn, monkeypatch):
    # source: home-rest-G1.md §14 -- at most 3 a day; an album once tried is not tried again
    for n in range(6):
        make_album(conn, f"al{n}")
    conn.execute("UPDATE album SET tracklist_pulled_at = 'x' WHERE album_id = 'al0'")
    conn.commit()
    fetched = []
    monkeypatch.setattr(entities, "fetch_album_tracklist", lambda c, a: (fetched.append(a), Fetched)[1])
    albums = [f"al{n}" for n in range(6)]
    now = conftest.FROZEN_NOW.timestamp()
    app_module._fetch_home_tracklists(conn.account_id, albums, now)
    assert fetched == ["al1", "al2", "al3"]
    app_module._fetch_home_tracklists(conn.account_id, albums[4:], now)
    assert len(fetched) == 3
    app_module._fetch_home_tracklists(conn.account_id, albums[4:], now + 86400)
    assert fetched[3:] == ["al4", "al5"]


def test_a_failing_fetch_never_raises(conn, monkeypatch):
    # source: home-rest-G1.md §14 -- "It never delays or breaks a load"
    make_album(conn, "al")

    def fail(*a):
        raise RuntimeError("boom")

    monkeypatch.setattr(entities, "fetch_album_tracklist", fail)
    app_module._fetch_home_tracklists(conn.account_id, ["al"])


def test_the_settings_switch_shows_what_is_stored(client, conn, listened):
    # source: home-rest-G1.md §6 -- "Ask to keep a card after moving it, on by default"
    def on():
        body = client.get("/settings").get_data(as_text=True)
        tag = next(t for t in body.split("<input")[1:] if 'name="ask_keep"' in t and "checkbox" in t)
        return "checked" in tag.split(">")[0]

    assert on()
    client.post("/settings/home", data={"ask_keep": "0"})
    assert not on()
    client.post("/settings/home", data={"ask_keep": "1"})
    assert on()


def test_the_admins_arrows_move_a_visual_the_way_they_point(client, listened, monkeypatch):
    # source: home-rest-G1.md §9.2 -- "position with up and down"
    monkeypatch.setattr(visuals, "FILES", {k: visuals.Visual(None, k, "t", "l") for k in ("oddall", "b", "c")})

    def order():
        cat = db.connect_catalog()
        try:
            return [r["key"] for r in visuals.queue(cat)]
        finally:
            cat.close()

    assert order() == ["oddall", "b", "c"]
    client.post("/admin/visuals/move", data={"key": "b", "direction": "up"})
    assert order() == ["b", "oddall", "c"]
    client.post("/admin/visuals/move", data={"key": "oddall", "direction": "down"})
    assert order() == ["b", "c", "oddall"]
