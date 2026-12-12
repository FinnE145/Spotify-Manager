"""Scoring (docs/specs/scoring-H.md): a general score ranking version groups,
and by aggregation songs, albums, artists, playlists and any arbitrary
collection of tracks, on one absolute scale.

The version group is the atom (§3.2): `recompute()` computes weighted plays,
play rate, membership count and tenure per version, saturates and weights
them, then shrinks toward a bucket baseline -- both horizons -- and
materializes the result into the `score` table, along with recording/
release/track's own lightly-blended variants (§6). Song, album, artist,
playlist and arbitrary collections are **not** materialized; they aggregate
at query time from the stored version scores via `combine()`, the one
power-mean function every collection type shares (§5).

docs/scoring/tuning_prototype.py is the executable reference this module
must reproduce (§0.2, §12) -- run it, and compare its printed validation-set
order and version-score percentiles against this module's output. If the two
disagree, one of them is wrong and the difference must be resolved
deliberately, never by re-tuning until the numbers look nice.

Read-only w.r.t. Spotify -- no calls here, like everything except
roundtrip.py."""

import sqlite3
import statistics
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import api_log
import canonical
import config
import db
import generations
import jobs

# ============================================================================
# PARAMETERS -- docs/specs/scoring-H.md §10.1. Every value here was tuned in
# the planning session against the real DB; docs/scoring/tuning_prototype.py
# is the executable record of *why*. THESE ARE NOT LIVE DIALS: changing any
# one of them invalidates every row already in the `score` table, because two
# rows would then reflect two different algorithms. After editing a value,
# call recompute() immediately (or use the "Recompute scores" button on
# /advanced/scoring) -- if you forget, the §9.3 read-time backstop will eventually
# catch the drift and recompute on its own, but only after paying its
# fingerprint check on some later request.
# ============================================================================

MIN_EXPOSURE_DAYS = 14
K_RATE = 0.5          # half-value for R, plays per 30 days
K_MEM = 4.0            # half-value for M, live membership count
K_TEN = 2.0            # half-value for T, distinct generations present in
W_RATE = 0.40          # structural, not fitted -- see spec §4.4
W_MEM = 0.35
W_TEN = 0.25
K_SHRINK = 3.0
SHRINK_MAX = 0.5
P_AGG = 2.5            # combine()'s power-mean exponent -- a ceiling, §5.2
TAIL_FLOOR = 1.0        # deliberately inert -- see combine()'s docstring
FEATURED_WEIGHT = 0.6   # collection-membership weight for a featured-only credit
ARTIST_BEST_K = 7       # an artist is scored on their best K versions, zero-padded to K
                        # (docs/specs/artist-best-k.md): over the full catalogue one-song
                        # artists topped the list and deep catalogues sank under their tails
SUBTIER_W = 0.05        # recording/release/track's own-score blend, §6
RECENT_WINDOW_DAYS = 90
RECENT_ALLTIME_BLEND = 0.15
# The recent horizon's own constants (docs/specs/recent-horizon-scale.md).
# Counted over a 90-day window, memberships and tenure can't get near the
# values the all-time constants were set for, and the window's few plays made
# K_SHRINK a flat discount toward a baseline of 0, so even the most-played
# current song topped out near 80 recent against 92 all-time (measured
# 2026-12-06: the 400 most active songs averaged 23 points lower recently).
K_MEM_RECENT = 1.0      # half-value for M, memberships added within the window
K_TEN_RECENT = 0.25     # half-value for T, the SHARE of the window's generations present in
K_SHRINK_RECENT = 1.0
# The generation-free score (docs/specs/everyone-settings-AE1.md §5.5): an
# account with no generations in use has no tenure, so T is replaced by W, the
# version's total weighted plays, and the memberships half-value is derived
# from the account's own library. Chosen by the owner from a measurement on the
# production copy (docs/everyone-settings-AE1/scoring_findings.md), not tuned
# here: K_PLAYS is the one half-value that measurement picked, shared by both
# horizons.
K_PLAYS = 20.0          # half-value for W, total weighted plays
MIN_INFO_SHARE = 0.05   # an input that fewer versions than this carry drops out
K_MEM_MEDIAN_SHARE = 0.75   # derived K_MEM = median live M (versions that have one) / this
SCALE = 100.0
GAMMA = 0.5

# The four materialized tiers (§9.1). "song" is deliberately absent -- it
# aggregates at query time like album/artist/playlist, it is not stored.
_SUBTIER_COLUMN = {"recording": "recording_id", "release": "release_id", "track": "track_id"}


# ---------------------------------------------------------------- core math


def _sat(x, k):
    """x/(x+k) -- the saturating transform (§4.4). Bounded by construction
    (no reference maximum needed), k is the interpretable half-value, and it
    never fully saturates so ordering survives in the tail."""
    return x / (x + k)


# Which formula an account's scores use (AE1 §5.5). `_TODAY` is H's, and is
# what every caller that passes no profile gets, so `tuning_prototype.py` stays
# the reference for it. `_profile()` builds the other from the account's data.
_TODAY = {"plays": False, "k_mem": K_MEM, "w_mem": W_MEM, "w_third": W_TEN, "w_rate": W_RATE}


def _raw(inputs, recent=False, profile=None):
    """§4.4's weighted sum of the three saturated terms -- shared by version
    scoring (feeding §4.5's shrinkage) and by the subtier own-score (used
    unshrunk, see _fetch_own_inputs's docstring). `recent` picks that
    horizon's half-values; K_RATE is shared, since R is already a rate per 30
    days on both. `profile` swaps the third term (T for W) and the all-time
    memberships half-value, and may weight M at 0 (AE1 §5.5)."""
    p = profile or _TODAY
    k_mem = K_MEM_RECENT if recent else p["k_mem"]
    if p["plays"]:
        third = _sat(inputs["W"], K_PLAYS)
    else:
        third = _sat(inputs["T"], K_TEN_RECENT if recent else K_TEN)
    return (
        p["w_rate"] * _sat(inputs["R"], K_RATE)
        + p["w_mem"] * _sat(inputs["M"], k_mem)
        + p["w_third"] * third
    )


