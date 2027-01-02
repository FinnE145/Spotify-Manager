"""One builder per home card (docs/specs/home-new-look-F.md §9, §10): plain data, never
formatted text or coordinates, which are `home_view`'s.

**Read-only, no Flask, no Spotify request.** Each builder takes the account's loaded plays
(`listening.Library`) and `now` (epoch seconds) and returns a dict, or None when its card
cannot show. The definitions are the handoff's `07-data/data-definitions.md` with §9.2's
changes; the figures differ from the mockups' where those matched songs by text or counted
short plays.
"""

import json
import math
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import canonical
import db
import generations
import listening
import play_context
import scoring
from listening import DAY, HOUR, MIN_COVERAGE

#: Hour order on the charts that start the day at 6 am.
HOUR_ORDER = list(range(6, 24)) + list(range(0, 6))
SESSION_GAP = 20 * 60
SESSION_LIMITS = (15, 30, 60, 120, 180)
TIER_CUTS = (0.05, 0.10, 0.25, 0.50)


def _shows(lib, lo, hi):
    return lib.share_covered(lo, hi) >= MIN_COVERAGE


def _last(days):
    return lambda lib, now: [(now - days * DAY, now)]


#: The windows each rotating card needs 70% of, for the cards that need any: read by its
#: builder and by the count of cards held back by missing data (home-rest-G1.md §7.2).
WINDOWS = {
    **dict.fromkeys(("night", "early", "scatter", "life1", "life2", "life3", "share30", "comeback", "known"),
                    _last(30)),
    "newfinds": _last(91), "oldest": _last(90), "cool": _last(91),
    "slope": lambda lib, now: [(now - 30 * DAY, now), (now - 60 * DAY, now - 30 * DAY)],
    "oddall": lambda lib, now: [(lib.plays[0].start, now)] if lib.plays else [],
}


def has_enough(key, lib, now):
    """Whether there is enough data for the windows a rotating card draws."""
    return key not in WINDOWS or all(_shows(lib, lo, hi) for lo, hi in WINDOWS[key](lib, now))


def _gap_days(lib, lo, hi):
    """[(first uncovered local date, last)] for the gaps a day or longer."""
    clock = lib.clock
    return [(clock.day(a), clock.day(b - 1)) for a, b in lib.gaps(lo, hi)]


def _missing_days(lib, lo, now):
    """[(first, last)] local dates each gap covers whole: what a day axis marks. A partly
    covered day is drawn from the data it has, so a mark over it would sit on its bar."""
    clock, out = lib.clock, []
    for a, b in lib.gaps(lo, now):
        first, last = clock.day(a), clock.day(b - 1)
        if a > clock.midnight(first):
            first += timedelta(days=1)
        # Today is whole once the gap reaches now.
        if b < now and b < clock.midnight(last + timedelta(days=1)):
            last -= timedelta(days=1)
        if first <= last:
            out.append((first, last))
    return out


def _day_covered(lib, day, now):
    """Whether a day up to today has data. Coverage ends at the last poll, so between
    midnight and the day's first poll today has none yet: that is only missing once the
    stretch since the last data is long enough to be a gap."""
    lo, hi = lib.clock.midnight(day), lib.clock.midnight(day + timedelta(days=1))
    if lib.covered_seconds(lo, min(hi, now)) > 0:
        return True
    return hi > now and any(b > now - listening.GAP_SECONDS for _, b in lib.covered)


def _first_date(lib, intervals):
    return lib.clock.day(intervals[0][0]), lib.clock.day(intervals[-1][1] - 1)


def _in(lib, intervals):
    """(minutes pairs, counted plays) over several intervals."""
    ms, starting = [], []
    for lo, hi in intervals:
        ms.extend(lib.overlapping(lo, hi))
        starting.extend(lib.starting(lo, hi))
    return ms, starting


def _rank(minutes, counts, name, limit=None):
    """Keys ordered by minutes, then 30 s plays, then name, then the key itself."""
    keys = sorted(minutes, key=lambda k: (-minutes[k], -counts.get(k, 0), name(k).casefold(), str(k)))
    return keys[:limit]


def _by_kind(ms_pairs, starting, key_of):
    minutes, plays = defaultdict(float), Counter()
    for p, ms in ms_pairs:
        for key in key_of(p):
            minutes[key] += ms
    for p in starting:
        if p.counted:
            for key in key_of(p):
                plays[key] += 1
    return {k: v / 60000 for k, v in minutes.items()}, plays


def _all_artists(p):
    return p.artists


def _first_artist(p):
    return p.artists[:1]


def _album(p):
    return (p.album,) if p.album else ()


def _song(p):
    return (p.song,) if p.song else ()


def _artist_top_album(lib, ms_pairs, artist_id):
    """The artist's album with the most minutes among these plays that has a cover."""
    minutes = defaultdict(float)
    for p, ms in ms_pairs:
        if p.album and artist_id in p.artists and lib.album_cover(p.album):
            minutes[p.album] += ms
    if not minutes:
        return None
    return min(minutes, key=lambda a: (-minutes[a], lib.album_name(a).casefold(), a))


def _artist_picture(lib, ms_pairs, artist_id):
    image = lib.artist_image(artist_id)
    if image:
        return image
    album = _artist_top_album(lib, ms_pairs, artist_id)
    return lib.album_cover(album) if album else None


# -- 1: the hero ------------------------------------------------------------------

HERO_KINDS = ("artist", "album", "song")


def _entry(lib, ms_pairs, kind, key, minutes, plays):
    item = {"kind": kind, "key": key, "minutes": minutes[key], "plays": plays.get(key, 0)}
    if kind == "artist":
        album = _artist_top_album(lib, ms_pairs, key)
        item.update(name=lib.artist_name(key), image=lib.artist_image(key),
                    picture=_artist_picture(lib, ms_pairs, key), id=key, album=album,
                    album_cover=lib.album_cover(album) if album else None)
    elif kind == "album":
        cover = lib.album_cover(key)
        item.update(name=lib.album_name(key), image=cover, picture=cover, id=key,
                    album=key, album_cover=cover)
    else:
        track = lib.song_track(key)
        album = lib.tracks.get(track, (None, None, None))[1]
        cover = lib.album_cover(album) if album else None
        item.update(name=lib.song_name(key), image=cover, picture=cover, id=track,
                    album=album, album_cover=cover)
    return item


def _lead(values):
    """#1's minutes over the mean of #2 to #5's; None with nothing behind it."""
    others = values[1:5]
    if not others or not sum(others):
        return None
    return values[0] / (sum(others) / len(others))


