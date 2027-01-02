"""Home's curiosities (docs/specs/home-rest-G1.md §10): generators that each return every
fact worth showing for an account, and the slots that show them.

**No Flask, no Spotify request.** The one writer of `curiosity_shown`. A fact has to be
notable for this account, by the bar in its generator, so a generator with nothing over its
bar returns nothing: no fact is shown because a slot was empty. A fact keeps the text it
was given; it does not tick up. Plays count from 30 seconds; minutes count every play.
"""

import bisect
import json
import random
import threading
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import db
import generations
import home_data
import listening
import scoring
import snapshot
from home_format import clean, cut, date_long, date_short, fmt_int, month_year

#: How many characters a name may take in a fact's line.
NAME_CHARS = 40
#: Onboarding's answer: the playlist that holds nearly everything (setup.CATCH_ALL_KEY).
CATCH_ALL_KEY = "catch_all_playlist_id"
REPEAT_DAYS = 60
#: A category shown this recently is half as likely.
RECENT_CATEGORY_DAYS = 3
ON_THIS_DAY_WEIGHT = 3
#: The hour each of the first three slots changes (§10.2); the rest change at 5.
SLOT_HOURS = (5, 13, 21)
SEASONS = (("summer", "May to August", (5, 6, 7, 8)), ("winter", "November to February", (11, 12, 1, 2)))


class Fact:
    def __init__(self, category, key, top, big, unit, below, about=(None, None), today_only=False):
        self.category, self.key = category, f"{category}:{key}"
        self.top, self.big, self.unit, self.below = top, str(big), unit, below
        self.entity_kind, self.entity_id = about
        self.today_only = today_only

    @property
    def about(self):
        return (self.entity_kind, self.entity_id) if self.entity_kind else None


def _name(text):
    return cut(clean(text), NAME_CHARS)


def _n(count, one, many=None):
    return one if count == 1 else many or one + "s"


def _clear_winner(counts, lead=1):
    """The top key of `counts`, or None: a tie (or too small a lead) skips the fact."""
    if not counts:
        return None
    ordered = sorted(counts, key=lambda k: (-counts[k], str(k)))
    if len(ordered) > 1 and counts[ordered[0]] - counts[ordered[1]] < lead:
        return None
    return ordered[0]


def _top(counts, n, floor=None):
    ordered = sorted((k for k in counts if floor is None or counts[k] >= floor),
                     key=lambda k: (-counts[k], str(k)))
    return ordered[:n]


class Facts:
    """One account's data as the generators read it, worked out once."""

    def __init__(self, conn, lib, now):
        self.conn, self.lib, self.now = conn, lib, now
        self.today = lib.clock.day(now)
        self.plays = [p for p in lib.plays if p.counted and p.song]
        self.by_song = defaultdict(list)
        self.by_artist = defaultdict(list)
        self.by_album = defaultdict(list)
        for p in self.plays:
            self.by_song[p.song].append(p)
            for artist in p.artists:
                self.by_artist[artist].append(p)
            if p.album:
                self.by_album[p.album].append(p)
        self.days = [lib.clock.day(p.start) for p in self.plays]
        self._export = None
        self._songs = None

    def day(self, p):
        return self.lib.clock.day(p.start)

    def song(self, song):
        return _name(self.lib.song_name(song))

    def artist(self, artist):
        return _name(self.lib.artist_name(artist))

    def album(self, album):
        return _name(self.lib.album_name(album))

    def about_song(self, song):
        return ("song", str(song))

    def artists_of(self, song):
        for p in self.by_song[song]:
            if p.artists:
                return p.artists
        return ()

    def lead_artist(self, song):
        artists = self.artists_of(song)
        return self.artist(artists[0]) if artists else ""

    def export(self):
        """Export rows with what only an export knows: (start, ms, track, skipped, shuffle,
        platform, country, offline)."""
        if self._export is None:
            uris = {r[0]: r[1] for r in self.conn.execute("SELECT uri, track_id FROM played_uri_track")}
            self._export = [
                (listening.parse(r[0]) - r[1] / 1000.0, r[1], uris.get(r[2]), r[3], r[4], r[5], r[6], r[7])
                for r in self.conn.execute(
                    "SELECT ts, ms_played, spotify_track_uri, skipped, shuffle, platform, "
                    "conn_country, offline FROM play WHERE source = 'export'")]
        return self._export

    def song_of(self, track):
        if self._songs is None:
            self._songs = {p.track: p.song for p in self.lib.plays if p.track is not None}
        return self._songs.get(track)


# -- songs --------------------------------------------------------------------------


def once(f):
    counts = {s: len(v) for s, v in f.by_song.items()}
    ones = sum(1 for n in counts.values() if n == 1)
    out = []
    if ones >= 10:
        out.append(Fact("once", "1", "You've played", fmt_int(ones), "songs", "exactly once"))
    for cutoff in (25, 50, 100):
        n = sum(1 for v in counts.values() if v >= cutoff)
        if n >= 10:
            out.append(Fact("once", str(cutoff), "You've played", fmt_int(n), "songs",
                            f"{cutoff} times or more"))
    return out


def top_song(f):
    counts = {s: len(v) for s, v in f.by_song.items()}
    best = _clear_winner(counts, 3)
    if best is None or counts[best] < 25:
        return []
    return [Fact("top_song", str(best), f"{f.song(best)} has", fmt_int(counts[best]), "plays",
                 "making it your #1 song", f.about_song(best))]


def top_song_year(f):
    years = defaultdict(Counter)
    for p, day in zip(f.plays, f.days):
        years[day.year][p.song] += 1
    out = []
    for year, counts in sorted(years.items()):
        best = _clear_winner(counts)
        if best is not None and counts[best] >= 20:
            out.append(Fact("top_song_year", str(year), f"You played {f.song(best)}", fmt_int(counts[best]),
                            "times", f"in {year}, more than any other song", f.about_song(best)))
    return out


def _played_through(f, p):
    meta = f.lib.tracks.get(p.track)
    return bool(meta and meta[2] and p.ms >= 0.95 * meta[2])


