"""Every route rule as a concrete, issuable request (P2_tests.md §4.6).

**One catalog, two consumers**: the permanent non-5xx sweep
(`test_routes.py`) and the ephemeral golden-snapshot tooling (`golden.py`).
Deliberately shared rather than written twice -- two lists drift, and the
drift is invisible in the worst way, since a route missing from one list is
simply untested there and nothing says so.

Capture needs the routes as URLs **carrying real ids**, which is why this is
session 4's and not session 0's: the ids come from whatever database the
caller points it at. `discover()` reads them out of the DB rather than
hard-coding them, so the same catalog serves the builders' fixture corpus here
and P3's sampled DB later.

**`discover()` raises rather than substituting a placeholder id.** A missing
fixture would otherwise turn a page test into a 404 test -- still non-5xx,
still green, and asserting nothing about the page. That is exactly the
"returned 200" non-observation `P2_tests.md` §1 warns is this session's
cheapest failure mode, so it fails loudly instead.

**What this file does not decide:** whether a job-starting POST actually runs
its job. That is the caller's fixture choice (`run_jobs_inline` to run it, a
stubbed `jobs.try_start` to assert only that the route claimed the slot). The
catalog knows URLs and bodies, nothing about threads.
"""

from dataclasses import dataclass, field

# Flask adds these to every rule; neither is a route anyone wrote.
_IMPLICIT_METHODS = {"HEAD", "OPTIONS"}


@dataclass(frozen=True)
class Case:
    """One issuable request against one route rule.

    `endpoint` + `method` is the key back to `app.url_map`, which is what
    `catalog_rules()` compares against `app_rules()` to prove the catalog is
    complete.
    """

    endpoint: str
    method: str
    path: str
    json: dict | None = None
    form: dict | None = None
    #: False for the routes whose response is not a stable document -- see
    #: `golden_cases()`.
    golden: bool = True
    #: Set only where one endpoint+method carries two rules and so two cases
    #: (today: roundtrip start/reconcile, one view function under two
    #: @app.route decorators). Without it both cases produce the same slug,
    #: which is a snapshot filename -- so a capture covering POSTs would
    #: silently write one over the other and compare() would report no diff
    #: for a route it never actually compared (P2-008).
    variant: str | None = None
    #: True for a route that answers 404 while the account has Advanced options off
    #: (advanced-mode-AF1.md §4). The switch's test reads this rather than a second
    #: hand-kept list, so a route added without it is caught by the "Advanced routes
    #: are gated" test failing, not by nobody remembering.
    advanced: bool = False
    #: True for a route of the admin portal (admin-portal-AF2.md §3): 404 for a
    #: signed-in non-admin, a confirm redirect for an admin whose sign-in is not fresh.
    #: The portal's test reads this, and a second test checks every `/admin` rule in the
    #: app carries it, so a new portal route cannot slip past the gate unlisted.
    admin: bool = False

    @property
    def slug(self):
        """A filename-safe name for this case, unique across the catalog
        (asserted by test_routes.py)."""
        suffix = f"_{self.variant}" if self.variant else ""
        return f"{self.method.lower()}_{self.endpoint}{suffix}"


def discover(conn):
    """The ids the parameterised routes need, read out of `conn`.

    Raises `LookupError` naming what is missing -- see the module docstring for
    why this is not allowed to fall back to a placeholder.
    """

    def one(sql, what):
        row = conn.execute(sql).fetchone()
        if row is None:
            raise LookupError(
                f"routes_catalog.discover: no {what} in this database. "
                "The route catalog needs one to build a concrete URL; build the "
                "fixture corpus before calling."
            )
        return row[0]

    def group(tier):
        return one(
            f"SELECT id FROM canonical_group WHERE tier = '{tier}' ORDER BY id",
            f"{tier}-tier canonical_group",
        )

    return {
        "track": one("SELECT track_id FROM track ORDER BY track_id", "track"),
        # The ?tracks= variants need a *pair*, and an ad-hoc group of one id
        # is rejected with a 400 before it reaches the code being swept.
        "track2": one(
            "SELECT track_id FROM track ORDER BY track_id LIMIT 1 OFFSET 1", "second track"
        ),
        "album": one("SELECT album_id FROM album ORDER BY album_id", "album"),
        "artist": one("SELECT artist_id FROM artist ORDER BY artist_id", "artist"),
        "playlist": one("SELECT playlist_id FROM snapshot ORDER BY playlist_id", "snapshot"),
        "song": group("song"),
        "version": group("version"),
        "recording": group("recording"),
        "release": group("release"),
        "card": one("SELECT id FROM card ORDER BY id", "card"),
        "label": one("SELECT id FROM label ORDER BY id", "label"),
        "generation_playlist": one(
            "SELECT playlist_id FROM generation ORDER BY ordinal", "generation"
        ),
        "generation_ordinal": one("SELECT ordinal FROM generation ORDER BY ordinal", "generation"),
    }