def build_hero(lib, conn, now):
    intervals, backfilled = lib.backfilled(now, 7, 4)
    ms_pairs, starting = _in(lib, intervals)
    if not sum(ms for _, ms in ms_pairs):
        if not lib.plays:
            return None
        # A week with no plays at all: the most recent seven days that have some.
        end = max(p.end for p in lib.plays)
        intervals, backfilled = [(end - 7 * DAY, end)], True
        ms_pairs, starting = _in(lib, intervals)

    tops, leads = {}, {}
    key_of = {"artist": _first_artist, "album": _album, "song": _song}
    name_of = {"artist": lib.artist_name, "album": lib.album_name, "song": lib.song_name}
    for kind in HERO_KINDS:
        minutes, plays = _by_kind(ms_pairs, starting, key_of[kind])
        ranked = _rank(minutes, plays, name_of[kind], 5)
        tops[kind] = [_entry(lib, ms_pairs, kind, k, minutes, plays) for k in ranked]
        leads[kind] = _lead([t["minutes"] for t in tops[kind]])
    present = [k for k in HERO_KINDS if tops[k]]
    if not present:
        return None
    # The largest lead wins; ties go artist, album, song, and no lead loses.
    kind = max(present, key=lambda k: (leads[k] if leads[k] is not None else -1,
                                       -HERO_KINDS.index(k)))

    minutes, plays = defaultdict(float), Counter()
    for p, ms in ms_pairs:
        if p.context and play_context.parse_uri(p.context)[0] == "playlist":
            minutes[p.context] += ms / 60000
    for p in starting:
        if p.counted and p.context in minutes:
            plays[p.context] += 1
    described = play_context.describe(conn, list(minutes))

    def playlist_name(uri):
        return described[uri]["name"] or ""

    playlists = [
        {"kind": "playlist", "name": playlist_name(uri) or "A playlist",
         "picture": described[uri]["image_url"], "minutes": minutes[uri], "plays": plays.get(uri, 0),
         "id": described[uri]["entity_id"] if described[uri]["known"] else None,
         "url": described[uri]["spotify_url"]}
        for uri in _rank(minutes, plays, playlist_name, 5)
    ]

    top = tops[kind][0]
    cloud = []
    if kind == "artist" and not top["image"]:
        seen, album_minutes = set(), defaultdict(float)
        for p, ms in ms_pairs:
            if p.album and top["key"] in p.artists and lib.album_cover(p.album):
                album_minutes[p.album] += ms
        for album in sorted(album_minutes, key=lambda a: (-album_minutes[a], a)):
            name = lib.album_name(album).casefold()
            if name not in seen:
                seen.add(name)
                cloud.append({"picture": lib.album_cover(album), "name": lib.album_name(album)})
            if len(cloud) == 5:
                break

    first, last = _first_date(lib, intervals)
    return {
        "kind": kind, "top": top, "lead": leads[kind], "tops": tops, "playlists": playlists,
        "cloud": cloud, "backfilled": backfilled, "first": first, "last": last,
        # The picture the page's colours come from: the top item's album.
        "palette_cover": top["album_cover"] or top["picture"],
    }


# -- 2, 3: minutes ------------------------------------------------------------------


def build_minutes_year(lib, now):
    today = lib.clock.day(now)
    lo = lib.clock.midnight(date(today.year, 1, 1))
    minutes = lib.ms_between(lo, now) / 60000
    return {"year": today.year, "minutes": minutes, "days": minutes / 1440,
            "gaps": _gap_days(lib, lo, now)}


def build_minutes_week(lib, now):
    intervals, backfilled = lib.backfilled(now, 7, 4)
    minutes = sum(lib.ms_between(lo, hi) for lo, hi in intervals) / 60000
    first, last = _first_date(lib, intervals)
    return {"minutes": minutes, "backfilled": backfilled, "first": first, "last": last,
            "gaps": [] if backfilled else _gap_days(lib, now - 7 * DAY, now)}


# -- 4: minutes per hour --------------------------------------------------------------


def build_strips(lib, now):
    clock, hourly = lib.clock, lib.hourly()
    today, this_hour = clock.day(now), clock.hour(now)
    rows = []
    for i in range(7):
        day = today - timedelta(days=i)
        midnight = clock.midnight(day)
        hours = []
        for h in range(24):
            if i == 0 and h > this_hour:
                hours.append(None)
                continue
            ms = hourly.get((day, h), 0)
            lo = midnight + h * HOUR
            # Covered and nothing played is a zero; not covered is nothing at all.
            missing = not ms and lib.covered_seconds(lo, min(lo + HOUR, now)) <= 0
            hours.append(None if missing else ms / 60000)
        top = None
        played = [p for p in lib.starting(midnight, midnight + DAY) if p.artists]
        if played:
            minutes, plays = _by_kind([(p, p.ms) for p in played], played, _all_artists)
            top = lib.artist_name(_rank(minutes, plays, lib.artist_name, 1)[0])
        rows.append({"day": day, "today": i == 0, "hours": hours, "top_artist": top,
                     "total": sum(v for v in hours if v), "covered": _day_covered(lib, day, now)})
    return {"rows": rows}


# -- 5: the artist cloud --------------------------------------------------------------


def build_cloud(lib, now):
    intervals, backfilled = lib.backfilled(now, 30, 17)
    ms_pairs, starting = _in(lib, intervals)
    minutes, plays = _by_kind(ms_pairs, starting, _all_artists)
    ranked = _rank(minutes, plays, lib.artist_name, 15)
    if not ranked:
        return None
    first, last = _first_date(lib, intervals)
    return {
        "artists": [{"id": a, "name": lib.artist_name(a), "minutes": minutes[a],
                     "plays": plays.get(a, 0), "picture": _artist_picture(lib, ms_pairs, a)}
                    for a in ranked],
        "backfilled": backfilled, "first": first, "last": last,
        "gaps": [] if backfilled else _gap_days(lib, now - 30 * DAY, now),
    }


# -- 6: the top album of each day -------------------------------------------------------


def build_album_grid(lib, now):
    clock = lib.clock
    today = clock.day(now)
    start = listening.monday_of(today) - timedelta(weeks=3)
    lo = clock.midnight(start)
    if not _shows(lib, lo, now):
        return None
    total, by_album = defaultdict(float), defaultdict(lambda: defaultdict(float))
    for p, ms in lib.overlapping(lo, now):
        a, b = max(p.start, lo), min(p.end, now)
        for day, _, seconds in clock.segments(a, b):
            total[day] += seconds * 1000
            if p.album:
                by_album[day][p.album] += seconds * 1000
    counted, plays_by_day = Counter(), defaultdict(Counter)
    for p in lib.starting(lo, now):
        if p.counted and p.album:
            counted[p.album] += 1
            plays_by_day[clock.day(p.start)][p.album] += 1
    cells, on_top = [], Counter()
    for i in range(28):
        day = start + timedelta(days=i)
        cell = {"day": day, "state": "future", "album": None, "minutes": 0}
        if day <= today:
            cell["minutes"] = total.get(day, 0) / 60000
            covered = _day_covered(lib, day, now)
            cell["state"] = "quiet" if covered or cell["minutes"] else "gap"
            albums = by_album.get(day)
            if albums:
                album = min(albums, key=lambda a: (-albums[a], -plays_by_day[day][a],
                                                   lib.album_name(a).casefold(), a))
                if cell["minutes"] >= 10 and lib.album_cover(album):
                    cell.update(state="album", album=album, name=lib.album_name(album),
                                picture=lib.album_cover(album), plays=plays_by_day[day][album])
                    on_top[album] += 1
        cells.append(cell)
    # The two albums on top most often (ties: the one shown first), then by plays.
    top = [a for a, _ in on_top.most_common(2)]
    top.sort(key=lambda a: -counted[a])
    footer = [{"id": a, "name": lib.album_name(a), "picture": lib.album_cover(a),
               "days": on_top[a], "plays": counted[a]} for a in top]
    return {"cells": cells, "footer": footer, "gaps": _gap_days(lib, lo, now)}