def combine(scores, weights=None):
    """The weighted power mean (§5.1), over NORMALIZED [0,1) scores -- the
    one aggregator every collection (song, album, artist, playlist, an
    ad-hoc bag of tracks) shares. `weights` is u_i, the collection-membership
    weight (§5.3, e.g. FEATURED_WEIGHT); the tail weight w_i is derived from
    the scores themselves (§5.2).

    TAIL_FLOOR=1.0 makes that derivation inert by design -- tuning found
    lowering it makes every ranking worse, since every real collection has a
    tail. It stays a real parameter rather than being simplified away because
    a future case may need it, but it is not a live dial: don't move it
    without evidence the specific failure it addresses is actually
    happening.

    Callers holding materialized (display-space) scores must _undisplay()
    them first -- this function only ever operates in normalized space
    (§8)."""
    if not scores:
        return 0.0
    peak = max(scores) or 1.0
    tail_weights = [
        max(s / peak, TAIL_FLOOR) * (weights[i] if weights else 1.0)
        for i, s in enumerate(scores)
    ]
    total = sum(tail_weights)
    if total == 0:
        return 0.0
    return (
        sum(tail_weights[i] * scores[i] ** P_AGG for i in range(len(scores))) / total
    ) ** (1 / P_AGG)


def _display(x):
    """The one monotonic transform to the displayed number (§8), applied
    exactly once at the very end of whatever computation produced x."""
    return SCALE * (max(x, 0.0) ** GAMMA)


def _undisplay(y):
    """Inverts _display(). Materialized rows store display-space numbers
    (§9.1), but combine() must run in normalized space (§8) -- aggregation
    therefore undisplays each materialized input, combines, and redisplays
    once. Monotonic, so this round-trip changes no ordering; it only
    recovers the space the power mean is defined in."""
    return (max(y, 0.0) / SCALE) ** (1 / GAMMA)


# ---------------------------------------------------------------- version-tier inputs


