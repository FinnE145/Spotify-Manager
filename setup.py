"""Onboarding's state and logic (docs/specs/onboarding-AD1.md §15): which page an account
is on, what each answer sets, the rule that starts the first pull, and every page's read
path.

**No Flask**, like `entities.py` and `admin.py`: no `request`, no `abort`, no
`render_template`, so every function is callable against a fixture account. A refusal is
an `Outcome` naming a problem and the route supplies the response.

**It writes a setting only through that setting's own writer** (`generations`, `db`,
`spotify_client`, `roundtrip`, `scrobble`) and owns only the state of the flow itself:
`meta.setup_step`, `setup_done`, the pull's start counter and the draft of page 20. The
quiz's raw answers are `meta.quiz:<question>` as JSON, stored as given and read by nothing
yet (§6.3). Imported only by `app.py` and `setup_reopen.py`.

**The flow is a path computed from the answers** (`path`), never a table of arrows: the
pages an account sees depend on what it said at pages 7, 9 and 10, so next and back both
read the same list and cannot disagree about a skipped page. Only the current page is ever
served, and a post to any other changes nothing (§4.1).
"""

import json
from dataclasses import dataclass
from datetime import datetime, timezone

import config
import db
import generations
import jobs
import problems
import roundtrip
import scrobble
import snapshot
import spotify_client
from spotify_client import get_spotify_client

#: Page 6's figure, until Verify's dev round measures the real flow (§2.1).
ESTIMATE_MINUTES = 15

#: In the order an account meets them. Reordered at AD1's verify (owner's call): the quiz and
#: page 11 come after the connection, so they and pages 15 to 18 fill the first pull's time;
#: the playlist pages (20 to 22) open as soon as the pull has listed the playlists, and the
#: wait comes last, skipped when there is nothing left to wait for.
STEPS = (
    "how_long", "time_zone", "have_export", "upload", "request_new", "request_export", "app_1", "app_2",
    "app_3", "app_credentials", "connect", "likes", "tired", "no_generations", "restore",
    "others", "advanced", "scrobbler", "loader", "generations", "catch_all", "to_listen",
    "wait", "done",
)

#: Pages with no Back (§4.3): the first, the one after the connection, the wait and the end.
NO_BACK = frozenset({"how_long", "likes", "wait", "done"})

#: The pages that ask about the playlists themselves: they need the list, not the contents.
LIST_STEPS = ("generations", "catch_all", "to_listen")

STEP_KEY = "setup_step"
DONE_KEY = "setup_done"
#: How many times setup has started the first pull, less the ones a rate limit cut short
#: (§9.3). Two is the first start and its one automatic retry.
STARTS_KEY = "setup_pull_starts"
STARTED_AT_KEY = "setup_pull_started_at"
RECORDED_KEY = "setup_pull_recorded_at"
FAILURE_KEY = "setup_pull_error"
IMPORT_RECORDED_KEY = "setup_import_recorded_at"
DRAFT_KEY = "setup_generation_draft"
#: Page 20's answer, kept until the pull completes: a generation's place comes from its
#: playlist's earliest added date, which only the contents give.
CHOICE_KEY = "setup_generation_choice"
#: Page 11's "I restored some": one refresh once the first pull is done, so the restored
#: playlists are read (the first pull listed the library before they came back).
REPULL_KEY = "setup_repull"
MAX_STARTS = 2

CATCH_ALL_KEY = "catch_all_playlist_id"
TO_LISTEN_KEY = "to_listen_playlist_id"

#: Page 9 and page 10's options, in the order shown (§6.1).
LIKES = (
    ("liked_songs", "Add them to Liked Songs"),
    ("one_playlist", "Add them to one particular playlist"),
    ("by_mood", "Add them to playlists by mood, genre and the like"),
    ("just_play", "Just queue or play them"),
)
TIRED = (
    ("stay", "They stay where they are"),
    ("new_playlist", "I make a new playlist of the ones I still like"),
    ("take_out", "I take them out of the playlist"),
    ("delete", "I delete the playlist"),
)

