"""AE1 §5 exploration: how well can a score WITHOUT generations reproduce the owner's score WITH them?

    venv/bin/python docs/everyone-settings-AE1/explore_scoring.py [--source data/prod-copy] [--cache PATH]
                                                                  [--out PATH]

Companion to measure_scoring.py (which scores the spec's three tenure candidates). This one is the
open-ended part: many alternative formulas, each scored on the whole production copy and compared with
the owner's CURRENT version scores (library 1 under today's algorithm, recomputed here at the same
instant, so clock drift is not part of any difference).

Same safety as measure_scoring.py: it copies the production copy into a scratch directory, never opens
the source for writing, never calls Spotify and writes no `score` row. Candidates are computed from
per-version features gathered once per library and cached (--cache), so trying a new formula costs
seconds, not a re-read of the database.

Libraries (as in measure_scoring.py): 1 the owner's as is, 2 generations off, 3 likes-and-unlikes,
4 always-likes, 5 other people's playlists off. The target is always library 1's current score.
"""

import argparse
import os
import pickle
import shutil
import statistics
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

os.environ.setdefault("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:1/callback")
os.environ.setdefault("SYMR_SECRET_KEY", "measurement-only")

BANDS = [(0, 5), (5, 10), (10, 20), (20, 35), (35, 50), (50, 70), (70, 101)]
WINDOW_DAYS = 90


# -- gathering ------------------------------------------------------------------------


