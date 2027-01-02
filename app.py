import functools
import json
import logging
import secrets
import threading
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from urllib.parse import quote, urlencode

from flask import Flask, abort, flash, g, get_template_attribute, jsonify, make_response, redirect, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException

import api
import admin
import api_log
import autorefresh
import config
import artists
import backfill
import canonical
import canonical_autogroup
import decisions
import canonical_detect
import db
import entities
import generations
import home_layout
import home_view
import history_import
import jobs
import play_context
import problems
import resources
import roundtrip
import scoring
import scrobble
import search
import setup
import snapshot
import spotify_client
import static_files
import suggestions
import visuals
from auth import accounts as auth_accounts, api_keys, flask_layer, gate, store as auth_store
from config import (
    APP_DEBUG,
    APP_PORT,
    MAX_CONTENT_LENGTH,
    SECRET_KEY,
    SPOTIFY_CANONICAL_HOST,
    SPOTIFY_CANONICAL_ORIGIN,
)
from grouping import render_export_text
from spotify_client import NoSpotifyApp, get_auth_manager, get_spotify_client


# /grouping's two scrolling listings render every row they're given, which
# unfiltered was ~800 four-tier trees and ~600 buckets -- 4.3MB of HTML. Both
# are capped unless you've searched; a search is taken as asking for all of its
# matches, so `%` (a LIKE wildcard in both filters) still gets you everything.
_LISTING_CAP = 50


def _cap_listing(rows, query):
    return rows if query else rows[:_LISTING_CAP]


def _scrobble_payload(conn):
    """What both /api/scrobble endpoints return: index_data plus the plays
    table's rows, server-rendered.

    The rows come back as HTML rather than as JSON for the reason
    /api/canonical/cross/listing does -- it is the same fragment scrobble.html
    includes on page load, so a poll cannot render a row differently from the
    page that spawned it, and the entity links in it stay entity_link.

    Both endpoints get it, not just the poll: the two returning one identical
    shape is what lets scrobble.js re-render the whole status block from
    either, and 50 rows of already-fetched data is not worth a second shape."""
    data = scrobble.index_data(conn)
    data["plays_html"] = render_template("_scrobble_plays_rows.html", **data)
    return data


#: Tracklists home may fetch for an account a day, for *Albums to finish* (home-rest-G1.md §14).
_HOME_FETCHES_A_DAY = 3
_home_fetch_lock = threading.Lock()


def _fetch_home_tracklists(account_id, album_ids, now=None):
    """The one Spotify request home can cause, after the page is sent: the tracklists of
    albums the card would show. At most three a day an account, and an album that was
    ever tried is not tried again (P1-016). It never delays or breaks a load."""
    try:
        with _home_fetch_lock, api_log.as_account(account_id), closing(db.connect(account_id)) as conn:
            day = home_layout.home_day(datetime.now(timezone.utc).timestamp() if now is None else now,
                                       db.time_zone(conn))
            stored_day, _, count = (db.get_meta(conn, "home_tracklist_fetches") or "").partition(":")
            used = int(count) if stored_day == day else 0
            for album_id in album_ids:
                if used >= _HOME_FETCHES_A_DAY:
                    break
                row = conn.execute("SELECT tracklist_pulled_at FROM album WHERE album_id = ?",
                                   (album_id,)).fetchone()
                if row is None or row["tracklist_pulled_at"]:
                    continue
                used += 1
                db.set_meta(conn, "home_tracklist_fetches", f"{day}:{used}")
                conn.commit()
                if entities.fetch_album_tracklist(conn, album_id).outcome == "no_client":
                    break
    except Exception as e:  # a failure here must never matter to the page
        logging.getLogger(__name__).warning("home tracklist fetch failed: %s", type(e).__name__)