#: Page 20's presets: (pattern, how it reads). Each is a pattern `generations.matches` takes.
PRESETS = (
    ("v#.#.#", "v1.0.0, v1.0.1, v1.1.0, ..."),
    ("v#", "v1, v2, v3, ..."),
    ("* #", "Favourites 1, Favourites 2, ... or January 2026, February 2026, ..."),
)

#: What a refusal says. Closed, so a flash is never free text from a request.
PROBLEMS = {
    "pick_one": "Choose an answer.",
    "pick_some": "Choose at least one.",
    "no_back": "There is no page before this one.",
    "bad_zone": "Choose a time zone from the list.",
    "client_id": "The client ID is letters and digits only.",
    "client_secret": "Enter the client secret.",
    "no_app": "Save the app's client ID and secret first.",
    "not_connected": "Connect to Spotify first.",
    "not_a_playlist": "That is not a playlist link or id.",
    "playlist_unreadable": "Spotify did not return that playlist.",
    "playlist_name": f"That playlist is not named {roundtrip.LOADER_NAME}.",
    "playlist_owner": "That playlist is not yours.",
    "loader_create": "Spotify did not create the playlist.",
    "need_loader": "Set the round-trip playlist first.",
    "pull_not_done": "The first pull has not finished yet.",
    "not_listed": "Your playlists are still being read.",
    "pattern": f"The pattern must be 1 to {generations.MAX_PATTERN_LENGTH} characters.",
    "unknown_playlist": "That playlist is not in your library.",
}


@dataclass
class Outcome:
    """What a page's post did. `problem` is a key of `PROBLEMS` (or None); `text` replaces
    its words where one is built server-side from a number; `fresh` asks the route for a
    second-factor check; `notify` names a security email to send; `recompute` asks the
    route to recompute scores after it commits."""
    problem: str | None = None
    text: str | None = None
    fresh: bool = False
    notify: str | None = None
    recompute: bool = False


# -- state ---------------------------------------------------------------------------


def _now():
    return datetime.now(timezone.utc)


def _parse(text):
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def has_pull(conn):
    """Whether a library pull, of either kind, has ever run to completion."""
    return bool(db.get_meta(conn, "last_full_pull_at") or db.get_meta(conn, "last_refresh_at"))


def is_done(conn):
    """§4.1's rule. Done once `setup_done` is set, **or when the account has no `setup_step`
    and a completed pull**: that is what keeps every account that predates onboarding out of
    the flow with no migration. An account that has a step is never done by its pull alone,
    or the pull finishing at page 19 would let it into the site before pages 20 to 23."""
    if db.get_meta(conn, DONE_KEY) == "1":
        return True
    return db.get_meta(conn, STEP_KEY) is None and has_pull(conn)


def start(conn):
    """Writes the first page for an account that has none, so §4.1's rule can never take a
    new account for an old one. Caller commits."""
    if db.get_meta(conn, STEP_KEY) is None and not is_done(conn):
        db.set_meta(conn, STEP_KEY, STEPS[0])


def current_step(conn):
    step = db.get_meta(conn, STEP_KEY)
    return step if step in STEPS else STEPS[0]


def set_step(conn, step):
    if step not in STEPS:
        raise ValueError(step)
    db.set_meta(conn, STEP_KEY, step)


def reopen(conn):
    """The `setup_reopen` command's whole effect: not done, and back at page 7. Deletes
    nothing. Caller commits."""
    conn.execute("DELETE FROM meta WHERE key = ?", (DONE_KEY,))
    set_step(conn, "have_export")


# -- the raw answers (§6.3) -------------------------------------------------------------


def answer(conn, question):
    raw = db.get_meta(conn, "quiz:" + question)
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def record_answer(conn, question, value):
    db.set_meta(conn, "quiz:" + question, json.dumps(value))


def _forget_answer(conn, question):
    conn.execute("DELETE FROM meta WHERE key = ?", ("quiz:" + question,))


# -- the path -----------------------------------------------------------------------------


def generations_wanted(tired):
    """§6.2: generations are on when page 10 says a new playlist or a deleted one."""
    return bool({"new_playlist", "delete"} & set(tired or []))


def only_just_play(likes):
    return list(likes or []) == ["just_play"]


