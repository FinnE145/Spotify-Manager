"""AE2: how a looser auto-group would score against the owner's own groupings, run on the
production copy and nowhere else.

    venv/bin/python docs/everyone-settings-AE2/measure_autogroup.py [--source data/prod-copy]

What it touches: it COPIES `account.db` and `catalog.db` from --source into a scratch
directory under data/ and opens only the copies. It never opens --source for writing,
never calls Spotify, and writes nothing to either copy (the one write a connection can
make, ensure_track_groups, is not called). Two outputs:

  docs/everyone-settings-AE2/autogroup_measurement.md  -- counts only, no names (public repo)
  data/ae2-measure/<rule>.md                            -- every disagreement, with track
                                                            names (gitignored, agent-local)

The owner's judgement is read in two sets of pairs, kept apart because they mean
different things:

  own   every pair inside each of the owner's own grouping decisions (2,991 on the copy).
        These are the groupings the owner made that today's auto-group did not already
        agree with when AB2b migrated (its §9.7 deleted the ones it did).
  auto  every pair inside today's auto decisions. The owner never contradicted these, so
        they read as agreement, but the owner may never have looked at them.

For each pair the owner's answer at each tier is today's built state (`track_group`),
which is what the owner sees. A rule's answer is its partition of the catalog, with a
track it does not group a singleton -- which is what a new account with no decisions of
its own would see. Pairs whose tracks share no artist (cross-artist candidates) stay
manual whatever the rule (owner's call, AE2 planning), so they are counted and set aside.

The rules:
  strict    today's auto_group_closable: every pair same ISRC, length, explicit flag and
            full normalized title; one song, version and recording, release by album.
  nosuffix  strict without the title-suffix requirement (same base title only).
  prefill   detection's own four-tier guess (the review queue's pre-filled labels) over
            every same-artist candidate group, with no saved state behind it.
  prefill_known  prefill only over candidate groups whose every track has a suffix
            detection understands (base or recording class); others stay unclaimed.
"""

import argparse
import os
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import combinations

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

os.environ.setdefault("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:1/callback")
os.environ.setdefault("SYMR_SECRET_KEY", "measurement-only")

TIERS = ("song", "version", "recording", "release")
TUNE_FLAGS = ("isrc_song", "tolerance", "same_suffix", "long_gap", "generic")


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=os.path.join(ROOT, "data", "prod-copy"))
    ap.add_argument("--out", default=os.path.join(HERE, "autogroup_measurement.md"))
    ap.add_argument("--detail", default=os.path.join(ROOT, "data", "ae2-measure"))
    return ap.parse_args()


def pair(a, b):
    return (a, b) if a < b else (b, a)


# -- rules: each returns {track_id: {tier: label}} for the tracks it groups ----------------


def rule_strict(cd, tracks, components, pair_fn=None):
    pair_fn = pair_fn or cd._auto_group_pair
    labels = {}
    for n, comp in enumerate(components):
        ids = sorted(comp)
        if all(pair_fn(tracks, a, b) for a, b in combinations(ids, 2)):
            for tid in ids:
                labels[tid] = {
                    "song": f"s{n}", "version": f"s{n}", "recording": f"s{n}",
                    "release": f"s{n}:{tracks[tid]['album_norm']}",
                }
    return labels


def rule_nosuffix(cd, tracks, components):
    def fn(t, a, b):
        return bool(cd._same_recording_identity(t, a, b) and t[a]["base"] == t[b]["base"])
    return rule_strict(cd, tracks, components, fn)


def rule_prefill(cd, tracks, components, known_only=False):
    labels = {}
    for n, comp in enumerate(components):
        ids = sorted(comp)
        if known_only and any(tracks[t]["suffix_class"] not in ("base", "recording") for t in ids):
            continue
        for tid, lab in cd._prefill_labels(ids, tracks).items():
            labels[tid] = {tier: f"p{n}:{lab[tier]}" for tier in TIERS}
    return labels


GENERIC_TITLES = {"intro", "outro", "interlude", "skit", "prelude", "untitled"}
LONG_GAP_MS = 15000  # a "sounds the same" pair whose lengths differ by more is a different cut
SAME_SUFFIX_MS = 10000