# -- 7: the year wheel ------------------------------------------------------------------


def build_year_wheel(lib, now):
    clock = lib.clock
    today = clock.day(now)
    first = today - timedelta(days=364)
    lo = clock.midnight(first)
    if not _shows(lib, lo, now):
        return None
    daily = lib.daily()
    days = []
    for i in range(365):
        day = first + timedelta(days=i)
        ms = daily.get(day, 0)
        days.append({"day": day, "minutes": ms / 60000 if ms or _day_covered(lib, day, now) else None})
    return {"days": days, "today": today, "total": sum(d["minutes"] or 0 for d in days),
            "gaps": _missing_days(lib, lo, now)}


# -- 8: plays per song in the current generation ------------------------------------------


def build_generation(lib, conn, now):
    if not generations.enabled(conn):
        return None
    spans = [s for s in generations.generation_spans(conn) if s["started_at"] is not None]
    if not spans:
        return None
    span = spans[-1]
    start = listening.parse(span["started_at"])
    counts, first = Counter(), {}
    for p in lib.starting(start, now):
        if p.counted and p.song:
            counts[p.song] += 1
            first.setdefault(p.song, p.start)
    if not counts:
        return None
    songs = sorted(counts, key=lambda s: (-counts[s], first[s]))[:14]
    lines = _artist_lines(lib)
    return {
        "name": span["name"], "ordinal": span["ordinal"], "playlist_id": span["playlist_id"],
        "since": lib.clock.day(start),
        "songs": [{"id": lib.song_track(s), "name": lib.song_name(s), "plays": counts[s],
                   "artist": lines.get(lib.song_track(s), "")} for s in songs],
        "gaps": _gap_days(lib, start, now),
    }


def _artist_lines(lib):
    """{track: "A, B"} once, for the builders that name a song's artists."""
    out = {}
    for p in lib.plays:
        if p.track is not None and p.track not in out:
            out[p.track] = ", ".join(lib.artist_name(a) for a in p.artists)
    return out


# -- 9: weekly minutes --------------------------------------------------------------------


def build_weekly(lib, now):
    lo = now - 17 * 7 * DAY
    # The card is about this week, so without this week's data there is nothing to say.
    if not _shows(lib, lo, now) or not _shows(lib, now - 7 * DAY, now):
        return None
    weeks = []
    for i in range(16, -1, -1):
        end = now - i * 7 * DAY
        start = end - 7 * DAY
        drawn = _shows(lib, start, end)
        weeks.append({"start": lib.clock.day(start), "end": lib.clock.day(end - 1),
                      "minutes": lib.ms_between(start, end) / 60000 if drawn else None})
    earlier = [w["minutes"] for w in weeks[:-1] if w["minutes"] is not None]
    drawn = earlier + [weeks[-1]["minutes"]]
    average = sum(earlier) / len(earlier) if earlier else 0
    this = weeks[-1]["minutes"]
    return {"weeks": weeks, "this": this, "average": average,
            "change": this / average - 1 if average else None,
            "rank": 1 + sum(1 for m in drawn if m > this), "of": len(drawn),
            "gaps": _gap_days(lib, lo, now)}


def _song_counts(lib):
    return Counter(p.song for p in lib.plays if p.counted and p.song)


# -- 11, 12: the rank lines ----------------------------------------------------------------


def build_ranks(lib, now, kind):
    clock = lib.clock
    today = clock.day(now)
    first = today - timedelta(days=29)
    lo = clock.midnight(first)
    if not _shows(lib, lo, now):
        return None
    key_of = _all_artists if kind == "artist" else _song
    name_of = lib.artist_name if kind == "artist" else lib.song_name
    by_day = [defaultdict(float) for _ in range(30)]
    for p, _ in lib.overlapping(lo, now):
        for day, _, seconds in clock.segments(max(p.start, lo), min(p.end, now)):
            j = (day - first).days
            for key in key_of(p):
                by_day[j][key] += seconds / 60
    total, reached, ranks = defaultdict(float), {}, defaultdict(lambda: [None] * 30)
    covered = []
    for j in range(30):
        covered.append(_day_covered(lib, first + timedelta(days=j), now))
        for key, minutes in by_day[j].items():
            if minutes:
                total[key] += minutes
                reached[key] = j  # when this total was reached: earlier ranks higher
        order = sorted(total, key=lambda k: (-total[k], reached[k], name_of(k).casefold(), str(k)))
        if covered[j]:
            for r, key in enumerate(order[:6], 1):
                ranks[key][j] = r
    if not total:
        return None
    final = sorted(total, key=lambda k: (-total[k], reached[k], name_of(k).casefold(), str(k)))[:5]
    top5_days = {k: sum(1 for r in v if r is not None and r <= 5) for k, v in ranks.items()}
    others = sorted((k for k, n in top5_days.items() if n >= 14 and k not in final), key=str)

    month = list(lib.overlapping(lo, now))

    def entry(key):
        item = {"name": name_of(key), "total": total[key], "ranks": ranks[key],
                "days": top5_days.get(key, 0),
                "best": min((r for r in ranks[key] if r), default=None)}
        if kind == "artist":
            item.update(id=key, picture=_artist_picture(lib, month, key))
        else:
            item.update(id=lib.song_track(key), picture=lib.song_cover(key))
        return item

    return {"kind": kind, "first": first, "top": [entry(k) for k in final],
            "others": [entry(k) for k in others], "gaps": _missing_days(lib, lo, now)}


# -- 13: listening sessions -----------------------------------------------------------------


def session_bucket(minutes):
    return sum(1 for limit in SESSION_LIMITS if minutes >= limit)