def path(conn):
    """The pages this account goes through, in order, from its answers so far."""
    have = answer(conn, "have_export")
    pages = ["how_long", "time_zone", "have_export"]
    pages += ["upload", "request_new"] if have == "yes" else ["request_export"]
    pages += ["app_1", "app_2", "app_3", "app_credentials", "connect", "likes"]
    likes = answer(conn, "likes")
    if likes is not None:
        if only_just_play(likes):
            pages.append("no_generations")
        else:
            pages.append("tired")
            tired = answer(conn, "tired")
            if tired is not None:
                if "delete" in tired:
                    pages.append("restore")
                elif not generations_wanted(tired):
                    pages.append("no_generations")
    pages += ["others", "advanced", "scrobbler", "loader"]
    if generations.enabled(conn):
        pages.append("generations")
    pages += ["catch_all", "to_listen", "wait", "done"]
    return pages


def next_step(conn, step):
    if step == "request_export":
        # Reached by "Remind me how" after an upload: it comes back (§5.4).
        return "request_new" if answer(conn, "have_export") == "yes" else "app_1"
    pages = path(conn)
    if step in pages:
        return pages[min(pages.index(step) + 1, len(pages) - 1)]
    # A page the answers have since taken off the path: the first page after it that stays.
    return next((p for p in pages if STEPS.index(p) > STEPS.index(step)), pages[-1])


def back_step(conn, step):
    if step in NO_BACK:
        return None
    if step == "request_export":
        return "request_new" if answer(conn, "have_export") == "yes" else "have_export"
    pages = path(conn)
    if step in pages:
        return pages[pages.index(step) - 1]
    return next((p for p in reversed(pages) if STEPS.index(p) < STEPS.index(step)), pages[0])


# -- the first pull (§9) ------------------------------------------------------------------


def past_connect(conn):
    return STEPS.index(current_step(conn)) > STEPS.index("connect")


def backoff_until(conn):
    """The end of a stored rate-limit wait if it is still ahead, else None."""
    until = _parse(db.get_meta(conn, snapshot.AUTO_BACKOFF_KEY))
    return until if until and until > _now() else None


def _note_outcomes(conn):
    """Records the last run's failure once, on the Errors page (§9.2), and keeps the reason
    for a page that loads after a restart. Deduplicated on the run's finish time.

    **Commits what the caller has pending first.** A connection that has written holds the
    catalog's write lock too (the catalog is attached and the connection is IMMEDIATE), and
    `problems.record` writes the catalog through its own connection, so it would wait out
    the busy timeout and then lose the row. Every caller commits right after anyway."""
    conn.commit()
    status = snapshot.get_status()
    if status.get("phase") == "error" and status.get("finished_at") != db.get_meta(conn, RECORDED_KEY):
        reason = status.get("error_reason") or "the pull failed"
        kind = "rate_limited" if status.get("retry_at") else "pull_failed"
        problems.record(conn.account_id, current_step(conn), kind, reason)
        db.set_meta(conn, RECORDED_KEY, status.get("finished_at") or "")
        db.set_meta(conn, FAILURE_KEY, reason)
    hstatus = _import_status()
    if hstatus.get("phase") == "error" and hstatus.get("finished_at") != db.get_meta(conn, IMPORT_RECORDED_KEY):
        problems.record(conn.account_id, current_step(conn), "import_failed", "the import stopped with an error")
        db.set_meta(conn, IMPORT_RECORDED_KEY, hstatus.get("finished_at") or "")


def _import_status():
    import history_import
    return history_import.get_status()