def prefill_tuned(cd, ids, tracks, flags):
    """detection's _prefill_labels with the candidate fixes the owner's 43 differing groups
    suggest, each behind a flag so it can be measured alone:

      isrc_song    same ISRC is the same song even without a shared primary artist
                   (a soundtrack credited to the composer on one release, the singer on another)
      tolerance    same ISRC within 5s (not 2s) is still the same recording
      same_suffix  the identical suffix on both (two releases of "1947 Version") is one
                   version, within SAME_SUFFIX_MS
      long_gap     base/recording-class tracks share a version only within LONG_GAP_MS
                   (an extended cut, a single edit, a live album with no "live" in the title)
      generic      a generic title (Intro, Outro, ...) is one song only by recording identity
    """
    labels = {tid: {} for tid in ids}
    counter = cd._Counter()

    def dur_close(a, b, limit):
        da, db_ = tracks[a]["duration_ms"], tracks[b]["duration_ms"]
        return da is not None and db_ is not None and abs(da - db_) <= limit

    def same_isrc(a, b):
        return bool(tracks[a]["isrc"] and tracks[a]["isrc"] == tracks[b]["isrc"])

    def same_song(a, b):
        if "generic" in flags and tracks[a]["base"] in GENERIC_TITLES:
            return cd._same_recording_identity(tracks, a, b)
        if "isrc_song" in flags and same_isrc(a, b):
            return True
        return bool(tracks[a]["primary_ids"] & tracks[b]["primary_ids"])

    def shares(a, b):
        if not (tracks[a]["suffix_class"] in ("base", "recording")
                and tracks[b]["suffix_class"] in ("base", "recording")):
            return False
        return "long_gap" not in flags or dur_close(a, b, LONG_GAP_MS)

    def same_version(a, b):
        if cd._same_recording(tracks, a, b) or cd._same_release(tracks, a, b):
            return True
        if cd._clean_explicit_pair(tracks, a, b):
            return True
        if ("same_suffix" in flags and tracks[a]["suffix_norm"]
                and tracks[a]["suffix_norm"] == tracks[b]["suffix_norm"]
                and dur_close(a, b, SAME_SUFFIX_MS)):
            return True
        return shares(a, b)

    def same_rec(a, b):
        return cd._same_recording(tracks, a, b) or cd._same_release(tracks, a, b)

    for song in cd._group_by_rule(ids, same_song):
        sl = counter.label("song")
        for tid in song:
            labels[tid]["song"] = sl
        for ver in cd._group_by_rule(song, same_version):
            vl = counter.label("version")
            for tid in ver:
                labels[tid]["version"] = vl
            for rec in cd._group_by_rule(ver, same_rec):
                rl = counter.label("recording")
                for tid in rec:
                    labels[tid]["recording"] = rl
                for rel in cd._group_by_rule(rec, lambda a, b: cd._same_release(tracks, a, b)):
                    el = counter.label("release")
                    for tid in rel:
                        labels[tid]["release"] = el
    return labels


def rule_tuned(cd, tracks, components, flags):
    saved = cd._DURATION_TOLERANCE_MS
    if "tolerance" in flags:
        cd._DURATION_TOLERANCE_MS = 5000
    try:
        labels = {}
        for n, comp in enumerate(components):
            for tid, lab in prefill_tuned(cd, sorted(comp), tracks, flags).items():
                labels[tid] = {tier: f"t{n}:{lab[tier]}" for tier in TIERS}
        return labels
    finally:
        cd._DURATION_TOLERANCE_MS = saved


# -- comparison --------------------------------------------------------------------


def same(labels, a, b, tier):
    la, lb = labels.get(a), labels.get(b)
    return bool(la and lb and la[tier] == lb[tier])


def compare(rule_labels, owner, judged_pairs):
    """Per tier: agree, wrong merge (rule together, owner apart), missed merge (rule apart,
    owner together). Returns the counts and the disagreeing (pair, tier, kind) list."""
    counts = {t: Counter() for t in TIERS}
    bad = []
    for a, b in judged_pairs:
        for tier in TIERS:
            r, o = same(rule_labels, a, b, tier), same(owner, a, b, tier)
            if r == o:
                counts[tier]["agree"] += 1
            else:
                kind = "wrong_merge" if r else "missed_merge"
                counts[tier][kind] += 1
                bad.append(((a, b), tier, kind))
    return counts, bad


def category(tracks, a, b, tier, kind):
    ta, tb = tracks[a], tracks[b]
    classes = "/".join(sorted((ta["suffix_class"], tb["suffix_class"])))
    isrc = "same ISRC" if ta["isrc"] and ta["isrc"] == tb["isrc"] else "other ISRC"
    expl = "same explicit" if bool(ta["explicit"]) == bool(tb["explicit"]) else "explicit differs"
    da, db_ = ta["duration_ms"], tb["duration_ms"]
    dur = "same length" if da is not None and db_ is not None and abs(da - db_) <= 2000 else "other length"
    prim = "shared primary" if ta["primary_ids"] & tb["primary_ids"] else "featured only"
    return f"{tier} {kind.replace('_', ' ')}: {classes}; {isrc}; {dur}; {expl}; {prim}"


def describe(tracks, tid):
    t = tracks[tid]
    secs = (t["duration_ms"] or 0) // 1000
    return (f"{t['name']} | {t['artists']} | {t['album_name']} | {secs // 60}:{secs % 60:02d} | "
            f"{'E' if t['explicit'] else '-'} | {t['isrc'] or 'no ISRC'} | {t['suffix_class']}")


