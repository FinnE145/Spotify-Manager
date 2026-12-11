"""AE1 §5.4: the scoring measurement, run on the production copy and nowhere else.

    venv/bin/python docs/everyone-settings-AE1/measure_scoring.py [--source data/prod-copy] [--out PATH]

Scores five libraries under three tenure candidates, each with the account's own
memberships half-value and with today's fixed one, and writes the percentile tables
and top-100 retention to a markdown file (docs/everyone-settings-AE1/scoring_measurement.md).

What it touches: it COPIES `account.db` and `catalog.db` from --source into a scratch
directory and works only on the copies, one fresh account file per library. It never
opens --source for writing, never calls Spotify, and writes no `score` row: it calls
scoring._version_horizons() (the real pipeline: inputs, saturation, bucket baselines,
shrinkage, the recent blend) with the inputs adjusted per candidate, and aggregates
songs with scoring.combine() exactly as scoring.song_scores() does.

The five libraries (spec §5.4):
  1. the owner's, as it is;
  2. the owner's with generations off;
  3. "likes and unlikes": generations off, memberships replaced by one Liked Songs
     playlist holding exactly the latest generation's tracks;
  4. "always likes": generations off, one Liked Songs playlist holding every track ever
     in any generation, deduplicated, each added at its first appearance, never removed;
  5. the owner's with other people's playlists off, generations on.

The three candidates (spec §5.2): (a) drop T and rescale the weights; (b) a
generation-free tenure for every account (the union of a version's membership intervals
in any counted playlist, in days; on the recent horizon the share of the 90-day window
covered); (c) (b) only where generations are off. (a) is reported for every library
though it is meant for generations-off accounts, so the tables can be compared.
"""

import argparse
import os
import shutil
import statistics
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

# The environment is set before the first project import, for the same reason
# tests/conftest.py does it: config.py reads it at import.
os.environ.setdefault("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:1/callback")
os.environ.setdefault("SYMR_SECRET_KEY", "measurement-only")

LIKED = "__liked__"
PERCENTILES = (10, 25, 50, 75, 90, 99)
BASE_WEIGHTS = {"R": 0.40, "M": 0.35, "T": 0.25}
NO_INFO_SHARE = 0.05  # spec §5.3: fewer than 5% of versions with M >= 2 means M carries no information


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=os.path.join(ROOT, "data", "prod-copy"))
    ap.add_argument("--out", default=os.path.join(HERE, "scoring_measurement.md"))
    return ap.parse_args()


# -- libraries -----------------------------------------------------------------------


def build_library(scratch, source, name):
    """A fresh account file for one library, built from the copy. Returns the account
    file's path."""
    accounts = os.path.join(scratch, "accounts")
    os.makedirs(accounts, exist_ok=True)
    path = os.path.join(accounts, "1.db")
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(path + suffix):
            os.remove(path + suffix)
    shutil.copy(os.path.join(source, "account.db"), path)
    return path


def shape_library(conn, number):
    """Applies library `number`'s change to the scratch account file."""
    latest = conn.execute("SELECT playlist_id FROM generation ORDER BY ordinal DESC LIMIT 1").fetchone()
    if number == 1:
        return
    if number == 5:
        # The copy predates the ownership columns, so the owner of a playlist is its
        # display name against the account's own. Collaborative is not stored: a
        # collaborative playlist someone else made is counted as theirs here, which
        # under-counts the owner's own and is noted in the report.
        me = conn.execute("SELECT spotify_user_name, spotify_user_id FROM spotify_app").fetchone()
        conn.execute(
            "UPDATE snapshot SET owner_id = CASE WHEN owner = ? THEN ? ELSE 'other:' || COALESCE(owner, '?') END, "
            "collaborative = 0",
            (me["spotify_user_name"], me["spotify_user_id"]),
        )
        conn.execute("DELETE FROM meta WHERE key = 'count_others_playlists'")
        return
    if number == 2:
        conn.execute("DELETE FROM generation")
        return
    # 3 and 4: one Liked Songs playlist replaces every membership.
    if number == 3:
        rows = conn.execute(
            "SELECT track_id, added_at FROM membership WHERE playlist_id = ? AND removed_at IS NULL",
            (latest["playlist_id"],),
        ).fetchall()
        liked = {r["track_id"]: r["added_at"] for r in rows}
    else:
        rows = conn.execute(
            "SELECT track_id, MIN(added_at) AS added_at FROM membership WHERE playlist_id IN "
            "(SELECT playlist_id FROM generation) GROUP BY track_id"
        ).fetchall()
        liked = {r["track_id"]: r["added_at"] for r in rows}
    conn.execute("DELETE FROM generation")
    conn.execute("DELETE FROM membership")
    conn.execute(
        "INSERT OR IGNORE INTO snapshot (playlist_id, name, owner, pulled_at) VALUES (?, 'Liked Songs', NULL, datetime('now'))",
        (LIKED,),
    )
    conn.executemany(
        "INSERT INTO membership (playlist_id, track_id, position, added_at, removed_at) VALUES (?, ?, ?, ?, NULL)",
        [(LIKED, t, i, a) for i, (t, a) in enumerate(liked.items())],
    )