def tick(conn):
    """§9.3's one rule, run on every setup page load and every wait-page poll: the account
    is past the connection, has no completed pull, has no job running, no stored back-off
    ahead and has not used up its automatic retry, so the pull starts. That is all of
    "start after the import", "retry once" and "start again after a rate limit": nothing is
    chained onto a job's end. Returns whether a pull was started. Caller commits."""
    _note_outcomes(conn)
    if not past_connect(conn) or jobs.active() is not None:
        return False
    if backoff_until(conn) is not None:
        return False
    if not spotify_client.app_status(conn)["connected"]:
        return False
    if has_pull(conn):
        # Page 11's repull, once the first pull is done: a refresh, which reads only the
        # playlists that changed or are new. It is asked for once, so a refresh that fails
        # is not retried here (the account's automatic refresh catches it later).
        if db.get_meta(conn, REPULL_KEY) != "1" or not snapshot.start_refresh():
            return False
        conn.execute("DELETE FROM meta WHERE key = ?", (REPULL_KEY,))
        return True
    starts = int(db.get_meta(conn, STARTS_KEY) or 0)
    # The last start ended in a rate limit (a back-off set after it began): that is not a
    # failure and does not spend the retry.
    last = _parse(db.get_meta(conn, STARTED_AT_KEY))
    stored = _parse(db.get_meta(conn, snapshot.AUTO_BACKOFF_KEY))
    if starts and last and stored and stored > last:
        starts -= 1
    if starts >= MAX_STARTS:
        return False
    if not snapshot.start_full_pull():
        return False
    db.set_meta(conn, STARTS_KEY, str(starts + 1))
    db.set_meta(conn, STARTED_AT_KEY, jobs.now_iso())
    return True


def retry_pull(conn):
    """The Retry button: a fresh pair of starts. Caller commits."""
    db.set_meta(conn, STARTS_KEY, "0")
    conn.execute("DELETE FROM meta WHERE key IN (?, ?)", (snapshot.AUTO_BACKOFF_KEY, FAILURE_KEY))


def relative_progress(fraction, baseline):
    """The wait page's bar (§9.2): the share of what was left when the page opened, so a
    pull already 80% done fills from 0 to 100 at a steady pace instead of jumping to 80."""
    fraction = min(max(float(fraction), 0.0), 1.0)
    baseline = min(max(float(baseline), 0.0), 1.0)
    if baseline >= 1.0:
        return 1.0 if fraction >= 1.0 else 0.0
    return min(max((fraction - baseline) / (1.0 - baseline), 0.0), 1.0)