def main():
    args = parse_args()
    source = os.path.abspath(args.source)
    for name in ("account.db", "catalog.db"):
        if not os.path.exists(os.path.join(source, name)):
            sys.exit(f"{source}/{name} is missing")

    scratch = tempfile.mkdtemp(prefix="symr-AE2-measure-", dir=os.path.join(ROOT, "data"))
    os.chmod(scratch, 0o700)
    os.makedirs(os.path.join(scratch, "accounts"))
    shutil.copy(os.path.join(source, "catalog.db"), os.path.join(scratch, "catalog.db"))
    shutil.copy(os.path.join(source, "account.db"), os.path.join(scratch, "accounts", "1.db"))
    os.environ["SYMR_CATALOG_DB"] = os.path.join(scratch, "catalog.db")
    os.environ["SYMR_ACCOUNTS_DIR"] = os.path.join(scratch, "accounts")
    os.environ["SYMR_AUTH_DB"] = os.path.join(scratch, "auth.db")
    sys.path.insert(0, ROOT)
    import canonical_detect as cd
    import db
    import decisions

    conn = db.connect(1)
    tracks = cd._fetch_tracks(conn)
    for t in tracks.values():
        t["real_groups"] = None  # the rule is a function of the catalog, never of saved state
    owner = {
        r["track_id"]: {tier: r[f"{tier}_id"] for tier in TIERS}
        for r in conn.execute("SELECT track_id, song_id, version_id, recording_id, release_id FROM track_group")
    }

    components = []
    comp_of = {}
    for _base, comps in cd._bucket_components(tracks):
        for comp in comps:
            if len(comp) >= 2:
                for tid in comp:
                    comp_of[tid] = len(components)
                components.append(comp)

    own = decisions.own_decisions(conn)
    auto = decisions.auto_decisions(conn)

    def judged(decs):
        pairs, cross = set(), set()
        for d in decs:
            for a, b in combinations(sorted(d["labels"]), 2):
                if a not in tracks or b not in tracks:
                    continue
                p = pair(a, b)
                if comp_of.get(a) is not None and comp_of.get(a) == comp_of.get(b):
                    pairs.add(p)
                else:
                    cross.add(p)
        return pairs, cross

    own_pairs, own_cross = judged(own)
    auto_pairs, _ = judged(auto)
    auto_pairs -= own_pairs

    rules = {
        "strict": rule_strict(cd, tracks, components),
        "nosuffix": rule_nosuffix(cd, tracks, components),
        "prefill": rule_prefill(cd, tracks, components),
        "prefill_known": rule_prefill(cd, tracks, components, known_only=True),
        # The copy must reproduce prefill exactly with no flags, or the flags below are
        # measured against a different baseline (checked after the loop).
        "tuned_none": rule_tuned(cd, tracks, components, set()),
    }
    for flag in TUNE_FLAGS:
        rules[f"tuned_{flag}"] = rule_tuned(cd, tracks, components, {flag})
    rules["tuned_all"] = rule_tuned(cd, tracks, components, set(TUNE_FLAGS))
    # The three that each helped alone (2026-12-11 run): tolerance and long_gap each made
    # more of the owner's groups differ than they fixed.
    rules["tuned_helpful"] = rule_tuned(cd, tracks, components, {"isrc_song", "same_suffix", "generic"})
    # The owner's pick (AE2 planning): those three plus the 5s tolerance, which the owner
    # chose for consistency knowing it contradicts more of their own splits than it fixes.
    rules["tuned_chosen"] = rule_tuned(cd, tracks, components, {"isrc_song", "same_suffix", "generic", "tolerance"})

    reviewed_comps = []
    own_pair_set = own_pairs | auto_pairs
    for comp in components:
        ps = {pair(a, b) for a, b in combinations(sorted(comp), 2)}
        if ps <= own_pair_set:
            reviewed_comps.append(sorted(comp))

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out = [
        "# AE2 auto-group measurement", "",
        f"Run {now} on the production copy (`measure_autogroup.py`). Counts only; the "
        "disagreements with track names are agent-local in `data/ae2-measure/`.", "",
        f"- Catalog tracks seen by the owner's account: {len(tracks):,}",
        f"- Same-artist candidate groups (2+ tracks): {len(components):,}, holding "
        f"{len(comp_of):,} tracks",
        f"- Own decisions: {len(own):,}; pairs inside them: {len(own_pairs):,} same-artist, "
        f"{len(own_cross):,} cross-artist (set aside)",
        f"- Auto decisions today: {len(auto):,}; pairs inside them not also in an own decision: "
        f"{len(auto_pairs):,}",
        f"- Candidate groups whose every pair the owner judged (own or auto): {len(reviewed_comps):,}",
        "",
    ]

    os.makedirs(args.detail, mode=0o700, exist_ok=True)
    for name, labels in rules.items():
        grouped = sum(1 for tid in labels if any(
            labels.get(o) and labels[o]["song"] == labels[tid]["song"] for o in components[comp_of[tid]] if o != tid
        ))
        out += [f"## {name}", "", f"Tracks grouped with at least one other: {grouped:,}", ""]
        detail = [f"# {name}: disagreements with the owner", "",
                  "Each line: name | artists | album | length | explicit | ISRC | suffix class. "
                  "Owner and rule labels are per tier (song, version, recording, release); equal "
                  "letters mean the same group within that pair.", ""]
        for set_name, pairs in (("own", own_pairs), ("auto", auto_pairs)):
            counts, bad = compare(labels, owner, pairs)
            out += [f"Pairs from **{set_name}** decisions ({len(pairs):,}):", "",
                    "| tier | agree | wrong merge | missed merge |", "|---|---:|---:|---:|"]
            for tier in TIERS:
                c = counts[tier]
                out.append(f"| {tier} | {c['agree']:,} | {c['wrong_merge']:,} | {c['missed_merge']:,} |")
            out.append("")
            cats = defaultdict(list)
            for p, tier, kind in bad:
                cats[category(tracks, *p, tier, kind)].append(p)
            if cats:
                out += ["Disagreements by kind:", ""]
                for cat, ps in sorted(cats.items(), key=lambda kv: -len(kv[1])):
                    out.append(f"- {len(ps):,} — {cat}")
                out.append("")
            detail += [f"## Pairs from {set_name} decisions", ""]
            for cat, ps in sorted(cats.items(), key=lambda kv: -len(kv[1])):
                detail += [f"### {cat} ({len(ps)})", ""]
                for a, b in sorted(ps)[:40]:
                    detail += [f"- A: {describe(tracks, a)}", f"  B: {describe(tracks, b)}",
                               "  owner: " + " ".join("=" if same(owner, a, b, t) else "≠" for t in TIERS)
                               + "  rule: " + " ".join("=" if same(labels, a, b, t) else "≠" for t in TIERS)]
                if len(ps) > 40:
                    detail.append(f"- ... and {len(ps) - 40} more")
                detail.append("")

        # Own decisions the rule fully agrees with: what deleting them would remove.
        agree = conflict = 0
        for d in own:
            ids = [t for t in d["labels"] if t in tracks]
            ps = [pair(a, b) for a, b in combinations(sorted(ids), 2) if comp_of.get(a) is not None and comp_of.get(a) == comp_of.get(b)]
            if not ps or len(ps) != len(list(combinations(ids, 2))):
                continue
            _, bad = compare(labels, owner, ps)
            if bad:
                conflict += 1
            else:
                agree += 1
        exact = sum(
            1 for comp in reviewed_comps
            if not compare(labels, owner, [pair(a, b) for a, b in combinations(comp, 2)])[1]
        )
        out += [
            f"Own decisions wholly inside one candidate group: {agree + conflict:,}; the rule agrees "
            f"with {agree:,} at every pair and tier, disagrees somewhere in {conflict:,}.", "",
            f"Fully judged candidate groups reproduced exactly at all four tiers: {exact:,} of "
            f"{len(reviewed_comps):,}.", "",
        ]
        # The same differences group by group, which is how a person reads them: each
        # differing fully-judged group with every track's owner and rule label per tier,
        # a letter per distinct group within that candidate group.
        groups = ["", "## Differing fully-judged candidate groups", ""]
        for comp in reviewed_comps:
            if not compare(labels, owner, [pair(a, b) for a, b in combinations(comp, 2)])[1]:
                continue
            letters = {}
            def letter(side, tier, tid, lab):
                key = (side, tier, lab.get(tid, {}).get(tier, ("solo", tid)))
                return letters.setdefault(key, "ABCDEFGHIJKLMNOPQRSTUVWXYZ"[
                    sum(1 for k in letters if k[:2] == (side, tier)) % 26])
            groups += [f"### {tracks[comp[0]]['base']}", "",
                       "| track | owner s v r R | rule s v r R |", "|---|---|---|"]
            for tid in comp:
                o = " ".join(letter("o", t, tid, owner) for t in TIERS)
                r = " ".join(letter("r", t, tid, labels) for t in TIERS)
                groups.append(f"| {describe(tracks, tid)} | {o} | {r} |")
            groups.append("")
        with open(os.path.join(args.detail, f"{name}.md"), "w") as f:
            f.write("\n".join(detail + groups) + "\n")

    conn.close()
    with open(args.out, "w") as f:
        f.write("\n".join(out) + "\n")
    shutil.rmtree(scratch)
    print(f"wrote {args.out} and {args.detail}/")


if __name__ == "__main__":
    main()
