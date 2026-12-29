"""Static files' versioned URLs and how long a browser keeps them (static_files.py)."""

import hashlib
import os
import re
from pathlib import Path

import pytest
from flask import Flask, url_for

import static_files

ROOT = Path(__file__).resolve().parent.parent
YEAR = 31536000


def _asked(page):
    return re.findall(r'(?:href|src)="((?:/auth)?/static/[^"]+)"', page)


def _kept(response):
    cc = response.cache_control
    return cc.max_age == YEAR and cc.immutable and not cc.no_cache and not cc.no_store


@pytest.mark.parametrize("path", ["/", "/playlists", "/account", "/account/keys"])
def test_every_file_a_page_loads_is_versioned_by_content_and_kept(client, path):
    # source: owner, slow pages 2026-12-29 -- "a version that changes with the file's content and long caching"
    page = client.get(path)
    urls = _asked(page.get_data(as_text=True))
    assert any("css/style.css" in u for u in urls) and any("js/navbar.js" in u for u in urls)
    for url in urls:
        got = client.get(url)
        assert got.status_code == 200 and _kept(got), url
        if "/static/fonts/" in url:
            # The stylesheet asks for a font by its plain name; a preload must match it.
            assert "?" not in url
        else:
            assert url.endswith("?v=" + hashlib.sha256(got.data).hexdigest()[:16]), url


def test_the_auth_layers_own_scripts_are_versioned_too(client):
    # source: owner, slow pages 2026-12-29 -- "Give the other static URLs a version"
    urls = [u for u in _asked(client.get("/account/keys").get_data(as_text=True)) if u.startswith("/auth/")]
    assert urls and all("?v=" in u for u in urls)


def test_the_signed_out_pages_get_versioned_files(anon_client):
    # source: owner, slow pages 2026-12-29 -- "auth/templates/auth/base.html ... needs its own answer"
    urls = [u for u in _asked(anon_client.get("/login").get_data(as_text=True)) if "/fonts/" not in u]
    assert urls and all("?v=" in u for u in urls)
    assert all(_kept(anon_client.get(u)) for u in urls)


@pytest.mark.parametrize("query", ["", "?v=", "?v=0123456789abcdef"])
def test_a_url_without_the_current_version_is_never_kept(client, query):
    # source: owner, slow pages 2026-12-29 -- "A deploy must never leave a browser on an old stylesheet or script"
    got = client.get("/static/css/style.css" + query)
    assert got.status_code == 200
    assert got.cache_control.no_cache and got.cache_control.max_age is None


def test_a_revalidated_file_is_kept_from_then_on(client):
    # source: static_files.keep -- a 304 "replaces the headers the browser stored"
    url = next(u for u in _asked(client.get("/").get_data(as_text=True)) if "style.css" in u)
    again = client.get(url, headers={"If-None-Match": client.get(url).headers["ETag"]})
    assert again.status_code == 304 and _kept(again)


def test_a_kept_file_is_private_and_does_not_vary_by_sign_in(client):
    # source: static_files.KEEP -- the response may carry a refreshed sign-in cookie; Vary: Cookie would undo the caching
    url = next(u for u in _asked(client.get("/").get_data(as_text=True)) if "style.css" in u)
    got = client.get(url)
    assert got.cache_control.private and not got.cache_control.public
    assert "cookie" not in got.headers.get("Vary", "").lower()


def test_an_edit_changes_the_url_and_the_old_one_is_not_kept(tmp_path):
    # source: owner, slow pages 2026-12-29 -- "a version that changes with the file's content"
    sheet = tmp_path / "a.css"
    sheet.write_text("a{}")
    app = Flask(__name__, static_folder=str(tmp_path), static_url_path="/static")
    static_files.init_app(app)

    def url():
        with app.test_request_context():
            return url_for("static", filename="a.css")

    old = url()
    assert _kept(app.test_client().get(old))
    # Same size, new time: what a one-character edit looks like.
    sheet.write_text("b{}")
    os.utime(sheet, ns=(1, 1))
    new = url()
    assert new != old
    assert _kept(app.test_client().get(new)) and not _kept(app.test_client().get(old))
    # Touched but not changed: a rebuilt image must not throw every browser's copy away.
    os.utime(sheet, ns=(2, 2))
    assert url() == new


def test_a_missing_file_has_no_version_and_a_404_is_not_kept(app, client):
    # source: static_files.version -- "or None if there is no such file"
    with app.test_request_context():
        assert url_for("static", filename="css/none.css") == "/static/css/none.css"
    for path in ("/static/css/none.css?v=None", "/static/fonts/none.woff2"):
        got = client.get(path)
        assert got.status_code == 404 and got.cache_control.max_age is None, path


def test_the_icon_font_is_kept_under_the_url_its_stylesheet_uses(client):
    # source: static_files.FONT_FOLDERS -- "Bootstrap Icons' carries its own ?hash"
    css = (ROOT / "static/css/vendor/bootstrap-icons.css").read_text()
    font = re.search(r'url\("\./(fonts/bootstrap-icons\.woff2\?\w+)"\)', css).group(1)
    assert _kept(client.get("/static/css/vendor/" + font))


def test_no_template_writes_a_static_path_by_hand():
    # source: static_files -- only url_for adds the version, so a literal path would be re-checked on every page
    found = [str(p.relative_to(ROOT)) for d in ("templates", "auth/templates") for p in (ROOT / d).rglob("*.html")
             if re.search(r'''["'(]/(?:auth/)?static/''', p.read_text())]
    assert found == []


def test_only_pages_that_can_show_a_secret_refuse_compression(client, anon_client):
    # source: gate.NO_STORE -- `no-transform` "keeps the reverse proxy from compressing it" (BREACH)
    for got in (client.get("/account"), client.get("/account/keys"), anon_client.get("/login")):
        assert got.status_code == 200 and got.cache_control.no_transform and got.cache_control.no_store
    for path in ("/", "/playlists", "/static/css/style.css"):
        assert not client.get(path).cache_control.no_transform, path
