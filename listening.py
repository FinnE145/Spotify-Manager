"""The account's plays, loaded for the home page, and the arithmetic every card shares
(docs/specs/home-new-look-F.md §9): resolved tracks, song groups, credits, splitting a
play across hours and days, coverage and gaps, backfill and first plays.

**Read-only, no Flask, no Spotify request**, like `entities.py`: everything here is callable
against a fixture database. Nothing that pulls, imports or round-trips imports it.

Times are epoch seconds. `play.ts` is when a play *stopped* (§9.2), so it started at
`ts - ms_played`. Minutes are split across hour and day boundaries; counts, sessions and
windows use the start. Local hours and dates are the account's time zone.
"""

import calendar
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import db
import play_context

DAY = 86400.0
HOUR = 3600.0
#: A gap is this long or longer (§9.4); shorter holes are not marked.
GAP_SECONDS = DAY
#: A card shows when this share of its window is covered.
MIN_COVERAGE = 0.70


class Play:
    __slots__ = ("start", "end", "ms", "track", "song", "album", "artists", "context", "counted")

    def __init__(self, start, end, ms, track, song, album, artists, context):
        self.start, self.end, self.ms = start, end, ms
        self.track, self.song, self.album, self.artists = track, song, album, artists
        self.context = context
        self.counted = ms >= play_context.MIN_COUNTED_MS


def parse(stamp):
    """Epoch seconds of a stored UTC stamp, with or without fractions and 'Z'."""
    if not stamp:
        return None
    text = stamp.replace("Z", "+00:00")
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