def _day(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() / 86400


def collect(scoring, conn, now):
    """{version_id: features} for one library, both horizons' inputs plus the generation-free
    facts the candidates draw on."""
    recent_ordinals = scoring._recent_ordinals(conn, now)
    all_rows = scoring._fetch_version_inputs(conn, False, now, recent_ordinals)
    rec_rows = scoring._fetch_version_inputs(conn, True, now, recent_ordinals)
    feats = {}
    for vid, r in all_rows.items():
        q = rec_rows[vid]
        feats[vid] = {
            "W": r["W"], "M": r["M"], "Tg": r["T"], "R": r["R"], "bucket": r["bucket"],
            "Wr": q["W"], "Mr": q["M"], "Tgr": q["T"], "Rr": q["R"],
        }
    now_d = now.timestamp() / 86400
    win_d = now_d - WINDOW_DAYS

    version_of = {r["track_id"]: r["version_id"] for r in conn.execute("SELECT track_id, version_id FROM track_group")}
    spans = defaultdict(list)
    for r in conn.execute("SELECT track_id, playlist_id, added_at, removed_at FROM counted_membership"):
        vid = version_of.get(r["track_id"])
        if vid is None or r["added_at"] is None:
            continue
        s = _day(r["added_at"])
        e = _day(r["removed_at"]) if r["removed_at"] else now_d
        spans[vid].append((s, max(e, s), r["playlist_id"], r["removed_at"] is None))
    for vid, f in feats.items():
        items = spans.get(vid, [])
        f.update(n_ever=len(items), n_pl=len({i[2] for i in items}), n_pl1=0, n_ever1=0, n_pl_r=0, n_pl1r=0, union=0.0, win_share=0.0,
                 longest=0.0, age=0.0, oldest_live=0.0, ongoing=0.0, live_union=0.0)
        # "Beyond the first": a track held in one place only says nothing about being kept.
        f["n_pl1"] = max(f["n_pl"] - 1, 0)
        f["n_ever1"] = max(f["n_ever"] - 1, 0)
        f["n_pl_r"] = len({i[2] for i in items if i[0] >= win_d})
        f["n_pl1r"] = max(f["n_pl_r"] - 1, 0)
        if not items:
            continue
        ordered = sorted(items)
        merged = []
        for s, e, _p, live in ordered:
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
                merged[-1][2] = merged[-1][2] or live
            else:
                merged.append([s, e, live])
        f["union"] = sum(e - s for s, e, _ in merged)
        f["win_share"] = min(sum(max(min(e, now_d) - max(s, win_d), 0) for s, e, _ in merged) / WINDOW_DAYS, 1.0)
        f["longest"] = max(e - s for s, e, _ in merged)
        f["age"] = now_d - ordered[0][0]
        live_starts = [s for s, _e, _p, live in ordered if live]
        f["oldest_live"] = (now_d - min(live_starts)) if live_starts else 0.0
        ongoing = [s for s, e, live in merged if live]
        f["ongoing"] = (now_d - min(ongoing)) if ongoing else 0.0
        f["live_union"] = sum(e - s for s, e, live in merged if live)

    win_iso = datetime.fromtimestamp(win_d * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    year_iso = datetime.fromtimestamp((now_d - 365) * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    weight = scoring._PLAY_WEIGHT_SQL
    plays = conn.execute(f"""
        SELECT tg.version_id AS v, COUNT(*) AS n, COUNT(DISTINCT substr(p.ts, 1, 7)) AS months,
               MIN(p.ts) AS first, MAX(p.ts) AS last,
               SUM(CASE WHEN p.ts >= ? THEN {weight} ELSE 0 END) AS w365,
               COUNT(DISTINCT CASE WHEN p.ts >= ? THEN substr(p.ts, 1, 7) END) AS months_recent
        FROM play p JOIN played_uri_track x ON x.uri = p.spotify_track_uri
        JOIN track t ON t.track_id = x.track_id JOIN track_group tg ON tg.track_id = t.track_id
        GROUP BY tg.version_id""", (year_iso, win_iso)).fetchall()
    for f in feats.values():
        f.update(n_plays=0, months=0, play_span=0.0, w365=0.0, months_recent=0, since_last=9999.0)
    for r in plays:
        f = feats[r["v"]]
        f.update(n_plays=r["n"], months=r["months"], w365=r["w365"], months_recent=r["months_recent"],
                 play_span=_day(r["last"]) - _day(r["first"]), since_last=now_d - _day(r["last"]))
    by_song = defaultdict(set)
    for r in conn.execute("SELECT DISTINCT song_id, version_id FROM track_group WHERE song_id IS NOT NULL"):
        by_song[r["song_id"]].add(r["version_id"])
    return feats, {k: sorted(v) for k, v in by_song.items()}


def gather(source, cache):
    if cache and os.path.exists(cache):
        with open(cache, "rb") as handle:
            return pickle.load(handle)
    import measure_scoring as ms

    scratch = tempfile.mkdtemp(prefix="symr-AE1-explore-", dir=os.path.join(ROOT, "data"))
    os.chmod(scratch, 0o700)
    shutil.copy(os.path.join(source, "catalog.db"), os.path.join(scratch, "catalog.db"))
    os.environ["SYMR_CATALOG_DB"] = os.path.join(scratch, "catalog.db")
    os.environ["SYMR_ACCOUNTS_DIR"] = os.path.join(scratch, "accounts")
    os.environ["SYMR_AUTH_DB"] = os.path.join(scratch, "auth.db")
    sys.path.insert(0, ROOT)
    import db
    import scoring

    now = datetime.now(timezone.utc)
    data = {"libs": {}, "now": now}
    for number in (1, 2, 3, 4, 5):
        ms.build_library(scratch, source, number)
        conn = db.connect(1)
        ms.shape_library(conn, number)
        conn.commit()
        feats, by_song = collect(scoring, conn, now)
        data["libs"][number] = feats
        data["by_song"] = by_song
        if number == 1:
            # The target: today's algorithm, exactly, at this instant.
            ro = scoring._recent_ordinals(conn, now)
            a, r = scoring._version_horizons(conn, now, ro)
            data["target_all"], data["target_recent"] = a, r
        conn.close()
        print(f"library {number}: {len(feats):,} versions", flush=True)
    shutil.rmtree(scratch)
    if cache:
        with open(cache, "wb") as handle:
            pickle.dump(data, handle)
    return data


# -- scoring a candidate ----------------------------------------------------------------

K_SHRINK, K_SHRINK_RECENT, SHRINK_MAX, BLEND, SCALE, GAMMA, P_AGG = 3.0, 1.0, 0.5, 0.15, 100.0, 0.5, 2.5

# How each input is read for a horizon: (all-time key, recent key). A candidate names its third
# input by one of these; None means that input has no recent analogue here.
INPUTS = {
    "R": ("R", "Rr"), "M": ("M", "Mr"), "Tg": ("Tg", "Tgr"),
    "union": ("union", "win_share"), "age": ("age", None), "oldest_live": ("oldest_live", None),
    "ongoing": ("ongoing", None), "longest": ("longest", None), "live_union": ("live_union", None),
    "n_ever": ("n_ever", None), "n_pl1": ("n_pl1", "n_pl1r"), "n_ever1": ("n_ever1", None), "n_pl": ("n_pl", "n_pl_r"), "months": ("months", "months_recent"),
    "play_span": ("play_span", None), "w365": ("w365", None), "W": ("W", "Wr"), "n_plays": ("n_plays", None),
    "since_last": ("since_last", None),
}


def sat(x, k):
    return x / (x + k)


def bucket_of(f, mode):
    if mode == "gen":
        return f["bucket"]
    if mode == "two":
        return "B" if f["M"] > 0 else "A"
    if mode == "ever":
        return "C" if f["n_ever"] > 0 else "A"
    if mode == "ever3":
        return "C" if f["n_pl"] >= 2 else ("B" if f["n_ever"] > 0 else "A")
    if mode == "one":
        return "A"
    raise ValueError(mode)


def score_horizon(feats, cand, recent):
    """Normalized version scores for one horizon; None if a term has no recent analogue."""
    terms = {n: (w, k) for n, (w, k, kr) in cand["terms"].items() if w > 0}
    ks = {n: (kr if recent else k) for n, (w, k, kr) in cand["terms"].items()}
    idx = 1 if recent else 0
    keys = {}
    for n in terms:
        key = INPUTS[n][idx]
        if key is None:
            return None
        keys[n] = key
    wsum = sum(w for w, _ in terms.values())
    raw, bucket = {}, {}
    for vid, f in feats.items():
        raw[vid] = sum(w / wsum * sat(f[keys[n]], ks[n]) for n, (w, _k) in terms.items())
        bucket[vid] = bucket_of(f, cand.get("bucket", "gen"))
    base = {}
    for b in set(bucket.values()):
        members = [feats[v] for v in bucket if bucket[v] == b]
        base[b] = sum(w / wsum * sat(statistics.median([m[keys[n]] for m in members]), ks[n]) for n, (w, _k) in terms.items())
    k_shrink = K_SHRINK_RECENT if recent else K_SHRINK
    wkey = "Wr" if recent else "W"
    out = {}
    for vid, f in feats.items():
        pull = min(k_shrink / (f[wkey] + k_shrink), SHRINK_MAX)
        out[vid] = raw[vid] + pull * (base[bucket[vid]] - raw[vid])
    return out


def score_candidate(feats, cand):
    a = score_horizon(feats, cand, False)
    r = score_horizon(feats, cand, True)
    if r is not None:
        r = {v: (1 - BLEND) * r[v] + BLEND * a[v] for v in a}
    return a, r


def disp(x):
    return SCALE * (max(x, 0.0) ** GAMMA)


def combine(scores):
    peak = max(scores) or 1.0
    tail = [max(s / peak, 1.0) for s in scores]
    total = sum(tail)
    return (sum(tail[i] * scores[i] ** P_AGG for i in range(len(scores))) / total) ** (1 / P_AGG)


# -- comparison ---------------------------------------------------------------------------


def ranks(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for t in range(i, j + 1):
            out[order[t]] = (i + j) / 2
        i = j + 1
    return out


def spearman(a, b):
    ra, rb = ranks(a), ranks(b)
    n = len(a)
    ma, mb = sum(ra) / n, sum(rb) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra)
    vb = sum((y - mb) ** 2 for y in rb)
    return cov / (va * vb) ** 0.5 if va and vb else 0.0


def song_map(by_song, version_scores):
    return {s: combine([version_scores[v] for v in vs]) for s, vs in by_song.items()}


def top(scores, n):
    return {k for k, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:n]}


def compare(target, cand_scores, by_song, tsong=None):
    """Metrics of candidate vs target, both {version_id: normalized score}."""
    vids = sorted(target)
    t = [disp(target[v]) for v in vids]
    c = [disp(cand_scores[v]) for v in vids]
    d = [ci - ti for ci, ti in zip(c, t)]
    out = {"sp": spearman(t, c)}
    hi = [i for i, x in enumerate(t) if x >= 50]
    lo = [i for i, x in enumerate(t) if x < 20]
    mid = [i for i, x in enumerate(t) if 20 <= x < 50]
    top1k = sorted(range(len(t)), key=lambda i: -t[i])[:1000]
    out["sp_top1k"] = spearman([t[i] for i in top1k], [c[i] for i in top1k])
    for name, sel in (("hi", hi), ("mid", mid), ("lo", lo)):
        out[f"mae_{name}"] = sum(abs(d[i]) for i in sel) / max(len(sel), 1)
        out[f"bias_{name}"] = statistics.median([d[i] for i in sel]) if sel else 0.0
    tv = dict(zip(vids, t))
    cv = dict(zip(vids, c))
    for n in (100, 500, 1000):
        out[f"v{n}"] = len(top(tv, n) & top(cv, n)) / n * 100
    if tsong is None:
        tsong = song_map(by_song, target)
    csong = song_map(by_song, cand_scores)
    for n in (100, 500):
        out[f"s{n}"] = len(top(tsong, n) & top(csong, n)) / n * 100
    out["big"] = sum(1 for x in d if abs(x) > 5) / len(d) * 100
    bands = []
    for lo_b, hi_b in BANDS:
        sel = [i for i, x in enumerate(t) if lo_b <= x < hi_b]
        if sel:
            diffs = sorted(d[i] for i in sel)
            bands.append((lo_b, hi_b, len(sel), statistics.median(diffs), sum(abs(x) for x in diffs) / len(sel),
                          diffs[int(len(diffs) * 0.1)], diffs[min(int(len(diffs) * 0.9), len(diffs) - 1)]))
    out["bands"] = bands
    return out


def loss(m):
    """What the fits minimise, in display points: the three score bands count equally (so the bulk of
    low scores cannot drown the top), the top 1,000's order counts for 100 points per unit of rank
    correlation, and the top 100's membership for a tenth of a point per version lost."""
    return (m["mae_hi"] + m["mae_mid"] + m["mae_lo"] + 100 * (1 - m["sp_top1k"]) + (100 - m["v100"]) / 10)


# -- fitting --------------------------------------------------------------------------------


def fit(feats, target, by_song, cand, free, rounds=4, tsong=None, max_sweeps=12):
    """Coordinate descent on the named parameters of `cand`: ('w', term) or ('k', term). Multiplicative
    steps, shrinking. Deterministic."""
    best = _copy(cand)
    best_loss = loss(compare(target, score_horizon(feats, best, False), by_song, tsong))
    step = 1.6
    for _ in range(rounds):
        improved, sweeps = True, 0
        while improved and sweeps < max_sweeps:
            improved, sweeps = False, sweeps + 1
            for kind, term in free:
                for mult in (step, 1 / step):
                    trial = _copy(best)
                    w, k, kr = trial["terms"][term]
                    if kind == "w":
                        w = max(w * mult, 1e-4)
                    else:
                        k, kr = k * mult, kr * mult
                    trial["terms"][term] = (w, k, kr)
                    value = loss(compare(target, score_horizon(feats, trial, False), by_song, tsong))
                    if value < best_loss - 1e-3:
                        best, best_loss, improved = trial, value, True
        step = step ** 0.5
    return best, best_loss


def _copy(cand):
    return {**cand, "terms": dict(cand["terms"])}


def normalised(cand):
    total = sum(w for w, _k, _kr in cand["terms"].values())
    return {n: round(w / total, 3) for n, (w, _k, _kr) in cand["terms"].items()}


# -- the report ------------------------------------------------------------------------------


def swap_candidate(name, k_w, bucket, weights=(0.40, 0.35, 0.25), k_r=0.5, k_m=4.0, k_w_recent=None):
    """Today's formula with the generation count T replaced by total weighted plays W."""
    return {"name": name, "bucket": bucket, "terms": {
        "R": (weights[0], k_r, k_r), "M": (weights[1], k_m, 1.0),
        "W": (weights[2], k_w, k_w if k_w_recent is None else k_w_recent)}}


def plain(name, x=None, k=None, kr=None, weights=(0.40, 0.35, 0.25), bucket="two"):
    terms = {"R": (weights[0], 0.5, 0.5), "M": (weights[1], 4.0, 1.0)}
    if x:
        terms[x] = (weights[2], k, k if kr is None else kr)
    return {"name": name, "bucket": bucket, "terms": terms}


CANDIDATES = [
    plain("naive: T = 0, weights kept", x="Tg", k=2.0, kr=0.25),
    plain("(a) drop T, weights rescaled"),
    plain("(a) drop T, baseline by playlists held", bucket="ever3"),
    plain("(b) union of membership intervals, K=1177 d", x="union", k=1177.0, kr=0.25),
    plain("age since first added, K=1000 d", x="age", k=1000.0),
    plain("playlists beyond the first, K=2", x="n_pl1", k=2.0, kr=1.0),
    plain("total weighted plays, K=20", x="W", k=20.0, kr=20.0),
    swap_candidate("T replaced by total plays (K=20), baseline by playlists held", 20.0, "ever3", k_w_recent=20.0),
    swap_candidate("T replaced by total plays (K=30), baseline by playlists held", 30.0, "ever3", k_w_recent=30.0),
]


def fmt_row(name, lib, m):
    return (f"| {name} | {lib} | {m['sp']:.3f} | {m['sp_top1k']:.3f} | {m['mae_hi']:.1f} | {m['mae_mid']:.1f} | "
            f"{m['mae_lo']:.1f} | {m['bias_hi']:+.1f} | {m['bias_mid']:+.1f} | {m['v100']:.0f} | {m['v500']:.0f} | "
            f"{m['s100']:.0f} | {m['s500']:.0f} | {m['big']:.1f} |")


TABLE_HEAD = ("| candidate | lib | rank corr, all | rank corr, top 1,000 | error, target >= 50 | error, 20 to 50 | "
              "error, < 20 | bias, >= 50 | bias, 20 to 50 | top 100 kept (versions) | top 500 | top 100 (songs) | "
              "top 500 (songs) | moved > 5 points (%) |\n|" + "---|" * 14)


def derived_for(feats, candidate):
    """A candidate with the account-derived memberships half-value (spec 5.3) and the
    no-information rule applied to M, as it would run on this library."""
    c = _copy(candidate)
    members = [f["M"] for f in feats.values() if f["M"] > 0]
    share_m2 = sum(1 for f in feats.values() if f["M"] >= 2) / len(feats)
    if "M" in c["terms"]:
        if share_m2 < 0.05:
            c["terms"].pop("M")
        elif members:
            w, _k, kr = c["terms"]["M"]
            c["terms"]["M"] = (w, statistics.median(members) / 0.75, kr)
    return c


def report(data, out_path):
    target, target_recent, by_song = data["target_all"], data["target_recent"], data["by_song"]
    tsong = song_map(by_song, target)
    tsong_r = song_map(by_song, target_recent)
    lines = ["# AE1 scoring exploration", "",
             f"Run {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} on the production copy, "
             "`explore_scoring.py`. Target: the owner's current version scores (generations on, today's algorithm). "
             "Libraries: 2 = generations off, 3 = likes and unlikes, 4 = always likes, 5 = other people's playlists off "
             "(spec 5.4). Errors are display points (mean absolute difference from the target) within the target's "
             "score band; bias is the median signed difference; `top N kept` is overlap with the target's top N.", "",
             "## All-time horizon", "", TABLE_HEAD]
    for cand in CANDIDATES:
        for lib in (2, 5, 4, 3):
            c = derived_for(data["libs"][lib], cand)
            a, _ = score_candidate(data["libs"][lib], c)
            lines.append(fmt_row(cand["name"], lib, compare(target, a, by_song, tsong)))
    lines += ["", "## Recent horizon (library 2)", "", TABLE_HEAD]
    for cand in CANDIDATES:
        c = derived_for(data["libs"][2], cand)
        _, r = score_candidate(data["libs"][2], c)
        if r is None:
            continue
        lines.append(fmt_row(cand["name"], 2, compare(target_recent, r, by_song, tsong_r)))

    pick = CANDIDATES[-2]
    lines += ["", f"## Where it differs: {pick['name']}, library 2, all-time", "",
              "| target score | versions | median change | mean abs change | 10th pct | 90th pct |", "|---|---|---|---|---|---|"]
    c = derived_for(data["libs"][2], pick)
    a, _ = score_candidate(data["libs"][2], c)
    m = compare(target, a, by_song, tsong)
    for lo, hi, n, med, mae, p10, p90 in m["bands"]:
        lines.append(f"| {lo} to {min(hi, 100)} | {n:,} | {med:+.1f} | {mae:.1f} | {p10:+.1f} | {p90:+.1f} |")
    feats = data["libs"][1]
    groups = defaultdict(list)
    for vid, t in target.items():
        if disp(t) >= 50:
            groups[min(int(feats[vid]["Tg"]), 4)].append(disp(a[vid]) - disp(t))
    lines += ["", "Versions the owner scores 50 or more, by how many generations they were in:", "",
              "| generations | versions | median change | mean abs change |", "|---|---|---|---|"]
    for g in sorted(groups):
        d = groups[g]
        label = f"{g}+" if g == 4 else str(g)
        lines.append(f"| {label} | {len(d):,} | {statistics.median(d):+.1f} | {sum(abs(x) for x in d) / len(d):.1f} |")
    movers = sorted(target, key=lambda v: -abs(disp(a[v]) - disp(target[v])))[:10]
    lines += ["", "Ten largest changes (version ids only):", "", "| version | target | candidate | generations | live memberships | weighted plays |", "|---|---|---|---|---|---|"]
    for v in movers:
        f = feats[v]
        lines.append(f"| {v} | {disp(target[v]):.1f} | {disp(a[v]):.1f} | {int(f['Tg'])} | {f['M']} | {f['W']:.1f} |")
    with open(out_path, "w") as handle:
        handle.write("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=os.path.join(ROOT, "data", "prod-copy"))
    ap.add_argument("--cache", default=None)
    ap.add_argument("--out", default=os.path.join(HERE, "scoring_exploration.md"))
    args = ap.parse_args()
    report(gather(os.path.abspath(args.source), args.cache), args.out)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