def build_sessions(lib, now):
    lo = now - 30 * DAY
    if not _shows(lib, lo, now):
        return None
    intervals, backfilled = lib.backfilled(now, 30, 17)
    _, starting = _in(lib, intervals)
    sessions, current = [], None
    for p in starting:
        if current and p.start - current["end"] <= SESSION_GAP:
            current["end"] = max(current["end"], p.end)
            current["ms"] += p.ms
        else:
            current = {"start": p.start, "end": p.end, "ms": p.ms}
            sessions.append(current)
    if not sessions:
        return None
    out = [{"minutes": s["ms"] / 60000, "bucket": session_bucket(s["ms"] / 60000),
            "day": lib.clock.day(s["start"]),
            "from": datetime.fromtimestamp(s["start"], lib.clock.zone),
            "to": datetime.fromtimestamp(s["end"], lib.clock.zone)} for s in sessions]
    counts = Counter(s["bucket"] for s in out)
    first, last = _first_date(lib, intervals)
    return {"sessions": out, "counts": [counts.get(i, 0) for i in range(6)],
            "minutes": sum(s["minutes"] for s in out), "backfilled": backfilled,
            "first": first, "last": last, "gaps": [] if backfilled else _gap_days(lib, lo, now)}


# -- 15: relative listening ------------------------------------------------------------------


def base_cutoff(clock, end):
    """The latest May 1 or September 1 (local midnight) not after `end`."""
    year = clock.day(end).year
    marks = [clock.midnight(date(y, m, 1)) for y in (year - 1, year) for m in (5, 9)]
    return max(mark for mark in marks if mark <= end)


def build_relative(lib, now):
    week = now - 7 * DAY
    cut = max(week - 112 * DAY, base_cutoff(lib.clock, week))
    week_days = lib.covered_seconds(week, now) / DAY
    base_days = lib.covered_seconds(cut, week) / DAY
    if not _shows(lib, week, now) or week - cut < 7 * DAY or not _shows(lib, cut, week):
        return None
    current, base = [0.0] * 24, [0.0] * 24
    for lo, hi, into in ((week, now, current), (cut, week, base)):
        for p, _ in lib.overlapping(lo, hi):
            for _, hour, seconds in lib.clock.segments(max(p.start, lo), min(p.end, hi)):
                into[hour] += seconds / 60
    current = [m / week_days for m in current]
    base = [m / base_days for m in base]
    if not sum(base):
        return None
    ratio = sum(current) / sum(base)
    return {
        "change": ratio - 1,
        "hours": [{"hour": h, "diff": current[h] - base[h] * ratio,
                   "week": current[h], "usual": base[h]} for h in HOUR_ORDER],
        "week": sum(current), "usual": sum(base), "gaps": _gap_days(lib, week, now),
    }


# -- 16: the top artists' share --------------------------------------------------------------


def _tiers(lib, lo, hi):
    minutes, total = defaultdict(float), 0.0
    for p, ms in lib.overlapping(lo, hi):
        total += ms
        for artist in p.artists:
            minutes[artist] += ms
    if not total:
        return None
    ranked = sorted(minutes.values(), reverse=True)
    shares, counts, previous, before = [], [], 0.0, 0
    for cut in TIER_CUTS:
        k = max(1, math.ceil(len(ranked) * cut)) if ranked else 0
        share = sum(ranked[:k]) / total
        shares.append(share - previous)
        counts.append(k - before)
        previous, before = share, k
    # A play credits each of its artists, so the tiers can pass the whole.
    shares.append(max(0.0, 1 - previous))
    counts.append(len(ranked) - before)
    return shares, counts


def build_share(lib, now):
    week = now - 7 * DAY
    usual_from = now - 13 * 7 * DAY
    if not _shows(lib, week, now) or not _shows(lib, usual_from, week):
        return None
    current = _tiers(lib, week, now)
    if current is None:
        return None
    earlier = []
    for i in range(12, 0, -1):
        found = _tiers(lib, now - (i + 1) * 7 * DAY, now - i * 7 * DAY)
        if found:
            earlier.append(found[0])
    if not earlier:
        return None
    usual = [sum(w[i] for w in earlier) / len(earlier) for i in range(5)]
    return {"now": current[0], "usual": usual, "artists": current[1],
            "gaps": _gap_days(lib, week, now)}


# -- 72: rising lately -----------------------------------------------------------------------


def build_rising(lib, conn, now):
    ids = [r[0] for r in conn.execute("SELECT DISTINCT song_id FROM track_group")]
    scores = scoring.song_scores(conn, ids)
    rising = [(s, v) for s, v in scores.items()
              if v["all_time"] >= 50 and v["recent"] > v["all_time"]]
    if len(rising) < 3:
        return None
    plays_recent = Counter(p.song for p in lib.starting(now - 91 * DAY, now) if p.counted)
    plays_all = _song_counts(lib)
    lines = _artist_lines(lib)

    def stand_in(song_id):
        track = lib.song_track(("g", song_id)) or canonical.representative(conn, song_id)
        meta = lib.tracks.get(track, ("", None, None))
        return track, meta[0], lib.album_cover(meta[1]) if meta[1] else None

    named = [(song_id, value, *stand_in(song_id)) for song_id, value in rising]
    named.sort(key=lambda x: (-(x[1]["recent"] - x[1]["all_time"]), -x[1]["recent"], x[3].casefold()))
    return {"songs": [
        {"id": track, "name": name, "picture": cover, "all_time": value["all_time"],
         "recent": value["recent"], "artist": lines.get(track, ""),
         "plays_90": plays_recent.get(("g", song_id), 0), "plays": plays_all.get(("g", song_id), 0)}
        for song_id, value, track, name, cover in named[:8]
    ]}


# -- 20: new against familiar -----------------------------------------------------------------


def build_new_familiar(lib, conn, now):
    clock = lib.clock
    today = clock.day(now)
    first_day = today - timedelta(days=29)
    lo = now - 30 * DAY
    if not _shows(lib, lo, now):
        return None
    # With scrobbles alone, everything is "new" for a while (data-definitions D19).
    exported = conn.execute("SELECT 1 FROM play_import WHERE error IS NULL LIMIT 1").fetchone()
    if not exported and sum(b - a for a, b in lib.covered) < 365 * DAY:
        return None
    first = lib.first_counted()
    by_day = defaultdict(set)
    for p in lib.starting(lo, now):
        if p.counted and p.song:
            by_day[clock.day(p.start)].add(p.song)
    days = []
    for i in range(30):
        day = first_day + timedelta(days=i)
        songs = by_day.get(day, set())
        a = sum(1 for s in songs if clock.day(first[s]) == day)
        b = sum(1 for s in songs if first[s] >= lo and clock.day(first[s]) < day)
        days.append({"day": day, "first": a, "found": b, "known": len(songs) - a - b,
                     "covered": _day_covered(lib, day, now)})
    return {"days": days, "new": sum(d["first"] for d in days), "gaps": _missing_days(lib, lo, now)}


# -- 24: the clock over the years --------------------------------------------------------------