class Clock:
    """Local time for one zone. Offsets change on hour boundaries in every zone Symr
    meets, so one lookup per UTC hour is enough and cached."""

    def __init__(self, name):
        self.zone = ZoneInfo(name)
        self._offsets = {}

    def offset(self, t):
        key = int(t // 900)
        found = self._offsets.get(key)
        if found is None:
            found = datetime.fromtimestamp(key * 900, self.zone).utcoffset().total_seconds()
            self._offsets[key] = found
        return found

    def local(self, t):
        """Seconds since the epoch on the local wall clock."""
        return t + self.offset(t)

    def day(self, t):
        return date.fromordinal(719163 + int(self.local(t) // DAY))

    def hour(self, t):
        return int(self.local(t) % DAY // HOUR)

    def midnight(self, day):
        """The instant local midnight starts `day`. Real local midnights, never a fixed
        offset: across a daylight-saving change a day is 23 or 25 hours long."""
        return datetime(day.year, day.month, day.day, tzinfo=self.zone).timestamp()

    def segments(self, start, end):
        """(local date, local hour, seconds) pieces of [start, end), cut at every local
        hour boundary."""
        t = start
        while t < end:
            local = self.local(t)
            boundary = t + (HOUR - local % HOUR)
            stop = min(end, boundary)
            yield date.fromordinal(719163 + int(local // DAY)), int(local % DAY // HOUR), stop - t
            t = stop


class Library:
    """One account's plays and what they resolve to, loaded once."""

    def __init__(self, conn, zone_name):
        self.clock = Clock(zone_name)
        self.tracks = {}
        for r in conn.execute("SELECT track_id, name, album_id, duration_ms FROM track"):
            self.tracks[r[0]] = (r[1], r[2], r[3])
        songs = {r[0]: r[1] for r in conn.execute("SELECT track_id, song_id FROM track_group")}
        credits = defaultdict(list)
        for r in conn.execute(
            "SELECT track_id, artist_id FROM resolved_track_artist ORDER BY track_id, position"
        ):
            if r[1] not in credits[r[0]]:
                credits[r[0]].append(r[1])
        self.artist_info = {
            r[0]: (r[1], r[2]) for r in conn.execute("SELECT artist_id, name, image_url FROM artist")
        }
        self.album_info = {
            r[0]: (r[1], r[2]) for r in conn.execute("SELECT album_id, name, image_url FROM album")
        }
        uris = {r[0]: r[1] for r in conn.execute("SELECT uri, track_id FROM played_uri_track")}

        plays = []
        shared = {}
        for ts, ms, uri, context in conn.execute(
            "SELECT ts, ms_played, spotify_track_uri, context_uri FROM play"
        ):
            end = parse(ts)
            start = end - ms / 1000.0
            track = uris.get(uri)
            if track is None:
                # Unresolved: its minutes count, nothing can be credited to it.
                plays.append(Play(start, end, ms, None, None, None, (), context))
                continue
            info = shared.get(track)
            if info is None:
                meta = self.tracks.get(track)
                song = songs.get(track)
                info = shared[track] = (
                    ("g", song) if song is not None else ("t", track),
                    meta[1] if meta else None,
                    tuple(credits.get(track, ())),
                )
            plays.append(Play(start, end, ms, track, info[0], info[1], info[2], context))
        plays.sort(key=lambda p: p.start)
        self.plays = plays
        self.starts = [p.start for p in plays]
        self.covered = coverage(conn)
        self._hourly = None
        self._song_tracks = None
        self._first_song = None

    # -- windows ----------------------------------------------------------------

    def starting(self, lo, hi):
        """Plays whose start is in [lo, hi): what counts, sessions and lists use."""
        return self.plays[bisect_left(self.starts, lo):bisect_left(self.starts, hi)]

    def overlapping(self, lo, hi):
        """(play, ms inside [lo, hi)): what minutes use. A play straddling the start of
        the window is split."""
        first = bisect_left(self.starts, lo - DAY)
        for p in self.plays[first:bisect_left(self.starts, hi)]:
            if p.start >= lo and p.end <= hi:
                yield p, p.ms
                continue
            inside = min(p.end, hi) - max(p.start, lo)
            if inside > 0:
                yield p, inside * 1000.0

    def ms_between(self, lo, hi):
        return sum(ms for _, ms in self.overlapping(lo, hi))

    # -- hours and days -----------------------------------------------------------

    def hourly(self):
        """{(local date, local hour): ms} over every play."""
        if self._hourly is None:
            out = defaultdict(float)
            clock = self.clock
            for p in self.plays:
                if not p.ms:
                    continue
                local = clock.local(p.start)
                if local % HOUR + p.ms / 1000.0 <= HOUR:
                    out[(date.fromordinal(719163 + int(local // DAY)), int(local % DAY // HOUR))] += p.ms
                else:
                    for day, hour, seconds in clock.segments(p.start, p.end):
                        out[(day, hour)] += seconds * 1000.0
            self._hourly = out
        return self._hourly

    def daily(self):
        out = defaultdict(float)
        for (day, _), ms in self.hourly().items():
            out[day] += ms
        return out

    # -- identities ----------------------------------------------------------------

    def song_track(self, song):
        """The track that stands for a song: the one played most (30 s plays), ties to
        the lower id, so it is the same on every load."""
        if self._song_tracks is None:
            counts = defaultdict(lambda: defaultdict(int))
            for p in self.plays:
                if p.track is not None:
                    counts[p.song][p.track] += 1 if p.counted else 0
            self._song_tracks = {
                key: min(tracks, key=lambda t: (-tracks[t], t)) for key, tracks in counts.items()
            }
        return self._song_tracks.get(song)

    def song_name(self, song):
        meta = self.tracks.get(self.song_track(song))
        return meta[0] if meta else ""

    def song_cover(self, song):
        meta = self.tracks.get(self.song_track(song))
        return self.album_cover(meta[1]) if meta else None

    def artist_name(self, artist_id):
        info = self.artist_info.get(artist_id)
        return info[0] if info else ""

    def artist_image(self, artist_id):
        info = self.artist_info.get(artist_id)
        return info[1] if info else None

    def album_name(self, album_id):
        info = self.album_info.get(album_id)
        return info[0] if info else ""

    def album_cover(self, album_id):
        info = self.album_info.get(album_id)
        return info[1] if info else None

    def first_counted(self):
        """{song: start of its first 30 s play}."""
        if self._first_song is None:
            out = {}
            for p in self.plays:
                if p.counted and p.song is not None and p.song not in out:
                    out[p.song] = p.start
            self._first_song = out
        return self._first_song

    # -- coverage (§9.4) -----------------------------------------------------------

    def covered_seconds(self, lo, hi):
        return sum(max(0.0, min(b, hi) - max(a, lo)) for a, b in self.covered)

    def share_covered(self, lo, hi):
        return self.covered_seconds(lo, hi) / (hi - lo) if hi > lo else 0.0

    def gaps(self, lo, hi):
        """[(start, end)] uncovered stretches of a day or more inside [lo, hi)."""
        out, at = [], lo
        for a, b in self.covered:
            if b <= lo or a >= hi:
                continue
            if a > at:
                out.append((at, a))
            at = max(at, b)
        if at < hi:
            out.append((at, hi))
        return [(a, b) for a, b in out if b - a >= GAP_SECONDS]

    def backfilled(self, now, days, switch_days):
        """The intervals a list over `days` days reads: the window itself while the
        covered time since its last gap is at least `switch_days`; otherwise the newest
        `days` days of covered time, reaching back past the gap. Returns
        (intervals, was backfilled)."""
        lo = now - days * DAY
        gaps = self.gaps(lo, now)
        if not gaps:
            return [(lo, now)], False
        after = gaps[-1][1]
        if self.covered_seconds(after, now) >= switch_days * DAY:
            return [(after, now)], False
        need, out = days * DAY, []
        for a, b in reversed(self.covered):
            a_, b_ = a, min(b, now)
            if b_ <= a_:
                continue
            take = min(need, b_ - a_)
            out.append((b_ - take, b_))
            need -= take
            if need <= 0:
                break
        if not out:
            # Nothing covered at all: there is nothing to reach back to.
            return [(lo, now)], False
        return out[::-1], True


def merge(intervals):
    out = []
    for a, b in sorted(i for i in intervals if i[1] > i[0]):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def subtract(intervals, holes):
    for h0, h1 in holes:
        cut = []
        for a, b in intervals:
            if h1 <= a or h0 >= b:
                cut.append([a, b])
                continue
            if a < h0:
                cut.append([a, h0])
            if h1 < b:
                cut.append([h1, b])
        intervals = cut
    return intervals


def coverage(conn):
    """The covered stretches, merged and sorted: every successful import's range, and the
    stretch the scrobbler read (first good poll's oldest play to the newest good poll),
    less each gap a poll flagged (more than 50 plays may have been missed there)."""
    spans = []
    for r in conn.execute(
        "SELECT range_start, range_end FROM play_import WHERE error IS NULL "
        "AND range_start IS NOT NULL AND range_end IS NOT NULL"
    ):
        spans.append((parse(r[0]), parse(r[1])))
    good = conn.execute(
        "SELECT started_at, oldest_played, newest_played, gap_warning FROM scrobble_poll "
        "WHERE error IS NULL AND retry_after IS NULL ORDER BY id"
    ).fetchall()
    holes, first, last, previous = [], None, None, None
    for r in good:
        if first is None and r[1]:
            first = parse(r[1])
        last = parse(r[0])
        if r[3] and previous and r[1]:
            holes.append((previous, parse(r[1])))
        if r[2]:
            previous = parse(r[2])
    if first is not None and last is not None:
        scrobbled = subtract(merge([(first, last)]), holes)
        spans.extend((a, b) for a, b in scrobbled)
    return [(a, b) for a, b in merge(spans)]


def poller_stop(conn):
    """The poller's stop, as `(states, last_good)`: `paused` while it is switched off,
    `failing` while its last three polls all failed. `last_good` is the newest poll row
    that read the endpoint, or None; it is what tells one stop from the next."""
    states = []
    if db.get_meta(conn, "scrobble_enabled") == "0":
        states.append("paused")
    last = conn.execute("SELECT error FROM scrobble_poll ORDER BY id DESC LIMIT 3").fetchall()
    if len(last) == 3 and all(row["error"] is not None for row in last):
        states.append("failing")
    if not states:
        return [], None
    good = conn.execute(
        "SELECT id, started_at FROM scrobble_poll WHERE error IS NULL AND retry_after IS NULL "
        "ORDER BY id DESC LIMIT 1").fetchone()
    return states, good


def month_start(day):
    return day.replace(day=1)


def days_in_month(year, month):
    return calendar.monthrange(year, month)[1]


def monday_of(day):
    return day - timedelta(days=day.weekday())


def index_at(sorted_list, value):
    return bisect_right(sorted_list, value)