def length(f):
    found = {}
    for song, plays in f.by_song.items():
        track = f.lib.song_track(song)
        meta = f.lib.tracks.get(track)
        if meta and meta[2] and any(_played_through(f, p) for p in plays):
            found[song] = meta[2]
    if len(found) < 10:
        return []
    out = []
    for word, pick in (("shortest", min), ("longest", max)):
        best = pick(found.values())
        songs = [s for s in found if found[s] == best]
        if len(songs) != 1:
            continue
        song = songs[0]
        minutes, seconds = best >= 60000, best // 1000
        out.append(Fact("length", word, f"The {word} song you've played is {f.song(song)}",
                        fmt_int(best // 60000 if minutes else seconds),
                        _n(best // 60000 if minutes else seconds, "minute" if minutes else "second"),
                        f"by {f.lead_artist(song)}", f.about_song(song)))
    return out


def finishing(f):
    by_song = defaultdict(list)
    for start, ms, track, skipped, *_ in f.export():
        meta = f.lib.tracks.get(track)
        if meta and meta[2] and ms >= 30000:
            by_song[f.song_of(track)].append(not skipped and ms >= 0.95 * meta[2])
    lengths = {}
    for song, done in by_song.items():
        if song is not None and len(done) >= 5 and all(done):
            meta = f.lib.tracks.get(f.lib.song_track(song))
            if meta and meta[2]:
                lengths[song] = meta[2]
    out = []
    for i, song in enumerate(_top(lengths, 2)):
        minutes = lengths[song] // 60000
        line = "The longest song you always finish is" if not i else f"You always finish {f.song(song)}"
        below = f"{f.song(song)} by {f.lead_artist(song)}" if not i else f"by {f.lead_artist(song)}"
        out.append(Fact("finishing", str(song), line, fmt_int(minutes), _n(minutes, "minute"), below,
                        f.about_song(song)))
    return out


def song_day(f):
    days = Counter((p.song, day) for p, day in zip(f.plays, f.days))
    best = {}
    for (song, day), n in days.items():
        if n >= 10 and (song not in best or n > best[song][0]):
            best[song] = (n, day)
    out = []
    ordered = sorted(best, key=lambda s: (-best[s][0], best[s][1], str(s)))[:15]
    for i, song in enumerate(ordered):
        n, day = best[song]
        first = not i and (len(ordered) == 1 or best[ordered[1]][0] < n)
        below = f"on {date_long(day)}" + (", your most in one day" if first else "")
        out.append(Fact("song_day", str(song), f"You played {f.song(song)}", fmt_int(n), "times", below,
                        f.about_song(song)))
    return out


def in_a_row(f):
    best, previous, run = {}, None, 0
    for p in f.plays:
        run = run + 1 if p.song == previous else 1
        previous = p.song
        if run >= 8 and run > best.get(p.song, 0):
            best[p.song] = run
    out = []
    ordered = _top(best, 15)
    for i, song in enumerate(ordered):
        n = best[song]
        if not i and (len(ordered) == 1 or best[ordered[1]] < n):
            out.append(Fact("in_a_row", str(song), "Your longest back-to-back run is", fmt_int(n), "plays",
                            f"of {f.song(song)}", f.about_song(song)))
        else:
            out.append(Fact("in_a_row", str(song), f"You once played {f.song(song)}", fmt_int(n), "times",
                            "in a row", f.about_song(song)))
    return out


def firsts(f):
    if not f.plays:
        return []
    first, day = f.plays[0], f.days[0]
    out = [Fact("firsts", "ever", "The first song Symr has for you is", day.year, "",
                f"{f.song(first.song)} by {f.lead_artist(first.song)}, on {date_long(day)}",
                f.about_song(first.song))]
    seen = {day.year}
    for p, day in zip(f.plays, f.days):
        if day.year not in seen:
            seen.add(day.year)
            out.append(Fact("firsts", str(day.year), f"Your first song of {day.year} was", date_short(day), "",
                            f"{f.song(p.song)} by {f.lead_artist(p.song)}", f.about_song(p.song)))
    return out


def _ago(f, seconds):
    years = int(seconds / (365 * listening.DAY))
    return f"{years} {_n(years, 'year')}"


def gone_quiet(f):
    found = {}
    for song, plays in f.by_song.items():
        away = f.now - plays[-1].start
        if len(plays) >= 50 and away >= 365 * listening.DAY:
            found[song] = away * len(plays)
    return [Fact("gone_quiet", str(s), f"You once played {f.song(s)}", fmt_int(len(f.by_song[s])), "times",
                 f"and haven't played it in {_ago(f, f.now - f.by_song[s][-1].start)}", f.about_song(s))
            for s in _top(found, 20)]


def _longest_break(f, plays, total, after):
    """(days, index of the play that came back) of the longest break of a year or more that
    was followed by `after` plays."""
    best = None
    for i in range(1, len(plays)):
        days = (f.day(plays[i]) - f.day(plays[i - 1])).days
        if days >= 365 and len(plays) - i >= after and len(plays) >= total and (not best or days > best[0]):
            best = (days, i)
    return best


def came_back(f):
    found = {}
    for song, plays in f.by_song.items():
        best = _longest_break(f, plays, 10, 3)
        if best:
            found[song] = best[0]
    out = []
    ordered = _top(found, 20)
    for i, song in enumerate(ordered):
        days = found[song]
        if not i and (len(ordered) == 1 or found[ordered[1]] < days):
            out.append(Fact("came_back", str(song), "Your longest wait before going back to a song is",
                            fmt_int(days), "days", f"for {f.song(song)}", f.about_song(song)))
        else:
            out.append(Fact("came_back", str(song), "You went", fmt_int(days), "days",
                            f"without playing {f.song(song)}, then came back to it", f.about_song(song)))
    return out


def staying_power(f):
    recent = f.now - 90 * listening.DAY
    found = []
    for song, plays in f.by_song.items():
        lately = sum(1 for p in plays if p.start >= recent)
        if lately >= 3 and f.now - plays[0].start >= 730 * listening.DAY:
            found.append((plays[0].start, str(song), song, lately))
    out = []
    for i, (start, _, song, lately) in enumerate(sorted(found)[:5]):
        year = f.lib.clock.day(start).year
        line = (f"The oldest song still in your rotation is {f.song(song)}" if not i
                else f"Still in your rotation: {f.song(song)}")
        out.append(Fact("staying_power", str(song), line, year, "",
                        f"first played, {lately} times in the past 90 days", f.about_song(song)))
    return out


def speed(f):
    found = {}
    for song, plays in f.by_song.items():
        if len(plays) >= 25:
            took = plays[24].start - plays[0].start
            if took <= 7 * listening.DAY:
                found[song] = took
    ordered = sorted(found, key=lambda s: (found[s], str(s)))[:10]
    out = []
    for i, song in enumerate(ordered):
        hours = int(found[song] // 3600)
        days = int(found[song] // listening.DAY)
        big, unit = (hours, _n(hours, "hour")) if days < 2 else (days, "days")
        first = not i and (len(ordered) == 1 or found[ordered[1]] > found[song])
        if first:
            out.append(Fact("speed", str(song), f"{f.song(song)} reached 25 plays in", fmt_int(big), unit,
                            "faster than any other song", f.about_song(song)))
        else:
            out.append(Fact("speed", str(song), f"{f.song(song)} went from first play to 25 plays in",
                            fmt_int(big), unit, "", f.about_song(song)))
    return out


def names(f):
    lengths = {s: len(f.lib.song_name(s)) for s in f.by_song}
    best = _clear_winner(lengths)
    if best is None or lengths[best] < 40:
        return []
    return [Fact("names", str(best), "Your longest song title has", fmt_int(lengths[best]), "characters",
                 _name(f.lib.song_name(best)), f.about_song(best))]


def credited(f):
    counts = {s: len(f.artists_of(s)) for s in f.by_song}
    best = _clear_winner(counts)
    if best is None or counts[best] < 5:
        return []
    return [Fact("credited", str(best), f"{f.song(best)} credits", fmt_int(counts[best]), "artists",
                 "the most of any song you've played", f.about_song(best))]


# -- skips (need an export) ------------------------------------------------------------


def _skip_counts(f):
    played, skipped = Counter(), Counter()
    for _, ms, track, skip, *_ in f.export():
        song = f.song_of(track)
        if song is None or ms < 1000:
            continue
        played[song] += 1
        if skip:
            skipped[song] += 1
    return played, skipped


def skipped(f):
    played, skips = _skip_counts(f)
    out = []
    ordered = _top(skips, 10, 15)
    for i, song in enumerate(ordered):
        n = skips[song]
        if not i and (len(ordered) == 1 or skips[ordered[1]] < n):
            out.append(Fact("skipped", str(song), f"Your most skipped song is {f.song(song)}", fmt_int(n),
                            "skips", f"out of {fmt_int(played[song])} plays", f.about_song(song)))
        else:
            out.append(Fact("skipped", str(song), f"You've skipped {f.song(song)}", fmt_int(n), "times",
                            f"out of {fmt_int(played[song])} plays", f.about_song(song)))
    return out


def never_skipped(f):
    played, skips = _skip_counts(f)
    clean_songs = {s: n for s, n in played.items() if not skips.get(s)}
    return [Fact("never_skipped", str(s), f"You've played {f.song(s)}", fmt_int(clean_songs[s]), "times",
                 "without skipping it once", f.about_song(s))
            for s in _top(clean_songs, 10, 25)]


def under_thirty(f):
    started = {p.song for p in f.lib.plays if p.song and p.ms >= 1000}
    never = len(started - set(f.by_song))
    if never < 50:
        return []
    return [Fact("under_thirty", "all", "You've started", fmt_int(never), "songs",
                 "and never got 30 seconds into them")]


# -- artists -----------------------------------------------------------------------------


def one_play(f):
    if len(f.by_artist) < 50:
        return []
    once_only = sum(1 for v in f.by_artist.values() if len(v) == 1)
    if once_only < 10:
        return []
    return [Fact("one_play", "all", f"Of the {fmt_int(len(f.by_artist))} artists you've played",
                 fmt_int(once_only), "artists", "got exactly one play")]


def breadth(f):
    songs = {a: len({p.song for p in v}) for a, v in f.by_artist.items()}
    return [Fact("breadth", a, "You've played", fmt_int(songs[a]), "songs", f"by {f.artist(a)}", ("artist", a))
            for a in _top(songs, 10, 50)]


def _song_counts_of(f, artist):
    return Counter(p.song for p in f.by_artist[artist])


def one_song(f):
    found = {}
    for artist in f.by_artist:
        counts = _song_counts_of(f, artist)
        (best, n), rest = counts.most_common(1)[0], sum(counts.values())
        if n >= 25 and rest - n < 5:
            found[artist] = (n, best)
    ordered = sorted(found, key=lambda a: (-found[a][0], a))[:15]
    return [Fact("one_song", a, f"{f.song(found[a][1])} has", fmt_int(found[a][0]), "plays",
                 f"but you've barely played anything else by {f.artist(a)}", ("artist", a)) for a in ordered]


def concentration(f):
    taken = {fact.entity_id for fact in one_song(f)}
    found = {}
    for artist, plays in f.by_artist.items():
        if artist in taken or len(plays) < 50:
            continue
        counts = _song_counts_of(f, artist)
        best, n = counts.most_common(1)[0]
        if len(counts) >= 3 and n / len(plays) >= 0.7:
            found[artist] = (n / len(plays), best)
    ordered = sorted(found, key=lambda a: (-found[a][0], a))[:15]
    return [Fact("concentration", a, f"{f.song(found[a][1])} is", fmt_int(round(100 * found[a][0])), "%",
                 f"of everything you've played by {f.artist(a)}", ("artist", a)) for a in ordered]


def artist_quiet(f):
    found = {a: len(v) for a, v in f.by_artist.items()
             if len(v) >= 100 and f.now - v[-1].start >= 365 * listening.DAY}
    return [Fact("artist_quiet", a, f"You once played {f.artist(a)}", fmt_int(found[a]), "times",
                 f"and haven't in {_ago(f, f.now - f.by_artist[a][-1].start)}", ("artist", a))
            for a in _top(found, 15)]


def artist_back(f):
    found = {}
    for artist, plays in f.by_artist.items():
        best = _longest_break(f, plays, 30, 1)
        if best:
            found[artist] = best[0]
    return [Fact("artist_back", a, "You went", fmt_int(found[a]), "days",
                 f"without playing {f.artist(a)}, then came back", ("artist", a)) for a in _top(found, 15)]


def artist_day(f):
    days = Counter((a, f.day(p)) for a, v in f.by_artist.items() for p in v)
    best = {}
    for (artist, day), n in days.items():
        if n >= 25 and (artist not in best or n > best[artist][0]):
            best[artist] = (n, day)
    ordered = sorted(best, key=lambda a: (-best[a][0], a))[:15]
    return [Fact("artist_day", a, f"You played {f.artist(a)}", fmt_int(best[a][0]), "times",
                 f"on {date_long(best[a][1])}", ("artist", a)) for a in ordered]


def _year_minutes(f, key_of):
    out = defaultdict(lambda: defaultdict(float))
    for p in f.lib.plays:
        key = key_of(p)
        if key is None:
            continue
        for k in key if isinstance(key, tuple) else (key,):
            out[f.lib.clock.day(p.start).year][k] += p.ms / 60000
    return out


def top_artist_year(f):
    out = []
    for year, minutes in sorted(_year_minutes(f, lambda p: p.artists or None).items()):
        best = _clear_winner(minutes)
        if best is not None and minutes[best] >= 600:
            out.append(Fact("top_artist_year", str(year), f"You played {f.artist(best)} for",
                            fmt_int(minutes[best] // 60), "hours", f"in {year}, more than any other artist",
                            ("artist", best)))
    return out


def seasons(f):
    total = len(f.plays)
    out = []
    for season, words, months in SEASONS:
        own = sum(1 for d in f.days if d.month in months) / total if total else 0
        found = {}
        for artist, plays in f.by_artist.items():
            if len(plays) < 50:
                continue
            days = [f.day(p) for p in plays]
            inside = [d for d in days if d.month in months]
            share = len(inside) / len(days)
            # A winter runs over the new year, so it is counted by the year it starts in.
            years = {d.year - (1 if d.month <= 2 else 0) if season == "winter" else d.year for d in inside}
            if share >= 0.6 and share >= 1.5 * own and len(years) >= 2:
                found[artist] = share
        for artist in _top(found, 10):
            out.append(Fact("seasons", f"{season}:{artist}", f"{f.artist(artist)} is your {season} artist",
                            fmt_int(round(100 * found[artist])), "%", f"of their plays land in {words}",
                            ("artist", artist)))
    return out[:10]


def late_night(f):
    found = {}
    for artist, plays in f.by_artist.items():
        if len(plays) >= 50:
            share = sum(1 for p in plays if f.lib.clock.hour(p.start) < 5) / len(plays)
            if share >= 0.4:
                found[artist] = share
    return [Fact("late_night", a, "", fmt_int(round(100 * found[a])), "%",
                 f"of your plays of {f.artist(a)} are between midnight and 5 am", ("artist", a))
            for a in _top(found, 10)]


# -- albums ------------------------------------------------------------------------------


def _album_lead(f, album):
    for p in f.by_album.get(album, ()):
        if p.artists:
            return f.artist(p.artists[0])
    return ""


def top_album_year(f):
    out = []
    for year, minutes in sorted(_year_minutes(f, lambda p: p.album).items()):
        best = _clear_winner(minutes)
        if best is not None and minutes[best] >= 300:
            out.append(Fact("top_album_year", str(year), f"You played {f.album(best)} by {_album_lead(f, best)} for",
                            fmt_int(minutes[best] // 60), "hours", f"in {year}, more than any other album",
                            ("album", best)))
    return out


def album_day(f):
    minutes = defaultdict(float)
    for p in f.lib.plays:
        if p.album:
            minutes[(p.album, f.lib.clock.day(p.start))] += p.ms / 60000
    best = {}
    for (album, day), m in minutes.items():
        if m >= 120 and (album not in best or m > best[album][0]):
            best[album] = (m, day)
    ordered = sorted(best, key=lambda a: (-best[a][0], a))[:10]
    return [Fact("album_day", a, f"You played {f.album(a)} by {_album_lead(f, a)} for", fmt_int(best[a][0]),
                 "minutes", f"on {date_long(best[a][1])}", ("album", a)) for a in ordered]


def album_back(f):
    found = {}
    for album, plays in f.by_album.items():
        best = _longest_break(f, plays, 30, 1)
        if best:
            found[album] = best[0]
    return [Fact("album_back", a, "You went", fmt_int(found[a]), "days",
                 f"without playing {f.album(a)}, then came back", ("album", a)) for a in _top(found, 10)]


def _tracklists(f, albums):
    out = {}
    albums = list(albums)
    for i in range(0, len(albums), 500):
        part = albums[i:i + 500]
        for r in f.conn.execute(
            "SELECT album_id, tracklist_json FROM album WHERE tracklist_json IS NOT NULL "
            f"AND album_id IN ({','.join('?' * len(part))})", part
        ):
            out[r[0]] = json.loads(r[1])
    return out


def start_to_finish(f):
    lists = {a: [i.get("id") for i in items] for a, items in _tracklists(f, f.by_album).items() if len(items) >= 4}
    sizes = _tracklists(f, lists)
    at, last, done = {}, {}, set()
    for p in f.plays:
        ids = lists.get(p.album)
        if ids is None:
            last["any"] = p.album
            continue
        # Any other play in between breaks the run, as does a pause past a session's.
        if at.get(p.album) and (p.start - last[p.album][0] > home_data.SESSION_GAP or last["any"] != p.album):
            at[p.album] = 0
        step = at.get(p.album, 0)
        if p.track == ids[step]:
            step += 1
        else:
            step = 1 if p.track == ids[0] else 0
        at[p.album], last[p.album], last["any"] = step, (p.start + p.ms / 1000, p.album), p.album
        if step == len(ids):
            done.add(p.album)
            at[p.album] = 0
    best = {a: sum(i.get("duration_ms") or 0 for i in sizes[a]) for a in done}
    top = _clear_winner(best)
    if top is None:
        return []
    return [Fact("start_to_finish", top, "The longest album you've played start to finish runs",
                 fmt_int(best[top] // 60000), "minutes", f"{f.album(top)} by {_album_lead(f, top)}",
                 ("album", top))]


def to_finish(f):
    if not f.lib.plays or f.now - f.lib.plays[0].start < 365 * listening.DAY:
        return []
    ranked, _ = home_data.album_progress(f.lib, f.conn, f.now)
    out = []
    for row in ranked:
        if row["songs"] and 1 <= row["left"] <= 3:
            out.append(Fact("to_finish", row["id"], f"{_name(row['name'])} by {_name(row['artist'])} has",
                            fmt_int(row["left"]), _n(row["left"], "song"), "left to hear", ("album", row["id"])))
    return out[:10]


def release_week(f):
    dates = {}
    albums = list(f.by_album)
    for i in range(0, len(albums), 500):
        part = albums[i:i + 500]
        for r in f.conn.execute(
            "SELECT album_id, release_date FROM album WHERE release_date_precision = 'day' "
            f"AND album_id IN ({','.join('?' * len(part))})", part
        ):
            dates[r[0]] = r[1]
    songs = defaultdict(set)
    for p, day in zip(f.plays, f.days):
        out = dates.get(p.album)
        if out and day.year == f.today.year and 0 <= (day - date.fromisoformat(out)).days < 7:
            songs[day.year].add(p.song)
    return [Fact("release_week", str(year), "You played", fmt_int(len(v)), "songs",
                 "in their release week this year") for year, v in songs.items() if len(v) >= 5]


# -- time ------------------------------------------------------------------------------------


def on_this_day(f):
    daily = f.lib.daily()
    if not daily:
        return []
    ordered = sorted(daily.values())
    median = ordered[len(ordered) // 2] / 60000
    lifetime_song = {s: len(v) for s, v in f.by_song.items()}
    lifetime_artist = {a: len(v) for a, v in f.by_artist.items()}
    out = []
    for back in range(1, f.today.year - min(daily).year + 1):
        try:
            day = f.today.replace(year=f.today.year - back)
        except ValueError:
            continue  # February 29
        lo, hi = f.lib.clock.midnight(day), f.lib.clock.midnight(day + timedelta(days=1))
        plays = [p for p in f.lib.starting(lo, hi) if p.counted and p.song]
        words = f"On this day {back} {_n(back, 'year')} ago"
        found = []
        minutes = daily.get(day, 0) / 60000
        if minutes >= 120 and minutes >= 1.5 * median:
            artists = Counter()
            for p in f.lib.starting(lo, hi):
                for a in p.artists:
                    artists[a] += p.ms
            if artists:
                top = max(artists, key=lambda a: (artists[a], a))
                found.append(Fact("on_this_day", f"{back}:minutes", f"{words} you played", fmt_int(minutes),
                                  "minutes", f"mostly {f.artist(top)}", ("artist", top), True))
        songs = Counter(p.song for p in plays)
        for song in _top(songs, 1, 5):
            found.append(Fact("on_this_day", f"{back}:song", f"{words} you played {f.song(song)}",
                              fmt_int(songs[song]), "times", "", f.about_song(song), True))
        artists = Counter(a for p in plays for a in p.artists)
        for artist in _top(artists, 1, 10):
            found.append(Fact("on_this_day", f"{back}:artist", f"{words} you played {f.artist(artist)}",
                              fmt_int(artists[artist]), "times", "", ("artist", artist), True))
        for p in plays:
            if f.by_song[p.song][0] is p and lifetime_song[p.song] >= 50:
                found.append(Fact("on_this_day", f"{back}:first:{p.song}", f"{words} you first played",
                                  fmt_int(lifetime_song[p.song]), "plays ago",
                                  f"{f.song(p.song)}, which you went on to love", f.about_song(p.song), True))
                break
        for p in plays:
            new = next((a for a in p.artists if f.by_artist[a][0] is p and lifetime_artist[a] >= 100), None)
            if new:
                found.append(Fact("on_this_day", f"{back}:met:{new}", f"{words} you first played",
                                  fmt_int(lifetime_artist[new]), "plays ago",
                                  f"{f.artist(new)}, now a mainstay", ("artist", new), True))
                break
        out += found[:5]
    return out


def big_days(f):
    daily = {d: ms / 60000 for d, ms in f.lib.daily().items()}
    if not daily:
        return []
    ordered = sorted(daily.values())
    median = ordered[len(ordered) // 2]
    out = []
    ranked = _top(daily, 10, 3 * median)
    for i, day in enumerate(ranked):
        minutes = daily[day]
        if not i and (len(ranked) == 1 or daily[ranked[1]] < minutes):
            out.append(Fact("big_days", day.isoformat(), "Your biggest day ever", fmt_int(minutes), "minutes",
                            f"on {date_long(day)}, over {int(minutes // 60)} hours"))
        else:
            out.append(Fact("big_days", day.isoformat(), "You listened for", fmt_int(minutes), "minutes",
                            f"on {date_long(day)}"))
    return out


def months(f):
    totals = defaultdict(float)
    for d, ms in f.lib.daily().items():
        totals[d.replace(day=1)] += ms / 60000
    this = f.today.replace(day=1)
    whole = {m: v for m, v in totals.items()
             if m < this and f.lib.share_covered(f.lib.clock.midnight(m),
                                                f.lib.clock.midnight((m + timedelta(days=32)).replace(day=1))) >= 0.95}
    if len(whole) < 3:
        return []
    out = []
    best = _clear_winner(whole)
    if best is not None:
        out.append(Fact("months", "ever", "Your biggest month was", fmt_int(whole[best] // 60), "hours",
                        f"{best:%B %Y}"))
    for year in sorted({m.year for m in whole}):
        of_year = {m: v for m, v in whole.items() if m.year == year}
        top = _clear_winner(of_year)
        if top is not None and len(of_year) >= 3:
            out.append(Fact("months", str(year), f"Your biggest month of {year} was", fmt_int(of_year[top] // 60),
                            "hours", f"{top:%B}"))
    return out


def streaks(f):
    days = sorted(d for d, ms in f.lib.daily().items() if ms >= 60000)
    runs, run = [], []
    for d in days:
        if run and (d - run[-1]).days == 1:
            run.append(d)
        else:
            run = [d]
            runs.append(run)
    out = []
    for r in sorted((r for r in runs if len(r) >= 14), key=lambda r: (-len(r), r[0]))[:5]:
        under_way = (f.today - r[-1]).days <= 1
        if under_way:
            out.append(Fact("streaks", r[0].isoformat(), "You've listened every day for", fmt_int(len(r)), "days",
                            f"in a row, since {date_long(r[0])}, and counting"))
        else:
            out.append(Fact("streaks", r[0].isoformat(), "You listened every day for", fmt_int(len(r)), "days",
                            f"in a row, from {date_long(r[0])} to {date_long(r[-1])}"))
    return out


def parts_of_day(f):
    hourly = f.lib.hourly()
    total = sum(hourly.values()) / 60000
    if not total:
        return []
    out = []
    for key, words, hours in (("night", "between midnight and 5 am", range(0, 5)),
                              ("evening", "after 6 pm", range(18, 24)), ("early", "before 9 am", range(5, 9))):
        minutes = sum(ms for (_, h), ms in hourly.items() if h in hours) / 60000
        if minutes >= 0.05 * total:
            out.append(Fact("parts_of_day", key, "You've listened for", fmt_int(minutes), "minutes", words))
    return out


def weekdays(f):
    daily = f.lib.daily()
    if not daily:
        return []
    first = min(daily)
    totals, counts = [0.0] * 7, [0] * 7
    d = first
    while d <= f.today:
        if f.lib.covered_seconds(f.lib.clock.midnight(d), f.lib.clock.midnight(d + timedelta(days=1))) > 0:
            counts[d.weekday()] += 1
            totals[d.weekday()] += daily.get(d, 0) / 60000
        d += timedelta(days=1)
    means = {i: totals[i] / counts[i] for i in range(7) if counts[i]}
    best = _clear_winner(means)
    if best is None or means[best] < 1.1 * (sum(means.values()) / len(means)):
        return []
    name = date(2024, 1, 1 + best).strftime("%A")
    return [Fact("weekdays", name, f"{name} is your busiest day, with", fmt_int(means[best]), "minutes", "on average")]


def sessions(f):
    found, current = [], None
    for p in f.lib.plays:
        if current and p.start - current[1] <= home_data.SESSION_GAP:
            current[1] = max(current[1], p.end)
            current[2] += p.ms
        else:
            current = [p.start, p.end, p.ms]
            found.append(current)
    long = sorted((s for s in found if s[2] >= 6 * 3600000), key=lambda s: (-s[2], s[0]))[:5]
    out = []
    for i, s in enumerate(long):
        day = f.lib.clock.day(s[0])
        hours = fmt_int(s[2] // 3600000)
        first = not i and (len(long) == 1 or long[1][2] < s[2])
        out.append(Fact("sessions", day.isoformat(), "Your longest session ran" if first else "A session once ran",
                        hours, "hours", f"on {date_long(day)}"))
    return out


def totals(f):
    days = sum(p.ms for p in f.lib.plays) / 86400000
    if days < 10:
        return []
    return [Fact("totals", "days", "You've listened for", fmt_int(days), "days", "of nonstop music")]


def pace(f):
    lo = f.now - 365 * listening.DAY
    total = sum(p.ms for p in f.lib.plays) / 60000
    year = f.lib.ms_between(lo, f.now) / 60000
    if year < 1000 or f.lib.share_covered(lo, f.now) < listening.MIN_COVERAGE:
        return []
    step = 100000 if total >= 100000 else 10000
    target = (int(total // step) + 1) * step
    days = (target - total) / (year / 365)
    if not 1 <= days <= 365:
        return []
    when = f.today + timedelta(days=int(days))
    return [Fact("pace", str(target), "At this pace you'll pass", fmt_int(target), "minutes", f"on {date_long(when)}")]


def new_artists(f):
    lo = f.now - 30 * listening.DAY
    if not f.lib.plays or f.lib.plays[0].start > f.now - 182 * listening.DAY:
        return []
    found = sum(1 for v in f.by_artist.values() if v[0].start >= lo)
    if found < 10:
        return []
    return [Fact("new", "artists", "You found", fmt_int(found), "new artists", "in the past 30 days")]


# -- habits (need an export) ------------------------------------------------------------------


def shuffle(f):
    rows = [r for r in f.export() if r[1] >= 30000 and r[4] is not None]
    if not rows:
        return []
    overall = sum(1 for r in rows if r[4]) / len(rows)
    out = [Fact("shuffle", "all", "You listen on shuffle", fmt_int(round(100 * overall)), "%", "of the time")]
    by_artist = defaultdict(list)
    artists = {}
    for p in f.plays:
        artists.setdefault(p.track, p.artists)
    for r in rows:
        for a in artists.get(r[2], ()):
            by_artist[a].append(bool(r[4]))
    found = {}
    for artist, v in by_artist.items():
        if len(v) >= 50:
            share = sum(v) / len(v)
            if abs(share - overall) >= 0.3 and (share >= 0.9 or share <= 0.1):
                found[artist] = (abs(share - overall), share)
    for artist in sorted(found, key=lambda a: (-found[a][0], a))[:5]:
        share = found[artist][1]
        word = "shuffle" if share >= 0.5 else "don't shuffle"
        out.append(Fact("shuffle", artist, f"You almost always {word} {f.artist(artist)}",
                        fmt_int(round(100 * share)), "%", "of their plays are on shuffle", ("artist", artist)))
    return out


def devices(f):
    rows = [r for r in f.export() if r[1] >= 30000 and r[5]]
    if not rows:
        return []
    kinds = Counter()
    for r in rows:
        name = r[5].lower()
        if name.startswith(("android", "ios")):
            kinds["phone"] += 1
        elif name.startswith(("windows", "osx", "os x", "mac", "linux")):
            kinds["computer"] += 1
    return [Fact("devices", kind, "You've listened", fmt_int(round(100 * n / len(rows))), "%", f"on your {kind}")
            for kind, n in kinds.most_common(2) if n / len(rows) >= 0.1]


def countries(f):
    found = {r[6] for r in f.export() if r[6] and r[6] != "ZZ"}
    if len(found) < 2:
        return []
    return [Fact("countries", "all", "You've listened in", fmt_int(len(found)), "countries", "")]


def offline(f):
    minutes = sum(r[1] for r in f.export() if r[7]) / 60000
    if minutes < 60:
        return []
    return [Fact("offline", "all", "You've listened offline for", fmt_int(minutes), "minutes", "")]


# -- playlists and library ------------------------------------------------------------------


class Playlists:
    """The account's own live playlists and their songs, for the generators that need them."""

    def __init__(self, f):
        conn = f.conn
        self.catch_all = db.get_meta(conn, CATCH_ALL_KEY)
        self.generation = {r[0] for r in conn.execute("SELECT playlist_id FROM generation")}
        self.names = {r[0]: r[1] for r in conn.execute(
            "SELECT playlist_id, name FROM snapshot WHERE unfollowed_at IS NULL AND playlist_id != ?",
            (snapshot.LIKED_PLAYLIST_ID,))}
        songs = {r[0]: r[1] for r in conn.execute("SELECT track_id, song_id FROM track_group")}
        self.rows = [(r[0], ("g", songs[r[1]]) if r[1] in songs else ("t", r[1]), r[2], r[3])
                     for r in conn.execute(
                         "SELECT playlist_id, track_id, added_at, removed_at FROM counted_membership")
                     if r[0] in self.names]
        self.live = defaultdict(set)
        for playlist, song, _, removed in self.rows:
            if removed is None:
                self.live[playlist].add(song)

    def own(self):
        """Live playlists that are neither the catch-all nor a generation."""
        return {p: v for p, v in self.live.items() if p != self.catch_all and p not in self.generation}


def _playlists(f):
    if not hasattr(f, "_lists"):
        f._lists = Playlists(f)
    return f._lists


def in_many(f):
    lists = _playlists(f)
    counts = Counter(song for songs in lists.own().values() for song in songs if song in f.by_song)
    others = []
    if lists.generation:
        others.append("generations")
    if lists.catch_all in lists.names:
        others.append(_name(lists.names[lists.catch_all]))
    tail = f", not counting {' or '.join(others)}" if others else ""
    return [Fact("in_many", str(s), f"{f.song(s)} is in", fmt_int(counts[s]), "playlists", f"of yours{tail}",
                 f.about_song(s)) for s in _top(counts, 10, 5)]


def biggest(f):
    own = _playlists(f).own()
    sizes = {p: len(v) for p, v in own.items()}
    best = _clear_winner(sizes)
    if best is None or sizes[best] < 50:
        return []
    return [Fact("size", best, f"Your biggest playlist, {_name(_playlists(f).names[best])}, holds",
                 fmt_int(sizes[best]), "songs", "", ("playlist", best))]


def never_played(f):
    own = _playlists(f).own()
    played = set(f.by_song) | {p.song for p in f.lib.plays if p.song}
    never = {s for songs in own.values() for s in songs} - played
    out = []
    if len(never) >= 20:
        out.append(Fact("never_played", "all", "Your own playlists hold", fmt_int(len(never)), "songs",
                        "you have never played"))
    shares = {p: len(v - played) / len(v) for p, v in own.items() if len(v) >= 20}
    for playlist in _top(shares, 5, 0.5):
        out.append(Fact("never_played", playlist, f"In {_name(_playlists(f).names[playlist])}",
                        fmt_int(round(100 * shares[playlist])), "%", "of the songs have never been played",
                        ("playlist", playlist)))
    return out


def this_year(f):
    library = {s for songs in _playlists(f).live.values() for s in songs}
    if len(library) < 100:
        return []
    start = f.lib.clock.midnight(date(f.today.year, 1, 1))
    played = {p.song for p in f.lib.starting(start, f.now) if p.counted and p.song}
    share = len(library & played) / len(library)
    if not share:
        return []
    return [Fact("this_year", str(f.today.year), "You've played", fmt_int(round(100 * share)), "%",
                 "of your library this year")]


def never_saved(f):
    library = {song for _, song, _, _ in _playlists(f).rows}
    if not library:
        return []
    counts = {s: len(v) for s, v in f.by_song.items() if s not in library}
    return [Fact("never_saved", str(s), f"You've played {f.song(s)}", fmt_int(counts[s]), "times",
                 "and it's in none of your playlists", f.about_song(s)) for s in _top(counts, 10, 25)]


def _change_days(f):
    lists = _playlists(f)
    out = defaultdict(set)
    for playlist, _, added, removed in lists.rows:
        for stamp in (added, removed):
            if stamp:
                out[playlist].add(f.lib.clock.day(listening.parse(stamp)))
    return out


def editing(f):
    lists = _playlists(f)
    days = {p: v for p, v in _change_days(f).items() if p != lists.catch_all and p not in lists.generation}
    spans = {p: (max(v) - min(v)).days for p, v in days.items()}
    prefix = f"Besides {_name(lists.names[lists.catch_all])}, " if lists.catch_all in lists.names else ""
    you = "you" if prefix else "You"
    out = []
    long = _clear_winner(spans)
    if long is not None and spans[long] >= 365:
        years = spans[long] // 365
        out.append(Fact("editing", "span", f"{prefix}{you} kept changing {_name(lists.names[long])} for",
                        years, _n(years, "year"), f"from {month_year(min(days[long]))} to "
                        f"{month_year(max(days[long]))}", ("playlist", long)))
    counts = {p: len(v) for p, v in days.items()}
    most = _clear_winner(counts)
    if most is not None and counts[most] >= 10:
        out.append(Fact("editing", "days", f"You changed {_name(lists.names[most])} on", fmt_int(counts[most]),
                        "days", "more than any other playlist", ("playlist", most)))
    once_only = sum(1 for n in counts.values() if n == 1)
    if once_only >= 10:
        out.append(Fact("editing", "once", "You changed", fmt_int(once_only), "playlists", "on a single day"))
    often = sum(1 for n in counts.values() if n > 10)
    if often >= 10:
        out.append(Fact("editing", "often", "You changed", fmt_int(often), "playlists", "on more than 10 days"))
    return out


def made(f):
    created = {p: min(v) for p, v in _change_days(f).items()}
    months_made = Counter(d.replace(day=1) for d in created.values())
    best = None
    for month in sorted(months_made):
        span = [month, (month + timedelta(days=32)).replace(day=1)]
        span.append((span[1] + timedelta(days=32)).replace(day=1))
        n = sum(months_made.get(m, 0) for m in span)
        if best is None or n > best[0]:
            best = (n, span[0], span[2])
    if best is None or best[0] < 5:
        return []
    return [Fact("made", best[1].isoformat(), "You made", fmt_int(best[0]), "playlists",
                 f"from {best[1]:%B}{'' if best[1].year == best[2].year else f' {best[1].year}'} to "
                 f"{best[2]:%B %Y}, more than any other three months")]


def added_in_a_day(f):
    lists = _playlists(f)
    by_day = defaultdict(lambda: defaultdict(set))
    for playlist, song, added, _ in lists.rows:
        if added:
            by_day[f.lib.clock.day(listening.parse(added))][playlist].add(song)
    totals = {}
    for day, per in by_day.items():
        new = set()  # a song put in two playlists is one song
        for playlist, songs in per.items():
            # A copy of a whole playlist is not adding songs.
            if not any(songs <= lists.live.get(other, set()) and len(songs) > 1 and other != playlist
                       for other in lists.live):
                new |= songs
        totals[day] = len(new)
    return [Fact("added_in_a_day", d.isoformat(), "You added", fmt_int(totals[d]), "songs",
                 f"to your playlists on {date_long(d)}, not counting copies of whole playlists")
            for d in _top(totals, 5, 40)]


def played_from(f):
    start = f.lib.clock.midnight(f.today.replace(day=1))
    lo = f.now - 30 * listening.DAY
    month = f.lib.starting(start, f.now)
    if not month:
        return []
    known = sum(1 for p in f.lib.starting(lo, f.now) if p.context)
    total = len(f.lib.starting(lo, f.now))
    if not total or known / total < listening.MIN_COVERAGE:
        return []
    lists = _playlists(f)
    minutes = defaultdict(float)
    for p in month:
        if p.context and p.context.startswith("spotify:playlist:"):
            minutes[p.context.rsplit(":", 1)[1]] += p.ms / 60000
    best = _clear_winner(minutes)
    if best is None or minutes[best] < 60 or best not in lists.names:
        return []
    return [Fact("played_from", best, f"You played from {_name(lists.names[best])} for", fmt_int(minutes[best]),
                 "minutes", "this month, more than any other playlist", ("playlist", best))]


# -- generations and scores ------------------------------------------------------------------


def _presence(f):
    """(generations in order with their start, {song: set of ordinals})."""
    if not hasattr(f, "_gens"):
        spans = generations.generation_spans(f.conn) if generations.enabled(f.conn) else []
        songs = defaultdict(set)
        for r in f.conn.execute("SELECT ordinal, track_id, song_id FROM generation_presence"):
            songs[("g", r[2])].add(r[0])
        f._gens = (spans, songs)
    return f._gens


def runs(f):
    spans, songs = _presence(f)
    if len(spans) < 5:
        return []
    last = spans[-1]["ordinal"]
    found = {}
    for song, ordinals in songs.items():
        best = max(generations.runs(ordinals), key=lambda r: r[1] - r[0])
        if best[1] - best[0] + 1 >= 5:
            found[song] = (best[1] - best[0] + 1, best)
    # A song never played has no name to show, and only a real play counts (§10.1).
    found = {s: v for s, v in found.items() if s in f.by_song}
    ordered = sorted(found, key=lambda s: (-found[s][0], str(s)))[:10]
    out = []
    starts = {s["ordinal"]: s["started_at"] for s in spans}
    for song in ordered:
        n, (a, b) = found[song]
        start = listening.parse(starts[a]) if starts.get(a) else None
        if start is None:
            continue
        end = f.now if b == last else listening.parse(starts.get(b + 1)) or f.now
        length = max(1, round((end - start) / (30.44 * listening.DAY)))
        tail = "and it is still in" if b == last else f"about {length} {_n(length, 'month')}"
        out.append(Fact("runs", str(song), f"{f.song(song)} stayed in your generations for", fmt_int(n),
                        "generations", f"in a row, {tail}", f.about_song(song)))
    return out


def turnover(f):
    spans, songs = _presence(f)
    if len(spans) < 5:
        return []
    members = defaultdict(set)
    for song, ordinals in songs.items():
        for o in ordinals:
            members[o].add(song)
    ordinals = [s["ordinal"] for s in spans]
    brought = {o: len(members[o] - members[prev]) for prev, o in zip(ordinals, ordinals[1:])}
    dropped = {prev: len(members[prev] - members[o]) / len(members[prev])
               for prev, o in zip(ordinals, ordinals[1:]) if members[prev]}
    names = {s["ordinal"]: s["name"] for s in spans}
    out = []
    best = _clear_winner(brought)
    if best is not None and brought[best]:
        out.append(Fact("turnover", f"new:{best}", f"Generation {best} brought in", fmt_int(brought[best]),
                        "new songs", "the most of any generation"))
    worst = _clear_winner(dropped, 1e-9)
    if worst is not None and dropped[worst] >= 0.5:
        out.append(Fact("turnover", f"drop:{worst}", f"When {_name(names[worst])} ended, you dropped",
                        fmt_int(round(100 * dropped[worst])), "%",
                        f"of its {fmt_int(len(members[worst]))} songs, the most turnover"))
    return out


def after_leaving(f):
    spans, songs = _presence(f)
    if len(spans) < 5:
        return []
    starts = {s["ordinal"]: listening.parse(s["started_at"]) for s in spans if s["started_at"]}
    ordinals = sorted(starts)
    out = []
    last_weeks, after = 0.0, 0.0
    for song, present in songs.items():
        for _, b in generations.runs(present):
            if b + 1 not in starts:
                continue
            left = starts[b + 1]
            if left + 30 * listening.DAY > f.now:
                continue
            times = [p.start for p in f.by_song.get(song, ())]
            last_weeks += bisect.bisect_left(times, left) - bisect.bisect_left(times, left - 30 * listening.DAY)
            after += bisect.bisect_left(times, left + 30 * listening.DAY) - bisect.bisect_left(times, left)
    if last_weeks >= 50 and after < last_weeks:
        out.append(Fact("after_leaving", "less", "A month after a song leaves your generation you play it",
                        fmt_int(round(100 * (1 - after / last_weeks))), "% less",
                        "than in its last few weeks in"))
    joined, still = 0, 0
    for song, present in songs.items():
        for a, b in generations.runs(present):
            if a == ordinals[0] or a not in starts:
                continue
            later = starts[a] + 91 * listening.DAY
            if later > f.now:
                continue
            current = max(o for o in ordinals if starts[o] <= later)
            joined += 1
            still += a <= current <= b
    if joined >= 50:
        out.append(Fact("after_leaving", "still", "Three months after joining a generation",
                        fmt_int(round(100 * still / joined)), "%", "of songs are still in"))
    return out


def generation_count(f):
    spans, _ = _presence(f)
    starts = [s["started_at"] for s in spans if s["started_at"]]
    if len(spans) < 3 or not starts:
        return []
    since = f.lib.clock.day(listening.parse(min(starts)))
    return [Fact("count", "all", "Your generations so far", fmt_int(len(spans)), "generations",
                 f"since {month_year(since)}")]


def _song_scores(f):
    if not hasattr(f, "_scores"):
        ids = [r[0] for r in f.conn.execute("SELECT DISTINCT song_id FROM track_group")]
        f._scores = scoring.song_scores(f.conn, ids)
    return f._scores


def scores(f):
    found = _song_scores(f)
    out = []
    if not found:
        return out
    for horizon, key, line, below in (
            ("all_time", "top", "Your highest-scored song, {}, scores", "the highest of any song"),
            ("recent", "lately", "Right now {} scores", "the highest of any song lately")):
        values = {s: round(v[horizon]) for s, v in found.items()}
        best = _clear_winner(values)
        song = ("g", best)
        if best is not None and song in f.by_song:
            out.append(Fact("scores", key, line.format(f.song(song)), values[best], "", below, f.about_song(song)))
    high = sum(1 for v in found.values() if v["all_time"] >= 80)
    if high >= 10:
        out.append(Fact("scores", "high", "You have", fmt_int(high), "songs", "scoring 80 or more"))
    risers = {s: v["recent"] - v["all_time"] for s, v in found.items() if v["all_time"] >= 50}
    best = _clear_winner(risers)
    if best is not None and round(risers[best]) >= 10 and ("g", best) in f.by_song:
        out.append(Fact("scores", "riser", f"{f.song(('g', best))} has risen", fmt_int(round(risers[best])),
                        "points", "lately, more than any song you already liked", f.about_song(("g", best))))
    return out


def collections(f):
    lists = _playlists(f)
    own = {p: v for p, v in lists.own().items() if len(v) >= 20}
    out = []
    if len(own) >= 3:
        found = {p: round(v["all_time"]) for p, v in scoring.playlist_scores(f.conn, list(own)).items()}
        best = _clear_winner(found)
        if best is not None:
            out.append(Fact("collections", "playlist",
                            f"Of your playlists with 20+ songs, {_name(lists.names[best])} scores", found[best], "",
                            "the highest, leaving out generations", ("playlist", best)))
    spans, _ = _presence(f)
    if len(spans) >= 3:
        ids = {s["playlist_id"]: s["name"] for s in spans}
        found = {p: round(v["all_time"]) for p, v in scoring.playlist_scores(f.conn, list(ids)).items()}
        best = _clear_winner(found)
        if best is not None:
            out.append(Fact("collections", "generation", f"Your highest-scored generation, {_name(ids[best])}, scores",
                            found[best], "", f"the best of your {fmt_int(len(spans))}", ("playlist", best)))
    return out


GENERATORS = (
    once, top_song, top_song_year, length, finishing, song_day, in_a_row, firsts, gone_quiet, came_back,
    staying_power, speed, names, credited,
    skipped, never_skipped, under_thirty,
    one_play, breadth, one_song, concentration, artist_quiet, artist_back, artist_day, top_artist_year, seasons,
    late_night,
    top_album_year, album_day, album_back, start_to_finish, to_finish, release_week,
    on_this_day, big_days, months, streaks, parts_of_day, weekdays, sessions, totals, pace, new_artists,
    shuffle, devices, countries, offline,
    in_many, biggest, never_played, this_year, never_saved, editing, made, added_in_a_day, played_from,
    runs, turnover, after_leaving, generation_count, scores, collections,
)


def generate(conn, lib, now):
    """{category: [Fact]} for every generator with something over its bar."""
    if not lib.plays:
        return {}
    facts = Facts(conn, lib, now)
    out = defaultdict(list)
    for generator in GENERATORS:
        for fact in generator(facts):
            out[fact.category].append(fact)
    return dict(out)


_cache_lock = threading.Lock()
_cache = {}


def reset_cache():
    with _cache_lock:
        _cache.clear()


def _facts_for(account_id, conn, lib, now, day):
    """The day's facts, worked out once: a fact's number does not move during the day."""
    with _cache_lock:
        held = _cache.get(account_id)
    if held and held[0] == day:
        return held[1]
    found = generate(conn, lib, now)
    with _cache_lock:
        _cache[account_id] = (day, found)
    return found


# -- slots (§10.2) --------------------------------------------------------------------------


def _stamp(now):
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slot_start(slot, now, zone):
    """The UTC stamp of the last time slot `slot` (0 first) was due to change: 5, 13 or 21
    local for the first three, 5 for the rest."""
    hour = SLOT_HOURS[slot] if slot < len(SLOT_HOURS) else SLOT_HOURS[0]
    info = ZoneInfo(zone)
    local = datetime.fromtimestamp(now, info)
    due = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    if due > local:
        due = (due.replace(tzinfo=None) - timedelta(days=1)).replace(tzinfo=info)
    return _stamp(due.timestamp())


def pick(pool, shown, on_page, now, rng, morning):
    """The next fact (§10.2), or None. `shown` is [(fact_key, category, shown_from)],
    `on_page` the rows on the page."""
    def since(days):
        return _stamp(now - days * listening.DAY)

    recent_keys = {k for k, _, at in shown if at > since(REPEAT_DAYS)}
    recent_categories = {c for _, c, at in shown if at > since(RECENT_CATEGORY_DAYS)}
    on_categories = {r["category"] for r in on_page}
    on_keys = {r["fact_key"] for r in on_page}
    about = {(r["entity_kind"], r["entity_id"]) for r in on_page if r["entity_kind"]}

    def open_facts(facts, repeats=False):
        return [f for f in facts if f.key not in on_keys and f.about not in about
                and (repeats or f.key not in recent_keys) and (morning or not f.today_only)]

    choices = {c: open_facts(v) for c, v in pool.items() if c not in on_categories}
    choices = {c: v for c, v in choices.items() if v}
    if choices:
        weights = []
        for category, facts in choices.items():
            weight = len(facts) ** 0.5
            if category in recent_categories:
                weight /= 2
            if facts[0].today_only:
                weight *= ON_THIS_DAY_WEIGHT
            weights.append(weight)
        category = rng.choices(list(choices), weights=weights)[0]
        return rng.choice(choices[category])
    # Nothing fresh left: the fact shown longest ago.
    last = {}
    for key, _, at in shown:
        last[key] = max(at, last.get(key, ""))
    left = [f for c, v in pool.items() if c not in on_categories for f in open_facts(v, repeats=True)]
    return min(left, key=lambda f: (last.get(f.key, ""), f.key), default=None)


def _row(fact, slot, stamp):
    return {"slot": slot, "fact_key": fact.key, "category": fact.category, "top": fact.top, "big": fact.big,
            "unit": fact.unit, "below": fact.below, "entity_kind": fact.entity_kind,
            "entity_id": fact.entity_id, "shown_from": stamp}


def slots(conn, account_id, lib, now, zone, count, rng=None):
    """Up to `count` curiosities, one a slot, each kept until its slot is due again. Writes
    and commits what it newly shows."""
    rng = rng or random.Random()
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM curiosity_shown WHERE shown_from >= ? ORDER BY id", (_stamp(now - 2 * listening.DAY),))]
    current = {}
    for r in rows:
        current[r["slot"]] = r
    due = [i for i in range(count) if i not in current or current[i]["shown_from"] < slot_start(i, now, zone)]
    if due:
        day = datetime.fromtimestamp(now, ZoneInfo(zone)).replace(tzinfo=None)
        facts = _facts_for(account_id, conn, lib, now, (day - timedelta(hours=5)).date().isoformat())
        db.begin_write(conn)
        shown = [(r[0], r[1], r[2]) for r in conn.execute(
            "SELECT fact_key, category, shown_from FROM curiosity_shown WHERE shown_from >= ?",
            (_stamp(now - REPEAT_DAYS * listening.DAY),))]
        # Another tab may have filled a slot while the facts were being worked out.
        for r in conn.execute("SELECT * FROM curiosity_shown WHERE shown_from >= ? ORDER BY id",
                              (_stamp(now - 2 * listening.DAY),)):
            current[r["slot"]] = dict(r)
        for i in due:
            if i in current and current[i]["shown_from"] >= slot_start(i, now, zone):
                continue
            current.pop(i, None)
            on_page = [current[j] for j in range(count) if j in current]
            # *On this day* is only true today, so it enters only at 5 am.
            morning = slot_start(i, now, zone) == slot_start(3, now, zone)
            fact = pick(facts, shown, on_page, now, rng, morning)
            if fact is None:
                continue
            row = _row(fact, i, _stamp(now))
            conn.execute(
                f"INSERT INTO curiosity_shown ({', '.join(row)}) VALUES ({', '.join(':' + k for k in row)})", row)
            current[i] = row
            shown.append((fact.key, fact.category, row["shown_from"]))
        conn.commit()
    return [current[i] for i in range(count) if i in current]