def build_clock(lib, now):
    if not lib.plays:
        return None
    clock = lib.clock
    today = clock.day(now)
    first = clock.day(lib.plays[0].start).replace(day=1)
    months = []
    month = first
    while month <= today:
        months.append(month)
        month = (month + timedelta(days=32)).replace(day=1)
    # "Over the years" needs at least one.
    if len(months) < 12:
        return None
    totals = defaultdict(float)
    for (day, hour), ms in lib.hourly().items():
        totals[(day.replace(day=1), hour)] += ms / 60000
    out = []
    for m in months:
        following = (m + timedelta(days=32)).replace(day=1)
        lo, hi = clock.midnight(m), min(clock.midnight(following), now)
        # Minutes a day, over the days there is data for: a part month is not lighter.
        covered = lib.covered_seconds(lo, hi) / DAY
        if covered < 0.5:
            out.append({"month": m, "hours": None})
            continue
        out.append({"month": m, "hours": [totals.get((m, h), 0) / max(covered, 1) for h in HOUR_ORDER]})
    # From the first data, not the first of its month: what came before is no gap.
    since = min([lib.plays[0].start] + [a for a, _ in lib.covered[:1]])
    return {"months": out, "gaps": _gap_days(lib, max(since, clock.midnight(first)), now)}


# -- G1a: the rotating cards (home-rest-G1.md §14; the handoff's 06-cards) ----------------
#
# Every list here counts 30 s plays and groups editions by song, like F's (§9.2). A card
# that cannot show returns None, and that is the only place its conditions are written
# (§5.1).

#: The handoff's "after midnight" and its early-morning sibling: local hours [from, to).
NIGHT_HOURS = (0, 5)
EARLY_HOURS = (5, 9)
#: 41's parts of the day: name, range as written, first hour, end hour (wrapping).
PARTS = (("Morning", "5 am to 12 pm", 5, 12), ("Afternoon", "12 to 5 pm", 12, 17),
         ("Evening", "5 to 11 pm", 17, 23), ("Night", "11 pm to 5 am", 23, 29))
ODD_MIN_PART, ODD_MIN_TOTAL, ODD_LIFT = 8, 20, 1.6
ODD_ROWS = 6
EVERY_SHOWN, EVERY_LOVED, EVERY_NEEDED = 10, 25, 50


class _Window:
    """A list card's window: `days` back from now, reaching past a gap when fewer than
    `switch` days are current (F §9.4)."""

    def __init__(self, lib, now, days, switch=17):
        self.intervals, self.backfilled = lib.backfilled(now, days, switch)
        self.ms, self.starting = _in(lib, self.intervals)
        self.first, self.last = _first_date(lib, self.intervals)
        self.gaps = [] if self.backfilled else _gap_days(lib, now - days * DAY, now)

    def data(self):
        return {"backfilled": self.backfilled, "first": self.first, "last": self.last,
                "gaps": self.gaps}


def _counted(plays):
    return [p for p in plays if p.counted and p.song]


def _song_line(lib, song, plays_by_song=None):
    """What a row says about a song: its name, its first artist and its cover."""
    track = lib.song_track(song)
    lead = ""
    for p in plays_by_song.get(song, ()) if plays_by_song else ():
        if p.artists:
            lead = lib.artist_name(p.artists[0])
            break
    return {"id": track, "name": lib.song_name(song), "artist": lead,
            "picture": lib.song_cover(song)}


def _by_song(plays):
    out = defaultdict(list)
    for p in plays:
        out[p.song].append(p)
    return out


def _has_history(lib, conn, days):
    """Whether "first heard" means anything: an export, or `days` of covered time."""
    exported = conn.execute("SELECT 1 FROM play_import WHERE error IS NULL LIMIT 1").fetchone()
    return bool(exported) or sum(b - a for a, b in lib.covered) >= days * DAY


def build_part_of_day(lib, now, hours):
    """Card 14 and its sibling: songs played in `hours` far more than usual."""
    if not has_enough("night", lib, now):
        return None
    window = _Window(lib, now, 30)
    plays = _counted(window.starting)
    by_song = _by_song(plays)
    inside = Counter(p.song for p in plays if hours[0] <= lib.clock.hour(p.start) < hours[1])
    if not plays or not inside:
        return None
    base = sum(inside.values()) / len(plays)
    found = []
    for song, n in inside.items():
        total = len(by_song[song])
        if n >= 3 and total >= 6 and n / total >= 2 * base:
            lift = (n / total) / base
            found.append((-(lift * math.sqrt(n)), -n, lib.song_name(song).casefold(), str(song),
                          song, n, total, lift))
    if len(found) < 3:
        return None
    rows = [dict(_song_line(lib, song, by_song), n=n, total=total, lift=lift)
            for *_, song, n, total, lift in sorted(found)[:5]]
    return {"rows": rows, "base": base, **window.data()}


def build_scatter(lib, now):
    """Card 19: each artist's minutes against the days they were played."""
    if not has_enough("scatter", lib, now):
        return None
    window = _Window(lib, now, 30)
    minutes, days = defaultdict(float), defaultdict(set)
    for p, ms in window.ms:
        if not ms:
            continue
        for artist in p.artists:
            minutes[artist] += ms / 60000
            days[artist].add(lib.clock.day(p.start))
    ranked = sorted(minutes, key=lambda a: (-minutes[a], lib.artist_name(a).casefold(), a))[:80]
    dots = [{"id": a, "name": lib.artist_name(a), "minutes": minutes[a], "days": len(days[a])}
            for a in ranked if minutes[a] >= 10]
    if len(dots) < 8:
        return None
    return {"artists": dots, **window.data()}


def build_lifelines(lib, now, copy):
    """Card 21, copy 0, 1 or 2: your songs ranked copy+1, copy+4, ... as each day's share."""
    if not has_enough("life1", lib, now):
        return None
    window = _Window(lib, now, 30)
    plays = _counted(window.starting)
    by_song = _by_song(plays)
    ranked = sorted(by_song, key=lambda s: (-len(by_song[s]), -sum(p.ms for p in by_song[s]),
                                            by_song[s][0].start, str(s)))
    ranked = [s for s in ranked if len(by_song[s]) >= 3][:18]
    if len(ranked) < 16 + copy:
        return None
    today = lib.clock.day(now)
    days = [today - timedelta(days=29 - i) for i in range(30)]
    # Every counted play of those days, not only the ranking's: a share is of the day.
    recent = _counted(lib.starting(lib.clock.midnight(days[0]), now))
    totals = Counter(lib.clock.day(p.start) for p in recent)
    covered = [_day_covered(lib, d, now) for d in days]
    first = lib.first_counted()
    picked = []
    for song in ranked[copy::3]:
        mine = Counter(lib.clock.day(p.start) for p in recent if p.song == song)
        share = [mine[d] / totals[d] if totals[d] else 0 for d in days]
        smooth = []
        for j in range(30):
            around = [share[k] for k in range(max(0, j - 1), min(30, j + 2)) if covered[k]]
            smooth.append(sum(around) / len(around) if covered[j] and around else None)
        picked.append(dict(_song_line(lib, song, by_song), share=smooth, plays=[mine[d] for d in days],
                           totals=[totals[d] for d in days],
                           age=(today - lib.clock.day(first[song])).days))
    return {"songs": picked, "days": days, "gaps": window.gaps,
            "backfilled": window.backfilled, "first": window.first, "last": window.last}