def create_app():
    app = Flask(__name__)
    app.secret_key = SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
    db.init_db()

    app.teardown_appcontext(db.close_db)

    # The v1 JSON API (docs/specs/api-Z1.md §2.1) -- the one Blueprint in the
    # app; every other route is registered below.
    app.register_blueprint(api.bp, url_prefix="/api/v1")

    # -- Accounts and the Spotify guard ---------------------------------

    # The sign-in layer (docs/specs/accounts-AB1.md §4.1): registers the auth
    # Blueprint and inserts the gate as the first before_request hook. The gate
    # is one middleware over the whole app, so a route added later is gated
    # without anyone remembering to, and it replaces the cross-site-writes hook
    # (its origin check is the stricter one, §4.4).
    flask_layer.init_app(app, extensions=[api_keys])
    # After both Blueprints: the auth layer has a static folder of its own.
    static_files.init_app(app)

    # Endpoints that exist to make the Spotify connection, plus the ones that
    # need nothing from it. The v1 Blueprint is exempt from require_spotify only
    # (below): its reads still need scores to be fresh.
    _NO_SPOTIFY_NEEDED = {"spotify_login", "callback", "static", "health",
                          # The bell reads only the library's own files (F §5.3).
                          "api_notifications", "api_notifications_seen"}

    def _spotify_not_needed():
        return (
            request.endpoint is None
            or request.endpoint in _NO_SPOTIFY_NEEDED
            or request.endpoint.startswith("settings")
            or request.endpoint.startswith("setup")
            or request.endpoint.startswith("admin_")
            or request.blueprint == "auth"
        )

    def _admin_account_id():
        with flask_layer.auth().conn() as auth_conn:
            return auth_store.admin_account_id(auth_conn)

    def _request_account():
        """Whose library this request is (accounts-AB2.md §3.3): a signed-in
        account's own, and so is an API key's (accounts-AB3.md §5); the dev
        sign-in acts as the admin account; nobody's on a public path. The one place that decides it --
        everything below reads `g.account_id`."""
        who = flask_layer.principal()
        if who is not None and who.kind in ("user", "key"):
            return who.account_id
        if who is not None and who.kind == "dev":
            return _admin_account_id()
        return None

    # First of the hooks Symr itself adds -- load-bearing order
    # (docs/specs/partial-pulls-J.md §4.3): require_spotify below already calls
    # get_spotify_client(), which can itself trigger a token-refresh POST, so
    # the context label has to be set before that happens. Unconditional --
    # /callback's own token exchange is a logged request too.
    @app.before_request
    def set_api_context():
        api_log.api_context.set(request.endpoint)
        # The account is set here too, unconditionally and with the same care: a
        # server thread is reused, and a value left from the last request would
        # hand this one that account's quota and job slot. Reset in teardown.
        g.account_id = _request_account()
        g.account_token = api_log.account_context.set(g.account_id)
        if g.account_id is None and flask_layer.principal() is not None:
            # The dev sign-in, with no admin account to act as.
            return api_error("no_admin_account", 503) if request.path.startswith("/api/") else abort(
                503, description="No admin account exists yet."
            )
        return None

    @app.teardown_request
    def release_account(exc=None):
        token = g.pop("account_token", None)
        if token is not None:
            api_log.account_context.reset(token)

    # Onboarding's redirect (docs/specs/onboarding-AD1.md §4.2): a signed-in account whose
    # setup is not done goes to /setup on every page GET. It needs the account set above,
    # and runs before require_spotify, whose own redirect would send an account with no app
    # to /settings. **It is not leakproof and must not need to be**: every page and
    # endpoint still answers an account in any state of setup without a 5xx, and the
    # routes sweep runs once more mid-setup. Left alone: /setup itself, /account and the
    # sign-in pages (the auth Blueprint), /static, /health, the two OAuth routes page 14
    # uses, and every /api/* (internal endpoints keep their guards and v1 keeps answering
    # keys and sign-ins).
    _SETUP_EXEMPT = {"spotify_login", "callback", "static", "health"}

    @app.before_request
    def setup_redirect():
        if request.method != "GET" or g.account_id is None:
            return None
        who = flask_layer.principal()
        if who is None or who.kind != "user":
            return None
        endpoint = request.endpoint
        if (
            endpoint is None
            or endpoint in _SETUP_EXEMPT
            or endpoint.startswith("setup")
            or request.blueprint in ("auth", "api")
            or request.path.startswith(("/api/", "/static/", "/account", "/setup"))
        ):
            return None
        if setup.is_done(db.get_db()):
            return None
        return redirect(url_for("setup_page"))

    # Runs only for a request the gate let through. Asks one thing: does Symr's
    # Spotify connection exist? Only a signed-in account can make it
    # (/spotify/login and /callback are gated like everything else), so this is
    # not a sign-in check and 401 is never its answer.
    @app.before_request
    def require_spotify():
        if _spotify_not_needed():
            return None
        # docs/specs/api-Z1.md §4.1: the whole v1 Blueprint is exempt, reads
        # and writes alike -- nothing in it needs the token, and a dashboard or
        # an MCP can't connect Spotify again. Keyed on the Blueprint, not the
        # /api/ prefix: the 45 internal /api/* endpoints keep the guard. It has
        # to return before get_spotify_client(), which can fire a token-refresh
        # POST that a v1 request must never cause (§4.3).
        if request.blueprint == "api":
            return None
        if g.account_id is None:
            return None
        if get_spotify_client(g.account_id) is None:
            # An /api/* caller wants JSON like every other /api/* error
            # (P1-014) -- an HTML redirect here is invisible to fetch().
            if request.path.startswith("/api/"):
                return api_error("spotify_not_connected", 503)
            # No app at all sends the page to Settings to make one (D10); an app
            # with no token yet sends it to Spotify to connect.
            if not spotify_client.has_app(db.get_db()):
                # Says why: otherwise every link on the site seems to lead here.
                flash(_SETTINGS_PROBLEMS["no_app"], "problem")
                return redirect(url_for("settings"))
            return redirect(url_for("spotify_login"))
        return None

    # docs/specs/scoring-H.md §9.3's read-time backstop, run on every
    # authenticated request rather than scattered per-route like
    # canonical.ensure_track_groups(conn) -- a single hook is a write path
    # that can never be forgotten, which is the property the backstop exists
    # for. Cheap on the common case (a 0.002ms PRAGMA); see scoring.ensure_fresh.
    @app.before_request
    def refresh_scores():
        if _spotify_not_needed() or g.account_id is None:
            return None
        scoring.ensure_fresh()
        # The same discipline for the grouping the shared lists feed (decisions.py):
        # asks for a background rebuild when this account's built state is behind.
        decisions.ensure_built(db.get_db())
        return None

    # docs/specs/accounts-AB1.md §4.2 (T §1's redirect, moved out of the Spotify
    # route): the sign-in cookie is per host exactly as Flask's session is, and
    # the gate's origin check compares against the canonical origin, so a sign-in
    # started on `localhost` would fail its own POST -- and a Spotify sign-in
    # there is guaranteed a 400 at /callback. Reveals nothing, so it runs before
    # the gate (inserted at the front, after init_app put the gate there).
    def canonical_host():
        if (
            SPOTIFY_CANONICAL_HOST
            and request.method == "GET"
            and request.path in ("/login", "/spotify/login")
            and "canonical" not in request.args
        ):
            # Hostname only -- never scheme or port (T §1.3): behind Caddy the
            # container sees http on 45660 while the browser is on https, and
            # comparing either would loop forever.
            host = request.host.split(":", 1)[0].lower()
            if host != SPOTIFY_CANONICAL_HOST:
                query = urlencode([*request.args.items(multi=True), ("canonical", "1")])
                return redirect(f"{SPOTIFY_CANONICAL_ORIGIN}{request.path}?{query}")
        return None

    app.before_request_funcs.setdefault(None, []).insert(0, canonical_host)

    @app.route("/health")
    def health():
        # Allowlisted by the gate and touching nothing: deploy.sh's health check,
        # which `/login` can no longer be (it answers 200 to anyone).
        return "ok"

    # docs/specs/async-recompute-N.md §7.1: a background recompute failure has
    # no request to 500 -- this is its visible signal. Reads an in-memory dict
    # copy under a lock (scoring.recompute_status()), so it costs nothing per
    # request. base.html renders the banner only when scoring_failed is set;
    # the next successful recompute overwrites the status and the banner
    # clears itself.
    @app.context_processor
    def inject_scoring_status():
        status = scoring.recompute_status()
        return {
            "scoring_failed": status["outcome"] == "error",
            "scoring_error": status["error"],
        }

    # The Advanced pages, in one place because they are rendered twice: the
    # navbar icon's hover menu and the Advanced layout's sidebar
    # (advanced-mode-AF1.md §2.3). Two copies would drift the first time a page
    # was added. Every blurb is an instruction, not a description: this is an
    # index of tools, so the useful thing is what you would go there to do.
    _ADVANCED_PAGES = [
        ("advanced_library", "Library pulls",
         "Pull the whole library, backfill it and manage excluded playlists."),
        ("advanced_grouping", "Grouping", "Work the review queues and read the grouping stats."),
        ("advanced_import", "Data Import",
         "Read the import history in detail and check the scrobbler."),
        ("advanced_roundtrip", "Round-trip",
         "Resolve played-but-unknown URIs. Writes to Spotify."),
        ("advanced_scoring", "Scoring", "Inspect materialized scores and recompute them."),
        ("advanced_stats", "Symr Stats", "Catalog totals and this account's figures."),
    ]

    # The admin portal's pages (admin-portal-AF2.md §4): one list, rendered by the
    # sidebar of admin_base.html.
    _ADMIN_PAGES = [
        ("admin_accounts", "Accounts"),
        ("admin_invites", "Invites"),
        ("admin_autogroup", "Auto-group"),
        ("admin_exceptions", "Catalog exceptions"),
        ("admin_errors", "Errors"),
        ("admin_log", "Log"),
        ("admin_visuals", "Visuals"),
        ("admin_requests", "Requests"),
        ("admin_home_cards", "Home cards"),
    ]

    # The pages in the navbar, and the cards on the home page, from this one
    # list (§5): two copies would drift. (endpoint, label, shown). Home itself is
    # left out of both lists, since it is where the cards are.
    _NAV_PAGES = [
        ("playlists_page", "Playlists"),
        ("plays_page", "Plays"),
        ("grouping_page", "Grouping"),
        ("import_page", "Data Import"),
        ("canvas", "Canvas"),
        ("generations_page", "Generations"),
    ]

    @app.context_processor
    def inject_navigation():
        """`advanced_on` (read by both shells and every cross-link, the
        generations_on pattern), the Advanced pages, and the shared nav list. A
        page with no account has neither the switch nor Generations."""
        if g.get("account_id") is None:
            return {"advanced_on": False, "advanced_pages": _ADVANCED_PAGES, "admin_pages": _ADMIN_PAGES,
                    "nav_pages": [p for p in _NAV_PAGES if p[0] != "generations_page"]}
        conn = db.get_db()
        gens = generations.enabled(conn)
        return {
            "advanced_on": db.advanced_enabled(conn),
            "advanced_pages": _ADVANCED_PAGES,
            "admin_pages": _ADMIN_PAGES,
            "nav_pages": [p for p in _NAV_PAGES if p[0] != "generations_page" or gens],
        }

    def _advanced_or_404(conn):
        """First line of every Advanced page and of every endpoint only they use
        (§2.2, §4), as _generations_or_404 is for the generation pages: the
        switch is the account's, so off means the page does not exist."""
        if not db.advanced_enabled(conn):
            abort(404, description="Advanced options are off.")

    # The standing banners of AE2 §4.2 (a failed automatic refresh, or one waiting
    # on a first pull). Read on every page rather than flashed: a background run has
    # no browser to flash to. A page with no account has neither.
    @app.context_processor
    def inject_refresh_banner():
        if g.get("account_id") is None:
            return {"refresh_banner": None}
        return {"refresh_banner": autorefresh.banner(db.get_db())}

    # The navbar's Generations link exists only while the account has generations
    # (AE1 §3.5). A page with no account (an error before the gate, say) has none.
    @app.context_processor
    def inject_generations_on():
        if g.get("account_id") is None:
            return {"generations_on": False}
        return {"generations_on": generations.enabled(db.get_db())}

    # Who the gate let through, for base.html's account menu (AB1 D6): a
    # `gate.Principal`, or None on a public path.
    @app.context_processor
    def inject_auth_principal():
        return {"auth_principal": flask_layer.principal()}

    # The account menu's head and the button's letter (home-new-look-F.md §5.4).
    @app.context_processor
    def inject_nav_account():
        who = flask_layer.principal()
        if who is None or g.get("account_id") is None:
            return {"nav_account": None}
        status = spotify_client.app_status(db.get_db())
        email = None
        if who.kind == "user":
            with flask_layer.auth().conn() as auth_conn:
                account = auth_store.get_account(auth_conn, who.account_id)
            email = account["email"] if account else None
        name = status["user_name"] or email or "Dev sign-in"
        return {"nav_account": {"name": name, "initial": (email or name)[0].upper(),
                                "connected": status["connected"]}}


    # -- Error handling -------------------------------------------------

    def api_error(slug, code, detail=None):
        """The one shape every /api/* JSON error response takes (P1-014):
        {"error": <slug>, "detail": <string-or-null>}, code. render_error
        below derives its slug mechanically from the HTTP status name for
        generic/uncaught errors; call sites that need to signal a specific
        expected precondition (not authenticated, a job already running)
        call this directly with their own hand-picked slug instead, so the
        response shape can't drift between the two paths."""
        return jsonify({"error": slug, "detail": detail}), code

    def render_error(code, name, detail=None, exc=None):
        if request.path.startswith("/api/"):
            slug = name.lower().replace(" ", "_")
            message = exc if exc is not None else detail
            return api_error(slug, code, detail=message)

        try:
            return (
                render_template(
                    "error.html",
                    code=code,
                    name=name,
                    detail=detail,
                    exc=exc,
                    method=request.method,
                    # full_path always appends "?" even with no query string.
                    path=request.full_path if request.query_string else request.path,
                ),
                code,
            )
        except Exception:
            return (
                f"<h1>Error {code}.</h1>"
                "<p>An error occurred, and the templated error page could not be rendered.</p>",
                code,
            )

    @app.errorhandler(HTTPException)
    def handle_http_exception(e):
        return render_error(e.code, e.name, detail=e.description)

    @app.errorhandler(Exception)
    def handle_exception(e):
        exc = f"{type(e).__name__}: {e}"
        return render_error(500, "Internal Server Error", exc=exc)

    # -- Pages --------------------------------------------------------

    def _suggestion_extra():
        """What only the auth layer knows, for the suggestions that need it: whether the
        account has neither an authenticator app nor a passkey (onboarding-AD1.md §13.2)."""
        with flask_layer.auth().conn() as auth_conn:
            account = auth_store.get_account(auth_conn, g.account_id)
            has = bool(account and account["totp_secret_enc"]) or bool(
                auth_store.list_passkeys(auth_conn, g.account_id))
        return {"no_second_factor": not has}

    @app.route("/")
    def index():
        conn = db.get_db()
        home, palette, wanted = home_view.build_page(conn, g.account_id)
        response = make_response(render_template("home.html", active="home", home=home, palette=palette))
        if wanted:
            account_id = g.account_id
            response.call_on_close(lambda: threading.Thread(
                target=_fetch_home_tracklists, args=(account_id, wanted), daemon=True).start())
        return response

    # -- Home's cards (home-rest-G1.md §13) ------------------------------------

    def _home_body():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            abort(400, description="Expected a JSON object.")
        return body

    def _home_day():
        """The account's home day, with this week's spotlights left out of the grids."""
        _, day, _ = home_view.day_for(db.get_db(), g.account_id)
        return day

    def _refused(e):
        return jsonify(error=e.reason), e.status

    @app.route("/api/home/card/<key>", methods=["POST"], endpoint="api_home_card")
    def api_home_card(key):
        action = _home_body().get("action")
        try:
            home_layout.act(_home_day(), key, action)
        except home_layout.Refused as e:
            db.get_db().rollback()
            return _refused(e)
        # No card moves for these, so the page keeps its cards and only changes this one's menu.
        more = {}
        if action in ("more", "less"):
            more = home_view.speed_offers(db.get_db(), key)
        elif action in ("keep", "rotate"):
            menu = get_template_attribute("home/_menu.html", "menu")
            more = {"menu": str(menu(home_view.card_menu(db.get_db(), key)))}
        return jsonify(ok=True, **more)

    @app.route("/api/home/move", methods=["POST"], endpoint="api_home_move")
    def api_home_move():
        body = _home_body()
        card, before, segment = body.get("card"), body.get("before"), body.get("segment")
        if not all(v is None or isinstance(v, str) for v in (card, before, segment)):
            abort(400, description="card, before and segment are strings.")
        try:
            ask = home_layout.move(_home_day(), card, before, segment)
        except home_layout.Refused as e:
            db.get_db().rollback()
            return _refused(e)
        return jsonify(ok=True, ask=ask and db.get_meta(db.get_db(), "home_ask_keep") != "0")

    @app.route("/api/home/reset", methods=["POST"], endpoint="api_home_reset")
    def api_home_reset():
        home_layout.reset(_home_day())
        return jsonify(ok=True)

    @app.route("/api/home/hidden", endpoint="api_home_hidden")
    def api_home_hidden():
        conn = db.get_db()
        keys = home_layout.Chosen(conn).hidden()
        drawn, css = home_view.draw_all(conn, g.account_id, keys)
        cards = [(d["key"], d["template"], d["card"], d["title"]) for d in drawn]
        return jsonify(html=render_template("home/_hidden.html", cards=cards), css=css)

    @app.route("/api/home/request", methods=["POST"], endpoint="api_home_request")
    def api_home_request():
        """*Request a visual* (§11). The account is the sign-in's, whatever the body says."""
        body = _home_body()
        text, card = body.get("text"), body.get("card")
        if not isinstance(text, str):
            abort(400, description="text is a string.")
        card = card if isinstance(card, str) and card in home_layout.CARDS else None
        with closing(db.connect_catalog()) as cat:
            status, mail = visuals.add_request(cat, g.account_id, text, card,
                                               datetime.now(timezone.utc).timestamp())
        if status == "empty":
            return jsonify(error="empty", detail="Write something first."), 400
        if status == "limit":
            return jsonify(error="limit", detail="That's 3 requests today. Try again tomorrow."), 429
        if mail:
            _mail_request(text.strip()[:visuals.REQUEST_LENGTH], card)
        return jsonify(ok=True)

    def _mail_request(text, card):
        """To the first admin, off the request so the answer never waits on the mail."""
        layer = flask_layer.auth()
        with layer.conn() as auth_conn:
            admin_id = auth_store.admin_account_id(auth_conn)
            owner = admin_id and auth_store.get_account(auth_conn, admin_id)
            sender = auth_store.get_account(auth_conn, g.account_id)
        if not owner:
            return
        title = home_layout.CARDS[card].title if card else "home"
        body = f"{sender['email'] if sender else 'Someone'} asked for a visual, on {title}:\n\n{text}\n"

        def send():
            if not layer.mailer.send(owner["email"], "Symr visual request", body):
                logging.getLogger(__name__).warning("visual request mail failed")

        threading.Thread(target=send, daemon=True).start()

    @app.route("/settings/home", methods=["POST"], endpoint="settings_home")
    def settings_home():
        conn = db.get_db()
        db.set_meta(conn, "home_ask_keep", "1" if _switch_arg("ask_keep") else "0")
        conn.commit()
        return _settings_redirect("home_saved")

    @app.route("/api/notifications", endpoint="api_notifications")
    def api_notifications():
        """The bell's items and its dot (home-new-look-F.md §5.3), fetched after a page
        has painted so none waits for them."""
        conn = db.get_db()
        rows = suggestions.for_bell(conn, _suggestion_extra())
        conn.commit()  # a returned item drops its dismissal, an emptied one its seen set
        return jsonify(dot=suggestions.dot(rows), html=render_template("_bell.html", items=rows))

    @app.route("/api/notifications/seen", methods=["POST"], endpoint="api_notifications_seen")
    def api_notifications_seen():
        conn = db.get_db()
        suggestions.mark_seen(conn, _suggestion_extra())
        conn.commit()
        return jsonify(dot="seen")

    @app.route("/suggestions/dismiss", methods=["POST"], endpoint="suggestions_dismiss")
    def suggestions_dismiss():
        """Hides one kind of suggestion until something new arrives (§6). The kind
        is a closed set; what is stored is recomputed here, never read off the
        request."""
        conn = db.get_db()
        try:
            suggestions.dismiss(conn, request.form.get("kind", ""), _suggestion_extra())
        except ValueError:
            abort(400, description="Unknown suggestion.")
        conn.commit()
        return redirect(gate.safe_next(request.form.get("next"), url_for("index")))

    @app.route("/canvas")
    def canvas():
        return render_template("canvas.html", active="canvas")

    # -- Entity pages (docs/specs/entity-pages-K.md) ---------------------
    #
    # Top-level, not under /dev: the canonical place each entity is
    # displayed, which every other page links into.

    @app.route("/song/<int:group_id>", endpoint="song_page", defaults={"tier": "song"})
    @app.route("/version/<int:group_id>", endpoint="version_page", defaults={"tier": "version"})
    @app.route("/recording/<int:group_id>", endpoint="recording_page", defaults={"tier": "recording"})
    @app.route("/release/<int:group_id>", endpoint="release_page", defaults={"tier": "release"})
    def group_page(group_id, tier):
        conn = db.get_db()
        canonical.ensure_track_groups(conn)
        conn.commit()

        data = entities.group_detail(conn, tier, group_id)
        if data is None:
            abort(404, description="No such group.")
        if not data["track_count"]:
            abort(404, description="Group has no members.")
        return render_template("entity_group.html", **data)

    @app.route("/track/<track_id>", endpoint="track_page")
    def track_page(track_id):
        conn = db.get_db()
        canonical.ensure_track_groups(conn)
        conn.commit()

        data = entities.track_detail(conn, track_id)
        if data is None:
            abort(404, description="Track not found.")
        return render_template("entity_track.html", **data)

    @app.route("/album/<album_id>", endpoint="album_page")
    def album_page(album_id):
        conn = db.get_db()
        canonical.ensure_track_groups(conn)
        conn.commit()

        data = entities.album_detail(conn, album_id)
        if data is None:
            abort(404, description="Album not found.")
        return render_template("entity_album.html", **data)

    @app.route("/artist/<artist_id>", endpoint="artist_page")
    def artist_page(artist_id):
        conn = db.get_db()

        # Stays in the route rather than moving to entities.py: it returns
        # a redirect, so it is routing (P3_refactor.md §4.1).
        # Joined to `artist` (the visible view): the alias table holds merges
        # inherited from other accounts, and redirecting an id this account cannot
        # see would tell it the merge exists and name the other artist (§8).
        alias_row = conn.execute(
            "SELECT aa.canonical_artist_id FROM artist_alias aa "
            "JOIN artist ar ON ar.artist_id = aa.artist_id WHERE aa.artist_id = ?",
            (artist_id,),
        ).fetchone()
        if alias_row is not None:
            return redirect(url_for("artist_page", artist_id=alias_row["canonical_artist_id"]))

        canonical.ensure_track_groups(conn)
        conn.commit()

        data = entities.artist_detail(conn, artist_id)
        if data is None:
            abort(404, description="Artist not found.")
        return render_template("entity_artist.html", **data)

    @app.route("/playlist/<playlist_id>", endpoint="playlist_page")
    def playlist_page(playlist_id):
        conn = db.get_db()
        canonical.ensure_track_groups(conn)
        conn.commit()

        data = entities.playlist_detail(conn, playlist_id)
        if data is None:
            abort(404, description="Playlist not found.")

        gen_view = None
        if data["generation"] is not None and request.args.get("generation") == "1":
            tier = request.args.get("tier", "version")
            tier = tier if tier in ("version", "song") else "version"
            gen_view = generations.generation_view(
                conn,
                data["generation"]["ordinal"],
                tier,
                [r["track_id"] for r in data["rows"]],
            )

        return render_template("entity_playlist.html", gen_view=gen_view, **data)

    @app.route("/search", endpoint="search_page")
    def search_page():
        conn = db.get_db()
        q = request.args.get("q", "").strip()

        # ensure_track_groups only when there is something to search for --
        # and "something" means a query the matcher will actually run, not
        # merely a non-empty string. A sub-MIN_QUERY_LEN query returns
        # nothing either way, so taking a write lock for it is pure cost.
        results = {
            "most_relevant": [],
            "songs": [], "songs_total": 0,
            "albums": [], "albums_total": 0,
            "artists": [], "artists_total": 0,
            "playlists": [], "playlists_total": 0,
        }
        if search.is_searchable(q):
            canonical.ensure_track_groups(conn)
            conn.commit()
            results = search.search_page(conn, q)

        return render_template("search.html", q=q, **results)

    @app.route("/api/search")
    def api_search():
        """The navbar dropdown's DROPDOWN_LIMIT mixed rows (better-search-L.md
        §5). No ensure_track_groups() here -- a GET returning a listing has
        no business taking a write lock, and here it would be one on every
        keystroke."""
        conn = db.get_db()
        q = request.args.get("q", "").strip()
        return jsonify({"html": render_template("_search_combined.html", rows=search.search_dropdown(conn, q))})

    @app.route("/api/search/more")
    def api_search_more():
        """One type section's rows beyond SECTION_LIMIT, up to SECTION_MAX
        (better-search-L.md §5/§6.2). type is whitelisted, never interpolated."""
        conn = db.get_db()
        q = request.args.get("q", "").strip()
        type_ = request.args.get("type", "")
        if type_ not in search.TYPES:
            abort(400, description="type must be one of songs/albums/artists/playlists")
        return jsonify({"html": render_template(f"_search_{type_}_rows.html", rows=search.search_more(conn, q, type_))})

    # -- Advanced pages (docs/specs/advanced-mode-AF1.md §2, §3) ----------------
    #
    # Everything below that begins `_advanced_or_404(conn)` answers 404 while the
    # account has Advanced options off, and so does each endpoint only those pages
    # use. A route that does not call it is never gated by the switch (§4).

    @app.route("/advanced", endpoint="advanced_index")
    def advanced_index():
        conn = db.get_db()
        _advanced_or_404(conn)
        return render_template("advanced.html", active="advanced_index")

    @app.route("/advanced/scoring", endpoint="advanced_scoring")
    def advanced_scoring_page():
        conn = db.get_db()
        _advanced_or_404(conn)
        return render_template("advanced_scoring.html", active="advanced_scoring",
            tier_counts=scoring.tier_counts(conn),
            recompute_status=scoring.recompute_status(),
        )

    @app.route("/api/scoring/recompute", methods=["POST"])
    def api_scoring_recompute():
        # The one deliberately synchronous recompute (docs/specs/
        # async-recompute-N.md §4.3): its response carries the fresh tier
        # counts and outcome scoring.js renders in place, and it's the manual
        # retry after a background failure, so it must call recompute()
        # directly rather than scoring.request_recompute(). A failure
        # propagates to the global exception handler, which renders it as the
        # same {"error", "detail"} JSON shape every other /api/* failure uses;
        # scoring.js reads either that or this success shape off the response.
        conn = db.get_db()
        _advanced_or_404(conn)
        scoring.recompute(conn)
        return jsonify({"tier_counts": scoring.tier_counts(conn), "status": scoring.recompute_status()})

    @app.route("/import", endpoint="import_page")
    def import_index():
        conn = db.get_db()
        # The round-trip's status line (§3.4): how many played tracks are waiting
        # to be looked up, and where to set the playlist that does it when there
        # is none. Nothing else of the round-trip is on this page.
        return render_template(
            "import.html",
            active="import_page",
            coverage=history_import.coverage_counts(conn),
            has_upload=history_import.latest_upload(conn) is not None,
            remaining_uris=roundtrip.remaining_count(conn),
            loader_set=bool(db.get_meta(conn, roundtrip.LOADER_META_KEY)),
        )

    @app.route("/advanced/import", endpoint="advanced_import")
    def advanced_import_index():
        conn = db.get_db()
        _advanced_or_404(conn)
        return render_template("advanced_import.html", active="advanced_import",
            coverage=history_import.coverage_counts(conn),
            imports=history_import.import_rows(conn),
            has_upload=history_import.latest_upload(conn) is not None,
            **scrobble.index_data(conn),
        )

    @app.route("/advanced/round-trip", endpoint="advanced_roundtrip")
    def roundtrip_index():
        conn = db.get_db()
        _advanced_or_404(conn)
        rt_counts = roundtrip.counts(conn)
        return render_template("advanced_roundtrip.html", active="advanced_roundtrip",
            counts=rt_counts,
            runs=roundtrip.run_rows(conn),
            failures=roundtrip.failed_uri_rows(conn),
            auto_on=roundtrip.auto_enabled(conn),
            state_labels=roundtrip.STATE_LABELS,
            loader_name=roundtrip.LOADER_NAME,
            # Server-rendered, no Spotify calls (spec M §4.6) -- the numbers
            # beside the Add buttons are the whole budget control, no
            # preview-then-confirm step.
            # With generations off the two buttons are scoped by score instead
            # (AE1 §6); `backfill_by_songs` tells the template which it holds.
            backfill_by_songs=not generations.enabled(conn),
            backfill_previews=(
                backfill.previews(conn, rt_counts["remaining_uris"])
                if generations.enabled(conn)
                else backfill.previews_songs(conn, rt_counts["remaining_uris"])
            ),
        )

    @app.route("/api/scrobble/poll", methods=["POST"])
    def api_scrobble_poll():
        # poll() handles a missing/invalid token itself (records a
        # scrobble_poll row and returns, docs/specs/scrobbling-R.md §4.5)
        # rather than needing a 401 pre-check like the job-starting routes --
        # it's designed to work everywhere, including the laptop where
        # nothing is authenticated to scrobble against yet.
        conn = db.get_db()
        _advanced_or_404(conn)
        scrobble.poll(conn)
        return jsonify(_scrobble_payload(conn))

    @app.route("/api/scrobble/toggle", methods=["POST"])
    def api_scrobble_toggle():
        body = request.get_json()
        conn = db.get_db()
        _advanced_or_404(conn)
        scrobble.set_enabled(conn, bool(body.get("enabled")))
        # The same payload /api/scrobble/poll returns, so the page's whole
        # status block re-renders from one shape -- pausing changes the
        # next-poll line too, not just which button is showing.
        return jsonify(_scrobble_payload(conn))

    # -- Grouping and Aliases, and Grouping (§3.3) -------------------------------

    @app.route("/grouping", endpoint="grouping_page")
    def grouping_index():
        """Today's Canonical Tracks and Artists pages as one, plus the round-trip's
        manual-alias picker (§3.3): tracks at the top, `#artists` and `#aliases`
        below."""
        conn = db.get_db()
        canonical.ensure_track_groups(conn)
        conn.commit()

        q = request.args.get("q", "").strip()
        show_singletons = request.args.get("singletons") == "1"
        search_q = request.args.get("search", "").strip()
        expand_song_id = request.args.get("expand", type=int)
        others = request.args.get("others") == "1"

        return render_template(
            "grouping.html",
            active="grouping_page",
            q=q,
            show_singletons=show_singletons,
            search_q=search_q,
            expand_song_id=expand_song_id,
            others=others,
            # canonical_autogroup imports canonical_detect, so this stays here
            # rather than moving into index_data (P3_refactor.md §4.1.1).
            auto_grouped=canonical.auto_grouped_ids(conn),
            pairs=artists.candidate_pairs(conn),
            merged=artists.merged_groups(conn),
            shared_pairs=artists.shared_pair_rows(conn) if others else [],
            review_rows=roundtrip.manual_alias_rows(conn),
            **canonical_detect.index_data(
                conn,
                q,
                show_singletons,
                search_q,
                expand_song_id,
                # A search is taken as asking for all of its matches; see
                # _cap_listing, which says the same for the cross listing.
                cap=None if q else _LISTING_CAP,
            ),
        )

    @app.route("/advanced/grouping", endpoint="advanced_grouping")
    def advanced_grouping_index():
        """The queues' entry points, the cross-artist listing and the stats (§3.3).
        The listing itself is fetched after paint from /api/canonical/cross/listing:
        it needs full detection (~350ms), which is why it is not on this load."""
        conn = db.get_db()
        _advanced_or_404(conn)
        canonical.ensure_track_groups(conn)
        conn.commit()
        return render_template("advanced_grouping.html", active="advanced_grouping",
            cross_q=request.args.get("cross", "").strip(),
            last_auto_run=canonical_autogroup.last_run(conn),
            **canonical_detect.stats_data(conn),
        )

    @app.route("/grouping/group/<int:group_id>", endpoint="grouping_group_deep_link")
    def canonical_group_deep_link(group_id):
        conn = db.get_db()
        row = conn.execute(
            "SELECT tier FROM canonical_group WHERE id = ?", (group_id,)
        ).fetchone()
        if row is None:
            abort(404, description="No such canonical group.")

        members = canonical.group_members(conn, group_id)
        if not members:
            abort(404, description="Group has no members.")
        song_id = canonical.groups_for_track(conn, members[0])["song"]

        return redirect(url_for("grouping_page", expand=song_id) + f"#group-{group_id}")

    # One view and one template under two routes (§3.3): the ad-hoc review Group
    # selected opens, which is normal, and the queues, which are Advanced.
    @app.route("/grouping/review", endpoint="grouping_review")
    @app.route("/advanced/grouping/review", endpoint="advanced_grouping_review")
    def canonical_review():
        queues = request.endpoint == "advanced_grouping_review"
        if queues:
            _advanced_or_404(db.get_db())
        tracks_param = request.args.get("tracks")
        if tracks_param is not None and len([t for t in tracks_param.split(",") if t]) < 2:
            abort(400, description="tracks= needs at least 2 track ids")
        # The ad-hoc screen is only ever reached with a pair of tracks to edit.
        if not queues and tracks_param is None:
            abort(400, description="tracks= needs at least 2 track ids")
        return render_template(
            "canonical_review.html",
            active="advanced_grouping" if queues else "grouping_page",
            exit_endpoint="advanced_grouping" if queues else "grouping_page",
            exit_label="Grouping" if queues else "Grouping and Aliases",
        )

    @app.route("/advanced/grouping/cross", endpoint="advanced_grouping_cross")
    def canonical_cross():
        _advanced_or_404(db.get_db())
        return render_template("canonical_cross.html", active="advanced_grouping")

    @app.route("/api/canonical/cross")
    def api_canonical_cross():
        conn = db.get_db()
        _advanced_or_404(conn)
        canonical.ensure_track_groups(conn)
        conn.commit()

        tracks_param = request.args.get("tracks")
        if tracks_param is not None:
            item = canonical_detect.cross_bucket_for(
                conn, [t for t in tracks_param.split(",") if t]
            )
            if item is None:
                abort(400, description="tracks= needs at least 2 known track ids")
            return jsonify({"items": [item], "pending_count": 0})

        return jsonify(
            {
                "items": canonical_detect.cross_buckets(conn),
                # Drives the redirect when the queue empties: assignments made
                # in an earlier sitting would otherwise be unreachable until
                # some future session happened to finish the queue.
                "pending_count": len(canonical_detect.pending_song_ids(conn)),
            }
        )

    @app.route("/api/canonical/cross/listing")
    def api_canonical_cross_listing():
        """The /advanced/grouping cross-artist pane, plus the two unreviewed counts
        that sit in its Stats panel. Split out of the page because all three
        need full detection (~350ms), which is most of what that page used to
        spend before painting anything.

        Returns rendered HTML rather than JSON rows so the entity links in it
        stay the same entity_link macro every other page uses.

        Assumes the page's own ensure_track_groups() has already run -- this is
        only ever fetched by that page, and a GET returning a listing has no
        business taking a write lock."""
        conn = db.get_db()
        _advanced_or_404(conn)
        cross_q = request.args.get("cross", "").strip()

        unreviewed_main, unreviewed_cross, all_groups = canonical_detect.canonical_page_groups(conn)
        matched = canonical_detect.filter_groups(
            [g for g in all_groups if g["cross_artist"]], cross_q
        )
        shown = _cap_listing(matched, cross_q)

        credit_track_ids = set()
        for g in shown:
            credit_track_ids.update(g["track_ids"])

        return jsonify(
            {
                "html": render_template(
                    "_canonical_cross.html",
                    groups=shown,
                    total=len(matched),
                    cross_q=cross_q,
                    artist_credits=canonical.artist_credits_for_tracks(
                        conn, list(credit_track_ids)
                    ),
                ),
                "total": len(matched),
                "unreviewed_main": len(unreviewed_main),
                "unreviewed_cross": len(unreviewed_cross),
            }
        )

    @app.route("/api/canonical/cross/apply", methods=["POST"])
    def api_canonical_cross_apply():
        body = request.get_json()
        track_ids = body.get("track_ids") or []
        assignments = body.get("assignments") or []
        conn = db.get_db()
        _advanced_or_404(conn)
        if len(track_ids) < 2:
            abort(400, description="track_ids needs at least 2 track ids")

        canonical.ensure_track_groups(conn)
        bucket = set(track_ids)

        for i, assignment in enumerate(assignments):
            newcomers = [t for t in (assignment.get("track_ids") or [])]
            # The bucket is the only thing this page is allowed to touch.
            outside = [t for t in newcomers if t not in bucket]
            if outside:
                abort(400, description=f"tracks not in this bucket: {sorted(outside)}")

            song_id = assignment.get("song_id")
            members = canonical.group_members(conn, song_id) if song_id else []
            targets = list(dict.fromkeys(members + newcomers))
            if len(targets) < 2:
                continue

            # One shared song label; every track keeps its existing version,
            # recording and release group. Passing the newcomer's current ids
            # rather than fresh singletons is deliberate: a song-tier decision
            # must not silently detach it from a finer-tier group it is
            # already in (see spec E §4.4).
            labels = {}
            for track_id in targets:
                current = canonical.groups_for_track(conn, track_id)
                if current is None:
                    abort(400, description=f"no track_group row for {track_id}")
                labels[track_id] = {
                    "song": f"cross:{i}",
                    "version": str(current["version"]),
                    "recording": str(current["recording"]),
                    "release": str(current["release"]),
                }
            try:
                decisions.apply(conn, labels, [])
            except ValueError as e:
                abort(400, description=str(e))

            for track_id in newcomers:
                conn.execute(
                    "INSERT OR IGNORE INTO pending_tier_review (track_id) VALUES (?)",
                    (track_id,),
                )

        # Cross-component pairs only, not every pair in the bucket -- that's
        # the exact set _cross_component_reviewed checks, so it's what stops
        # the bucket resurfacing until another newcomer arrives. A
        # within-component pair (same-artist tracks) is the main queue's
        # job: marking it here would suppress it from ever being asked there
        # (spec M §1).
        decisions.apply(conn, {}, canonical_detect.cross_component_pairs(conn, track_ids))
        conn.commit()
        scoring.request_recompute()
        return jsonify({"ok": True})

    @app.route("/api/canonical/queue")
    def api_canonical_queue():
        conn = db.get_db()
        tracks_param = request.args.get("tracks")
        # The ad-hoc review is normal; every queue is Advanced (§3.3, §4).
        if tracks_param is None:
            _advanced_or_404(conn)
        canonical.ensure_track_groups(conn)
        conn.commit()

        if tracks_param is not None:
            track_ids = [t for t in tracks_param.split(",") if t]
            if len(track_ids) < 2:
                abort(400, description="tracks= needs at least 2 track ids")
            placeholders = ",".join("?" for _ in track_ids)
            existing = {
                row["track_id"]
                for row in conn.execute(
                    f"SELECT track_id FROM track WHERE track_id IN ({placeholders})", track_ids
                )
            }
            missing = set(track_ids) - existing
            if missing:
                abort(400, description=f"unknown track ids: {sorted(missing)}")
            queue_name = "ad-hoc"
            items = [canonical_detect.ad_hoc_group(conn, track_ids)]
        elif request.args.get("queue") == "pending":
            queue_name = "pending"
            items = canonical_detect.pending_tier_items(conn)
        else:
            queue_name = "main"
            items = canonical_detect.candidate_groups(conn)
            if request.args.get("others") == "1":
                # D20: what others decided by hand and this account has not, as it
                # currently stands here. Shown in the same editor; saving records an
                # own decision, which is what takes the item out of this list.
                for track_ids in decisions.inherited_items(conn):
                    item = canonical_detect.ad_hoc_group(conn, track_ids)
                    item["shared"] = True
                    items.append(item)

        return jsonify({"queue": queue_name, "items": items})

    @app.route("/api/canonical/queue/check")
    def api_canonical_queue_check():
        """Whether a queue item has been settled for this account since the queue was
        loaded (§9.4: each item is rechecked just before it is shown). A shared item
        is settled by an own decision; every other by any reviewed pair set, which
        includes pairs an inherited decision has since marked."""
        track_ids = [t for t in request.args.get("tracks", "").split(",") if t]
        if len(track_ids) < 2:
            abort(400, description="tracks= needs at least 2 track ids")
        conn = db.get_db()
        if request.args.get("shared") == "1":
            settled = decisions.own_covers(conn, track_ids)
        else:
            settled = canonical_detect.all_reviewed(conn, track_ids)
        return jsonify({"settled": settled})

    @app.route("/api/canonical/apply", methods=["POST"])
    def api_canonical_apply():
        body = request.get_json()
        track_ids = body.get("track_ids") or []
        labels = body.get("labels") or {}
        pin = body.get("pin_representative")

        conn = db.get_db()
        try:
            result = decisions.apply(conn, labels, decisions.all_pairs(track_ids))
        except ValueError as e:
            abort(400, description=str(e))
        if pin:
            canonical.pin_representative(conn, pin)
        # A pending tier-review item is exactly the song group these tracks are
        # in, so committing it is what the pending row was waiting for.
        for track_id in track_ids:
            conn.execute("DELETE FROM pending_tier_review WHERE track_id = ?", (track_id,))
        conn.commit()
        scoring.request_recompute()
        return jsonify(result)

    @app.route("/api/canonical/pin", methods=["POST"])
    def api_canonical_pin():
        body = request.get_json()
        track_id = body.get("track_id")
        if not track_id:
            abort(400, description="track_id required")

        conn = db.get_db()
        try:
            canonical.pin_representative(conn, track_id)
        except ValueError as e:
            abort(400, description=str(e))
        conn.commit()
        scoring.request_recompute()
        return jsonify({"ok": True})

    # -- Playlists, Plays, Library pulls (§3.1, §3.2, §3.7) ----------------------

    _PLAYLISTS_PER_PAGE = 100
    _PLAYS_PER_PAGE = 50

    def _page_arg(name="page"):
        """?page= (or another argument), one-based; anything unreadable or below 1 is page 1."""
        return max(request.args.get(name, 1, type=int) or 1, 1)

    @app.route("/playlists", endpoint="playlists_page")
    def playlists_index():
        conn = db.get_db()
        # Built in-process from v1's own playlist builder (§8), so this table and
        # GET /api/v1/playlists can never disagree about a playlist. Last changed
        # first, then name; one that has never changed goes last. Unfollowed
        # playlists are never listed by the builder (W §9.14b).
        data = resources.list_entities(
            conn, "playlist", {}, [("last_changed", True), ("name", False)],
            resources.make_window(), _page_arg(), _PLAYLISTS_PER_PAGE,
        )
        return render_template(
            "playlists.html",
            active="playlists_page",
            playlists=data["items"],
            page=data["page"],
            pages=max(-(-data["total"] // _PLAYLISTS_PER_PAGE), 1),
            total=data["total"],
            summary=snapshot.summary_counts(conn),
            autorefresh_status=autorefresh.page_status(conn, g.account_id),
        )

    @app.route("/plays", endpoint="plays_page")
    def plays_index():
        conn = db.get_db()
        data = resources.plays_list(
            conn, None, None, resources.make_window(), False, _page_arg(), _PLAYS_PER_PAGE
        )
        # context_link takes play_context.describe's shape; v1's compact context
        # carries the same facts under other names, so it is mapped rather than
        # fetched a second time. A context Symr could not summarize links out.
        for play in data["items"]:
            c = play["context"]
            if c is not None:
                entity = c["entity"]
                c["link"] = {
                    "known": entity is not None,
                    "entity_type": entity["type"] if entity else None,
                    "entity_id": entity["id"] if entity else None,
                    "name": c["name"], "spotify_url": c["spotify_url"], "kind": c["kind"],
                }
        return render_template(
            "plays.html",
            active="plays_page",
            plays=data["items"],
            page=data["page"],
            pages=max(-(-data["total"] // _PLAYS_PER_PAGE), 1),
            total=data["total"],
        )

    @app.route("/advanced/library", endpoint="advanced_library")
    def library_index():
        conn = db.get_db()
        _advanced_or_404(conn)
        data = snapshot.index_data(conn)
        # Followed, not excluded: what the Add control offers (§3.2).
        addable = [p for p in data["playlists"] if not p["unfollowed_at"] and not p["excluded"]]
        return render_template("advanced_library.html", active="advanced_library",
            autorefresh_status=autorefresh.page_status(conn, g.account_id),
            excluded_playlists=[p for p in data["playlists"] if p["excluded"]],
            addable_playlists=addable,
            **data,
        )

    # -- Generations & tenure -------------------------------------------
    # Real pages since AE1 (docs/specs/everyone-settings-AE1.md §3.5), and each of
    # them answers 404 while the account has generations off (§3.6).

    def _generations_or_404(conn):
        if not generations.enabled(conn):
            abort(404, description="Generations are off.")

    def _generations_tier_arg():
        tier = request.args.get("tier", "version")
        return tier if tier in ("version", "song") else "version"

    @app.route("/generations", endpoint="generations_page")
    def generations_index():
        conn = db.get_db()
        _generations_or_404(conn)
        canonical.ensure_track_groups(conn)
        conn.commit()

        tier = _generations_tier_arg()
        return render_template(
            "generations.html",
            active="generations_page",
            tier=tier,
            gens=generations.generations(conn, tier=tier),
            pending_generation=generations.pending_new_generation(conn),
            addable=generations.addable_playlists(conn),
        )

    @app.route("/generations/tenure", endpoint="generations_tenure")
    def generations_tenure():
        conn = db.get_db()
        _generations_or_404(conn)
        canonical.ensure_track_groups(conn)
        conn.commit()

        return render_template(
            "generations_tenure.html",
            active="generations_page",
            # In entities.py rather than generations.py: it needs scoring,
            # which imports generations (P3_refactor.md §4.1 / P3-006).
            **entities.tenure_page(
                conn,
                _generations_tier_arg(),
                request.args.get("sort", "tenure"),
                request.args.get("page", 1, type=int) or 1,
            ),
        )

    def _generation_write(change):
        """One generations write: guard, apply `change(conn)`, commit, then recompute
        scores in the request. The generations are a scoring input and the owner is
        clicking and waiting (async-recompute-N.md §4.1), so it is synchronous."""
        conn = db.get_db()
        _generations_or_404(conn)
        playlist_id = request.form.get("playlist_id")
        if not playlist_id:
            abort(400, description="playlist_id is required")
        try:
            change(conn, playlist_id)
        except ValueError as e:
            abort(400, description=str(e))
        conn.commit()
        scoring.recompute(conn)

    @app.route("/generations/confirm", methods=["POST"], endpoint="generations_confirm")
    def generations_confirm():
        decision = request.form.get("decision")
        if decision not in ("yes", "no"):
            abort(400, description="playlist_id and a yes/no decision are required")
        if decision == "yes":
            _generation_write(generations.confirm_generation)
        else:
            # Declining only mutes the prompt and touches nothing scoring reads.
            conn = db.get_db()
            _generations_or_404(conn)
            playlist_id = request.form.get("playlist_id")
            if not playlist_id:
                abort(400, description="playlist_id and a yes/no decision are required")
            generations.decline_generation(conn, playlist_id)
            conn.commit()
        # Back to the page it was answered from; only a local path is followed.
        return redirect(gate.safe_next(request.form.get("next"), url_for("generations_page")))

    @app.route("/generations/add", methods=["POST"], endpoint="generations_add")
    def generations_add():
        _generation_write(generations.add_generation)
        return redirect(url_for("generations_page"))

    @app.route("/generations/remove", methods=["POST"], endpoint="generations_remove")
    def generations_remove():
        _generation_write(generations.remove_generation)
        return redirect(url_for("generations_page"))

    @app.route("/generations/move", methods=["POST"], endpoint="generations_move")
    def generations_move():
        direction = {"earlier": -1, "later": 1}.get(request.form.get("direction"))
        if direction is None:
            abort(400, description="direction must be earlier or later")
        _generation_write(lambda conn, playlist_id: generations.move_generation(conn, playlist_id, direction))
        return redirect(url_for("generations_page"))

    # -- OAuth ----------------------------------------------------------

    # Where the callback sends the browser afterwards: a closed set, never a path the
    # query string supplies. "setup" is the third member (onboarding-AD1.md §9.1).
    _OAUTH_RETURNS = {"index": "index", "settings": "settings", "setup": "setup_page"}

    @app.route("/spotify/login")
    def spotify_login():
        try:
            auth_manager = get_auth_manager(g.account_id)
        except NoSpotifyApp:
            # Nothing to authorize against yet: the account makes its app first.
            flash(_SETTINGS_PROBLEMS["no_app"], "problem")
            return redirect(url_for("settings"))
        state = secrets.token_urlsafe(32)
        session["oauth_state"] = state
        wanted = request.args.get("return")
        session["oauth_return"] = wanted if wanted in _OAUTH_RETURNS else "index"
        return redirect(auth_manager.get_authorize_url(state=state))

    # What page 14 says when the connection fails (§9.1): a closed table, never Spotify's
    # own words or anything the request carried.
    _CONNECT_PROBLEMS = {
        "denied": "Spotify did not give access: it was refused.",
        "no_state": "The sign-in did not start from this browser. Try again.",
        "bad_state": "The sign-in did not match this browser. Try again.",
        "no_code": "Spotify sent no authorization code.",
        "no_app": "This account has no Spotify app.",
        "rejected": "Spotify did not accept the app's client ID and secret.",
    }

    @app.route("/callback")
    def callback():
        conn = db.get_db()
        # Mid-setup, a failure comes back to page 14 with what happened, recorded for the
        # admin, instead of the error page. Anywhere else it is the 400 it always was.
        in_setup = not setup.is_done(conn)

        def refused(key, text):
            if not in_setup:
                abort(400, description=text)
            problems.record(g.account_id, "connect", "connect_failed", f"the connection failed ({key})")
            flash(_CONNECT_PROBLEMS[key], "problem")
            return redirect(url_for("setup_page"))

        error = request.args.get("error")
        if error:
            return refused("denied", f"Spotify authorization failed: {error}")

        expected = session.pop("oauth_state", None)
        if not expected:
            return refused("no_state", "This session carried no OAuth state.")
        if request.args.get("state") != expected:
            return refused("bad_state", "The OAuth state did not match.")

        code = request.args.get("code")
        if not code:
            return refused("no_code", "Missing authorization code.")

        try:
            auth_manager = get_auth_manager(g.account_id)
        except NoSpotifyApp:
            return refused("no_app", "This account has no Spotify app.")
        try:
            auth_manager.get_access_token(code, as_dict=False)
        except Exception as e:
            if not in_setup:
                raise
            problems.record(g.account_id, "connect", "connect_failed", problems.describe(e))
            flash(_CONNECT_PROBLEMS["rejected"], "problem")
            return redirect(url_for("setup_page"))

        # Who the token is for, once: the Settings page shows it, and it is the
        # name a guard failure can be explained with. One request, logged to this
        # account; a failure here must not undo a connection that worked.
        try:
            me = get_spotify_client(g.account_id).current_user()
            spotify_client.set_user(conn, me.get("id"), me.get("display_name") or me.get("id"))
        except Exception:
            pass
        target = _OAUTH_RETURNS.get(session.pop("oauth_return", "index"), "index")
        if in_setup:
            # Page 14 is satisfied, and the first pull starts here (§9.1).
            setup.connected(conn)
            setup.tick(conn)
            conn.commit()
            target = "setup_page"
        return redirect(url_for(target))

    # -- Onboarding (docs/specs/onboarding-AD1.md) -------------------------
    #
    # setup.py owns the state, the answers and every page's read path; these routes parse
    # the request, check the second factor where a credential is saved, and answer. Only
    # the current page is served, and a post to any other changes nothing. Page 8a's
    # upload and the two polls live here too, because the account has no Spotify token yet
    # and the /api/* endpoints they resemble refuse it.

    @app.route("/setup", endpoint="setup_page")
    def setup_index():
        conn = db.get_db()
        if setup.is_done(conn):
            return redirect(url_for("index"))
        setup.start(conn)
        setup.tick(conn)
        conn.commit()
        step = setup.current_step(conn)
        data = setup.page_data(conn, step)
        # Pages 20 to 22 before the pull has listed the playlists: the wait page stands in.
        template = "setup/wait.html" if data.get("list_wait") else f"setup/{step}.html"
        return render_template(template, fresh=flask_layer.principal().fresh, **data)

    @app.route("/setup/<step>", endpoint="setup_step")
    def setup_step_get(step):
        return redirect(url_for("setup_page"))

    @app.route("/setup/<step>", methods=["POST"], endpoint="setup_post")
    def setup_post(step):
        conn = db.get_db()
        if step not in setup.STEPS:
            abort(404)
        if setup.is_done(conn):
            return redirect(url_for("index"))
        outcome = setup.advance(conn, step, request.form, fresh=flask_layer.principal().fresh)
        if outcome is None:
            conn.rollback()
            return redirect(url_for("setup_page"))
        if outcome.fresh:
            # The form is not kept: a secret is never held across a redirect.
            conn.rollback()
            return redirect(f"{gate.ACCOUNT_PATH}/fresh?next={url_for('setup_page')}")
        conn.commit()
        if outcome.recompute:
            scoring.recompute(conn)
        if outcome.problem:
            flash(outcome.text or setup.PROBLEMS[outcome.problem], "problem")
        if outcome.notify:
            _notify(outcome.notify)
        return redirect(url_for("setup_page"))

    @app.route("/setup/import", methods=["POST"], endpoint="setup_import")
    def setup_import():
        """Page 8a's upload: the same import path /import uses, started in the background."""
        conn = db.get_db()
        if setup.is_done(conn) or setup.current_step(conn) != "upload":
            return redirect(url_for("setup_page"))
        upload = request.files.get("file")
        if upload is None or not upload.filename or not upload.filename.lower().endswith(".zip"):
            flash("Choose the export's .zip file itself.", "problem")
        elif history_import.busy():
            flash("Something else is running. Try again in a minute.", "problem")
        else:
            folder = history_import.save_upload(upload)
            if not history_import.start_upload(folder, upload.filename):
                flash("Something else is running. Try again in a minute.", "problem")
        return redirect(url_for("setup_page"))

    @app.route("/setup/status", endpoint="setup_status")
    def setup_status():
        """What setup.js polls: the import's progress on page 8a, the wait page's state on
        page 19 (`?baseline=` is the share the page opened at, which the bar is relative
        to), and a nudge to start the pull when the rule of §9.3 says so."""
        conn = db.get_db()
        if setup.is_done(conn):
            return jsonify({"done": True})
        setup.tick(conn)
        conn.commit()
        step = setup.current_step(conn)
        data = {"done": False, "step": step, "history": setup.history_state(conn)}
        if step == "wait" or step in setup.LIST_STEPS:
            data["wait"] = setup.wait_state(conn, request.args.get("baseline", type=float))
        return jsonify(data)

    @app.route("/setup/report", methods=["POST"], endpoint="setup_report")
    def setup_report():
        """Report a problem (§14.3): the setup pages from 6 on and the error page, for a
        signed-in account. Tied to the account's last error of the last hour."""
        conn = db.get_db()
        step = "site" if setup.is_done(conn) else setup.current_step(conn)
        if problems.report(g.account_id, step, request.form.get("what", "")) == "sent":
            flash("Report sent.", "info")
        else:
            flash("Too many reports today. Try again tomorrow.", "problem")
        return redirect(gate.safe_next(request.form.get("next"), url_for("setup_page")))

    # -- Settings (accounts-AB2.md §6.2) ----------------------------------

    _SETTINGS_MESSAGES = {
        "app_saved": "Spotify app saved.",
        "home_saved": "Home settings saved.",
        "app_removed": "Spotify app removed.",
        "disconnected": "Disconnected from Spotify.",
        "playlist_saved": "Round-trip playlist saved.",
        "playlist_created": "Round-trip playlist created and saved.",
        "playlist_cleared": "Round-trip playlist cleared.",
        "scrobbler_saved": "Scrobbler setting saved.",
        "shared_saved": "Shared grouping setting saved.",
        "generations_saved": "Generation settings saved.",
        "library_saved": "Library setting saved.",
        "refresh_saved": "Automatic refresh saved.",
        "advanced_saved": "Advanced options saved.",
        "roundtrip_auto_saved": "Automatic round-trip saved.",
        "remind_saved": "Export reminder saved.",
        "time_zone_saved": "Time zone saved.",
    }

    # Keyed like the messages above, so a flash is never free text from a request.
    _SETTINGS_PROBLEMS = {
        "no_app": "Add a Spotify app here first. The rest of Symr needs one.",
        "client_id": "The client ID is letters and digits only.",
        "client_secret": "Enter the client secret.",
        "not_a_playlist": "That is not a playlist link or id.",
        "not_connected": "Connect to Spotify first.",
        "playlist_unreadable": "Spotify did not return that playlist.",
        "playlist_name": f"That playlist is not named {roundtrip.LOADER_NAME}.",
        "playlist_owner": "That playlist is not yours.",
        "loader_create": "Spotify did not create the playlist.",
        "pattern": f"The pattern must be 1 to {generations.MAX_PATTERN_LENGTH} characters.",
    }

    def _settings_redirect(msg=None, problem=None, mail_failed=False, problem_text=None):
        """Flashes, then redirects to plain /settings (AE2 §4.1). The text always
        comes from the closed tables above, never from a request: `problem_text`
        is for the one message built server-side from a number."""
        if msg:
            flash(_SETTINGS_MESSAGES[msg], "info")
        if problem:
            flash(problem_text or _SETTINGS_PROBLEMS[problem], "problem")
        if mail_failed:
            flash("Couldn't send the security email.", "problem")
        return redirect(url_for("settings"))

    def _fresh_or_redirect():
        """None when a second factor was entered in the last fifteen minutes on this
        sign-in (CLAUDE.md: changing a credential needs one), else the redirect
        that asks for one and brings the browser back here. The form is not kept:
        a secret is never held across a redirect."""
        if flask_layer.principal().fresh:
            return None
        return redirect(f"{gate.ACCOUNT_PATH}/fresh?next={url_for('settings')}")

    def _notify(what):
        """The security email for a credential change, last: the change is done
        and never waits on it or fails because of it. True if it went."""
        try:
            with flask_layer.auth().conn() as auth_conn:
                return auth_accounts.notify(
                    auth_conn, flask_layer.auth().mailer, flask_layer.principal().account_id, what
                )
        except Exception:
            return False

    @app.route("/settings", endpoint="settings")
    def settings_page():
        conn = db.get_db()
        return render_template(
            "settings.html",
            app_status=spotify_client.app_status(conn),
            redirect_uri=config.SPOTIFY_REDIRECT_URI,
            playlist_id=db.get_meta(conn, roundtrip.LOADER_META_KEY),
            scrobble_enabled=db.get_meta(conn, "scrobble_enabled") != "0",
            inherit_shared=decisions.inherits(conn),
            contributing=db.contributing(conn, g.account_id),
            generation_suggest=generations.suggesting(conn),
            generation_pattern=generations.current_pattern(conn),
            count_others=db.count_others(conn),
            refresh_choices=autorefresh.CHOICES,
            refresh_interval=autorefresh.get_interval(conn),
            advanced=db.advanced_enabled(conn),
            ask_keep=db.get_meta(conn, "home_ask_keep") != "0",
            roundtrip_auto=roundtrip.auto_enabled(conn),
            remind_choices=suggestions.REMIND_CHOICES,
            remind_months=suggestions.remind_months(conn),
            time_zone=db.time_zone(conn),
            time_zones=db.time_zones(),
            fresh=flask_layer.principal().fresh,
        )

    @app.route("/settings/spotify-app", methods=["POST"], endpoint="settings_spotify_app")
    def settings_spotify_app():
        if (refused := _fresh_or_redirect()) is not None:
            return refused
        client_id = request.form.get("client_id", "").strip()
        client_secret = request.form.get("client_secret", "").strip()
        if (problem := spotify_client.app_problem(client_id, client_secret)) is not None:
            return _settings_redirect(problem=problem)
        spotify_client.set_app(db.get_db(), client_id, client_secret)
        sent = _notify("Your Spotify app was set")
        return _settings_redirect("app_saved", mail_failed=not sent)

    @app.route("/settings/spotify-app/remove", methods=["POST"], endpoint="settings_spotify_app_remove")
    def settings_spotify_app_remove():
        # No fresh check: making things safer is never made harder.
        spotify_client.clear_app(db.get_db())
        sent = _notify("Your Spotify app was removed")
        return _settings_redirect("app_removed", mail_failed=not sent)

    @app.route("/settings/spotify/disconnect", methods=["POST"], endpoint="settings_spotify_disconnect")
    def settings_spotify_disconnect():
        spotify_client.disconnect(db.get_db())
        return _settings_redirect("disconnected")

    @app.route("/settings/playlist", methods=["POST"], endpoint="settings_playlist")
    def settings_playlist():
        conn = db.get_db()
        raw = request.form.get("playlist", "").strip()
        if not raw:
            conn.execute("DELETE FROM meta WHERE key = ?", (roundtrip.LOADER_META_KEY,))
            conn.commit()
            return _settings_redirect("playlist_cleared")
        # The same two checks the round-trip makes before every run, here once as a
        # courtesy so a typo is found now: one request, and nothing is saved unless
        # the playlist is the loader and is yours (roundtrip.check_loader_candidate,
        # which onboarding's page 18 uses too).
        playlist_id, problem = roundtrip.check_loader_candidate(conn, get_spotify_client(g.account_id), raw)
        if problem:
            return _settings_redirect(problem=problem)
        db.set_meta(conn, roundtrip.LOADER_META_KEY, playlist_id)
        conn.commit()
        return _settings_redirect("playlist_saved")

    @app.route("/settings/playlist/create", methods=["POST"], endpoint="settings_playlist_create")
    def settings_playlist_create():
        conn = db.get_db()
        if get_spotify_client(g.account_id) is None:
            return _settings_redirect(problem="not_connected")
        try:
            roundtrip.create_loader(conn)
        except roundtrip.CreateLoaderError as e:
            # The status Spotify answered with, shown only as a number in the HTTP
            # range, never as free text.
            text = _SETTINGS_PROBLEMS["loader_create"]
            if isinstance(e.status, int) and 100 <= e.status <= 599:
                text += f" It answered {e.status}."
            return _settings_redirect(problem="loader_create", problem_text=text)
        conn.commit()
        return _settings_redirect("playlist_created")

    @app.route("/settings/scrobbler", methods=["POST"], endpoint="settings_scrobbler")
    def settings_scrobbler():
        scrobble.set_enabled(db.get_db(), request.form.get("enabled") == "1")
        return _settings_redirect("scrobbler_saved")

    def _form_flag(name):
        """A checkbox sent with a hidden "0" ahead of it, so unchecked still says
        so: True, False, or None when the field was not on the page at all."""
        values = request.form.getlist(name)
        return None if not values else values[-1] == "1"

    @app.route("/settings/generations", methods=["POST"], endpoint="settings_generations")
    def settings_generations():
        conn = db.get_db()
        try:
            changed = generations.set_settings(
                conn,
                on=_form_flag("generations"),
                suggest=_form_flag("suggest"),
                pattern=request.form.get("pattern"),
            )
        except ValueError:
            return _settings_redirect(problem="pattern")
        conn.commit()
        # The switch is a scoring input; the owner clicked and is waiting, so the
        # recompute is synchronous (async-recompute-N.md §4.1).
        if changed:
            scoring.recompute(conn)
        return _settings_redirect("generations_saved")

    @app.route("/settings/library", methods=["POST"], endpoint="settings_library")
    def settings_library():
        conn = db.get_db()
        changed = db.set_count_others(conn, _form_flag("count_others") is True)
        conn.commit()
        if changed:
            scoring.recompute(conn)
        return _settings_redirect("library_saved")

    @app.route("/settings/refresh", methods=["POST"], endpoint="settings_refresh")
    def settings_refresh():
        conn = db.get_db()
        try:
            autorefresh.set_interval(conn, request.form.get("interval", ""))
        except ValueError:
            abort(400, description="Unknown refresh interval.")
        conn.commit()
        return _settings_redirect("refresh_saved")

    def _switch_arg(name):
        """A switch sent with a hidden "0" ahead of its checkbox: True or False. A
        missing field or any other value is a 400 (an unknown value is never read
        as either)."""
        values = request.form.getlist(name)
        if not values or values[-1] not in ("0", "1"):
            abort(400, description=f"{name} must be 0 or 1.")
        return values[-1] == "1"

    @app.route("/settings/advanced", methods=["POST"], endpoint="settings_advanced")
    def settings_advanced():
        conn = db.get_db()
        db.set_advanced(conn, _switch_arg("advanced"))
        conn.commit()
        return _settings_redirect("advanced_saved")

    @app.route("/settings/roundtrip-auto", methods=["POST"], endpoint="settings_roundtrip_auto")
    def settings_roundtrip_auto():
        conn = db.get_db()
        roundtrip.set_auto(conn, _switch_arg("roundtrip_auto"))
        conn.commit()
        return _settings_redirect("roundtrip_auto_saved")

    @app.route("/settings/history-reminder", methods=["POST"], endpoint="settings_history_reminder")
    def settings_history_reminder():
        conn = db.get_db()
        try:
            suggestions.set_remind_months(conn, request.form.get("months", type=int))
        except ValueError:
            abort(400, description="Unknown reminder interval.")
        conn.commit()
        return _settings_redirect("remind_saved")

    @app.route("/settings/time-zone", methods=["POST"], endpoint="settings_time_zone")
    def settings_time_zone():
        conn = db.get_db()
        try:
            db.set_time_zone(conn, request.form.get("zone", ""))
        except ValueError:
            abort(400, description="Unknown time zone.")
        conn.commit()
        return _settings_redirect("time_zone_saved")

    @app.route("/settings/shared", methods=["POST"], endpoint="settings_shared")
    def settings_shared():
        conn = db.get_db()
        decisions.set_inherit(conn, request.form.get("inherit") == "1")
        conn.commit()
        return _settings_redirect("shared_saved")

    # -- Symr Stats (admin-portal-AF2.md §9) -------------------------------

    @app.route("/advanced/stats", endpoint="advanced_stats")
    def advanced_stats_page():
        conn = db.get_db()
        _advanced_or_404(conn)
        return render_template("advanced_stats.html", active="advanced_stats", **admin.stats(conn))

    # -- The admin portal (admin-portal-AF2.md) ----------------------------
    #
    # Every view is wrapped by `_admin_only`, which runs first (§3). Its order is
    # the spec's: a user who is not an admin gets the 404 an unknown page gets, so
    # the portal's existence is not advertised; an admin whose sign-in is not
    # fresh is sent to confirm, and a form post is never replayed after it; the
    # dev sign-in (a dev checkout only) is an admin and always fresh. Anonymous
    # requests and keys never get this far: the auth gate answers them first.

    def _admin_only(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            who = flask_layer.principal()
            if who is None or who.kind not in ("user", "dev") or (who.kind == "user" and not who.is_admin):
                abort(404)
            if who.kind == "user" and not who.fresh:
                # A GET comes back to where it was; a form post is not replayed after
                # the code (a secret-free form, but the action must not happen unseen),
                # so it lands on the portal's front page with nothing done.
                back = request.full_path.rstrip("?") if request.method == "GET" else "/admin"
                return redirect(f"{gate.ACCOUNT_PATH}/fresh?next={quote(back, safe='')}")
            # Never stored by the browser or anything between: the portal shows every
            # account's address and a new invite's one-time link, which /account sent
            # no-store when it showed that link (the auth layer's PAGE_HEADERS).
            response = make_response(view(*args, **kwargs))
            response.headers["Cache-Control"] = gate.NO_STORE
            return response
        return wrapped

    def _actor():
        who = flask_layer.principal()
        # The dev sign-in has no account of its own: it acts as the lowest-id admin
        # (g.account_id, set by set_api_context), and the log says it was dev.
        return admin.Actor(g.account_id if who.kind == "dev" else who.account_id, who.kind == "dev")

    @contextmanager
    def _admin_conns():
        with flask_layer.auth().conn() as auth_conn, closing(db.connect_catalog()) as cat_conn:
            yield auth_conn, cat_conn

    _ADMIN_MESSAGES = {
        "contribute_on": "Contributing is on.",
        "contribute_off": "Contributing is off.",
        "suspended": "Account suspended.",
        "unsuspended": "Account unsuspended.",
        "invite_revoked": "Invite revoked.",
        "autogroup_requested": "Auto-group run requested.",
        "failed_cleared": "Failed URI cleared.",
        "failed_cleared_all": "All failed URIs cleared.",
        "isrc_cleared": "Track cleared.",
        "isrc_cleared_all": "All no-ISRC tracks cleared.",
        "isrc_settled": "Incomplete ISRCs settled.",
        "unchanged": "Nothing changed.",
    }

    def _admin_flash(msg):
        flash(_ADMIN_MESSAGES[msg], "info")

    @app.route("/admin", endpoint="admin_index")
    @_admin_only
    def admin_index():
        return redirect(url_for("admin_accounts"))

    @app.route("/admin/accounts", endpoint="admin_accounts")
    @_admin_only
    def admin_accounts_page():
        with _admin_conns() as (auth_conn, cat_conn):
            rows = admin.accounts_overview(auth_conn, cat_conn)
        return render_template("admin_accounts.html", active="admin_accounts", accounts=rows)

    @app.route("/admin/accounts/<int:account_id>", endpoint="admin_account")
    @_admin_only
    def admin_account_page(account_id):
        with _admin_conns() as (auth_conn, cat_conn):
            row = admin.account_detail(auth_conn, cat_conn, account_id)
        if row is None:
            abort(404)
        return render_template("admin_account.html", active="admin_accounts", account=row)

    @app.route("/admin/accounts/<int:account_id>/contribute", methods=["POST"], endpoint="admin_account_contribute")
    @_admin_only
    def admin_account_contribute(account_id):
        state = request.form.get("state")
        if state not in ("on", "off"):
            abort(400, description="state must be on or off.")
        with _admin_conns() as (auth_conn, cat_conn):
            result = admin.set_contributing(auth_conn, cat_conn, _actor(), account_id, state == "on")
        if result == "unknown":
            abort(404)
        _admin_flash("unchanged" if result == "unchanged" else f"contribute_{state}")
        return redirect(url_for("admin_account", account_id=account_id))

    def _suspend(account_id, on):
        with _admin_conns() as (auth_conn, _cat):
            result = admin.suspend(auth_conn, _actor(), account_id, on)
        if result == "unknown":
            abort(404)
        if result == "admin":
            abort(400, description="An admin account cannot be suspended.")
        _admin_flash("unchanged" if result == "unchanged" else ("suspended" if on else "unsuspended"))
        return redirect(url_for("admin_account", account_id=account_id))

    @app.route("/admin/accounts/<int:account_id>/suspend", methods=["POST"], endpoint="admin_account_suspend")
    @_admin_only
    def admin_account_suspend(account_id):
        return _suspend(account_id, True)

    @app.route("/admin/accounts/<int:account_id>/unsuspend", methods=["POST"], endpoint="admin_account_unsuspend")
    @_admin_only
    def admin_account_unsuspend(account_id):
        return _suspend(account_id, False)

    def _invite_mode():
        return flask_layer.auth().settings.signup_mode == "invite"

    @app.route("/admin/invites", endpoint="admin_invites")
    @_admin_only
    def admin_invites_page():
        invites = []
        if _invite_mode():
            with _admin_conns() as (auth_conn, _cat):
                invites = admin.open_invites(auth_conn)
        return render_template("admin_invites.html", active="admin_invites",
                               invite_mode=_invite_mode(), invites=invites, link=None)

    @app.route("/admin/invites", methods=["POST"], endpoint="admin_invite_make")
    @_admin_only
    def admin_invite_make():
        if not _invite_mode():
            abort(404)
        with _admin_conns() as (auth_conn, _cat):
            raw = admin.make_invite(auth_conn, _actor())
            invites = admin.open_invites(auth_conn)
        # Shown here once and kept nowhere, as /account did. Never a redirect: the
        # code must not ride in a URL or a flash.
        link = f"{flask_layer.auth().origin}/signup?invite={raw}"
        return render_template("admin_invites.html", active="admin_invites", invite_mode=True,
                               invites=invites, link=link)

    @app.route("/admin/invites/<int:invite_id>/revoke", methods=["POST"], endpoint="admin_invite_revoke")
    @_admin_only
    def admin_invite_revoke(invite_id):
        if not _invite_mode():
            abort(404)
        with _admin_conns() as (auth_conn, _cat):
            if not admin.revoke_invite(auth_conn, _actor(), invite_id):
                abort(404)
        _admin_flash("invite_revoked")
        return redirect(url_for("admin_invites"))

    @app.route("/admin/auto-group", endpoint="admin_autogroup")
    @_admin_only
    def admin_autogroup_page():
        with _admin_conns() as (_auth, cat_conn):
            data = admin.autogroup_page(cat_conn, _page_arg())
        return render_template("admin_autogroup.html", active="admin_autogroup", **data)

    @app.route("/admin/auto-group/run", methods=["POST"], endpoint="admin_autogroup_run")
    @_admin_only
    def admin_autogroup_run():
        with _admin_conns() as (auth_conn, _cat):
            admin.request_autogroup_run(auth_conn, _actor())
        _admin_flash("autogroup_requested")
        return redirect(url_for("admin_autogroup"))

    @app.route("/admin/exceptions", endpoint="admin_exceptions")
    @_admin_only
    def admin_exceptions_page():
        with _admin_conns() as (_auth, cat_conn):
            data = admin.exceptions_page(cat_conn, _page_arg("failed_page"), _page_arg("isrc_page"))
        return render_template("admin_exceptions.html", active="admin_exceptions", **data)

    def _one_or_all(field):
        """The value of `field`, or None for `all=1`; 400 unless exactly one of the two."""
        value, every = request.form.get(field), request.form.get("all") == "1"
        if (value is not None) == every:
            abort(400, description=f"Give {field} or all=1, not both and not neither.")
        return value

    @app.route("/admin/exceptions/failed/clear", methods=["POST"], endpoint="admin_failed_clear")
    @_admin_only
    def admin_failed_clear():
        uri = _one_or_all("uri")
        with _admin_conns() as (auth_conn, cat_conn):
            if uri is None:
                admin.clear_all_failed_uris(auth_conn, cat_conn, _actor())
                _admin_flash("failed_cleared_all")
            elif admin.clear_failed_uri(auth_conn, cat_conn, _actor(), uri):
                _admin_flash("failed_cleared")
            else:
                abort(404)
        return redirect(url_for("admin_exceptions"))

    @app.route("/admin/exceptions/isrc/clear", methods=["POST"], endpoint="admin_isrc_clear")
    @_admin_only
    def admin_isrc_clear():
        track_id = _one_or_all("track")
        with _admin_conns() as (auth_conn, cat_conn):
            if track_id is None:
                admin.clear_all_isrc_absent(auth_conn, cat_conn, _actor())
                _admin_flash("isrc_cleared_all")
            elif admin.clear_isrc_absent(auth_conn, cat_conn, _actor(), track_id):
                _admin_flash("isrc_cleared")
            else:
                abort(404)
        return redirect(url_for("admin_exceptions"))

    @app.route("/admin/exceptions/isrc/settle", methods=["POST"], endpoint="admin_isrc_settle")
    @_admin_only
    def admin_isrc_settle():
        with _admin_conns() as (auth_conn, cat_conn):
            admin.settle_incomplete_isrc(auth_conn, cat_conn, _actor())
        _admin_flash("isrc_settled")
        return redirect(url_for("admin_exceptions"))

    @app.route("/admin/log", endpoint="admin_log")
    @_admin_only
    def admin_log_page():
        with _admin_conns() as (auth_conn, _cat):
            data = admin.log_page(auth_conn, _page_arg())
        return render_template("admin_log.html", active="admin_log", **data)

    # -- The visual of the week, its requests and every card (home-rest-G1.md §9.2, §11, §13)

    @app.route("/admin/visuals", endpoint="admin_visuals")
    @_admin_only
    def admin_visuals_page():
        with closing(db.connect_catalog()) as cat:
            rows, on = visuals.queue(cat), visuals.weekly_on(cat)
        return render_template("admin_visuals.html", active="admin_visuals", rows=rows, weekly=on)

    def _admin_log_action(action, detail):
        with flask_layer.auth().conn() as auth_conn:
            admin.log(auth_conn, _actor(), action, None, detail)

    @app.route("/admin/visuals/move", methods=["POST"], endpoint="admin_visuals_move")
    @_admin_only
    def admin_visuals_move():
        key, direction = request.form.get("key", ""), request.form.get("direction", "")
        if direction not in ("up", "down"):
            abort(400, description="direction is up or down.")
        with closing(db.connect_catalog()) as cat:
            moved = visuals.move(cat, key, direction == "up")
        if moved:
            _admin_log_action("visual_move", f"{key} {direction}")
        return redirect(url_for("admin_visuals"))

    @app.route("/admin/visuals/finished", methods=["POST"], endpoint="admin_visuals_finished")
    @_admin_only
    def admin_visuals_finished():
        key, on = request.form.get("key", ""), _switch_arg("finished")
        with closing(db.connect_catalog()) as cat:
            done = visuals.set_finished(cat, key, on)
        if not done:
            abort(409, description="That visual isn't drafted.")
        _admin_log_action("visual_finished", f"{key} {'on' if on else 'off'}")
        return redirect(url_for("admin_visuals"))

    @app.route("/admin/visuals/weekly", methods=["POST"], endpoint="admin_visuals_weekly")
    @_admin_only
    def admin_visuals_weekly():
        on = _switch_arg("weekly")
        zone = db.time_zone(db.get_db())
        with closing(db.connect_catalog()) as cat:
            if visuals.weekly_on(cat) == on:
                return redirect(url_for("admin_visuals"))
            visuals.set_weekly(cat, on, home_layout.home_day(datetime.now(timezone.utc).timestamp(), zone))
        _admin_log_action("visual_weekly", "on" if on else "off")
        return redirect(url_for("admin_visuals"))

    @app.route("/admin/visuals/<key>/preview", endpoint="admin_visuals_preview")
    @_admin_only
    def admin_visuals_preview(key):
        visual = visuals.FILES.get(key)
        if visual is None or not visual.drafted:
            abort(404)
        spot, cards, css, ridges = home_view.preview(db.get_db(), g.account_id, visual)
        return render_template("admin_preview.html", active="admin_visuals", spot=spot, cards=cards,
                               css=css, home={"ridges": ridges})

    @app.route("/admin/requests", endpoint="admin_requests")
    @_admin_only
    def admin_requests_page():
        with closing(db.connect_catalog()) as cat:
            rows = visuals.requests(cat)
        with flask_layer.auth().conn() as auth_conn:
            for row in rows:
                account = auth_store.get_account(auth_conn, row["account_id"])
                row["who"] = account["email"] if account else f"account {row['account_id']}"
        for row in rows:
            row["visual"] = home_layout.CARDS[row["card_key"]].title if row["card_key"] in home_layout.CARDS else None
        return render_template("admin_requests.html", active="admin_requests", rows=rows)

    @app.route("/admin/requests/done", methods=["POST"], endpoint="admin_requests_done")
    @_admin_only
    def admin_requests_done():
        request_id, done = request.form.get("id", type=int), _switch_arg("done")
        with closing(db.connect_catalog()) as cat:
            if request_id is None or not visuals.set_done(cat, request_id, done,
                                                          datetime.now(timezone.utc).timestamp()):
                abort(404)
        _admin_log_action("request_done", f"{request_id} {'done' if done else 'open'}")
        return redirect(url_for("admin_requests"))

    @app.route("/admin/home-cards", endpoint="admin_home_cards")
    @_admin_only
    def admin_home_cards():
        conn = db.get_db()
        sessions = [("Fixed cards", list(home_layout.FIXED)), ("Rotating cards", list(home_layout.ROTATING))]
        groups, styles = [], []
        for name, keys in sessions:
            cards, css = home_view.draw_all(conn, g.account_id, keys)
            groups.append((name, cards))
            styles.append(css)
        spots, spot_css, ridges = home_view.draw_spotlights(conn, g.account_id)
        return render_template("admin_home_cards.html", active="admin_home_cards", groups=groups, spots=spots,
                               titles={key: card.title for key, card in home_layout.CARDS.items()},
                               css="".join(styles) + spot_css, home={"ridges": ridges})

    @app.route("/admin/errors", endpoint="admin_errors")
    @_admin_only
    def admin_errors_page():
        with _admin_conns() as (auth_conn, cat_conn):
            data = admin.errors_page(auth_conn, cat_conn, _page_arg())
        return render_template("admin_errors.html", active="admin_errors", **data)

    # -- Stable links to a group (accounts-AB2.md §8.1, D22) --------------

    @app.route("/song/by-track/<track_id>", endpoint="song_by_track", defaults={"tier": "song"})
    @app.route("/version/by-track/<track_id>", endpoint="version_by_track", defaults={"tier": "version"})
    @app.route("/recording/by-track/<track_id>", endpoint="recording_by_track", defaults={"tier": "recording"})
    @app.route("/release/by-track/<track_id>", endpoint="release_by_track", defaults={"tier": "release"})
    def group_by_track(track_id, tier):
        """Group ids are an account's own row numbers, and a merge retires one, so
        a link that has to last names a group by one of its tracks: a Spotify id,
        the same for everyone and for good. Redirects to the group that holds the
        track in the viewer's own account. A track the viewer cannot see, or that
        is not in the catalog, answers exactly as an unknown group id does."""
        conn = db.get_db()
        canonical.ensure_track_groups(conn)
        conn.commit()
        row = conn.execute(
            f"SELECT tg.{canonical.TIER_COLUMN[tier]} AS group_id FROM track_group tg "
            "JOIN track t ON t.track_id = tg.track_id WHERE tg.track_id = ?",
            (track_id,),
        ).fetchone()
        if row is None:
            abort(404, description="No such group.")
        return redirect(url_for(f"{tier}_page", group_id=row["group_id"]))

    # -- Snapshot ---------------------------------------------------------

    @app.route("/api/snapshot/pull", methods=["POST"])
    def pull_snapshot():
        _advanced_or_404(db.get_db())
        if get_spotify_client(g.account_id) is None:
            return api_error("spotify_not_connected", 503)
        if not snapshot.start_full_pull():
            return api_error("already_running", 409)
        return jsonify({"started": True})

    @app.route("/api/snapshot/refresh", methods=["POST"])
    def refresh_snapshot():
        if get_spotify_client(g.account_id) is None:
            return api_error("spotify_not_connected", 503)
        if not snapshot.start_refresh():
            return api_error("already_running", 409)
        return jsonify({"started": True})

    @app.route("/api/snapshot/backfill", methods=["POST"])
    def backfill_snapshot():
        _advanced_or_404(db.get_db())
        if get_spotify_client(g.account_id) is None:
            return api_error("spotify_not_connected", 503)
        if not snapshot.start_backfill():
            return api_error("already_running", 409)
        return jsonify({"started": True})

    @app.route("/api/snapshot/stop", methods=["POST"])
    def stop_snapshot():
        # Cooperative, like every other job's stop: finishes the current
        # playlist (or track, for a backfill), commits, then ends in the
        # stopped-early state.
        _advanced_or_404(db.get_db())
        return jsonify({"stopping": jobs.request_stop("snapshot")})

    @app.route("/api/snapshot/status")
    def snapshot_status():
        conn = db.get_db()
        status = snapshot.get_status()
        status.update(snapshot.summary_counts(conn))
        # The next-refresh line, so a page watching a refresh finish shows the new time
        # without a reload (autorefresh.page_status says when it is worked out here).
        status["next_refresh_html"] = render_template(
            "_next_refresh.html", autorefresh_status=autorefresh.page_status(conn, g.account_id)
        )
        return jsonify(status)

    @app.route("/api/snapshot/exclude", methods=["POST"])
    def exclude_snapshot_playlists():
        body = request.get_json()
        playlist_ids = body.get("playlist_ids") or []
        conn = db.get_db()
        _advanced_or_404(conn)
        if not playlist_ids:
            abort(400, description="playlist_ids required")
        snapshot.set_excluded(conn, playlist_ids, bool(body.get("excluded")))
        return jsonify({"ok": True})

    # -- Play history -------------------------------------------------

    @app.route("/api/history/import", methods=["POST"])
    def import_history():
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            abort(400, description="A .zip export file is required.")
        if not upload.filename.lower().endswith(".zip"):
            abort(400, description="Upload the export .zip itself, not its contents.")
        # Checked before the file is copied anywhere, so a rejected import
        # doesn't leave a ~66 MB orphan folder behind.
        if history_import.busy():
            return api_error("already_running", 409)
        folder = history_import.save_upload(upload)
        if not history_import.start_upload(folder, upload.filename):
            return api_error("already_running", 409)
        return jsonify({"started": True})

    @app.route("/api/history/reimport", methods=["POST"])
    def reimport_history():
        conn = db.get_db()
        _advanced_or_404(conn)
        latest = history_import.latest_upload(conn)
        if latest is None:
            abort(400, description="Nothing uploaded yet — there's no folder to re-import.")
        if not history_import.start_reimport(latest["folder"], latest["original_name"]):
            return api_error("already_running", 409)
        return jsonify({"started": True})

    @app.route("/api/history/status")
    def history_status():
        conn = db.get_db()
        status = history_import.get_status()
        status.update(history_import.coverage_counts(conn))
        # So the page can grey its buttons out while another job holds the
        # slot, rather than taking the whole upload and only then answering 409.
        status["active_job"] = jobs.active()
        return jsonify(status)

    # -- Foreign-track round-trip -------------------------------------

    @app.route("/api/roundtrip/start", methods=["POST"], defaults={"reconcile_only": False})
    @app.route("/api/roundtrip/reconcile", methods=["POST"], defaults={"reconcile_only": True})
    def start_roundtrip(reconcile_only):
        _advanced_or_404(db.get_db())
        if get_spotify_client(g.account_id) is None:
            return api_error("spotify_not_connected", 503)
        if not db.get_meta(db.get_db(), roundtrip.LOADER_META_KEY):
            # The run would refuse at its guard anyway; this says why on the page.
            return api_error("no_roundtrip_playlist", 409, detail="Set a round-trip playlist in Settings.")
        if not roundtrip.start(reconcile_only=reconcile_only):
            return api_error("already_running", 409, detail=jobs.active())
        return jsonify({"started": True})

    @app.route("/api/roundtrip/stop", methods=["POST"])
    def stop_roundtrip():
        # Cooperative: the run finishes its current batch, commits, skips the
        # clear, and ends in the stopped-early state.
        _advanced_or_404(db.get_db())
        return jsonify({"stopping": jobs.request_stop("roundtrip")})

    @app.route("/api/roundtrip/status")
    def roundtrip_status():
        conn = db.get_db()
        _advanced_or_404(conn)
        status = roundtrip.get_status()
        status.update(roundtrip.counts(conn))
        status["active_job"] = jobs.active()
        return jsonify(status)

    @app.route("/api/roundtrip/alias", methods=["POST"])
    def alias_roundtrip_uris():
        body = request.get_json()
        pairs = [
            (entry.get("requested_uri"), entry.get("track_id"))
            for entry in (body.get("aliases") or [])
        ]
        if not pairs or not all(uri and track_id for uri, track_id in pairs):
            abort(400, description="aliases must be a non-empty list of {requested_uri, track_id}")
        conn = db.get_db()
        try:
            saved = roundtrip.set_manual_aliases(conn, pairs)
        except ValueError as e:
            abort(400, description=str(e))
        return jsonify({"ok": True, "saved": saved})

    # -- Round-trip queue (spec M §4.6) --------------------------------

    _WANTED_SOURCES = ("album", "backfill")

    @app.route("/api/roundtrip/wanted/clear", methods=["POST"])
    def clear_wanted_uris():
        # Closed set, not a raw client-supplied string: the two rows' Clear
        # buttons are the only callers, and each comes back for free (the
        # album page's next view, or re-clicking Add) so this needs no
        # confirm step.
        body = request.get_json()
        source = body.get("source")
        conn = db.get_db()
        _advanced_or_404(conn)
        if source not in _WANTED_SOURCES:
            abort(400, description=f"source must be one of {_WANTED_SOURCES}")
        conn.execute("DELETE FROM wanted_uri WHERE source = ?", (source,))
        conn.commit()
        return jsonify({"ok": True})

    @app.route("/api/roundtrip/listening/mute", methods=["POST"])
    def mute_roundtrip_listening():
        # Muting can't delete rows to undo -- there's nothing to delete, arm
        # 1 is a live query over play -- so it's a meta flag instead
        # (_WORK_LIST_SQL reads it as a correlated subquery).
        body = request.get_json()
        conn = db.get_db()
        _advanced_or_404(conn)
        db.set_meta(conn, "roundtrip_listening_muted", "1" if body.get("muted") else "0")
        conn.commit()
        return jsonify({"ok": True})

    # -- Album backfill (spec M §4.5) ----------------------------------

    _BACKFILL_GENERATION_COUNTS = (2, 7)

    @app.route("/api/backfill/start", methods=["POST"])
    def start_backfill_job():
        _advanced_or_404(db.get_db())
        if get_spotify_client(g.account_id) is None:
            return api_error("spotify_not_connected", 503)
        body = request.get_json()
        # Which button exists depends on the account's generations switch (AE1
        # §6): the other kind is refused rather than run against a scope the page
        # never offered.
        if generations.enabled(db.get_db()):
            n = body.get("generations")
            if n not in _BACKFILL_GENERATION_COUNTS:
                abort(400, description=f"generations must be one of {_BACKFILL_GENERATION_COUNTS}")
            started = backfill.start(n_generations=n)
        else:
            n = body.get("songs")
            if n not in backfill.TOP_SONG_COUNTS:
                abort(400, description=f"songs must be one of {backfill.TOP_SONG_COUNTS}")
            started = backfill.start(n_songs=n)
        if not started:
            return api_error("already_running", 409, detail=jobs.active())
        return jsonify({"started": True})

    @app.route("/api/backfill/stop", methods=["POST"])
    def stop_backfill_job():
        # Cooperative, like every other job's stop: finishes the current
        # album, commits, then ends in the stopped-early state.
        _advanced_or_404(db.get_db())
        return jsonify({"stopping": jobs.request_stop("backfill")})

    @app.route("/api/backfill/status")
    def backfill_status():
        _advanced_or_404(db.get_db())
        status = backfill.get_status()
        status["active_job"] = jobs.active()
        return jsonify(status)

    # -- Artists ------------------------------------------------------

    @app.route("/api/artists/alias", methods=["POST"])
    def alias_artists():
        body = request.get_json()
        artist_id_a = body.get("artist_id_a")
        artist_id_b = body.get("artist_id_b")
        if not artist_id_a or not artist_id_b:
            abort(400, description="artist_id_a and artist_id_b required")
        conn = db.get_db()
        if body.get("same"):
            artists.mark_same(conn, artist_id_a, artist_id_b)
        else:
            # "Not the same" on a pair that is merged here (a shared decision, say)
            # separates them first, or it would only record a review.
            if artists.are_merged(conn, artist_id_a, artist_id_b):
                artists.unmerge(conn, artist_id_a if artists.is_alias(conn, artist_id_a) else artist_id_b)
            artists.mark_not_same(conn, artist_id_a, artist_id_b)
        return jsonify({"ok": True})

    @app.route("/api/artists/unmerge", methods=["POST"])
    def unmerge_artist():
        body = request.get_json()
        artist_id = body.get("artist_id")
        if not artist_id:
            abort(400, description="artist_id required")
        conn = db.get_db()
        artists.unmerge(conn, artist_id)
        return jsonify({"ok": True})

    # -- Board state -------------------------------------------------

    @app.route("/api/board")
    def get_board():
        return jsonify(_board_state(db.get_db()))

    @app.route("/api/card/<int:card_id>", methods=["POST"])
    def update_card(card_id):
        body = request.get_json()
        conn = db.get_db()
        conn.execute(
            "UPDATE card SET placement = ?, x = ?, y = ? WHERE id = ? AND board_id = ?",
            (body["placement"], body.get("x"), body.get("y"), card_id, db.DEFAULT_BOARD_ID),
        )
        conn.commit()
        return jsonify({"ok": True})

    @app.route("/api/card/<int:card_id>", methods=["PATCH"])
    def patch_card(card_id):
        body = request.get_json()
        conn = db.get_db()
        fields, params = [], []
        for key in ("note", "x", "y", "placement"):
            if key in body:
                fields.append(f"{key} = ?")
                params.append(body[key])
        if fields:
            params.extend([card_id, db.DEFAULT_BOARD_ID])
            conn.execute(
                f"UPDATE card SET {', '.join(fields)} WHERE id = ? AND board_id = ?", params
            )
            conn.commit()
        return jsonify({"ok": True})

    # -- Labels -------------------------------------------------------

    @app.route("/api/label", methods=["POST"])
    def create_label():
        body = request.get_json()
        conn = db.get_db()
        cur = conn.execute(
            "INSERT INTO label (board_id, text, x, y) VALUES (?, ?, ?, ?)",
            (db.DEFAULT_BOARD_ID, body.get("text", ""), body["x"], body["y"]),
        )
        conn.commit()
        return jsonify({"id": cur.lastrowid})

    @app.route("/api/label/<int:label_id>", methods=["PATCH"])
    def update_label(label_id):
        body = request.get_json()
        conn = db.get_db()
        fields, params = [], []
        for key in ("text", "x", "y"):
            if key in body:
                fields.append(f"{key} = ?")
                params.append(body[key])
        if fields:
            params.extend([label_id, db.DEFAULT_BOARD_ID])
            conn.execute(
                f"UPDATE label SET {', '.join(fields)} WHERE id = ? AND board_id = ?", params
            )
            conn.commit()
        return jsonify({"ok": True})

    @app.route("/api/label/<int:label_id>", methods=["DELETE"])
    def delete_label(label_id):
        conn = db.get_db()
        conn.execute(
            "DELETE FROM label WHERE id = ? AND board_id = ?", (label_id, db.DEFAULT_BOARD_ID)
        )
        conn.commit()
        return jsonify({"ok": True})

    # -- Export ---------------------------------------------------------

    @app.route("/api/export")
    def export():
        cutoff = float(request.args.get("cutoff", 300))
        conn = db.get_db()
        state = _board_state(conn)
        text = render_export_text(state["cards"], state["labels"], cutoff)
        return jsonify({"text": text})

    return app


def _board_state(conn):
    # Columns named rather than `SELECT *` (P3_refactor.md §4.5), and this is
    # the site the rule matters most for: these rows are `dict(row)`-ed
    # straight into /api/board's JSON, so `*` meant any column added to `card`
    # silently widened the API payload.
    #
    # The order below is not load-bearing and no effort should go into
    # preserving it -- Flask's app.json.sort_keys is True, so jsonify emits
    # keys alphabetically and the insertion order never reaches the response.
    # (Worth stating because P3-001 first claimed the opposite and had to be
    # corrected: `*` did make the *dict's* order depend on migration history,
    # since `note` arrives by ALTER TABLE at db.py:660, but that was never
    # observable through the API.)
    #
    # The cost, accepted: a column added to either table has to be added here
    # too, where `*` would have picked it up. That is the point -- a query that
    # silently widens is what the rule exists to prevent.
    cards = [
        dict(row)
        for row in conn.execute(
            "SELECT id, board_id, entity_type, entity_id, display_name, image_url, "
            "placement, x, y, note FROM card WHERE board_id = ? ORDER BY id",
            (db.DEFAULT_BOARD_ID,),
        )
    ]
    labels = [
        dict(row)
        for row in conn.execute(
            "SELECT id, board_id, text, x, y FROM label WHERE board_id = ? ORDER BY id",
            (db.DEFAULT_BOARD_ID,),
        )
    ]
    return {"cards": cards, "labels": labels}


if __name__ == "__main__":
    app = create_app()
    app.run(port=APP_PORT, debug=APP_DEBUG)
