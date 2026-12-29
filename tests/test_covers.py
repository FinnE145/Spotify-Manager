"""Cover colours and the image fetcher (docs/specs/home-new-look-F.md §6, §15). The images are
generated: the handoff's covers are not ours to publish."""

import io
import threading
import time

import pytest
import requests
from PIL import Image, ImageDraw

import cover_colours
import covers
import jobs

REAL_REQUEST = covers.request
URL = "https://i.scdn.co/image/abc"


def image(*colours, size=64):
    """Equal vertical bands of `colours`."""
    out = Image.new("RGB", (size, size))
    draw = ImageDraw.Draw(out)
    for i, colour in enumerate(colours):
        draw.rectangle([i * size // len(colours), 0, (i + 1) * size // len(colours), size], fill=colour)
    return out


def png(picture):
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize("picture", [
    image("#C00000"), image("#C00000", "#0060C0"), image("#000000", "#FFFFFF"),
    image("#FFF9D0", "#F0E060")], ids=["one hue", "two", "black and white", "pale yellows"])
def test_every_colour_has_contrast_on_its_card_in_both_themes(picture):
    # source: home-new-look-F.md §15 -- "Every colour at least 3:1 on its card"
    light = cover_colours.palette_v(picture, mode="light")["cols"]
    assert len(set(light)) == 5
    for colours, mode in ((light, "light"), (cover_colours.dark_pal(light, 4.0, 24), "dark")):
        card = cover_colours.hex_lin(cover_colours.THEME_CARD[mode])
        for colour in colours:
            assert cover_colours.contrast(cover_colours.hex_lin(colour), card) >= 3


def test_one_hue_leads_with_that_hue():
    # source: home-new-look-F.md §6.1 -- "a cover's five chart colours"
    first = cover_colours.palette_v(image("#C00000"), mode="light")["cols"][0]
    r, g, b = (int(first[i:i + 2], 16) for i in (1, 3, 5))
    assert r > 2 * g and r > 2 * b


def test_a_cover_with_no_colour_gets_the_emerald_set():
    # source: home-new-look-F.md §15 -- "black and white (the emerald set)"
    found = cover_colours.palette_v(image("#000000", "#FFFFFF"), mode="light")
    assert found["cols"][0] == "#007D58" and found["tier"] == "greys"


@pytest.mark.parametrize("colour, expected", [
    ("#FCFAF7", {"light": True, "dark": False}), ("#181716", {"light": False, "dark": True}),
    ("#C00000", {"light": False, "dark": False})])
def test_a_border_is_drawn_where_the_edge_blends_into_that_themes_card(colour, expected):
    # source: home-new-look-F.md §15 -- "near-white and near-black edges per theme"
    assert cover_colours.edge_flags(image(colour)) == expected


# -- the fetcher ------------------------------------------------------------------------------


@pytest.mark.parametrize("url", [
    URL, "https://mosaic.scdn.co/640/x", "https://image-cdn-ak.spotifycdn.com/image/x",
    "https://i.scdn.co:443/image/x"])
def test_spotify_image_hosts_are_allowed(url):
    # source: home-new-look-F.md §6.2 -- "host in i.scdn.co, mosaic.scdn.co or image-cdn-*.spotifycdn.com"
    assert covers.allowed(url)


@pytest.mark.parametrize("url", [
    "http://i.scdn.co/image/x", "https://example.com/x", "https://i.scdn.co.example.com/x",
    "https://image-cdn-ak.spotifycdn.com.example.com/x", "https://user@i.scdn.co/x",
    "https://i.scdn.co:8443/x", "https://i.scdn.co:abc/x", "file:///etc/passwd", ""])
def test_anything_else_is_refused(url):
    # source: home-new-look-F.md §15 -- "refuses http, another host, a look-alike host"
    assert not covers.allowed(url)


class Response:
    def __init__(self, status=200, body=b""):
        self.status_code, self.body = status, body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, size):
        for start in range(0, len(self.body), size):
            yield self.body[start:start + size]


@pytest.fixture
def web(monkeypatch):
    """requests.get, replaced: set `.reply` to a Response or an exception."""
    class Web:
        reply = Response(body=png(image("#C00000")))
        calls = []

        def get(self, url, **kwargs):
            self.calls.append((url, kwargs))
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply

    fake = Web()
    fake.calls = []
    monkeypatch.setattr(covers.requests, "get", fake.get)
    return fake


def row(conn, url=URL):
    return conn.execute("SELECT * FROM cover_palette WHERE image_url = ?", (url,)).fetchone()


def test_a_cover_is_fetched_once_and_its_palette_stored(conn, web):
    # source: home-new-look-F.md §6.2, §6.3 -- "asked for urls, it fetches those with no row"
    covers.fetch(conn, URL)
    covers.fetch(conn, URL)
    assert len(web.calls) == 1
    assert web.calls[0][1] == {"timeout": 10, "allow_redirects": False, "stream": True}
    found = covers.palettes(conn, [URL, None, "https://i.scdn.co/image/other"])
    assert list(found) == [URL]
    assert len(found[URL]["light"]) == 5 and found[URL]["edge_light"] is False


def test_a_refused_address_is_never_requested_and_is_final(conn, web, freezer):
    # source: home-new-look-F.md §6.2 -- "https only"
    covers.fetch(conn, "http://i.scdn.co/image/x")
    assert web.calls == []
    stored = row(conn, "http://i.scdn.co/image/x")
    assert (stored["light_json"], stored["retry_after"]) == (None, None) and stored["error"]


@pytest.mark.parametrize("reply", [Response(404), Response(body=b"not an image")], ids=["404", "junk"])
def test_a_4xx_or_a_non_image_is_not_asked_for_again(conn, web, freezer, reply):
    # source: home-new-look-F.md §15 -- "a 404 is not asked for again"
    web.reply = reply
    covers.fetch(conn, URL)
    freezer.tick(2 * 86400)
    covers.fetch(conn, URL)
    assert len(web.calls) == 1 and row(conn)["error"] and row(conn)["light_json"] is None


@pytest.mark.parametrize("reply", [
    requests.Timeout(), Response(500), Response(302, png(image("#C00000")))],
    ids=["timeout", "500", "redirect"])
def test_anything_else_is_asked_again_after_a_day(conn, web, freezer, reply):
    # source: home-new-look-F.md §15 -- "a timeout is, after a day"
    web.reply = reply
    covers.fetch(conn, URL)
    assert row(conn)["light_json"] is None
    freezer.tick(86400 - 60)
    covers.fetch(conn, URL)
    assert len(web.calls) == 1
    freezer.tick(120)
    covers.fetch(conn, URL)
    assert len(web.calls) == 2


def test_an_oversized_body_is_refused(conn, web, monkeypatch):
    # source: home-new-look-F.md §15 -- "an oversized body"
    body = png(image("#C00000"))
    web.reply = Response(body=body)
    monkeypatch.setattr(covers, "MAX_BYTES", len(body) - 1)
    covers.fetch(conn, URL)
    assert row(conn)["error"] == "image too large" and row(conn)["light_json"] is None


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
def test_too_many_pixels_are_refused_before_decoding(conn, web, monkeypatch):
    # source: home-new-look-F.md §6.2 -- "Pillow's pixel limit, since the bytes are decoded"
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 64 * 64 - 1)
    covers.fetch(conn, URL)
    assert row(conn)["light_json"] is None and row(conn)["error"]


def test_the_worker_fetches_what_was_asked_without_taking_the_job_slot(conn, web):
    # source: home-new-look-F.md §6.2 -- "A coalescing worker, like scoring's and not a job"
    held = []
    web_get = web.get

    def get(url, **kwargs):
        held.append(list(jobs.active_accounts()))
        return web_get(url, **kwargs)

    covers.requests.get = get
    before = set(threading.enumerate())
    REAL_REQUEST([URL, URL, None])
    for thread in set(threading.enumerate()) - before:
        thread.join(5)
    assert held == [[]] and len(web.calls) == 1
    assert covers._alive is False and row(conn)["light_json"]


@pytest.mark.parametrize("colour, light, dark", [("#FCFAF7", True, False), ("#181716", False, True)])
def test_the_stored_edges_are_each_themes_own(conn, web, colour, light, dark):
    # source: home-new-look-F.md §15 -- "near-white and near-black edges per theme"
    web.reply = Response(body=png(image(colour)))
    covers.fetch(conn, URL)
    found = covers.palettes(conn, [URL])[URL]
    assert (found["edge_light"], found["edge_dark"]) == (light, dark)