def build_share30(lib, now):
    """Card 23: the top 5% of artists, day by day, each day over the seven before it."""
    if not has_enough("share30", lib, now):
        return None
    clock = lib.clock
    today = clock.day(now)
    days = [today - timedelta(days=29 - i) for i in range(30)]
    windows, union, album_of = [], [], {}
    for day in days:
        hi = clock.midnight(day + timedelta(days=1))
        lo = clock.midnight(day - timedelta(days=6))
        minutes, total, albums = defaultdict(float), 0.0, defaultdict(lambda: defaultdict(float))
        for p, ms in lib.overlapping(lo, min(hi, now)):
            total += ms
            for artist in p.artists:
                minutes[artist] += ms
                if p.album:
                    albums[artist][p.album] += ms
        if not _shows(lib, lo, min(hi, now)) or not total:
            windows.append(None)
            continue
        ranked = sorted(minutes, key=lambda a: (-minutes[a], lib.artist_name(a).casefold(), a))
        top = max(1, math.ceil(len(ranked) * 0.05))
        for artist in ranked[:top]:
            if artist not in union:
                union.append(artist)
                played = sorted(albums[artist], key=lambda al: (-albums[artist][al], al))[:5]
                album_of[artist] = [c for c in (lib.album_cover(al) for al in played) if c]
        target = sum(minutes[a] for a in ranked[:top]) / total
        # Only as many artists as reach the top tier's share are drawn in this window.
        kept, reached = set(), 0.0
        for artist in ranked:
            if reached >= target - 1e-9:
                break
            kept.add(artist)
            reached += minutes[artist] / total
        windows.append({a: minutes[a] / total for a in kept})
    if not any(windows) or not union:
        return None
    sums = {a: sum((w or {}).get(a, 0) for w in windows) for a in union}
    order = sorted(union, key=lambda a: (-sums[a], lib.artist_name(a).casefold(), a))
    return {
        "days": days,
        "artists": [{"id": a, "name": lib.artist_name(a), "covers": album_of.get(a, []),
                     "shares": [None if w is None else w.get(a, 0) for w in windows]}
                    for a in order],
        "gaps": _missing_days(lib, clock.midnight(days[0]), now),
    }


def build_new_finds(lib, conn, now):
    """Card 25: the artists and songs first heard in the past 91 days."""
    lo = now - 91 * DAY
    if not has_enough("newfinds", lib, now) or not _has_history(lib, conn, 182):
        return None
    first_artist, first_song = {}, lib.first_counted()
    for p in lib.plays:
        for artist in p.artists:
            first_artist.setdefault(artist, p.start)
    minutes, counts, by_song = defaultdict(float), Counter(), defaultdict(list)
    albums = defaultdict(lambda: defaultdict(float))
    for p, ms in lib.overlapping(lo, now):
        for artist in p.artists:
            if first_artist[artist] >= lo:
                minutes[artist] += ms / 60000
                if p.album:
                    albums[artist][p.album] += ms
    for p in _counted(lib.starting(lo, now)):
        if first_song[p.song] >= lo:
            counts[p.song] += 1
            by_song[p.song].append(p)
    artists = sorted(minutes, key=lambda a: (-minutes[a], first_artist[a], a))[:5]
    songs = sorted(counts, key=lambda s: (-counts[s], -sum(p.ms for p in by_song[s]), str(s)))[:5]
    if len(artists) < 2 or len(songs) < 2:
        return None

    def artist_row(a):
        picture = lib.artist_image(a)
        if not picture and albums[a]:
            picture = lib.album_cover(min(albums[a], key=lambda al: (-albums[a][al], al)))
        return {"id": a, "name": lib.artist_name(a), "picture": picture, "minutes": minutes[a],
                "since": lib.clock.day(first_artist[a]), "first_song": _first_song(lib, a)}

    return {"artists": [artist_row(a) for a in artists],
            "songs": [dict(_song_line(lib, s, by_song), plays=counts[s],
                           since=lib.clock.day(first_song[s])) for s in songs],
            "gaps": _gap_days(lib, lo, now)}


def _first_song(lib, artist_id):
    """The name of the first song played by an artist."""
    for p in lib.plays:
        if p.song and artist_id in p.artists:
            return lib.song_name(p.song)
    return ""


def build_oldest(lib, now):
    """Card 26: the longest-known songs still being played."""
    lo = now - 90 * DAY
    if not has_enough("oldest", lib, now):
        return None
    recent = _counted(lib.starting(lo, now))
    lately, by_song = Counter(p.song for p in recent), _by_song(recent)
    first = lib.first_counted()
    totals = _song_counts(lib)
    old = [s for s, n in lately.items() if n >= 3 and first[s] <= now - 365 * DAY]
    old.sort(key=lambda s: (first[s], -lately[s], str(s)))
    if len(old) < 3:
        return None
    last = {p.song: p.start for p in recent}
    return {"rows": [dict(_song_line(lib, s, by_song), lately=lately[s], total=totals[s],
                          first=lib.clock.day(first[s]), last=lib.clock.day(last[s]))
                     for s in old[:6]],
            "gaps": _gap_days(lib, lo, now)}


def build_slope(lib, now):
    """Card 27: artists played much more, and much less, than the 30 days before."""
    now_lo, before_lo = now - 30 * DAY, now - 60 * DAY
    # Never backfilled: against a reached-back month the comparison would mislead.
    if not has_enough("slope", lib, now):
        return None
    current, before = defaultdict(float), defaultdict(float)
    for lo, hi, into in ((now_lo, now, current), (before_lo, now_lo, before)):
        for p, ms in lib.overlapping(lo, hi):
            for artist in p.artists:
                into[artist] += ms / 60000
    rows = [(a, round(before.get(a, 0)), round(current.get(a, 0))) for a in set(before) | set(current)]
    order = lambda r: (-(r[1] + r[2]), lib.artist_name(r[0]).casefold(), r[0])
    risers = sorted((r for r in rows if r[2] > r[1]), key=lambda r: (-(r[2] - r[1]),) + order(r))[:4]
    fallers = sorted((r for r in rows if r[1] > r[2]), key=lambda r: (r[2] - r[1],) + order(r))[:3]
    if len(risers) + len(fallers) < 3:
        return None
    return {"artists": [{"id": a, "name": lib.artist_name(a), "before": b, "now": n, "up": n > b}
                        for a, b, n in risers + fallers],
            "gaps": _gap_days(lib, before_lo, now)}