def _recent_ordinals(conn, now):
    """Generation ordinals whose span *began* within the recency window
    (§7.1 -- "began within", not "overlaps"). generations.generation_spans()
    is the one place a generation's start is defined, so this reads through
    it rather than re-deriving "started_at" a second time.

    When none began within the window, the live generation stands in for
    them (recent-horizon-scale): a generation can run past 90 days (four have,
    up to 152), and an empty list would set every song's recent tenure to 0
    on the 90th day of one."""
    win = (now - timedelta(days=RECENT_WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    started = [s for s in generations.generation_spans(conn) if s["started_at"]]
    within = [s["ordinal"] for s in started if s["started_at"] >= win]
    if within or not started:
        return within
    return [started[-1]["ordinal"]]


def _tenure_input(t, recent, recent_ordinals):
    """T as the scoring terms read it: the count of generations on the
    all-time horizon, the share of the window's generations on the recent one
    (recent-horizon-scale). A count made the recent cap move with how many
    generations happened to start in the last 90 days -- one, two or three --
    so every recent score stepped down on the day an old one left the window."""
    if not recent:
        return t
    return t / len(recent_ordinals) if recent_ordinals else 0.0


# §4.2: a play's contribution is min(ms_played/duration_ms, 1.0); a track
# with no/zero duration contributes its raw play at weight 1.0 rather than
# dividing by zero. Written as an explicit CASE rather than
# MIN(x/NULLIF(duration,0), 1.0): SQLite's scalar MIN returns NULL if *any*
# argument is NULL, and SUM() silently drops NULL rows -- that reads as
# "contributes nothing", the opposite of the spec's rule.
_PLAY_WEIGHT_SQL = (
    "CASE WHEN t.duration_ms IS NULL OR t.duration_ms = 0 THEN 1.0 "
    "ELSE MIN(p.ms_played * 1.0 / t.duration_ms, 1.0) END"
)


def _first_opportunity_days(now, recent, win, fo):
    """§4.3's exposure E, in days: MIN_EXPOSURE_DAYS when there's no first
    opportunity at all, otherwise days since it (clamped to the window's
    start on the recent horizon, per §7.1's "Exposure E: ... clamped to the
    window")."""
    if recent and fo != "9999" and fo < win:
        fo = win
    if fo == "9999":
        return MIN_EXPOSURE_DAYS
    return max((now - datetime.fromisoformat(fo)).days, MIN_EXPOSURE_DAYS)


def _fetch_version_inputs(conn, recent, now, recent_ordinals):
    """Per-version-group raw inputs {version_id: {W, M, T, R, bucket}} for one
    horizon. Mirrors docs/scoring/tuning_prototype.py's fetch() -- that
    script is the executable reference (§0.2, §12); an implementation that
    disagrees with it is wrong, or the prototype is."""
    win = (now - timedelta(days=RECENT_WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    play_filter = "AND p.ts >= ?" if recent else ""
    added_filter = "AND m.added_at >= ?" if recent else ""
    if recent:
        ord_placeholders = ",".join("?" for _ in recent_ordinals) or "NULL"
        gen_filter = f"AND gp.ordinal IN ({ord_placeholders})"
    else:
        gen_filter = ""

    query = f"""
    WITH mem AS (
        SELECT tg.version_id, COUNT(*) AS n FROM counted_membership m
        JOIN track_group tg ON tg.track_id = m.track_id
        WHERE m.removed_at IS NULL {added_filter}
        GROUP BY tg.version_id
    ), ten AS (
        SELECT gp.version_id, COUNT(DISTINCT gp.ordinal) AS n FROM generation_presence gp
        WHERE 1 = 1 {gen_filter}
        GROUP BY gp.version_id
    ), pl AS (
        SELECT tg.version_id, SUM({_PLAY_WEIGHT_SQL}) AS w, MIN(p.ts) AS fp FROM play p
        JOIN played_uri_track x ON x.uri = p.spotify_track_uri
        JOIN track t ON t.track_id = x.track_id
        JOIN track_group tg ON tg.track_id = t.track_id
        WHERE 1 = 1 {play_filter}
        GROUP BY tg.version_id
    ), ad AS (
        SELECT tg.version_id, MIN(m.added_at) AS a, COUNT(*) AS n_ever,
               COUNT(DISTINCT m.playlist_id) AS n_pl
        FROM counted_membership m
        JOIN track_group tg ON tg.track_id = m.track_id
        GROUP BY tg.version_id
    ), mem_all AS (
        SELECT tg.version_id, COUNT(*) AS n FROM counted_membership m
        JOIN track_group tg ON tg.track_id = m.track_id
        WHERE m.removed_at IS NULL
        GROUP BY tg.version_id
    ), ten_all AS (
        SELECT version_id, COUNT(DISTINCT ordinal) AS n FROM generation_presence
        GROUP BY version_id
    )
    SELECT DISTINCT tg.version_id AS group_id,
           COALESCE(mem.n, 0) AS m, COALESCE(ten.n, 0) AS t, COALESCE(pl.w, 0.0) AS w,
           COALESCE(mem_all.n, 0) AS m_all, COALESCE(ten_all.n, 0) AS t_all,
           COALESCE(ad.n_ever, 0) AS n_ever, COALESCE(ad.n_pl, 0) AS n_pl,
           MIN(COALESCE(pl.fp, '9999'), COALESCE(ad.a, '9999')) AS fo
    FROM track_group tg
    LEFT JOIN mem ON mem.version_id = tg.version_id
    LEFT JOIN ten ON ten.version_id = tg.version_id
    LEFT JOIN pl ON pl.version_id = tg.version_id
    LEFT JOIN ad ON ad.version_id = tg.version_id
    LEFT JOIN mem_all ON mem_all.version_id = tg.version_id
    LEFT JOIN ten_all ON ten_all.version_id = tg.version_id
    """
    params = []
    if recent:
        params.append(win)  # mem's added_filter
        params.extend(recent_ordinals)  # ten's gen_filter
        params.append(win)  # pl's play_filter

    out = {}
    for row in conn.execute(query, params):
        exposure_days = _first_opportunity_days(now, recent, win, row["fo"])
        w = row["w"]
        out[row["group_id"]] = {
            "W": w,
            "M": row["m"],
            "T": _tenure_input(row["t"], recent, recent_ordinals),
            "R": w / exposure_days * 30,
            "bucket": "C" if row["t_all"] > 0 else ("B" if row["m_all"] > 0 else "A"),
            # The generation-free formula's bucket (AE1 §5.5): how many places held
            # it ever, removals included, where `bucket` asks about generations.
            "bucket_pl": "C" if row["n_pl"] >= 2 else ("B" if row["n_ever"] > 0 else "A"),
        }
    return out


def _profile(conn, all_rows):
    """Which formula this account's scores use, from its own all-time inputs
    (AE1 §5.5). H's own, untouched, when generations are on *and in use*: at
    least MIN_INFO_SHARE of the versions have been in a generation. A new
    account has generations on and none made, so T would be 0 for every
    version and cap every score near three quarters of the scale -- the same
    no-information rule as M's.

    Otherwise the generation-free one: W (total weighted plays) in T's place,
    the memberships half-value derived from this library, and M dropped, its
    weight shared out over the other two, when fewer than MIN_INFO_SHARE of
    the versions are held more than once (a Liked-Songs-only account holds
    everything once, so M says nothing about any one of them)."""
    if not all_rows:
        return _TODAY
    n = len(all_rows)
    if generations.enabled(conn):
        in_use = sum(1 for v in all_rows.values() if v["bucket"] == "C")
        if in_use / n >= MIN_INFO_SHARE:
            return _TODAY
    held = [v["M"] for v in all_rows.values() if v["M"] > 0]
    several = sum(1 for m in held if m >= 2)
    profile = {"plays": True, "k_mem": K_MEM, "w_mem": W_MEM, "w_third": W_TEN, "w_rate": W_RATE}
    if several / n < MIN_INFO_SHARE:
        shared = W_RATE + W_TEN
        profile.update(w_mem=0.0, w_rate=W_RATE / shared, w_third=W_TEN / shared)
    else:
        profile["k_mem"] = statistics.median(held) / K_MEM_MEDIAN_SHARE
    return profile


def _score_all(rows, recent=False, profile=None):
    """raw (§4.4) -> bucket baselines (median inputs, scored once, §4.5) ->
    bounded shrinkage. Returns (scores, baselines), both normalized [0,1).
    `recent` picks that horizon's constants (recent-horizon-scale); `profile`
    the formula (None is H's)."""
    k_shrink = K_SHRINK_RECENT if recent else K_SHRINK
    plays = bool(profile and profile["plays"])
    bucket_key = "bucket_pl" if plays else "bucket"
    inputs = ("R", "M", "W" if plays else "T")
    for v in rows.values():
        v["raw"] = _raw(v, recent, profile)

    baselines = {}
    for bucket in "ABC":
        members = [v for v in rows.values() if v[bucket_key] == bucket]
        if not members:
            baselines[bucket] = 0.0
            continue
        synthetic = {key: statistics.median([v[key] for v in members]) for key in inputs}
        baselines[bucket] = _raw(synthetic, recent, profile)

    scores = {}
    for group_id, v in rows.items():
        pull = min(k_shrink / (v["W"] + k_shrink), SHRINK_MAX)
        scores[group_id] = v["raw"] + pull * (baselines[v[bucket_key]] - v["raw"])
    return scores, baselines


def _version_horizons(conn, now, recent_ordinals, profile=None, all_rows=None):
    """Both horizons' normalized version-tier scores, with recent blended
    toward all_time (§7.1a) so the 86% of the library with zero recent
    activity gets a sensible internal order instead of one flat tie.
    `all_rows` is the all-time fetch when the caller already has it (it needed
    it to pick the `profile`)."""
    if all_rows is None:
        all_rows = _fetch_version_inputs(conn, False, now, recent_ordinals)
    recent_rows = _fetch_version_inputs(conn, True, now, recent_ordinals)
    all_scores, _all_baselines = _score_all(all_rows, profile=profile)
    recent_windowed, _recent_baselines = _score_all(recent_rows, recent=True, profile=profile)

    recent_scores = {
        vid: (1 - RECENT_ALLTIME_BLEND) * recent_windowed.get(vid, 0.0) + RECENT_ALLTIME_BLEND * s
        for vid, s in all_scores.items()
    }
    return all_scores, recent_scores


# ---------------------------------------------------------------- subtier (§6)


def _fetch_own_inputs(conn, tier, recent, now, recent_ordinals):
    """§6's "own track set" inputs at a finer tier than version -- same shape
    as _fetch_version_inputs but grouped by recording_id/release_id/track_id,
    and without the bucket/M_all/T_all machinery: resolved during
    implementation (spec was silent on how much of §4 "own" re-runs) that
    the own-score stays raw only (§4.4), never independently shrunk. §10.1
    already records SUBTIER_W as unvalidated with a blast radius limited to
    representative-track tie-breaking (§11.3), so a second full
    bucket-baseline system per tier isn't worth the cost for that.
    Returns {group_id: {R, M, T, W}}."""
    column = _SUBTIER_COLUMN[tier]
    win = (now - timedelta(days=RECENT_WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    play_filter = "AND p.ts >= ?" if recent else ""
    added_filter = "AND m.added_at >= ?" if recent else ""
    if recent:
        ord_placeholders = ",".join("?" for _ in recent_ordinals) or "NULL"
        gen_filter = f"AND gp.ordinal IN ({ord_placeholders})"
    else:
        gen_filter = ""

    query = f"""
    WITH mem AS (
        SELECT tg.{column} AS group_id, COUNT(*) AS n FROM counted_membership m
        JOIN track_group tg ON tg.track_id = m.track_id
        WHERE m.removed_at IS NULL {added_filter}
        GROUP BY tg.{column}
    ), ten AS (
        SELECT tg.{column} AS group_id, COUNT(DISTINCT gp.ordinal) AS n
        FROM generation_presence gp
        JOIN track_group tg ON tg.track_id = gp.track_id
        WHERE 1 = 1 {gen_filter}
        GROUP BY tg.{column}
    ), pl AS (
        SELECT tg.{column} AS group_id, SUM({_PLAY_WEIGHT_SQL}) AS w, MIN(p.ts) AS fp FROM play p
        JOIN played_uri_track x ON x.uri = p.spotify_track_uri
        JOIN track t ON t.track_id = x.track_id
        JOIN track_group tg ON tg.track_id = t.track_id
        WHERE 1 = 1 {play_filter}
        GROUP BY tg.{column}
    ), ad AS (
        SELECT tg.{column} AS group_id, MIN(m.added_at) AS a FROM counted_membership m
        JOIN track_group tg ON tg.track_id = m.track_id
        GROUP BY tg.{column}
    )
    SELECT DISTINCT tg.{column} AS group_id,
           COALESCE(mem.n, 0) AS m, COALESCE(ten.n, 0) AS t, COALESCE(pl.w, 0.0) AS w,
           MIN(COALESCE(pl.fp, '9999'), COALESCE(ad.a, '9999')) AS fo
    FROM track_group tg
    LEFT JOIN mem ON mem.group_id = tg.{column}
    LEFT JOIN ten ON ten.group_id = tg.{column}
    LEFT JOIN pl ON pl.group_id = tg.{column}
    LEFT JOIN ad ON ad.group_id = tg.{column}
    """
    params = []
    if recent:
        params.append(win)
        params.extend(recent_ordinals)
        params.append(win)

    out = {}
    for row in conn.execute(query, params):
        exposure_days = _first_opportunity_days(now, recent, win, row["fo"])
        out[row["group_id"]] = {
            "R": row["w"] / exposure_days * 30,
            "M": row["m"],
            "T": _tenure_input(row["t"], recent, recent_ordinals),
            "W": row["w"],
        }
    return out


def _own_tier_to_version(conn, tier):
    """{group_id: version_id} for a finer tier -- which version's score each
    recording/release/track blends toward (§6)."""
    column = _SUBTIER_COLUMN[tier]
    return {
        row["group_id"]: row["version_id"]
        for row in conn.execute(f"SELECT DISTINCT {column} AS group_id, version_id FROM track_group")
    }


def _subtier_scores(conn, tier, now, recent_ordinals, version_all, version_recent, profile=None):
    """§6: score(x) = (1-SUBTIER_W)*score(version(x)) + SUBTIER_W*score_own(x),
    both horizons, in normalized space, the own score on the same `profile`
    as the versions. Returns (all_time_scores, recent_scores) for the given
    finer tier."""
    version_of = _own_tier_to_version(conn, tier)

    def blend(own_rows, version_scores, recent):
        out = {}
        for group_id, inputs in own_rows.items():
            vid = version_of.get(group_id)
            v_score = version_scores.get(vid, 0.0) if vid is not None else 0.0
            out[group_id] = (1 - SUBTIER_W) * v_score + SUBTIER_W * _raw(inputs, recent, profile)
        return out

    own_all = _fetch_own_inputs(conn, tier, False, now, recent_ordinals)
    own_recent = _fetch_own_inputs(conn, tier, True, now, recent_ordinals)
    return blend(own_all, version_all, False), blend(own_recent, version_recent, True)


# ---------------------------------------------------------------- per-account state (AB2 §4)


def _pristine_status():
    return {
        "started_at": None,
        "finished_at": None,
        "duration_seconds": None,
        "outcome": None,  # "ok" | "error"
        "error": None,
        "counts": None,
    }


class _State:
    """Everything this module remembers between calls, for one account. It used
    to be module globals, which is only right while there is one library: a
    recompute worker, a backstop checker and a failure fingerprint are each *about*
    an account's file, and one account's recompute must neither run for nor be
    suppressed by another's."""

    def __init__(self):
        self.status_lock = threading.Lock()
        self.recompute_status = _pristine_status()
        self.worker_lock = threading.Lock()
        self.worker_pending = False   # a recompute has been asked for and not yet started
        self.worker_alive = False     # a worker thread exists right now
        self.backstop_lock = threading.Lock()
        self.checker_conn = None
        self.last_data_version = None
        self.last_fingerprint = None
        self.failed_fingerprint = None  # set by recompute()'s error path (§6.2);
                                        # cleared by _mark_seen() on the next success


_states = {}
_states_lock = threading.Lock()


def _state(account_id):
    with _states_lock:
        state = _states.get(account_id)
        if state is None:
            state = _states[account_id] = _State()
        return state


def reset_state():
    """Forgets every account's state, closing the checker handles: for a test's
    start and end, nothing else."""
    with _states_lock:
        for state in _states.values():
            if state.checker_conn is not None:
                state.checker_conn.close()
        _states.clear()


def worker_alive(account_id=None):
    """Whether the account's recompute worker thread exists right now."""
    if account_id is None:
        account_id = api_log.current_account()
    return _state(account_id).worker_alive


def any_worker_alive():
    with _states_lock:
        return any(state.worker_alive for state in _states.values())


# ---------------------------------------------------------------- recompute (§9)


def recompute(conn):
    """Whole-library recompute (§9.2): clear `score` and re-insert every
    version/recording/release/track row, both horizons, in one transaction.
    ~1.8s (§2.11; measured 2026-08-15). Idempotent -- a second run with no
    intervening writes produces the identical table.

    Of the account `conn` was opened for, and of nobody else's: `score` is in
    that account's file.

    Called explicitly at the end of every job/write path that touches a
    scoring input, and as a catch-all by the read-time backstop
    (ensure_fresh()) below for any path that isn't. Records its own outcome
    for /advanced/scoring via recompute_status() either way -- a failure is
    re-raised afterward, so the status is an extra receipt, never the only
    place the error surfaces.

    On success it also tells the backstop what it just accounted for, so an
    explicitly-triggered recompute doesn't leave the *next* request seeing
    the writes that triggered it and redoing the whole thing."""
    state = _state(conn.account_id)
    started_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.monotonic()
    # None until _observe() below succeeds -- a failure inside
    # ensure_track_groups() happens before that, so the except branch below
    # must handle "no fingerprint was ever read this run" (§6.2).
    observed = None
    try:
        canonical.ensure_track_groups(conn)
        conn.commit()

        # What the backstop would see right now, captured BEFORE this
        # recompute reads its inputs and published only if it succeeds
        # (_mark_seen below). Taking it first is what makes it safe: anything
        # committed while the recompute runs leaves the real fingerprint
        # ahead of the published one, so the next ensure_fresh() sees a
        # difference and recomputes again. Taking it afterwards would record
        # that change as already-accounted-for and lose it.
        observed = _observe(conn.account_id)

        now = datetime.now(timezone.utc)
        recent_ordinals = _recent_ordinals(conn, now)
        all_rows = _fetch_version_inputs(conn, False, now, recent_ordinals)
        profile = _profile(conn, all_rows)
        version_all, version_recent = _version_horizons(
            conn, now, recent_ordinals, profile, all_rows
        )

        rows = [
            ("version", str(vid), _display(version_all[vid]), _display(version_recent.get(vid, 0.0)))
            for vid in version_all
        ]
        for tier in ("recording", "release", "track"):
            sub_all, sub_recent = _subtier_scores(
                conn, tier, now, recent_ordinals, version_all, version_recent, profile
            )
            rows.extend(
                (tier, str(gid), _display(sub_all[gid]), _display(sub_recent.get(gid, 0.0)))
                for gid in sub_all
            )

        conn.execute("DELETE FROM score")
        conn.executemany(
            "INSERT INTO score (tier, group_id, all_time, recent) VALUES (?, ?, ?, ?)", rows
        )
        conn.commit()
    except Exception as e:
        if observed is not None:
            # A repeatable failure: arm auto-retry suppression (§6.2) so
            # ensure_fresh() stops re-triggering a doomed recompute on every
            # request. _mark_seen() on the next success clears this.
            with state.backstop_lock:
                state.failed_fingerprint = observed[1]
        _record_recompute(state, started_at, t0, "error", str(e), None)
        raise
    else:
        _mark_seen(conn.account_id, observed)
        _record_recompute(state, started_at, t0, "ok", None, tier_counts(conn))


def tier_counts(conn):
    """{tier: count} of materialized scores, for each of the four stored
    tiers (§9.1) -- what /advanced/scoring shows."""
    counts = {
        row["tier"]: row["c"]
        for row in conn.execute("SELECT tier, COUNT(*) AS c FROM score GROUP BY tier")
    }
    return {tier: counts.get(tier, 0) for tier in ("version", "recording", "release", "track")}


def recompute_status(account_id=None):
    """The most recent recompute() call's outcome for the account, in this
    process -- purely in-memory, like jobs.JobStatus, so it reads as "no run yet"
    right after a restart. That's brief in practice: the §9.3 backstop recomputes
    on the very first request after any restart, so by the time anyone loads
    /advanced/scoring there has almost always already been one.

    With no account at all (a sign-in page rendering the shared base template) it
    reads as "no run yet" too, rather than raising."""
    if account_id is None:
        account_id = api_log.account_context.get()
    if account_id is None:
        return _pristine_status()
    state = _state(account_id)
    with state.status_lock:
        return dict(state.recompute_status)


def _record_recompute(state, started_at, t0, outcome, error, counts):
    with state.status_lock:
        state.recompute_status = {
            "started_at": started_at,
            "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "duration_seconds": round(time.monotonic() - t0, 2),
            "outcome": outcome,
            "error": error,
            "counts": counts,
        }


# ---------------------------------------------------------------- async recompute worker (§3)


def request_recompute():
    """Marks a recompute as wanted for the thread's account and returns
    immediately. Callers never wait, never get a result, and never see an
    exception from the recompute itself (§3.1).

    `worker_alive` is set to True *before* the thread is spawned,
    deliberately: it closes the window in which ensure_fresh() (§5.2) could
    see "no worker running" and act on a change the worker is about to
    cover. One worker per account (accounts-AB2.md §4): a recompute asked for
    by A never runs B's, and A's worker deferring to A's job never waits on B's."""
    account_id = api_log.current_account()
    state = _state(account_id)
    with state.worker_lock:
        state.worker_pending = True
        if state.worker_alive:
            return
        state.worker_alive = True
    try:
        threading.Thread(target=_worker, args=(account_id,), daemon=True).start()
    except Exception:
        # The thread never ran, so _worker()'s own finally can't clear the
        # flag -- and a stuck worker_alive wedges scoring silently forever
        # (see _worker()). The caller still sees this raise.
        with state.worker_lock:
            state.worker_alive = False
        raise


def _worker(account_id):
    """The coalescing loop (§3.4). Commits landing during a ~1.8s recompute
    all set `worker_pending`, and are absorbed by one extra pass -- so
    holding Enter through ten queue items costs two or three recomputes, not
    ten.

    Exits without recomputing while the account's job holds its slot (§3.6),
    dropping `worker_pending` -- nothing is lost, because every job ends with its
    own recompute() on the success path and both failure paths, the same
    property ensure_fresh() already relies on for its own deferral.

    Uses a normal standalone db.connect(), opened once per worker run and
    closed in the finally -- never _checker(), which is autocommit and
    read-only by contract and must never be the connection that recomputes."""
    state = _state(account_id)
    idle = False
    try:
        api_log.account_context.set(account_id)
        conn = db.connect(account_id)
        try:
            while True:
                with state.worker_lock:
                    if not state.worker_pending or jobs.active(account_id):
                        # Down under the lock that decided to exit. Lowered only in
                        # the finally below, a request landing in between saw a live
                        # worker, left its flag for it, and had that flag cleared:
                        # a recompute asked for and never run.
                        state.worker_pending = False
                        state.worker_alive = False
                        idle = True
                        return
                    state.worker_pending = False
                try:
                    recompute(conn)
                except Exception:
                    # recompute() has already recorded the failure via
                    # _record_recompute() and armed failed_fingerprint
                    # (§6.2). Stopping here rather than looping is what stops
                    # a deterministic failure spinning.
                    return
        finally:
            conn.close()
    finally:
        # Cleared here rather than at each return, so that *any* way out
        # brings the flag down -- including db.connect() or jobs.active()
        # raising. A stuck worker_alive is the one unrecoverable state this
        # module has: request_recompute() would never spawn again,
        # ensure_fresh() would defer forever, and the §7.1 banner would never
        # appear, because recompute() never ran to record an error. Scoring
        # would simply stop, silently, for the life of the process.
        if not idle:
            with state.worker_lock:
                state.worker_pending = False
                state.worker_alive = False


# ---------------------------------------------------------------- backstop (§9.3)

# The union of every table a trigger above writes. reviewed_pair can't move a
# score on its own (it records that a pair was judged, not how tracks group)
# but stays in the list because it's written in the same breath as
# track_group, and an occasional redundant recompute costs a second.
#
# `track` and `track_uri_alias` are the catalog's: another account's ingest moves
# them too, and that can be a real input change here (a play of this account's
# that a newly stored track now resolves), so the cost is an occasional redundant
# recompute when anyone else's library grows. Counted whole, through a checker
# that has no visibility filter, deliberately: it asks "did the inputs move",
# not "what may this account see".
_FINGERPRINT_TABLES = (
    "play", "membership", "track", "track_uri_alias", "track_group",
    "canonical_group", "reviewed_pair", "artist_alias", "generation",
)


def _checker(account_id):
    """The dedicated long-lived connection the backstop reads PRAGMA
    data_version through, opened once per account per process. data_version is
    only meaningful relative to the connection that reads it, and never moves for
    that connection's own writes -- so this connection must never be the one
    that recomputes. Left in autocommit (isolation_level=None) so it never
    pins the WAL; it issues nothing but SELECT and PRAGMA, ever.

    The account's file with the catalog attached, so the one connection reads
    both files' versions and both files' counts."""
    state = _state(account_id)
    if state.checker_conn is None:
        # Opened through db.connect first so the account's file exists and is at
        # its schema; the checker is then a plain connection to the same files.
        db.connect(account_id).close()
        conn = sqlite3.connect(db.account_path(account_id), check_same_thread=False,
                               isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("ATTACH DATABASE ? AS catalog", (config.CATALOG_DB,))
        state.checker_conn = conn
    return state.checker_conn


def _versions(checker):
    return (
        checker.execute("PRAGMA data_version").fetchone()[0],
        checker.execute("PRAGMA catalog.data_version").fetchone()[0],
    )


def _counts(checker):
    return tuple(
        checker.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in _FINGERPRINT_TABLES
    )


def _observe(account_id):
    """(data_version, fingerprint) read through the account's checker
    connection -- the pair ensure_fresh() compares against. ~5ms, dominated by the
    nine COUNT(*)s (up to ~20ms on a cold page cache; measured 2026-08-15). The
    version half is both files' versions."""
    state = _state(account_id)
    with state.backstop_lock:
        checker = _checker(account_id)
        return _versions(checker), _counts(checker)


def _mark_seen(account_id, observed):
    """Record an _observe() pair as accounted for by a completed recompute.
    Only ever moves the remembered state to something a recompute has
    actually covered, so the worst it can do is under-claim and cause one
    redundant recompute -- never over-claim and skip a real change.

    Any success -- background or the manual button -- re-arms auto-retry by
    clearing `failed_fingerprint` (§6.2)."""
    state = _state(account_id)
    with state.backstop_lock:
        state.last_data_version, state.last_fingerprint = observed
        state.failed_fingerprint = None


def ensure_fresh():
    """The read-time backstop (§9.3/§5), for the thread's account. Cheap on every
    call (a ~0.002ms PRAGMA) unless some other connection has committed anything at
    all to the account's file or the catalog since the last check, in which case it
    pays a ~5ms fingerprint read, and only enqueues a recompute if the fingerprint
    actually moved.

    This exists for write paths nobody remembered to instrument explicitly
    -- canonical.ensure_track_groups() inserting track_group rows on a plain
    GET is the one it's mandatory for, not belt-and-braces politeness (see
    the module map's note on this). It never recomputes inline (§5.1) -- on
    a moved fingerprint it calls request_recompute() and returns, so it
    cannot keep a freshness guarantee anyway: a page loaded right after an
    edit shows scores one edit stale regardless, and is correct on the next
    load."""
    account_id = api_log.current_account()
    state = _state(account_id)

    # While the account's job holds its slot, defer -- do NOT check, and do not
    # remember anything. All four jobs commit continuously as they run (per
    # playlist, per batch, per chunk, per album) while their page polls status
    # every second, so checking here would recompute the whole library on every
    # poll and fight the job for SQLite's single writer -- all of it thrown away,
    # since every job but the backfill ends with a recompute of its own on the
    # success path and both failure paths. The backfill is the one exception
    # (it doesn't import this module at all -- documented in
    # docs/specs/grouping-fixes-backfill-M.md §4.5 via finding P1-017), and it
    # is precisely this backstop that catches it on the next request.
    #
    # This defers the check; it never skips it. Nothing below runs, so the
    # remembered state stays exactly where it was before the job started: the
    # first request after the slot is released compares against that same
    # older state, and recomputes if the job's own recompute never happened
    # (it raised, the process died mid-run, a future job forgets to call it).
    # Staleness is bounded by the job, which is the one window in which scores
    # would be computed from a half-updated library anyway.
    if jobs.active(account_id):
        return False

    # Likewise defer while the worker is alive (§5.2), under the same
    # discipline: remember nothing, so the next check compares against the
    # same older state. request_recompute() below is idempotent -- calling it
    # again while the worker runs would only set worker_pending, which is
    # already true -- but last_data_version/last_fingerprint can't move
    # until the worker's own recompute() finishes, so without this every
    # request in that ~1.8s window would still pay the ~5ms fingerprint
    # read for nothing.
    with state.worker_lock:
        if state.worker_alive:
            return False

    needs_recompute = False
    observed = None
    with state.backstop_lock:
        checker = _checker(account_id)
        version = _versions(checker)
        if version != state.last_data_version:
            fingerprint = _counts(checker)
            if fingerprint == state.failed_fingerprint:
                # A repeatable failure (§6.2): don't auto-retry the exact
                # fingerprint that already failed. Neither enqueue nor mark
                # seen, so last_data_version stays behind and the next
                # request re-pays this same ~5ms check rather than going
                # quiet about a broken recompute.
                pass
            else:
                observed = (version, fingerprint)
                needs_recompute = fingerprint != state.last_fingerprint

    if needs_recompute:
        # recompute() publishes its own _observe() pair, which supersedes
        # this one -- so nothing is recorded here on the path that recomputes.
        request_recompute()
    elif observed is not None:
        # Something committed, but no scoring input moved (a canvas card, a
        # pin, an exclude toggle). Remember the new data_version so the next
        # request is back to the 0.002ms path instead of re-paying the ~5ms.
        _mark_seen(account_id, observed)
    return needs_recompute


# ---------------------------------------------------------------- query-time aggregation (§5, §9.1)


def _version_scores_maps(conn):
    """{"all_time": {version_id: normalized}, "recent": {version_id: normalized}}
    -- the whole materialized version tier, undisplayed back to normalized
    space (see _undisplay's docstring for why aggregation needs that)."""
    all_time, recent = {}, {}
    for row in conn.execute("SELECT group_id, all_time, recent FROM score WHERE tier = 'version'"):
        vid = int(row["group_id"])
        all_time[vid] = _undisplay(row["all_time"])
        recent[vid] = _undisplay(row["recent"])
    return {"all_time": all_time, "recent": recent}


def song_scores(conn, song_ids):
    """{song_id: {"all_time": display, "recent": display}} -- combine() over
    each song's member version scores (§5: "Song groups aggregate their
    constituent version scores, using the same combiner as albums, artists
    and playlists ... A song is not special.")."""
    if not song_ids:
        return {}
    maps = _version_scores_maps(conn)
    placeholders = ",".join("?" for _ in song_ids)
    by_song = defaultdict(set)
    for row in conn.execute(
        f"SELECT DISTINCT song_id, version_id FROM track_group WHERE song_id IN ({placeholders})",
        list(song_ids),
    ):
        by_song[row["song_id"]].add(row["version_id"])
    return {
        sid: {
            h: _display(combine([maps[h][v] for v in versions if v in maps[h]]))
            for h in ("all_time", "recent")
        }
        for sid, versions in by_song.items()
    }


def album_scores(conn, album_ids):
    """{album_id: {"all_time": display, "recent": display}} -- combine() over
    each album's member version scores, padded with (total_tracks - known)
    zero-scoring members (§5.4)."""
    if not album_ids:
        return {}
    maps = _version_scores_maps(conn)
    placeholders = ",".join("?" for _ in album_ids)
    by_album = defaultdict(set)
    for row in conn.execute(
        f"SELECT DISTINCT t.album_id, tg.version_id FROM track t "
        f"JOIN track_group tg ON tg.track_id = t.track_id WHERE t.album_id IN ({placeholders})",
        list(album_ids),
    ):
        by_album[row["album_id"]].add(row["version_id"])
    have = {
        row["album_id"]: row["n"]
        for row in conn.execute(
            f"SELECT album_id, COUNT(*) AS n FROM track WHERE album_id IN ({placeholders}) GROUP BY album_id",
            list(album_ids),
        )
    }
    totals = {
        row["album_id"]: row["total_tracks"]
        for row in conn.execute(
            f"SELECT album_id, total_tracks FROM album WHERE album_id IN ({placeholders})",
            list(album_ids),
        )
    }
    out = {}
    for aid in album_ids:
        versions = by_album.get(aid, set())
        pad = max((totals.get(aid) or 0) - have.get(aid, 0), 0)
        out[aid] = {
            h: _display(combine([maps[h][v] for v in versions if v in maps[h]] + [0.0] * pad))
            for h in ("all_time", "recent")
        }
    return out


def _artist_role_rows(conn, artist_ids):
    """{artist_id: {version_id: featured_only}} for a batch of artists in one
    query -- featured_only is true iff every credit tying this version to
    this artist is a featured one (§5.3)."""
    placeholders = ",".join("?" for _ in artist_ids)
    out = defaultdict(dict)
    for row in conn.execute(
        f"SELECT r.artist_id, tg.version_id, "
        f"       MIN(CASE WHEN r.role = 'primary' THEN 0 ELSE 1 END) AS featured_only "
        f"FROM track_group tg JOIN track_artist_role r ON r.track_id = tg.track_id "
        f"WHERE r.artist_id IN ({placeholders}) GROUP BY r.artist_id, tg.version_id",
        list(artist_ids),
    ):
        out[row["artist_id"]][row["version_id"]] = bool(row["featured_only"])
    return out


def _best_k(scores, weights, k):
    """The k highest-scoring members, padded with zero-scoring members of
    weight 1.0 up to k (artist-best-k.md). Ties go to the heavier weight, so
    a primary credit is kept over a featured one at the same score. Like
    §5.4's album padding, this chooses what goes into combine(); combine()
    itself is unchanged."""
    ranked = sorted(zip(scores, weights), key=lambda sw: (-sw[0], -sw[1]))[:k]
    ranked += [(0.0, 1.0)] * (k - len(ranked))
    return [s for s, _ in ranked], [w for _, w in ranked]


def _weighted_score(maps, member_roles):
    """member_roles: {version_id: featured_only}. An artist's score, both
    horizons: each version weighted for its role (§5.3), then the best
    ARTIST_BEST_K of them, zero-padded to K, combined and displayed. The best
    K are picked per horizon, since a version's recent and all-time ranks
    differ."""
    out = {}
    for h in ("all_time", "recent"):
        scores, weights = [], []
        for vid, featured_only in member_roles.items():
            if vid not in maps[h]:
                continue
            scores.append(maps[h][vid])
            weights.append(FEATURED_WEIGHT if featured_only else 1.0)
        out[h] = _display(combine(*_best_k(scores, weights, ARTIST_BEST_K)))
    return out


def artist_scores(conn, artist_ids):
    """{artist_id: {"all_time": display, "recent": display}}, one entry per
    artist -- batched over many artists at once (e.g. /search). Scored on
    their best ARTIST_BEST_K versions (_weighted_score)."""
    if not artist_ids:
        return {}
    maps = _version_scores_maps(conn)
    roles = _artist_role_rows(conn, artist_ids)
    return {aid: _weighted_score(maps, roles.get(aid, {})) for aid in artist_ids}


def artist_group_score(conn, artist_ids):
    """{"all_time": display, "recent": display} for the UNION of one or more
    artists' credited versions, scored as one collection. A single artist_id
    is the ordinary per-artist score; several score a *group* of artists --
    e.g. a candidate duplicate-artist pair on /grouping, where "the
    pair's score" is the score of everything either credits, not a
    comparison of two separately-computed numbers, so the group is scored
    on its best ARTIST_BEST_K versions like any one artist."""
    if not artist_ids:
        return {"all_time": 0.0, "recent": 0.0}
    maps = _version_scores_maps(conn)
    roles = _artist_role_rows(conn, artist_ids)
    merged = {}
    for per_artist in roles.values():
        for vid, featured_only in per_artist.items():
            merged[vid] = merged.get(vid, True) and featured_only
    return _weighted_score(maps, merged)


def playlist_scores(conn, playlist_ids):
    """{playlist_id: {"all_time": display, "recent": display}} -- combine()
    over each playlist's live member version scores."""
    if not playlist_ids:
        return {}
    maps = _version_scores_maps(conn)
    placeholders = ",".join("?" for _ in playlist_ids)
    by_playlist = defaultdict(set)
    for row in conn.execute(
        f"SELECT DISTINCT m.playlist_id, tg.version_id FROM membership m "
        f"JOIN track_group tg ON tg.track_id = m.track_id "
        f"WHERE m.playlist_id IN ({placeholders}) AND m.removed_at IS NULL",
        list(playlist_ids),
    ):
        by_playlist[row["playlist_id"]].add(row["version_id"])
    out = {}
    for pid in playlist_ids:
        versions = by_playlist.get(pid, set())
        out[pid] = {
            h: _display(combine([maps[h][v] for v in versions if v in maps[h]]))
            for h in ("all_time", "recent")
        }
    return out


def scores_for_tier(conn, tier, group_ids):
    """{group_id: {"all_time": display, "recent": display}} -- direct,
    already-materialized lookups at one of the four stored tiers, batched.
    Keyed by whatever type the entries of group_ids already are (int for
    version/recording/release, the track_id string for track)."""
    if not group_ids:
        return {}
    id_list = list(group_ids)
    placeholders = ",".join("?" for _ in id_list)
    str_ids = [str(g) for g in id_list]
    rows = {
        row["group_id"]: {"all_time": row["all_time"], "recent": row["recent"]}
        for row in conn.execute(
            f"SELECT group_id, all_time, recent FROM score "
            f"WHERE tier = ? AND group_id IN ({placeholders})",
            (tier, *str_ids),
        )
    }
    return {g: rows[str(g)] for g in id_list if str(g) in rows}


def get_both(conn, tier, group_id):
    """A single materialized {"all_time", "recent"} score, or None if it
    doesn't exist yet (e.g. before the first recompute)."""
    row = conn.execute(
        "SELECT all_time, recent FROM score WHERE tier = ? AND group_id = ?",
        (tier, str(group_id)),
    ).fetchone()
    return {"all_time": row["all_time"], "recent": row["recent"]} if row else None


def group_score(display_scores):
    """combine() over a set of already-materialized (display-space) scores
    -- for an ad-hoc bag of tracks that doesn't (yet) form one of the four
    stored tiers, e.g. a canonical-grouping candidate in canonical_detect.py
    whose tracks aren't necessarily one version group yet. Undisplays each
    input, combines in normalized space (§8), redisplays once."""
    if not display_scores:
        return 0.0
    return _display(combine([_undisplay(s) for s in display_scores]))
