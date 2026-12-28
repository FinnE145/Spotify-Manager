"""Flash notices in the page shell (docs/specs/everyone-settings-AE2.md §4.1)."""

import re

import pytest

import autorefresh
import conftest
import db
import roundtrip
import spotify_client

A = conftest.TEST_ACCOUNT_ID


def _follow(client, resp):
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/settings")
    return client.get("/settings").get_data(as_text=True)


def test_a_settings_save_flashes_its_message_once_and_redirects_to_plain_settings(client):
    # source: everyone-settings-AE2.md Tests -- "each /settings writer flashes its message and
    # redirects to plain /settings; the message renders once and is gone on the next load"
    page = _follow(client, client.post("/settings/refresh", data={"interval": "6h"}))
    assert page.count("Automatic refresh saved.") == 1
    assert "Automatic refresh saved." not in client.get("/settings").get_data(as_text=True)


@pytest.mark.parametrize(
    "path, data, text",
    [
        ("/settings/scrobbler", {"enabled": "1"}, "Scrobbler setting saved."),
        ("/settings/shared", {"inherit": "1"}, "Shared grouping setting saved."),
        ("/settings/library", {"count_others": "1"}, "Library setting saved."),
        ("/settings/generations", {"generations": "1"}, "Generation settings saved."),
        ("/settings/spotify/disconnect", {}, "Disconnected from Spotify."),
        ("/settings/playlist", {"playlist": ""}, "Round-trip playlist cleared."),
        ("/settings/refresh", {"interval": "off"}, "Automatic refresh saved."),
    ],
)
def test_every_settings_writer_says_what_it_did(client, path, data, text):
    # source: everyone-settings-AE2.md §4.1 -- every writer that redirected with a query
    # string flashes the same text instead
    assert text in _follow(client, client.post(path, data=data))


def test_a_problem_carries_its_icon_and_a_message_does_not(client):
    # source: everyone-settings-AE2.md §4.1 -- "A problem carries an icon as well as its colour"
    problem = _follow(client, client.post("/settings/generations", data={"generations": "1", "pattern": ""}))
    assert "The pattern must be 1 to" in problem
    assert re.search(r'alert-warning[^>]*role="alert">\s*<svg class="icon icon-triangle-alert"', problem)
    info = _follow(client, client.post("/settings/scrobbler", data={"enabled": "1"}))
    assert "alert-warning" not in info and "icon-check" in info


def test_a_message_dismisses_without_any_inline_script(client):
    # source: everyone-settings-AE2.md §4.1 -- dismissible alerts, "Nothing inline: the auth shell's CSP holds"
    page = _follow(client, client.post("/settings/refresh", data={"interval": "6h"}))
    assert 'data-bs-dismiss="alert"' in page
    assert "onclick" not in page


def test_a_flash_renders_on_the_account_pages_under_their_csp(client):
    # source: everyone-settings-AE2.md Tests -- "Flashes render on the auth shell under its CSP
    # (no inline script)"
    client.post("/settings/refresh", data={"interval": "6h"})
    resp = client.get("/account")
    page = resp.get_data(as_text=True)
    assert "Automatic refresh saved." in page
    assert "'unsafe-inline'" not in resp.headers["Content-Security-Policy"].split("script-src")[1].split(";")[0]
    # The one inline script is the theme's, admitted by hash; nothing else is inline.
    assert re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", page) == ["<script>"]
    assert 'data-bs-dismiss="alert"' in page


def test_old_links_with_query_strings_show_nothing(client):
    # source: everyone-settings-AE2.md §4.1 -- "An old link carrying ?msg= now shows nothing"
    page = client.get("/settings?msg=app_saved&problem=playlist_owner&status=500&mail=0").get_data(as_text=True)
    for text in ("Spotify app saved.", "That playlist is not yours.", "It answered", "security email"):
        assert text not in page


@pytest.mark.parametrize(
    "status, shown", [(404, " It answered 404."), (100, " It answered 100."), (599, " It answered 599."),
                      (99, ""), (600, ""), (None, "")],
)
def test_the_loader_create_status_shows_only_as_a_number_in_the_http_range(client, monkeypatch, status, shown):
    # source: everyone-settings-AE2.md §4.1 -- "the loader-create status is still shown only as
    # a number in the HTTP range"
    import app as app_module
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: object())

    def refuse(conn):
        raise roundtrip.CreateLoaderError("no", status=status)

    monkeypatch.setattr(roundtrip, "create_loader", refuse)
    page = _follow(client, client.post("/settings/playlist/create"))
    alerts = re.findall(r'role="alert">\s*<svg.*?</svg><span class="notice-text">(.*?)</span>\s*<button', page, re.S)
    assert [a.strip() for a in alerts] == ["Spotify did not create the playlist." + shown]


def test_the_refresh_setting_saves_and_the_select_shows_it(client, conn):
    # source: everyone-settings-AE2.md §3.1 -- a select in the library section, stored per account
    client.post("/settings/refresh", data={"interval": "3d"})
    conn.rollback()
    assert autorefresh.get_interval(conn) == "3d"
    page = client.get("/settings").get_data(as_text=True)
    assert re.search(r'<option value="3d"\s+selected>3 days</option>', page)
    select = re.search(r'<select[^>]*name="interval".*?</select>', page, re.S).group(0)
    assert select.count("selected") == 1


def test_an_unknown_refresh_interval_is_refused_and_changes_nothing(client, conn):
    # source: everyone-settings-AE2.md §3.1 -- one writer, closed set
    client.post("/settings/refresh", data={"interval": "6h"})
    resp = client.post("/settings/refresh", data={"interval": "never-heard-of-it"})
    conn.rollback()
    assert resp.status_code == 400
    assert autorefresh.get_interval(conn) == "6h"


def test_a_security_email_that_did_not_go_is_said_beside_the_saved_message(client, monkeypatch):
    # source: everyone-settings-AE2.md §4.1 -- `?mail=` moves to a flash; CLAUDE.md Auth -- "No refusal
    # or failure is silent: a failed send is shown on the page"
    import app as app_module

    def no_mail(*a, **k):
        raise RuntimeError("mail down")

    monkeypatch.setattr(app_module.auth_accounts, "notify", no_mail)
    page = _follow(client, client.post("/settings/spotify-app/remove"))
    assert "Spotify app removed." in page
    assert re.search(r'role="alert">\s*<svg class="icon icon-triangle-alert".*?</svg><span class="notice-text">Couldn&#39;t send the security email.', page, re.S)


def test_a_sent_security_email_says_nothing_about_mail(client):
    # source: everyone-settings-AE2.md §4.1 -- the mail problem only when the send failed
    page = _follow(client, client.post("/settings/spotify-app/remove"))
    assert "security email" not in page


@pytest.mark.parametrize("path", ["/spotify/login", "/playlists"])
def test_a_page_needing_an_app_sends_you_to_settings_saying_why(client, monkeypatch, path):
    # source: everyone-settings-AE2.md §4.1 -- "including the two problem="no_app" redirects
    # (require_spotify and /spotify/login)"
    import app as app_module
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)
    resp = client.get(path)
    page = _follow(client, resp)
    assert page.count("Add a Spotify app here first.") == 1