# The catalog. Paths carry `{name}` placeholders filled from discover().
#
# Every rule in app.url_map appears here exactly once per (endpoint, method) --
# `test_routes.py` asserts that, so a route added later cannot escape the sweep
# by nobody remembering to list it.
CASES = (
    # -- Pages ------------------------------------------------------------
    Case("index", "GET", "/"),
    Case("canvas", "GET", "/canvas"),
    # -- Entity pages -----------------------------------------------------
    Case("song_page", "GET", "/song/{song}"),
    Case("version_page", "GET", "/version/{version}"),
    Case("recording_page", "GET", "/recording/{recording}"),
    Case("release_page", "GET", "/release/{release}"),
    Case("track_page", "GET", "/track/{track}"),
    Case("album_page", "GET", "/album/{album}"),
    Case("artist_page", "GET", "/artist/{artist}"),
    Case("playlist_page", "GET", "/playlist/{playlist}"),
    # better-search-L.md §4.6: MIN_QUERY_LEN=2, so "a" is now the short-query
    # branch (empty results, no ensure_track_groups) rather than an ordinary
    # search -- a second, real-query variant is needed to cover the branch
    # "a" used to exercise (P2-010: a variant proves the branch responds, and
    # test_routes.py carries the semantic assertion for the real one).
    Case("search_page", "GET", "/search?q=a", variant="short_query"),
    Case("search_page", "GET", "/search?q=ab", variant="real_query"),
    # -- The normal pages the old /dev pages became (advanced-mode-AF1.md §3) -------
    Case("playlists_page", "GET", "/playlists"),
    Case("plays_page", "GET", "/plays"),
    Case("grouping_page", "GET", "/grouping"),
    Case("import_page", "GET", "/import"),
    # -- The Advanced pages (404 while the switch is off) -----------------------------
    Case("advanced_index", "GET", "/advanced", advanced=True),
    Case("advanced_library", "GET", "/advanced/library", advanced=True),
    Case("advanced_grouping", "GET", "/advanced/grouping", advanced=True),
    Case("advanced_import", "GET", "/advanced/import", advanced=True),
    Case("advanced_roundtrip", "GET", "/advanced/round-trip", advanced=True),
    Case("advanced_scoring", "GET", "/advanced/scoring", advanced=True),
    Case("advanced_stats", "GET", "/advanced/stats", advanced=True),
    # -- The admin portal (admin-portal-AF2.md §11). Account 1 is the fixture owner.
    Case("admin_index", "GET", "/admin", admin=True),
    Case("admin_accounts", "GET", "/admin/accounts", admin=True),
    Case("admin_account", "GET", "/admin/accounts/1", admin=True),
    Case("admin_account_contribute", "POST", "/admin/accounts/1/contribute",
         form={"state": "on"}, admin=True),
    Case("admin_account_suspend", "POST", "/admin/accounts/1/suspend", admin=True),
    Case("admin_account_unsuspend", "POST", "/admin/accounts/1/unsuspend", admin=True),
    Case("admin_invites", "GET", "/admin/invites", admin=True),
    Case("admin_invite_make", "POST", "/admin/invites", admin=True),
    Case("admin_invite_revoke", "POST", "/admin/invites/1/revoke", admin=True),
    Case("admin_autogroup", "GET", "/admin/auto-group", admin=True),
    Case("admin_autogroup_run", "POST", "/admin/auto-group/run", admin=True),
    Case("admin_exceptions", "GET", "/admin/exceptions", admin=True),
    Case("admin_failed_clear", "POST", "/admin/exceptions/failed/clear",
         form={"uri": "spotify:track:nothing"}, admin=True),
    Case("admin_isrc_clear", "POST", "/admin/exceptions/isrc/clear",
         form={"track": "nothing"}, admin=True),
    Case("admin_isrc_settle", "POST", "/admin/exceptions/isrc/settle", admin=True),
    Case("admin_log", "GET", "/admin/log", admin=True),
    Case("admin_errors", "GET", "/admin/errors", admin=True),
    # -- The visual of the week, its requests and every card (home-rest-G1.md §13).
    Case("admin_visuals", "GET", "/admin/visuals", admin=True),
    Case("admin_visuals_move", "POST", "/admin/visuals/move",
         form={"key": "oddall", "direction": "up"}, admin=True),
    Case("admin_visuals_finished", "POST", "/admin/visuals/finished",
         form={"key": "oddall", "finished": "0"}, admin=True),
    Case("admin_visuals_weekly", "POST", "/admin/visuals/weekly", form={"weekly": "0"}, admin=True),
    Case("admin_visuals_preview", "GET", "/admin/visuals/oddall/preview", admin=True),
    Case("admin_requests", "GET", "/admin/requests", admin=True),
    Case("admin_requests_done", "POST", "/admin/requests/done", form={"id": "1", "done": "1"}, admin=True),
    Case("admin_home_cards", "GET", "/admin/home-cards", admin=True),
    # -- Home's cards (home-rest-G1.md §13).
    Case("api_home_card", "POST", "/api/home/card/night", json={"action": "more"}),
    Case("api_home_move", "POST", "/api/home/move", json={"card": "night", "before": None, "segment": "A"}),
    Case("api_home_reset", "POST", "/api/home/reset", json={}),
    Case("api_home_hidden", "GET", "/api/home/hidden"),
    Case("api_home_request", "POST", "/api/home/request", json={"text": "a chart"}),
    Case("settings_home", "POST", "/settings/home", form={"ask_keep": "1"}),
    Case("generations_page", "GET", "/generations"),
    Case("generations_tenure", "GET", "/generations/tenure"),
    Case("advanced_grouping_review", "GET", "/advanced/grouping/review", advanced=True),
    Case("advanced_grouping_cross", "GET", "/advanced/grouping/cross", advanced=True),
    # The ad-hoc review needs a pair of tracks (a 400 without), so its case is the
    # `tracks` variant below.
    # A redirect by design (302 to the viewer, deep-linked) -- a stable
    # document, so it snapshots fine.
    Case("grouping_group_deep_link", "GET", "/grouping/group/{song}"),
    # -- Spotify's connection, and /health ---------------------------------
    # Neither renders a stable document: /spotify/login redirects into Spotify's
    # authorize URL with a fresh random state per request, and /callback errors
    # differently depending on the session. Both are gated like every page
    # (accounts-AB1.md §4.5). The sign-in layer's own routes are AUTH_CASES, last.
    Case("spotify_login", "GET", "/spotify/login", golden=False),
    Case("callback", "GET", "/callback", golden=False),
    Case("health", "GET", "/health"),
    # -- Settings (accounts-AB2.md §6.2) and the stable group links (§8.1) ----
    Case("settings", "GET", "/settings"),
    Case("settings_spotify_app", "POST", "/settings/spotify-app",
         form={"client_id": "abc123", "client_secret": "s3cret"}),
    Case("settings_spotify_app_remove", "POST", "/settings/spotify-app/remove"),
    Case("settings_spotify_disconnect", "POST", "/settings/spotify/disconnect"),
    Case("settings_playlist", "POST", "/settings/playlist", form={"playlist": ""}),
    # Not connected in the sweep's fixture library, so it answers with a redirect and
    # makes no request; the creation itself is tested against the fake in test_roundtrip.py.
    Case("settings_playlist_create", "POST", "/settings/playlist/create"),
    Case("settings_scrobbler", "POST", "/settings/scrobbler", form={"enabled": "1"}),
    Case("settings_shared", "POST", "/settings/shared", form={"inherit": "1"}),
    Case("settings_generations", "POST", "/settings/generations", form={"generations": "1"}),
    Case("settings_library", "POST", "/settings/library", form={"count_others": "0"}),
    Case("settings_refresh", "POST", "/settings/refresh", form={"interval": "default"}),
    Case("settings_advanced", "POST", "/settings/advanced", form={"advanced": "0"}),
    Case("settings_roundtrip_auto", "POST", "/settings/roundtrip-auto", form={"roundtrip_auto": "1"}),
    Case("settings_time_zone", "POST", "/settings/time-zone", form={"zone": "America/Toronto"}),
    Case("settings_history_reminder", "POST", "/settings/history-reminder", form={"months": "3"}),
    # -- Onboarding (onboarding-AD1.md §4): a finished account is sent home from every one
    # of these, so the sweep proves they answer; the mid-setup sweep is test_setup.py's.
    Case("setup_page", "GET", "/setup", golden=False),
    Case("setup_step", "GET", "/setup/how_long", golden=False),
    Case("setup_post", "POST", "/setup/how_long", golden=False),
    Case("setup_import", "POST", "/setup/import", golden=False),
    Case("setup_status", "GET", "/setup/status", golden=False),
    Case("setup_report", "POST", "/setup/report", form={"what": "a problem", "next": "/"}, golden=False),
    Case("api_notifications", "GET", "/api/notifications"),
    Case("api_notifications_seen", "POST", "/api/notifications/seen"),
    Case("suggestions_dismiss", "POST", "/suggestions/dismiss", form={"kind": "artists"}),
    Case("song_by_track", "GET", "/song/by-track/{track}"),
    Case("version_by_track", "GET", "/version/by-track/{track}"),
    Case("recording_by_track", "GET", "/recording/by-track/{track}"),
    Case("release_by_track", "GET", "/release/by-track/{track}"),
    # -- Canonical API ----------------------------------------------------
    Case("api_canonical_queue", "GET", "/api/canonical/queue", advanced=True),
    Case("api_canonical_queue_check", "GET", "/api/canonical/queue/check?tracks={track},{track}"),
    Case("api_canonical_cross", "GET", "/api/canonical/cross", advanced=True),
    Case("api_canonical_cross_listing", "GET", "/api/canonical/cross/listing", advanced=True),
    Case(
        "api_canonical_apply",
        "POST",
        "/api/canonical/apply",
        json={"track_ids": ["{track}"], "labels": {}},
    ),
    Case(
        "api_canonical_cross_apply",
        "POST",
        "/api/canonical/cross/apply",
        json={"track_ids": ["{track}"], "assignments": {}}, advanced=True),
    Case("api_canonical_pin", "POST", "/api/canonical/pin", json={"track_id": "{track}"}),
    # -- Search API (better-search-L.md §5) --------------------------------
    Case("api_search", "GET", "/api/search?q=ab"),
    Case("api_search_more", "GET", "/api/search/more?q=ab&type=songs"),
    # -- Snapshot API -----------------------------------------------------
    Case("snapshot_status", "GET", "/api/snapshot/status"),
    Case("pull_snapshot", "POST", "/api/snapshot/pull", advanced=True),
    Case("refresh_snapshot", "POST", "/api/snapshot/refresh"),
    Case("backfill_snapshot", "POST", "/api/snapshot/backfill", advanced=True),
    Case("stop_snapshot", "POST", "/api/snapshot/stop", advanced=True),
    Case(
        "exclude_snapshot_playlists",
        "POST",
        "/api/snapshot/exclude",
        json={"playlist_ids": ["{playlist}"], "excluded": True}, advanced=True),
    # -- History API ------------------------------------------------------
    Case("history_status", "GET", "/api/history/status"),
    # No file part: the upload path itself is history_import.py's subject
    # (session 1). What the sweep asserts here is that the missing-file
    # precondition is a clean 4xx, not a 500.
    Case("import_history", "POST", "/api/history/import"),
    Case("reimport_history", "POST", "/api/history/reimport", advanced=True),
    # -- Round-trip API ---------------------------------------------------
    Case("roundtrip_status", "GET", "/api/roundtrip/status", advanced=True),
    Case("start_roundtrip", "POST", "/api/roundtrip/start", advanced=True),
    Case("start_roundtrip", "POST", "/api/roundtrip/reconcile", variant="reconcile", advanced=True),
    Case("stop_roundtrip", "POST", "/api/roundtrip/stop", advanced=True),
    Case("alias_roundtrip_uris", "POST", "/api/roundtrip/alias", json={"aliases": []}),
    Case("clear_wanted_uris", "POST", "/api/roundtrip/wanted/clear", json={"source": "album"}, advanced=True),
    Case(
        "mute_roundtrip_listening",
        "POST",
        "/api/roundtrip/listening/mute",
        json={"muted": True}, advanced=True),
    # -- Scrobble API -------------------------------------------------------
    Case("api_scrobble_poll", "POST", "/api/scrobble/poll", advanced=True),
    Case("api_scrobble_toggle", "POST", "/api/scrobble/toggle", json={"enabled": True}, advanced=True),
    # -- Backfill API -----------------------------------------------------
    Case("backfill_status", "GET", "/api/backfill/status", advanced=True),
    Case("start_backfill_job", "POST", "/api/backfill/start", json={"generations": 2}, advanced=True),
    Case("stop_backfill_job", "POST", "/api/backfill/stop", advanced=True),
    # -- Scoring API ------------------------------------------------------
    Case("api_scoring_recompute", "POST", "/api/scoring/recompute", advanced=True),
    # -- Artists API ------------------------------------------------------
    Case(
        "alias_artists",
        "POST",
        "/api/artists/alias",
        json={"artist_id_a": "{artist}", "artist_id_b": "{artist}", "same": False},
    ),
    Case("unmerge_artist", "POST", "/api/artists/unmerge", json={"artist_id": "{artist}"}),
    # -- Generations ------------------------------------------------------
    Case(
        "generations_confirm",
        "POST",
        "/generations/confirm",
        form={"playlist_id": "{generation_playlist}", "decision": "no"},
    ),
    Case("generations_add", "POST", "/generations/add", form={"playlist_id": "{generation_playlist}"}),
    Case("generations_remove", "POST", "/generations/remove", form={"playlist_id": "{generation_playlist}"}),
    Case(
        "generations_move",
        "POST",
        "/generations/move",
        form={"playlist_id": "{generation_playlist}", "direction": "earlier"},
    ),
    # -- Canvas API -------------------------------------------------------
    Case("get_board", "GET", "/api/board"),
    Case("export", "GET", "/api/export"),
    Case(
        "update_card",
        "POST",
        "/api/card/{card}",
        json={"placement": "placed", "x": 10, "y": 20},
    ),
    Case("patch_card", "PATCH", "/api/card/{card}", json={"note": "hello"}),
    Case("create_label", "POST", "/api/label", json={"text": "New", "x": 5, "y": 6}),
    Case("update_label", "PATCH", "/api/label/{label}", json={"text": "Renamed"}),
    Case("delete_label", "DELETE", "/api/label/{label}"),
    # -- The v1 JSON API (docs/specs/api-Z1.md; Tests 20) ------------------
    Case("api.index", "GET", "/api/v1/"),
    Case("api.status", "GET", "/api/v1/status"),
    Case("api.search", "GET", "/api/v1/search?q=ab", variant="sections"),
    Case("api.search", "GET", "/api/v1/search?q=ab&type=songs", variant="type"),
    Case("api.list_tracks", "GET", "/api/v1/tracks"),
    Case("api.list_albums", "GET", "/api/v1/albums"),
    Case("api.list_artists", "GET", "/api/v1/artists"),
    Case("api.list_playlists", "GET", "/api/v1/playlists"),
    Case("api.list_songs", "GET", "/api/v1/songs"),
    Case("api.list_versions", "GET", "/api/v1/versions"),
    Case("api.list_recordings", "GET", "/api/v1/recordings"),
    Case("api.list_releases", "GET", "/api/v1/releases"),
    Case("api.track_detail", "GET", "/api/v1/tracks/{track}"),
    Case("api.album_detail", "GET", "/api/v1/albums/{album}"),
    Case("api.artist_detail", "GET", "/api/v1/artists/{artist}"),
    Case("api.playlist_detail", "GET", "/api/v1/playlists/{playlist}"),
    Case("api.song_detail", "GET", "/api/v1/songs/{song}"),
    Case("api.version_detail", "GET", "/api/v1/versions/{version}"),
    Case("api.recording_detail", "GET", "/api/v1/recordings/{recording}"),
    Case("api.release_detail", "GET", "/api/v1/releases/{release}"),
    Case("api.playlist_items", "GET", "/api/v1/playlists/{playlist}/items"),
    Case("api.plays", "GET", "/api/v1/plays"),
    Case("api.plays_timeline", "GET", "/api/v1/plays/timeline"),
    Case("api.contexts", "GET", "/api/v1/contexts"),
    Case("api.generations_index", "GET", "/api/v1/generations"),
    Case("api.generations_pending", "GET", "/api/v1/generations/pending"),
    Case("api.generation_detail", "GET", "/api/v1/generations/{generation_ordinal}"),
    # Writes. Confirm/decline with nothing pending is the 400 path -- still
    # non-5xx; the semantics are test_api_writes.py's.
    Case("api.playlist_exclude", "PATCH", "/api/v1/playlists/{playlist}", json={"excluded": False}),
    Case(
        "api.generations_confirm", "POST", "/api/v1/generations/pending/confirm",
        json={"playlist_id": "{generation_playlist}"},
    ),
    Case(
        "api.generations_decline", "POST", "/api/v1/generations/pending/decline",
        json={"playlist_id": "{generation_playlist}"},
    ),
    Case("api.song_pin", "PUT", "/api/v1/songs/{song}/representative", json={"track_id": "{track}"}),
    # -- Query-string variants --------------------------------------------
    #
    # Every case above issues a query-string-free path, so an alternate render
    # path behind a query param is invisible to the sweep -- not because it was
    # forgotten, but because `catalog_rules()` keys on (endpoint, method) and a
    # query string is neither. `test_catalog_covers_every_registered_route`
    # therefore cannot catch it: the route *is* covered, one of its two bodies
    # is not. Session 4 hit one instance of this (`?generation=1`) and filled it
    # as a one-off; session 5's consolidated pass found it was systematic, so
    # the variants live here, in the shared catalog, where the golden capture
    # gets them too.
    #
    # Values are deliberately **fixture-independent** -- a filter that matches
    # nothing still takes the branch, and baking corpus strings in here would
    # break against P3's sampled DB. What the *content* of a filtered page
    # should be is asserted in `test_routes.py`, not here.
    Case("playlist_page", "GET", "/playlist/{playlist}?generation=1", variant="generation"),
    Case(
        "playlist_page",
        "GET",
        "/playlist/{playlist}?generation=1&tier=song",
        variant="generation_song",
    ),
    Case("grouping_page", "GET", "/grouping?q=zzz", variant="q"),
    Case("grouping_page", "GET", "/grouping?search=zzz", variant="search"),
    Case("grouping_page", "GET", "/grouping?singletons=1", variant="singletons"),
    Case("grouping_page", "GET", "/grouping?expand={song}", variant="expand"),
    Case("grouping_page", "GET", "/grouping?others=1", variant="others"),
    Case("grouping_review", "GET", "/grouping/review?tracks={track},{track2}", variant="tracks"),
    Case("advanced_grouping", "GET", "/advanced/grouping?cross=zzz", variant="cross_filter", advanced=True),
    Case("advanced_grouping_review", "GET", "/advanced/grouping/review?queue=pending",
         variant="pending", advanced=True),
    Case("advanced_grouping_review", "GET", "/advanced/grouping/review?others=1",
         variant="others", advanced=True),
    Case("playlists_page", "GET", "/playlists?page=2", variant="page2"),
    Case("plays_page", "GET", "/plays?page=2", variant="page2"),
    Case(
        "api_canonical_queue",
        "GET",
        "/api/canonical/queue?tracks={track},{track2}",
        variant="tracks",
    ),
    Case("api_canonical_queue", "GET", "/api/canonical/queue?queue=pending", variant="pending", advanced=True),
    Case(
        "api_canonical_cross",
        "GET",
        "/api/canonical/cross?tracks={track},{track2}",
        variant="tracks",
        advanced=True,
    ),
    Case(
        "api_canonical_cross_listing",
        "GET",
        "/api/canonical/cross/listing?cross=zzz",
        variant="cross_filter", advanced=True),
    Case("generations_page", "GET", "/generations?tier=song", variant="song"),
    Case("generations_tenure", "GET", "/generations/tenure?tier=song", variant="song"),
    Case(
        "generations_tenure",
        "GET",
        "/generations/tenure?sort=score&page=2",
        variant="sorted",
    ),
    # An unrecognised sort falls back to "tenure" rather than reaching SQL --
    # the whitelist is what keeps `sort` out of an interpolated ORDER BY.
    Case(
        "generations_tenure",
        "GET",
        "/generations/tenure?sort=;drop",
        variant="bad_sort",
    ),
    Case("export", "GET", "/api/export?cutoff=100", variant="cutoff"),
    # /callback's two argument-driven refusals. Neither reaches Spotify: both
    # abort before the token exchange, which is why the third arm (a valid
    # state carrying a code) is deliberately absent.
    # v1 variants (Tests 20). `spotify_request=1` is deliberately absent: with
    # the suite's blocked sockets it is a 503 by design, which this sweep's
    # non-5xx rule would read as a failure -- Tests 3 covers it instead.
    Case("api.album_detail", "GET", "/api/v1/albums/{album}?queue_unowned=1", variant="queue_unowned"),
    Case("api.list_tracks", "GET", "/api/v1/tracks?q_contains=zzz&explicit=1", variant="filter"),
    Case("api.list_songs", "GET", "/api/v1/songs?sort=-memberships,-plays&per_page=5", variant="multi_sort"),
    Case("api.list_songs", "GET", "/api/v1/songs?from=2025-03-01&to=2025-03-31&tz=UTC&sort=-plays", variant="window"),
    Case("api.plays_timeline", "GET", "/api/v1/plays/timeline?bucket=week&tz=UTC&from=2025-03-01&to=2025-03-31", variant="week"),
    Case("api.generation_detail", "GET", "/api/v1/generations/{generation_ordinal}?tier=song", variant="song"),
    Case("callback", "GET", "/callback?error=access_denied", golden=False, variant="error"),
    Case("callback", "GET", "/callback?state=mismatched", golden=False, variant="bad_state"),
)