LIBRARIES = {
    1: "the owner's library, as it is",
    2: "the owner's, generations off",
    3: "likes and unlikes (generations off; Liked Songs = the latest generation's tracks)",
    4: "always likes (generations off; Liked Songs = every track ever in a generation)",
    5: "the owner's, other people's playlists off (generations on)",
}


# -- inputs that depend on the candidate --------------------------------------------------


def interval_tenure(conn, now):
    """{version_id: (days_all_time, share_of_window)}: the union of the version's
    membership intervals over the counted memberships, in days, and the share of the
    90-day window it covers."""
    win_start = now - timedelta(days=90)
    spans = defaultdict(list)
    version_of = {r["track_id"]: r["version_id"] for r in conn.execute("SELECT track_id, version_id FROM track_group")}
    for r in conn.execute("SELECT track_id, added_at, removed_at FROM counted_membership WHERE added_at IS NOT NULL"):
        vid = version_of.get(r["track_id"])
        if vid is None:
            continue
        start = datetime.fromisoformat(r["added_at"])
        end = datetime.fromisoformat(r["removed_at"]) if r["removed_at"] else now
        if end > start:
            spans[vid].append((start, end))
    out = {}
    for vid, items in spans.items():
        items.sort()
        merged = []
        for s, e in items:
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        days = sum((e - s).total_seconds() for s, e in merged) / 86400
        covered = sum(max((min(e, now) - max(s, win_start)).total_seconds(), 0) for s, e in merged) / 86400
        out[vid] = (days, min(covered / 90, 1.0))
    return out


def run_candidate(scoring, conn, tenure_mode, k_mode, generations_on, constants):
    """Version scores (normalized, both horizons) for one candidate, plus the facts the
    report prints. `constants` carries the owner-derived scale factors."""
    now = datetime.now(timezone.utc)
    recent_ordinals = scoring._recent_ordinals(conn, now)
    original = scoring._fetch_version_inputs
    saved = (scoring.W_RATE, scoring.W_MEM, scoring.W_TEN, scoring.K_MEM, scoring.K_MEM_RECENT, scoring.K_TEN)
    tenure = interval_tenure(conn, now) if tenure_mode in ("b", "c") else {}
    use_interval = tenure_mode == "b" or (tenure_mode == "c" and not generations_on)
    facts = {}

    def patched(conn_, recent, now_, ordinals):
        rows = original(conn_, recent, now_, ordinals)
        if use_interval:
            for vid, row in rows.items():
                days, share = tenure.get(vid, (0.0, 0.0))
                row["T"] = share if recent else days
        if recent:
            m_pos = [r["M"] for r in rows.values() if r["M"] > 0]
            facts["recent_median_m"] = statistics.median(m_pos) if m_pos else None
        else:
            m_pos = [r["M"] for r in rows.values() if r["M"] > 0]
            facts["median_m"] = statistics.median(m_pos) if m_pos else None
            facts["share_m2"] = sum(1 for r in rows.values() if r["M"] >= 2) / max(len(rows), 1)
        return rows

    weights = dict(BASE_WEIGHTS)
    scoring._fetch_version_inputs = patched
    try:
        # A first pass, only to learn the library's medians (the patched fetch records them).
        original_horizons = scoring._version_horizons
        # The derived half-values need the medians before scoring, and the medians come from
        # the fetch, so fetch once up front with the constants as they are.
        patched(conn, False, now, recent_ordinals)
        patched(conn, True, now, recent_ordinals)
        drop = set()
        if tenure_mode == "a":
            drop.add("T")
        if k_mode == "derived":
            if facts["median_m"]:
                scoring.K_MEM = constants["scale_all"] * facts["median_m"]
            if facts.get("recent_median_m"):
                scoring.K_MEM_RECENT = constants["scale_recent"] * facts["recent_median_m"]
            if facts["share_m2"] < NO_INFO_SHARE:
                drop.add("M")
        if use_interval:
            scoring.K_TEN = constants["k_ten_days"]
        for term in drop:
            weights[term] = 0.0
        total = sum(weights.values())
        scoring.W_RATE, scoring.W_MEM, scoring.W_TEN = (weights[k] / total for k in ("R", "M", "T"))
        facts["dropped"] = sorted(drop)
        all_scores, recent_scores = original_horizons(conn, now, recent_ordinals)
    finally:
        scoring._fetch_version_inputs = original
        (scoring.W_RATE, scoring.W_MEM, scoring.W_TEN, scoring.K_MEM, scoring.K_MEM_RECENT, scoring.K_TEN) = saved
    return all_scores, recent_scores, facts


