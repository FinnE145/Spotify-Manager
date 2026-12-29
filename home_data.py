"""One builder per home card (docs/specs/home-new-look-F.md §9, §10): plain data, never
formatted text or coordinates, which are `home_view`'s.

**Read-only, no Flask, no Spotify request.** Each builder takes the account's loaded plays
(`listening.Library`) and `now` (epoch seconds) and returns a dict, or None when its card
cannot show. The definitions are the handoff's `07-data/data-definitions.md` with §9.2's
changes; the figures differ from the mockups' where those matched songs by text or counted
short plays.
"""

import math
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


# -- 10, 17, 22: the curiosities ------------------------------------------------------------


def _song_counts(lib):
    return Counter(p.song for p in lib.plays if p.counted and p.song)


def build_once(lib):
    once = sum(1 for n in _song_counts(lib).values() if n == 1)
    return {"songs": once} if once else None


def build_top_song(lib):
    counts = _song_counts(lib)
    if not counts:
        return None
    first = lib.first_counted()
    minutes = defaultdict(float)
    for p in lib.plays:
        if p.song in counts:
            minutes[p.song] += p.ms
    ranked = sorted(counts, key=lambda s: (-counts[s], -minutes[s], first[s]))
    best = ranked[0]
    second = counts[ranked[1]] if len(ranked) > 1 else 0
    if counts[best] < 25 or counts[best] - second < 3:
        return None
    return {"id": lib.song_track(best), "name": lib.song_name(best), "plays": counts[best]}


def build_biggest_day(lib):
    daily = lib.daily()
    if not daily:
        return None
    day = min(daily, key=lambda d: (-daily[d], d))
    minutes = daily[day] / 60000
    return {"day": day, "minutes": minutes} if minutes >= 180 else None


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