# The sign-in layer's routes (accounts-AB1.md §4.7), registered by auth/flask_layer
# and so all in `app.url_map`. Appended, never interleaved, and **the two sign-out
# cases are last**: they end the sweeping client's own sign-in (its id is 1), so any
# case after them would be swept as a stranger. None is a stable document -- tokens,
# codes and times -- so none is golden. Placeholders are filled by hand here, not by
# `discover()`: they name nothing in the library.
_AUTH = (
    ("auth.login_page", "GET", "/login"),
    ("auth.login", "POST", "/login"),
    ("auth.second_page", "GET", "/login/second"),
    ("auth.second", "POST", "/login/second"),
    ("auth.login_email", "POST", "/login/email"),
    ("auth.login_passkey_options", "POST", "/login/passkey/options"),
    ("auth.login_passkey_verify", "POST", "/login/passkey/verify"),
    ("auth.forgot_page", "GET", "/forgot"),
    ("auth.forgot", "POST", "/forgot"),
    ("auth.reset_page", "GET", "/reset/x"),
    ("auth.reset", "POST", "/reset/x"),
    ("auth.signup_page", "GET", "/signup"),
    ("auth.signup", "POST", "/signup"),
    ("auth.signup_confirm", "POST", "/signup/confirm"),
    ("auth.dev_login_page", "GET", "/dev-login"),
    ("auth.dev_login", "POST", "/dev-login"),
    ("auth.static", "GET", "/auth/static/passkey.js"),
    ("auth.account_home", "GET", "/account"),
    ("auth.fresh_page", "GET", "/account/fresh"),
    ("auth.fresh", "POST", "/account/fresh"),
    ("auth.fresh_email", "POST", "/account/fresh/email"),
    ("auth.fresh_passkey_options", "POST", "/account/fresh/passkey/options"),
    ("auth.fresh_passkey_verify", "POST", "/account/fresh/passkey/verify"),
    ("auth.password_page", "GET", "/account/password"),
    ("auth.change_password", "POST", "/account/password"),
    ("auth.totp_page", "GET", "/account/totp"),
    ("auth.totp_confirm", "POST", "/account/totp"),
    ("auth.totp_remove", "POST", "/account/totp/remove"),
    ("auth.emailed_codes", "POST", "/account/emailed-codes/on"),
    ("auth.passkey_add_page", "GET", "/account/passkeys/add"),
    ("auth.passkey_options", "POST", "/account/passkeys/options"),
    ("auth.passkey_verify", "POST", "/account/passkeys/verify"),
    ("auth.passkey_remove", "POST", "/account/passkeys/1/remove"),
    ("auth.recovery", "POST", "/account/recovery"),
    ("auth.sign_out_everywhere", "POST", "/account/sign-ins/revoke-all"),
    ("auth.sign_out_one", "POST", "/account/sign-ins/1/revoke"),
    ("auth.keys_page", "GET", "/account/keys"),
    ("auth.make_key", "POST", "/account/keys"),
    ("auth.revoke_api_key", "POST", "/account/keys/1/revoke"),
)
CASES = CASES + tuple(Case(e, m, path, golden=False) for e, m, path in _AUTH)