def build_cooling(lib, now):
    """Card 28: songs well down from their best week of the past 13."""
    lo = now - 91 * DAY
    if not has_enough("cool", lib, now):
        return None
    plays = _counted(lib.starting(lo, now))
    by_song = _by_song(plays)
    weeks = {}
    for song, mine in by_song.items():
        v = [0] * 13
        for p in mine:
            v[min(12, int((p.start - lo) // (7 * DAY)))] += 1
        weeks[song] = v
    found = []
    for song, v in weeks.items():
        peak = max(v)
        at = v.index(peak)
        if (peak >= 5 and at <= 10 and v[12] <= 0.3 * peak and v[11] + v[12] <= 0.5 * peak
                and sum(v) >= 10):
            found.append((-(peak - v[12]), -sum(v), lib.song_name(song).casefold(), str(song), song))
    if len(found) < 3:
        return None
    starts = [lib.clock.day(lo + i * 7 * DAY) for i in range(13)]
    covered = [lib.share_covered(lo + i * 7 * DAY, lo + (i + 1) * 7 * DAY) > 0 for i in range(13)]
    rows = []
    for *_, song in sorted(found)[:5]:
        v = weeks[song]
        rows.append(dict(_song_line(lib, song, by_song),
                         weeks=[n if covered[i] else None for i, n in enumerate(v)],
                         peak=max(v), now=v[12], peak_week=starts[v.index(max(v))]))
    return {"rows": rows, "starts": starts, "gaps": _gap_days(lib, lo, now)}


# -- albums to finish --------------------------------------------------------------------

_EDITION_WORDS = "deluxe|edition|version|remaster|expanded|anniversary|bonus|complete"
_ALBUM_BASE = (re.compile(rf"[(\[][^)\]]*(?:{_EDITION_WORDS})[^)\]]*[)\]]"),
               re.compile(r" - .*?(?:edition|deluxe|remaster|version).*$"))
_SONG_WORDS = "remaster|version|deluxe|edit|mono|stereo|live|feat|with|mix"
_SONG_BASE = (re.compile(rf"[(\[][^)\]]*\b(?:{_SONG_WORDS})\w*[^)\]]*[)\]]"),
              re.compile(r" - .*?(?:remaster|version|edit|mix|live).*$"))


def _squash(text, patterns):
    text = text.casefold()
    for pattern in patterns:
        text = pattern.sub(" ", text)
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def album_base(name):
    return _squash(name, _ALBUM_BASE)


def song_base(name):
    return _squash(name, _SONG_BASE)


def album_progress(lib, conn, now):
    """Card 29's albums ranked, best first: each with how many songs are left, and its
    songs when a tracklist is stored. Also returns the albums' catalog rows."""
    plays = [p for p in lib.plays if p.counted and p.track and p.album]
    by_album = defaultdict(list)
    for p in plays:
        by_album[p.album].append(p)
    info = {}
    ids = list(by_album)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for r in conn.execute(
            "SELECT album_id, album_type, total_tracks, tracklist_json FROM album "
            f"WHERE album_id IN ({','.join('?' * len(part))})", part
        ):
            info[r[0]] = (r[1], r[2], r[3])

    # Plays of a song under any of its editions: by track, or by (artist, name).
    by_name, by_track = defaultdict(list), defaultdict(list)
    for p in plays:
        artist = p.artists[0] if p.artists else ""
        meta = lib.tracks.get(p.track)
        by_name[(artist, song_base(meta[0] if meta else ""))].append(p)
        by_track[p.track].append(p)

    editions = defaultdict(list)
    for album, mine in by_album.items():
        kind, total, tracklist = info.get(album, (None, None, None))
        if kind != "album" or not total or total < 6:
            continue
        lead = Counter(p.artists[0] for p in mine if p.artists)
        artist = lead.most_common(1)[0][0] if lead else ""
        editions[(artist, album_base(lib.album_name(album)))].append(
            (-len(mine), not tracklist, total, album))

    cut = now - 548 * DAY
    ranked = []
    for (artist, _), found in editions.items():
        *_, album = min(found)
        total, tracklist = info[album][1], info[album][2]
        songs = []
        if tracklist:
            seen = set()
            for item in json.loads(tracklist):
                name, key = item.get("name") or "", song_base(item.get("name") or "")
                if (item.get("duration_ms") or 0) < 60000 or key in seen:
                    continue
                seen.add(key)
                mine = {id(p): p for p in by_track.get(item.get("id"), [])}
                named = by_name.get((artist, key), [])
                n = max(len(mine), len(named))
                mine.update((id(p), p) for p in named)
                last = max((p.start for p in mine.values()), default=0)
                status = ("heard" if n >= 3 else "never" if not n
                          else "lately" if last >= cut else "long")
                songs.append({"name": name, "plays": n, "status": status,
                              "last": lib.clock.day(last) if n else None,
                              "minutes": sum(p.ms for p in mine.values()) / 60000})
            tot = len(songs)
            left = sum(1 for s in songs if s["status"] in ("never", "long"))
            minutes = sum(s["minutes"] for s in songs)
        else:
            # Not fetched: counted against total_tracks, to decide whether to fetch it.
            tot = total
            counts = Counter(p.track for _, _, _, al in found for p in by_album[al])
            left = max(0, total - sum(1 for n in counts.values() if n >= 3))
            minutes = sum(p.ms for _, _, _, al in found for p in by_album[al]) / 60000
        if not tot or tot - left < 3 or left <= 0:
            continue
        ranked.append((-(minutes * left / tot), -minutes, lib.album_name(album).casefold(), album,
                       {"id": album, "name": lib.album_name(album), "artist": lib.artist_name(artist),
                        "picture": lib.album_cover(album), "left": left, "total": tot,
                        "songs": songs}))
    return [row for *_, row in sorted(ranked, key=lambda r: r[:4])], info


def build_albums(lib, conn, now):
    """Card 29: albums you know part of, one dot a song. `wanted` is the albums that would
    be drawn but have no stored tracklist yet, for the page to fetch (§14)."""
    if not lib.plays or now - lib.plays[0].start < 365 * DAY:
        return None
    ranked, info = album_progress(lib, conn, now)
    shown, wanted = [], []
    for row in ranked:
        if len(shown) == 4:
            break
        if row["songs"]:
            shown.append(row)
        elif not info[row["id"]][2] and len(wanted) < 3:
            wanted.append(row["id"])
    if len(shown) < 2:
        # Still says what to fetch: with nothing stored the card could never appear.
        return {"albums": [], "wanted": wanted} if wanted else None
    return {"albums": shown, "wanted": wanted}


def build_comebacks(lib, now):
    """Card 30: songs back this month after the longest breaks."""
    lo = now - 30 * DAY
    if not has_enough("comeback", lib, now):
        return None
    by_song = _by_song(_counted(lib.plays))
    gaps = lib.gaps(lib.plays[0].start, now)
    found = []
    for song, mine in by_song.items():
        back = next((p for p in mine if p.start >= lo), None)
        if back is None:
            continue
        i = mine.index(back)
        if not i:
            continue
        last = mine[i - 1]
        a, b = lib.clock.day(last.start), lib.clock.day(back.start)
        away = (b - a).days
        if away < 180:
            continue
        missing = sum(max(0.0, min(e, back.start) - max(s, last.start)) for s, e in gaps)
        if missing > (back.start - last.start) / 2:
            continue  # the break is mostly time Symr has no data for
        found.append((-away, -(len(mine) - i), lib.song_name(song).casefold(), str(song), song,
                      a, b, away, len(mine) - i))
    if len(found) < 3:
        return None
    rows = [dict(_song_line(lib, song, by_song), last=a, back=b, away=away, since=n)
            for *_, song, a, b, away, n in sorted(found, key=lambda f: f[:4])[:5]]
    return {"rows": rows, "count": len(found), "today": lib.clock.day(now),
            "gaps": _gap_days(lib, lo, now)}


def build_known(lib, now):
    """Card 31: this month's top artists and how long they've been around."""
    if not has_enough("known", lib, now) or now - lib.plays[0].start < 730 * DAY:
        return None
    window = _Window(lib, now, 30)
    minutes = defaultdict(float)
    for p, ms in window.ms:
        for artist in p.artists:
            minutes[artist] += ms / 60000
    first = {}
    for p in lib.plays:
        for artist in p.artists:
            first.setdefault(artist, p.start)
    ranked = sorted(minutes, key=lambda a: (-minutes[a], first[a], a))[:8]
    if not ranked:
        return None
    return {"artists": [{"id": a, "name": lib.artist_name(a), "minutes": minutes[a],
                         "first": lib.clock.day(first[a]), "first_song": _first_song(lib, a)}
                        for a in ranked],
            "start": lib.clock.day(lib.plays[0].start), "today": lib.clock.day(now),
            **window.data()}


# -- 41 and 33: the spotlights ---------------------------------------------------------------


def part_of(hour):
    return next(i for i, (_, _, a, b) in enumerate(PARTS) if a <= hour < b or a <= hour + 24 < b)


def build_odd_all(lib, now):
    """Card 41: songs that land in one part of the day far more often than usual."""
    if not lib.plays or not has_enough("oddall", lib, now):
        return None
    plays = _counted(lib.plays)
    per, hours, parts_total = {}, {}, [0, 0, 0, 0]
    for p in plays:
        hour = lib.clock.hour(p.start)
        part = part_of(hour)
        per.setdefault(p.song, [0, 0, 0, 0])[part] += 1
        hours.setdefault(p.song, [0] * 24)[hour] += 1
        parts_total[part] += 1
    if not plays:
        return None
    base = [n / len(plays) for n in parts_total]
    by_song = _by_song(plays)
    lists = []
    for part in range(4):
        found = []
        for song, v in per.items():
            n, total = v[part], sum(v)
            if n >= ODD_MIN_PART and total >= ODD_MIN_TOTAL and base[part]:
                lift = (n / total) / base[part]
                if lift >= ODD_LIFT:
                    found.append((-(lift * math.sqrt(n)), -n, lib.song_name(song).casefold(),
                                  str(song), song, n, total, lift))
        lists.append([dict(_song_line(lib, song, by_song), n=n, total=total, lift=lift,
                           share=n / total, hours=hours[song])
                      for *_, song, n, total, lift in sorted(found, key=lambda f: f[:4])[:ODD_ROWS]])
    if sum(1 for rows in lists if len(rows) >= 2) < 3:
        return None
    drawn = [(row["lift"], -i, -j, i, j) for i, rows in enumerate(lists) for j, row in enumerate(rows)]
    *_, best_part, best_row = max(drawn)
    morning = sum(1 for p in plays if part_of(lib.clock.hour(p.start)) == 0) / len(plays)
    return {"parts": lists, "base": base, "best": (best_part, best_row), "morning": morning,
            "gaps": _gap_days(lib, lib.plays[0].start, now)}


def build_every(lib, conn, now):
    """Card 33: every song with 10 or more plays, by the day it was found and how long it
    kept being played."""
    if not lib.plays or not _shows(lib, lib.plays[0].start, now):
        return None
    by_song = _by_song(_counted(lib.plays))
    today = lib.clock.day(now)
    songs = []
    for song, mine in by_song.items():
        n = len(mine)
        if n < EVERY_SHOWN:
            continue
        days = [lib.clock.day(p.start) for p in mine]
        p90 = days[max(0, int(0.9 * n) - 1)]
        songs.append({"song": song, "n": n, "first": days[0], "p90": p90,
                      "life": (p90 - days[0]).days, "last": days[-1]})
    if len(songs) < EVERY_NEEDED:
        return None
    loved = [s for s in songs if s["n"] >= EVERY_LOVED]
    for s in songs:
        s["name"] = lib.song_name(s["song"])
        s["artist"] = _song_line(lib, s["song"], by_song)["artist"]

    spans = []
    if generations.enabled(conn):
        spans = [dict(g, start=lib.clock.day(listening.parse(g["started_at"])))
                 for g in generations.generation_spans(conn) if g["started_at"] is not None]
    for s in songs:
        ended = [g for g in spans if g["start"] <= s["last"]]
        s["generation"] = ended[-1]["name"] if ended else None
    big = min(loved, key=lambda s: (-s["n"], s["first"], str(s["song"]))) if loved else \
        min(songs, key=lambda s: (-s["n"], s["first"], str(s["song"])))
    ge = None
    for g in spans:
        ended = sum(1 for s in loved if 0 <= (s["p90"] - g["start"]).days <= 21)
        if ended >= 10 and (ge is None or ended > ge["n"]):
            ge = {"name": g["name"], "start": g["start"], "n": ended}
    months = Counter(s["first"].replace(day=1) for s in loved)
    dens = max(months, key=lambda m: (months[m], m), default=None)
    if dens is not None and months[dens] < 15:
        dens = None
    for s in songs:
        del s["song"]
    return {"songs": songs, "big": big, "ge": ge, "dens": dens, "today": today,
            "start": lib.clock.day(lib.plays[0].start),
            "generations": [g["start"] for g in spans], "drawn": len(songs)}


def build_weeks(lib, now):
    """The spotlights' ridgelines: minutes by local hour for the 52 weeks ending at this
    week's Monday, oldest first. A week with no data is an empty row (§8.2)."""
    today = lib.clock.day(now)
    monday = listening.monday_of(today)
    start = monday - timedelta(weeks=52)
    lo, hi = lib.clock.midnight(start), lib.clock.midnight(monday)
    weeks = [[0.0] * 24 for _ in range(52)]
    for p, _ in lib.overlapping(lo, hi):
        for day, hour, seconds in lib.clock.segments(max(p.start, lo), min(p.end, hi)):
            weeks[(day - start).days // 7][hour] += seconds / 60
    return {"weeks": weeks}