def _import_fraction(conn):
    last = conn.execute(
        "SELECT error FROM play_import WHERE kind = 'upload' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    status = _import_status()
    if jobs.active() == "history_import":
        total = status.get("files_total") or 0
        return (status.get("files_done") or 0) / total if total else 0.0
    return 1.0 if last is not None and last["error"] is None else 0.0


def _pull_fraction(conn):
    # A running pull is measured even after a first one completed: page 11's repull.
    if has_pull(conn) and jobs.active() != "snapshot":
        return 1.0
    status = snapshot.get_status()
    phase = status.get("phase")
    if phase == "tracks" and status.get("run_total"):
        return 0.05 + 0.9 * status["run_done"] / status["run_total"]
    return {"playlists": 0.02, "liked_songs": 0.97}.get(phase, 0.0)


def overall_fraction(conn):
    """How far along everything the wait page waits for is: the pull, and the import from
    page 8a when there is one."""
    pull = _pull_fraction(conn)
    if answer(conn, "have_export") == "yes" and _imported_or_importing(conn):
        return round((_import_fraction(conn) + pull) / 2, 4)
    return round(pull, 4)


def _imported_or_importing(conn):
    return jobs.active() == "history_import" or conn.execute(
        "SELECT 1 FROM play_import WHERE kind = 'upload' LIMIT 1"
    ).fetchone() is not None


def wait_state(conn, baseline=None):
    """What page 19 shows. `state` is one of `ready` (a pull has completed and nothing is
    running), `running`, `rate_limited` (with `until`), `failed` (the automatic retry is
    spent) or `starting`. `shown` is the bar, relative to `baseline` (None: this is the
    page's first render, which is 0 by definition)."""
    fraction = overall_fraction(conn)
    if baseline is None:
        baseline = fraction
    until = backoff_until(conn)
    starts = int(db.get_meta(conn, STARTS_KEY) or 0)
    repull = db.get_meta(conn, REPULL_KEY) == "1"
    if jobs.active() is not None:
        state = "running"
    elif has_pull(conn) and not repull:
        state = "ready"
    elif until is not None:
        state = "rate_limited"
    elif has_pull(conn):
        state = "starting"  # the repull, which the next tick starts
    elif starts >= MAX_STARTS:
        state = "failed"
    else:
        state = "starting"
    job = jobs.active()
    return {
        "state": state,
        "job": job,
        "fraction": fraction,
        "baseline": baseline,
        "shown": relative_progress(fraction, baseline),
        "until": until.strftime("%Y-%m-%dT%H:%M:%SZ") if until else None,
        "reason": db.get_meta(conn, FAILURE_KEY),
        "listed": listed(conn),
    }


def listed(conn):
    """Whether the playlist list is in, which is all pages 20 to 22 need: a completed pull,
    or one past its listing. The pull commits every playlist's row before it reads any
    contents, and a listing it refuses writes nothing."""
    if has_pull(conn):
        return True
    return conn.execute(
        "SELECT 1 FROM snapshot WHERE playlist_id != ? LIMIT 1", (snapshot.LIKED_PLAYLIST_ID,)
    ).fetchone() is not None


# -- pages' read paths ----------------------------------------------------------------------


def _playlists(conn):
    return [dict(r) for r in conn.execute(
        "SELECT playlist_id, name FROM snapshot WHERE playlist_id != ? ORDER BY name COLLATE NOCASE",
        (snapshot.LIKED_PLAYLIST_ID,),
    )]


def generation_rows(conn, pattern, ticked=None):
    """Page 20's list: every playlist of the account, each with whether `generations.matches`
    says the pattern fits it, whether it is ticked and whether to warn. A pattern ticks
    exactly the playlists it matches; `ticked` (a set of ids) is the person's own edit of
    that. Unticking one the pattern matched warns, since new playlists named like it will
    still be offered (§11.1)."""
    rows = []
    for row in _playlists(conn):
        matched = generations.matches(pattern, row["name"])
        on = matched if ticked is None else row["playlist_id"] in ticked
        rows.append(dict(row, matched=matched, ticked=on, warn=matched and not on))
    return rows


def generation_draft(conn):
    raw = db.get_meta(conn, DRAFT_KEY)
    try:
        draft = json.loads(raw) if raw else None
    except ValueError:
        draft = None
    return draft if isinstance(draft, dict) else None


def history_state(conn):
    last = conn.execute(
        "SELECT error, rows_inserted FROM play_import WHERE kind = 'upload' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    status = _import_status()
    return {
        "running": jobs.active() == "history_import",
        "imported": last is not None and last["error"] is None and last["rows_inserted"] is not None,
        "failed": status.get("phase") == "error" or (last is not None and last["error"] is not None),
        "phase": status.get("phase"),
        "files_done": status.get("files_done") or 0,
        "files_total": status.get("files_total") or 0,
        "rows_read": status.get("rows_read") or 0,
    }


def page_data(conn, step):
    """The template's kwargs for `step`."""
    data = {"step": step, "can_back": step not in NO_BACK, "estimate_minutes": ESTIMATE_MINUTES}
    if step in LIST_STEPS and not listed(conn):
        # The pull has not listed the playlists yet: the wait page stands in, and reloads
        # into this page once they are in.
        data.update(list_wait=True, wait=wait_state(conn))
        return data
    if step == "time_zone":
        # A zone already confirmed stays chosen; otherwise the page takes the browser's.
        data.update(zone=db.time_zone(conn), zones=db.time_zones(),
                    saved=db.get_meta(conn, db.TIME_ZONE_KEY) is not None)
    elif step == "have_export":
        data["have_export"] = answer(conn, "have_export")
    elif step == "upload":
        data["history"] = history_state(conn)
    elif step in ("likes", "tired"):
        options = LIKES if step == "likes" else TIRED
        data["options"] = options
        data["checked"] = set(answer(conn, step) or [])
    elif step in ("app_2", "app_3", "app_credentials"):
        data["redirect_uri"] = config.SPOTIFY_REDIRECT_URI
        if step == "app_credentials":
            data["app"] = spotify_client.app_status(conn)
    elif step == "connect":
        data["app"] = spotify_client.app_status(conn)
    elif step in ("others", "advanced", "scrobbler"):
        data["current"] = {
            "others": db.count_others(conn),
            "advanced": db.advanced_enabled(conn),
            "scrobbler": db.get_meta(conn, "scrobble_enabled") != "0",
        }[step]
    elif step == "loader":
        data["loader_id"] = db.get_meta(conn, roundtrip.LOADER_META_KEY)
        data["loader_name"] = roundtrip.LOADER_NAME
    elif step == "wait":
        data["wait"] = wait_state(conn)
    elif step == "generations":
        # A draft while the page is being edited; else the answer it was continued with.
        draft = generation_draft(conn) or _generation_choice(conn) or {}
        pattern = draft.get("pattern") or generations.current_pattern(conn)
        ticked = set(draft["ticked"]) if "ticked" in draft else None
        if ticked is None:
            # An account reopened with `setup_reopen` already has generations: those are
            # its answer until it edits it. Ticking only what the pattern fits would have
            # Continue remove every generation named otherwise (found at AD1's verify).
            ticked = {r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation")} or None
        data.update(presets=PRESETS, pattern=pattern,
                    custom=pattern not in {p for p, _ in PRESETS},
                    rows=generation_rows(conn, pattern, ticked))
    elif step in ("catch_all", "to_listen"):
        key = CATCH_ALL_KEY if step == "catch_all" else TO_LISTEN_KEY
        data["playlists"] = _pickable(conn)
        data["chosen"] = db.get_meta(conn, key)
    return data


def _pickable(conn):
    """Pages 21 and 22's list: Liked Songs first, always (the pull lists it only near its
    end), then the account's playlists by name."""
    rows = [dict(r) for r in conn.execute(
        "SELECT playlist_id, name FROM snapshot WHERE playlist_id != ? ORDER BY name COLLATE NOCASE",
        (snapshot.LIKED_PLAYLIST_ID,),
    )]
    return [{"playlist_id": snapshot.LIKED_PLAYLIST_ID, "name": "Liked Songs"}] + rows


def _generation_choice(conn):
    raw = db.get_meta(conn, CHOICE_KEY)
    try:
        choice = json.loads(raw) if raw else None
    except ValueError:
        choice = None
    return choice if isinstance(choice, dict) and isinstance(choice.get("ticked"), list) else None


def apply_generations(conn):
    """Makes page 20's ticked playlists the account's generations, now that the pull has
    read their contents (`add_generation` places each by its earliest added date). Returns
    whether anything was applied. Caller commits."""
    choice = _generation_choice(conn)
    conn.execute("DELETE FROM meta WHERE key = ?", (CHOICE_KEY,))
    if choice is None or not generations.enabled(conn):
        return False
    ticked = [p for p in choice["ticked"] if isinstance(p, str)]
    have = {r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation")}
    for playlist_id in have - set(ticked):
        generations.remove_generation(conn, playlist_id)
    for playlist_id in ticked:
        try:
            generations.add_generation(conn, playlist_id)
        except ValueError:
            pass  # gone from the library since page 20
    return True


# -- the pages' writes --------------------------------------------------------------------------


def _go(conn, step):
    following = next_step(conn, step)
    if following == "wait" and wait_state(conn)["state"] == "ready":
        return _leave_wait(conn)  # nothing left to wait for
    set_step(conn, following)
    return Outcome()


def _leave_wait(conn):
    applied = apply_generations(conn)
    set_step(conn, next_step(conn, "wait"))
    return Outcome(recompute=applied)


def _choice(form):
    value = form.get("choice")
    return value if value in ("yes", "no") else None


def _ticked(form, options):
    allowed = {key for key, _ in options}
    chosen = [v for v in form.getlist("choice") if v in allowed]
    # Kept in the page's order, each once: what is stored is the answer, not the request.
    return [key for key, _ in options if key in chosen]


def _have_export(conn, form, fresh):
    value = _choice(form)
    if value is None:
        return Outcome(problem="pick_one")
    record_answer(conn, "have_export", value)
    return _go(conn, "have_export")


def _request_new(conn, form, fresh):
    if form.get("action") == "how":
        set_step(conn, "request_export")
        return Outcome()
    return _go(conn, "request_new")


def _likes(conn, form, fresh):
    chosen = _ticked(form, LIKES)
    if not chosen:
        return Outcome(problem="pick_some")
    record_answer(conn, "likes", chosen)
    if only_just_play(chosen):
        # Page 10 is skipped, and with nothing to replace there are no generations (§6.2).
        _forget_answer(conn, "tired")
        changed = generations.set_settings(conn, on=False, suggest=True)
        set_step(conn, next_step(conn, "likes"))
        return Outcome(recompute=changed and has_pull(conn))
    return _go(conn, "likes")


def _tired(conn, form, fresh):
    chosen = _ticked(form, TIRED)
    if not chosen:
        return Outcome(problem="pick_some")
    record_answer(conn, "tired", chosen)
    changed = generations.set_settings(conn, on=generations_wanted(chosen), suggest=True)
    set_step(conn, next_step(conn, "tired"))
    return Outcome(recompute=changed and has_pull(conn))


def _plain_continue(step):
    def handler(conn, form, fresh):
        return _go(conn, step)
    return handler


def _app_credentials(conn, form, fresh):
    client_id = (form.get("client_id") or "").strip()
    secret = (form.get("client_secret") or "").strip()
    if not client_id and not secret and spotify_client.has_app(conn):
        return _go(conn, "app_credentials")
    problem = spotify_client.app_problem(client_id, secret)
    if problem:
        problems.record(conn.account_id, "app_credentials", "app_refused", f"the form was refused ({problem})")
        return Outcome(problem=problem)
    if not fresh:
        return Outcome(fresh=True)
    spotify_client.set_app(conn, client_id, secret)
    set_step(conn, next_step(conn, "app_credentials"))
    return Outcome(notify="Your Spotify app was set")


def _connect(conn, form, fresh):
    if not spotify_client.app_status(conn)["connected"]:
        return Outcome(problem="not_connected")
    return _go(conn, "connect")


def _others(conn, form, fresh):
    value = _choice(form)
    if value is None:
        return Outcome(problem="pick_one")
    record_answer(conn, "others", value)
    changed = db.set_count_others(conn, value == "yes")
    set_step(conn, next_step(conn, "others"))
    return Outcome(recompute=changed and has_pull(conn))


def _advanced(conn, form, fresh):
    value = _choice(form)
    if value is None:
        return Outcome(problem="pick_one")
    record_answer(conn, "advanced", value)
    db.set_advanced(conn, value == "yes")
    return _go(conn, "advanced")


def _scrobbler(conn, form, fresh):
    value = _choice(form)
    if value is None:
        return Outcome(problem="pick_one")
    record_answer(conn, "scrobbler", value)
    scrobble.set_enabled(conn, value == "yes")
    return _go(conn, "scrobbler")


def _loader(conn, form, fresh):
    action = form.get("action", "continue")
    account_id = conn.account_id
    if action == "create":
        sp = get_spotify_client(account_id)
        if sp is None:
            return Outcome(problem="not_connected")
        try:
            roundtrip.create_loader(conn)
        except roundtrip.CreateLoaderError as e:
            problems.record(account_id, "loader", "loader_failed", problems.describe(e))
            text = PROBLEMS["loader_create"]
            if isinstance(e.status, int) and 100 <= e.status <= 599:
                text += f" It answered {e.status}."
            return Outcome(problem="loader_create", text=text)
        return Outcome()
    if action == "have":
        playlist_id, problem = roundtrip.check_loader_candidate(
            conn, get_spotify_client(account_id), form.get("playlist", "").strip())
        if problem:
            if problem != "not_a_playlist":
                problems.record(account_id, "loader", "playlist_refused", f"the playlist was refused ({problem})")
            return Outcome(problem=problem)
        db.set_meta(conn, roundtrip.LOADER_META_KEY, playlist_id)
        return Outcome()
    if not db.get_meta(conn, roundtrip.LOADER_META_KEY):
        return Outcome(problem="need_loader")
    return _go(conn, "loader")


def _wait(conn, form, fresh):
    if wait_state(conn)["state"] != "ready":
        return Outcome(problem="pull_not_done")
    return _leave_wait(conn)


def _restore(conn, form, fresh):
    if form.get("action") == "restored":
        db.set_meta(conn, REPULL_KEY, "1")
    else:
        conn.execute("DELETE FROM meta WHERE key = ?", (REPULL_KEY,))
    return _go(conn, "restore")


def _generations(conn, form, fresh):
    action = form.get("action", "continue")
    preset = form.get("pattern_choice", "")
    text = form.get("custom_pattern", "") if preset == "custom" else preset
    try:
        pattern = generations.check_pattern(text)
    except ValueError:
        return Outcome(problem="pattern")
    known = {r["playlist_id"] for r in _playlists(conn)}
    ticked = [p for p in form.getlist("playlist") if p in known]
    if action == "apply":
        # A pattern was chosen: the page comes back with exactly its matches ticked.
        ticked_ids = [r["playlist_id"] for r in generation_rows(conn, pattern)
                      if r["ticked"]]
        db.set_meta(conn, DRAFT_KEY, json.dumps({"pattern": pattern, "ticked": ticked_ids}))
        return Outcome()
    if action == "edit":
        db.set_meta(conn, DRAFT_KEY, json.dumps({"pattern": pattern, "ticked": ticked}))
        return Outcome()
    # The generations themselves are made when the pull completes (apply_generations).
    db.set_meta(conn, CHOICE_KEY, json.dumps({"pattern": pattern, "ticked": ticked}))
    generations.set_settings(conn, suggest=True, pattern=pattern)
    conn.execute("DELETE FROM meta WHERE key = ?", (DRAFT_KEY,))
    return _go(conn, "generations")


def _pick_playlist(step, question, key):
    def handler(conn, form, fresh):
        # "I don't have one" is a button named like the radios, so a radio left ticked
        # comes first in what the browser sends: the button has to win over it.
        chosen = form.getlist("playlist")
        choice = "none" if "none" in chosen else (chosen[0] if chosen else "")
        if not choice:
            return Outcome(problem="pick_one")
        if choice == "none":
            conn.execute("DELETE FROM meta WHERE key = ?", (key,))
            record_answer(conn, question, {"has": False})
        else:
            if choice not in {p["playlist_id"] for p in _pickable(conn)}:
                return Outcome(problem="unknown_playlist")
            db.set_meta(conn, key, choice)
            record_answer(conn, question, {"has": True, "playlist_id": choice})
        return _go(conn, step)
    return handler


def _time_zone(conn, form, fresh):
    try:
        db.set_time_zone(conn, form.get("zone", ""))
    except ValueError:
        return Outcome(problem="bad_zone")
    return _go(conn, "time_zone")


def _done(conn, form, fresh):
    db.set_meta(conn, DONE_KEY, "1")
    set_step(conn, "done")
    return Outcome()


_HANDLERS = {
    "how_long": _plain_continue("how_long"),
    "time_zone": _time_zone,
    "have_export": _have_export,
    "upload": _plain_continue("upload"),
    "request_new": _request_new,
    "request_export": _plain_continue("request_export"),
    "likes": _likes,
    "tired": _tired,
    "no_generations": _plain_continue("no_generations"),
    "restore": _restore,
    "app_1": _plain_continue("app_1"),
    "app_2": _plain_continue("app_2"),
    "app_3": _plain_continue("app_3"),
    "app_credentials": _app_credentials,
    "connect": _connect,
    "others": _others,
    "advanced": _advanced,
    "scrobbler": _scrobbler,
    "loader": _loader,
    "wait": _wait,
    "generations": _generations,
    "catch_all": _pick_playlist("catch_all", "catch_all", CATCH_ALL_KEY),
    "to_listen": _pick_playlist("to_listen", "to_listen", TO_LISTEN_KEY),
    "done": _done,
}


def advance(conn, step, form, fresh=True):
    """Handles a post to page `step`. **Only the current page takes one**: a post to any
    other changes nothing and says so by returning None (the route shows the current page).
    Caller commits (and recomputes, when the outcome asks)."""
    if step != current_step(conn):
        return None
    if form.get("action") == "retry" and past_connect(conn):
        # Retry is offered wherever the wait page shows, which pages 20 to 22 do too.
        retry_pull(conn)
        return Outcome()
    if step in LIST_STEPS and form.get("action") != "back" and not listed(conn):
        return Outcome(problem="not_listed")  # the wait page is standing in for this one
    if form.get("action") == "back":
        previous = back_step(conn, step)
        if previous is None:
            return Outcome(problem="no_back")
        set_step(conn, previous)
        return Outcome()
    return _HANDLERS[step](conn, form, fresh)


def connected(conn):
    """The callback's success: page 14 is satisfied. Caller commits."""
    if current_step(conn) == "connect":
        set_step(conn, next_step(conn, "connect"))