def _fill(value, ids):
    """Substitutes `{name}` placeholders anywhere in a path or a JSON body."""
    if isinstance(value, str):
        return value.format(**ids) if "{" in value else value
    if isinstance(value, dict):
        return {k: _fill(v, ids) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, ids) for v in value]
    return value


def cases_for(conn):
    """Every case with its placeholders resolved against `conn`."""
    ids = discover(conn)
    return [
        Case(
            endpoint=case.endpoint,
            method=case.method,
            path=_fill(case.path, ids),
            json=_fill(case.json, ids),
            form=_fill(case.form, ids),
            golden=case.golden,
            variant=case.variant,
            advanced=case.advanced,
            admin=case.admin,
        )
        for case in CASES
    ]


def golden_cases(conn):
    """The subset a golden snapshot is meaningful for: GET only.

    A POST changes state, so capturing it would make the snapshot depend on
    the order the capture ran in -- and the request would have to be re-issued
    against a mutated database on compare. `golden=False` additionally drops
    the two responses that legitimately differ run to run (see the auth cases).
    """
    return [c for c in cases_for(conn) if c.method == "GET" and c.golden]


def issue(client, case, headers=None):
    """Sends one case through a Flask test client."""
    kwargs = {}
    if case.json is not None:
        kwargs["json"] = case.json
    if case.form is not None:
        kwargs["data"] = case.form
    # Sec-Fetch-Site as Symr's own pages send it: v1's two GET options (spotify_request,
    # queue_unowned) are refused for a cookie otherwise (accounts-AB3.md D6).
    return client.open(case.path, method=case.method,
                       headers={"Sec-Fetch-Site": "same-origin", **(headers or {})}, **kwargs)


def app_rules(app):
    """`{(endpoint, method)}` for every route rule the app actually registers."""
    return {
        (rule.endpoint, method)
        for rule in app.url_map.iter_rules()
        if rule.endpoint != "static"
        for method in rule.methods - _IMPLICIT_METHODS
    }


def catalog_rules():
    """`{(endpoint, method)}` this catalog covers."""
    return {(case.endpoint, case.method) for case in CASES}