def song_top(scoring, conn, version_scores, n=100):
    """The top `n` song ids by all-time score, aggregated like scoring.song_scores()."""
    by_song = defaultdict(set)
    for r in conn.execute("SELECT DISTINCT song_id, version_id FROM track_group WHERE song_id IS NOT NULL"):
        by_song[r["song_id"]].add(r["version_id"])
    scores = {
        sid: scoring._display(scoring.combine([version_scores[v] for v in versions if v in version_scores]))
        for sid, versions in by_song.items()
    }
    return [sid for sid, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def percentiles(values):
    values = sorted(values)
    out = []
    for p in PERCENTILES:
        out.append(values[min(int(len(values) * p / 100), len(values) - 1)])
    out.append(values[-1])
    return out


def fmt(values):
    return " | ".join(f"{v:.1f}" for v in values)


# -- main ---------------------------------------------------------------------------------


def main():
    args = parse_args()
    source = os.path.abspath(args.source)
    for name in ("account.db", "catalog.db"):
        if not os.path.exists(os.path.join(source, name)):
            sys.exit(f"{source}/{name} is missing: run the production copy first")

    scratch = tempfile.mkdtemp(prefix="symr-AE1-measure-", dir=os.path.join(ROOT, "data"))
    os.chmod(scratch, 0o700)
    shutil.copy(os.path.join(source, "catalog.db"), os.path.join(scratch, "catalog.db"))
    os.environ["SYMR_CATALOG_DB"] = os.path.join(scratch, "catalog.db")
    os.environ["SYMR_ACCOUNTS_DIR"] = os.path.join(scratch, "accounts")
    os.environ["SYMR_AUTH_DB"] = os.path.join(scratch, "auth.db")
    sys.path.insert(0, ROOT)
    import db
    import scoring

    lines = ["# AE1 scoring measurement", "",
             f"Run {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} on the production copy "
             "(`measure_scoring.py`). Percentiles are over every version group's score; "
             "retention is how many of the owner's top 100 songs today (library 1, today's algorithm, "
             "fixed half-values) are in that candidate's top 100.", ""]

    # Production's own materialized scores, as the copy holds them: what the owner sees today.
    shutil.copy(os.path.join(source, "account.db"), os.path.join(scratch, "prod.db"))
    import sqlite3
    prod = sqlite3.connect(os.path.join(scratch, "prod.db"))
    prod_all = [r[0] for r in prod.execute("SELECT all_time FROM score WHERE tier = 'version'")]
    prod_recent = [r[0] for r in prod.execute("SELECT recent FROM score WHERE tier = 'version'")]
    prod.close()

    results = []
    baseline_top = None
    constants = {}
    for number in (1, 2, 3, 4, 5):
        path = build_library(scratch, source, number)
        conn = db.connect(1)
        shape_library(conn, number)
        conn.commit()
        generations_on = conn.execute("SELECT COUNT(*) FROM generation").fetchone()[0] > 0

        if number == 1:
            # The owner-derived constants (spec §5.2/§5.3): the scale that makes the owner's
            # median memberships land on today's 4.0 and 1.0, and the day-count half-value
            # that makes the interval tenure's median land where today's does.
            _, _, f = run_candidate(scoring, conn, "today", "fixed", True, {})
            constants["scale_all"] = scoring.K_MEM / f["median_m"]
            constants["scale_recent"] = scoring.K_MEM_RECENT / (f["recent_median_m"] or 1.0)
            now = datetime.now(timezone.utc)
            new_t = [d for d, _ in interval_tenure(conn, now).values() if d > 0]
            old_t = [r[0] for r in conn.execute(
                "SELECT COUNT(DISTINCT ordinal) FROM generation_presence GROUP BY version_id")]
            constants["k_ten_days"] = statistics.median(new_t) * scoring.K_TEN / statistics.median(old_t)
            lines += [
                "## Derived constants (from library 1)", "",
                f"- median live memberships over versions with at least one: {f['median_m']} "
                f"(all-time), {f['recent_median_m']} (recent) -> scale {constants['scale_all']:.3f} / "
                f"{constants['scale_recent']:.3f}, so K_MEM = {constants['scale_all']:.3f} x median.",
                f"- median interval tenure {statistics.median(new_t):.1f} days vs median generations "
                f"{statistics.median(old_t)} -> K_TEN in days = {constants['k_ten_days']:.1f}.",
                f"- versions with M >= 2: {f['share_m2'] * 100:.1f}% (library 1).", "",
                "## Production's materialized version scores (the copy's `score` table)", "",
                "| horizon | " + " | ".join(f"p{p}" for p in PERCENTILES) + " | max |",
                "|---|" + "---|" * (len(PERCENTILES) + 1),
                f"| all-time | {fmt(percentiles(prod_all))} |",
                f"| recent | {fmt(percentiles(prod_recent))} |", "",
            ]

        lines += [f"## Library {number}: {LIBRARIES[number]}", ""]
        versions = conn.execute("SELECT COUNT(DISTINCT version_id) FROM track_group").fetchone()[0]
        lines += [f"{versions:,} version groups; generations {'on' if generations_on else 'off'}.", "",
                  "| tenure | half-value | M dropped | horizon | " + " | ".join(f"p{p}" for p in PERCENTILES)
                  + " | max | top-100 kept |",
                  "|---|---|---|---|" + "---|" * (len(PERCENTILES) + 2)]
        for tenure_mode in ("today", "a", "b", "c"):
            for k_mode in ("fixed", "derived"):
                if tenure_mode == "today" and not generations_on:
                    continue
                all_s, rec_s, f = run_candidate(scoring, conn, tenure_mode, k_mode, generations_on, constants)
                top = song_top(scoring, conn, all_s)
                if number == 1 and tenure_mode == "today" and k_mode == "fixed":
                    baseline_top = top
                kept = len(set(top) & set(baseline_top)) if baseline_top else None
                dropped = ",".join(f["dropped"]) or "-"
                for horizon, scores in (("all-time", all_s), ("recent", rec_s)):
                    shown = [scoring._display(v) for v in scores.values()]
                    lines.append(
                        f"| {tenure_mode} | {k_mode} | {dropped} | {horizon} | {fmt(percentiles(shown))} | "
                        f"{kept if horizon == 'all-time' else ''} |"
                    )
        lines.append("")
        conn.close()

    lines += ["## Notes", "",
              "- Library 5 reads each playlist's owner from its display name (the copy predates `owner_id`), "
              "and `collaborative` is not stored, so a collaborative playlist someone else made counts as theirs.",
              "- `today` is the current algorithm; it exists only for libraries with generations on. "
              "(c) equals today's on those, and equals (b) on generations-off libraries.",
              "- Subtier (recording/release/track) own-scores are not part of this measurement: they blend "
              "at 0.05 and only break ties between tracks of one version.", ""]
    with open(args.out, "w") as handle:
        handle.write("\n".join(lines))
    shutil.rmtree(scratch)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
