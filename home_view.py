"""The home page's geometry, formatting and assembly (docs/specs/home-new-look-F.md §9, §10).

**No Flask.** `home_data` answers what each card says; this turns that into a list of marks
(rects, circles, lines, paths, text, images) that `templates/home/_svg.html` draws, so every
name goes through Jinja's autoescaping and nothing is ever built as a string of HTML. Colours
are class names (`home.css`), never values, so a theme change repaints without a reload; the
only values written are the page's own palette (`palette_css`), each checked to be a hex
colour first.

The layouts are the handoff's card documents. Read-only, no Spotify request: the palettes
it asks `covers` for arrive on a later load.
"""

import colorsys
import math
import re
import threading
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import cover_colours
import covers
import curiosities
import db
import home_data
import home_layout
import listening
import scoring
import visuals
from home_format import (  # noqa: F401 -- the views' and the tests' names
    MINUS, TIMES, ELLIPSIS, MIDDOT, fmt_int, fmt_signed, fmt_pct, fmt_duration, fmt_duration_short, ordinal,
    date_short, date_long, month_year, date_range, clock_time, hour_label, cut, clean, plural, letter)

# -- marks --------------------------------------------------------------------------


def tip(title, *rows):
    """A tooltip: the title, then rows; a (label, value) pair puts the value at the right."""
    lines = [str(title)]
    for row in rows:
        lines.append("\t".join(str(part) for part in row) if isinstance(row, tuple) else str(row))
    return "\n".join(line.replace("\r", " ") for line in lines)


# How far a list row's hover shade runs past the row's content, into the card's own padding.
ROW_PAD = 8


def rect(x, y, w, h, c, rx=0, **more):
    return {"t": "rect", "x": round(x, 2), "y": round(y, 2), "w": round(max(w, 0), 2),
            "h": round(max(h, 0), 2), "rx": round(rx, 2), "c": c, **more}


def circle(x, y, r, c, **more):
    return {"t": "circle", "x": round(x, 1), "y": round(y, 1), "r": round(r, 1), "c": c, **more}


def line(x1, y1, x2, y2, c, width=1, **more):
    return {"t": "line", "x1": round(x1, 1), "y1": round(y1, 1), "x2": round(x2, 1),
            "y2": round(y2, 1), "c": c, "width": width, **more}


def path(d, c, **more):
    return {"t": "path", "d": d, "c": c, **more}


def text(x, y, s, size=11, c="f-muted", anchor="start", weight=400, **more):
    return {"t": "text", "x": round(x, 1), "y": round(y, 1), "s": s, "size": size, "c": c,
            "anchor": anchor, "weight": weight, **more}


def image(x, y, w, h, href, rx=0, **more):
    return {"t": "image", "x": round(x, 1), "y": round(y, 1), "w": round(w, 1), "h": round(h, 1),
            "href": href, "rx": rx, **more}


def tile(x, y, size, cover, name, borders, rx=4, **more):
    """A cover, or a letter tile without one. A cover whose edge blends into the card
    carries the class that draws its border in that theme."""
    if not cover:
        return [rect(x, y, size, size, "f-brand", rx, o=0.18, **more),
                text(x + size / 2, y + size / 2 + size * 0.16, letter(name),
                     max(10, round(size * 0.42)), "f-brand", "middle", 600)]
    out = [image(x, y, size, size, cover, rx, **more)]
    palette = borders.get(cover)
    if palette:
        classes = [c for c, on in (("cvl", palette["edge_light"]), ("cvd", palette["edge_dark"])) if on]
        if classes:
            out.append(rect(x + 0.4, y + 0.4, size - 0.8, size - 0.8, " ".join(classes), max(0, rx - 0.4)))
    return out


def triangle(x, y, gap_first, gap_last, size=14):
    """The missing-data mark, centred on (x, y), with its dates in the hover."""
    s = size / 24
    return {"t": "icon", "x": round(x - size / 2, 1), "y": round(y - size / 2, 1), "s": round(s, 4),
            "tip": tip("No data", date_range(gap_first, gap_last))}


def gap_tip(gaps, years=False):
    """The subtitle triangle's hover, for a card with no time axis."""
    return tip("No data", *[date_range(a, b, years) for a, b in gaps]) if gaps else None


def gap_axis(x0, x1, base, gap_first, gap_last):
    """A gap on a time axis: a dotted baseline with the triangle above it."""
    out = [line(x0 + 2, base, max(x0 + 2, x1 - 2), base, "s-muted", 1.2, dash="2 4", cap="round")]
    out.append(triangle((x0 + x1) / 2, base - 14, gap_first, gap_last))
    return out


# -- 1: the hero ----------------------------------------------------------------------

_KIND_PLURAL = {"artist": "artists", "album": "albums", "song": "songs"}
_TILE_TITLE = {"artist": ("Top artist", "Top artists"), "album": ("Top album", "Top albums"),
               "song": ("Top song", "Top songs"),
               "playlist": ("Most played from", "Most played from")}
#: The cover cloud of an artist with no photo: relative size, angle and rotation.
_CLOUD_SIZES = (1, 0.8, 0.66, 0.55, 0.46)
_CLOUD_ANGLES = (200, 337.5, 57, 128)
_CLOUD_TURNS = (0, -4, 3.5, -8, 5)


def cloud_layout(n, width=292, height=264):
    """[(x, y, size, degrees)] for up to five covers, fitted to the box."""
    placed = []
    for i in range(n):
        size = _CLOUD_SIZES[i]
        if not i:
            placed.append((0.0, 0.0, size))
            continue
        angle = math.radians(_CLOUD_ANGLES[i - 1])
        d = (1 + size) / 2 * {3: 0.72, 4: 0.76}.get(i, 0.62)
        placed.append((d * math.cos(angle), d * math.sin(angle), size))
    left = min(x - s / 2 for x, _, s in placed)
    right = max(x + s / 2 for x, _, s in placed)
    top = min(y - s / 2 for _, y, s in placed)
    bottom = max(y + s / 2 for _, y, s in placed)
    scale = min(width / (right - left), height / (bottom - top), height)
    dx = (width - (right - left) * scale) / 2 - left * scale
    dy = (height - (bottom - top) * scale) / 2 - top * scale
    return [(dx + (x - s / 2) * scale, dy + (y - s / 2) * scale, s * scale, _CLOUD_TURNS[i])
            for i, (x, y, s) in enumerate(placed)]


def view_hero(data, stop):
    if data is None:
        return None
    kind, top = data["kind"], data["top"]
    window = date_range(data["first"], data["last"]) if data["backfilled"] else "past 7 days"
    label = f"Your top {kind}, {window}"
    if stop and not data["backfilled"]:
        label += f"{MIDDOT}through {date_short(stop)}"
    lead = None
    if data["lead"]:
        lead = f"{data['lead']:.1f}{TIMES} the average of your next four {_KIND_PLURAL[kind]}"

    def as_tile(item_kind, item):
        return {"kind": item_kind, "label": _TILE_TITLE[item_kind][0], "name": item["name"],
                "small": len(item["name"]) > 15, "picture": item["picture"],
                "value": f"{fmt_int(item['minutes'])} min"}

    tiles = [as_tile(k, data["tops"][k][0]) for k in home_data.HERO_KINDS
             if k != kind and data["tops"][k]]
    if data["playlists"]:
        tiles.append(as_tile("playlist", data["playlists"][0]))

    lists = {}
    groups = dict(data["tops"], playlist=data["playlists"])
    for list_kind, items in groups.items():
        if not items:
            continue
        most = items[0]["minutes"] or 1
        lists[list_kind] = {
            "title": _TILE_TITLE[list_kind][1],
            "subtitle": f"{window[0].upper()}{window[1:]}{MIDDOT}minutes",
            "rows": [{"name": it["name"], "picture": it["picture"], "round": list_kind == "artist",
                      "width": round(100 * it["minutes"] / most, 1), "opacity": round(1 - 0.13 * i, 2),
                      "value": fmt_int(it["minutes"])}
                     for i, it in enumerate(items[:5])],
        }

    cloud = None
    if data["cloud"]:
        cloud = [{"x": round(x, 1), "y": round(y, 1), "size": round(size, 1), "turn": turn,
                  "rx": 12 if not i else 9, "picture": c["picture"], "name": c["name"], "z": i}
                 for i, ((x, y, size, turn), c) in
                 enumerate(zip(cloud_layout(len(data["cloud"])), data["cloud"]))]
        cloud.reverse()  # later marks sit on top, so the first cover is drawn last
    return {
        "kind": kind, "label": label, "name": top["name"], "long": len(top["name"]) > 14,
        "lead": lead, "minutes": fmt_int(top["minutes"]), "plays": fmt_int(top["plays"]),
        "plays_word": "play" if top["plays"] == 1 else "plays",
        "cover": top["picture"], "cloud": cloud, "blur": top["picture"] or top["album_cover"],
        "tiles": tiles, "lists": lists,
    }


# -- 2, 3 -------------------------------------------------------------------------------


def view_minutes_year(data):
    return {"label": f"Minutes in {data['year']}", "chip": f"{data['days']:.1f} days",
            "number": fmt_int(data["minutes"]), "gap": gap_tip(data["gaps"])}


def view_minutes_week(data, stop):
    label = "Minutes in 7 days"
    if data["backfilled"]:
        label = f"Minutes, {date_range(data['first'], data['last'])}"
    return {"label": label,
            "chip": f"Through {date_short(stop)}" if stop else fmt_duration(data["minutes"]),
            "neutral": bool(stop), "number": fmt_int(data["minutes"]), "gap": gap_tip(data["gaps"])}


# -- 4: the strips ----------------------------------------------------------------------


def view_strips(data, width):
    """One drawing at the given inner width: 828 (two columns) or 388 (one)."""
    name_w, total_w, gap = 40, 72, 10
    cells_x = name_w + gap
    cells_w = width - name_w - total_w - 2 * gap
    cell = (cells_w - 23 * 2) / 24
    marks = []
    for i, row in enumerate(data["rows"]):
        y = i * 18
        strong = 600 if row["today"] else 400
        colour = "f-ink" if row["today"] else "f-muted"
        marks.append(text(0, y + 11, "Today" if row["today"] else f"{row['day']:%a}", 12, colour,
                          weight=strong))
        for h, minutes in enumerate(row["hours"]):
            if minutes is None:
                continue
            x = cells_x + h * (cell + 2)
            opacity = round(0.12 + 0.88 * min(1, minutes / 60), 2) if minutes else 1
            rows = [("Minutes", fmt_int(minutes))]
            marks.append(rect(x, y, cell, 13, "f-accent" if minutes else "f-empty",
                              min(6.5, cell / 2), o=opacity,
                              tip=tip(f"{row['day']:%a}, {hour_label(h)}", *rows)))
        if not row["covered"]:
            marks.append(triangle(width - 7, y + 6.5, row["day"], row["day"], 13))
        else:
            extra = [("Top artist", cut(row["top_artist"], 22))] if row["top_artist"] else []
            marks.append(text(width, y + 11, f"{fmt_int(row['total'])} min", 12, colour, "end",
                              strong, tip=tip(date_short(row["day"]), *extra), num=True))
    for h, label in ((0, "12 am"), (6, "6 am"), (12, "12 pm"), (18, "6 pm")):
        marks.append(text(cells_x + cells_w * h / 24, 7 * 18 + 11, label, 11))
    total = sum(r["total"] for r in data["rows"])
    return {"w": width, "h": 7 * 18 + 16, "marks": marks,
            "summary": f"Listening minutes per hour over the past 7 days, {fmt_int(total)} minutes."}


# -- 5: the artist cloud ----------------------------------------------------------------


def pack(radii, width, height):
    """Circle centres placed largest first along a spiral, shrunk until all fit."""
    scale = 1.0
    while True:
        placed = []
        for base in radii:
            r = base * scale
            for step in range(6000):
                a, dist = step * 0.35, step * 0.12
                x = width / 2 + dist * math.cos(a) * 1.35
                y = height / 2 + dist * math.sin(a)
                if x - r < 0 or x + r > width or y - r < 0 or y + r > height:
                    continue
                if all(math.hypot(x - px, y - py) >= r + pr + 3 for px, py, pr in placed):
                    placed.append((x, y, r))
                    break
            else:
                break
        if len(placed) == len(radii):
            return placed
        scale *= 0.96


def view_cloud(data):
    artists = data["artists"]
    most = artists[0]["minutes"] or 1
    places = pack([18 + 52 * math.sqrt(a["minutes"] / most) for a in artists], 388, 264)
    marks = []
    for i, ((x, y, r), a) in enumerate(zip(places, artists)):
        more = {"tip": tip(a["name"], ("Minutes", fmt_int(a["minutes"])), ("Plays", fmt_int(a["plays"])),
                           ("Rank", ordinal(i + 1)))}
        if a["picture"]:
            marks.append(image(x - r, y - r, 2 * r, 2 * r, a["picture"], r, **more))
        else:
            marks.append(circle(x, y, r, "f-brand", o=0.2, **more))
        marks.append(circle(x, y, r, "s-card ring"))
    window = date_range(data["first"], data["last"]) if data["backfilled"] else "Past 30 days"
    return {"window": window, "caption": f"top {len(artists)} artists by minutes",
            "gap": gap_tip(data["gaps"]),
            "svg": {"w": 388, "h": 264, "marks": marks,
                    "summary": "Top artists by minutes: " + ", ".join(a["name"] for a in artists[:5])}}


# -- 6: the album grid ------------------------------------------------------------------


def view_album_grid(data, borders):
    size, step = 52, 56
    marks = []
    for i, cell in enumerate(data["cells"]):
        x, y = (i % 7) * step, (i // 7) * step
        day = date_long(cell["day"])
        if cell["state"] == "album":
            marks += tile(x, y, size, cell["picture"], cell["name"], borders,
                          tip=tip(day, cell["name"], ("Minutes that day", fmt_int(cell["minutes"]))))
        elif cell["state"] == "quiet":
            marks.append(rect(x, y, size, size, "f-empty", 4,
                              tip=tip(day, ("Minutes that day", fmt_int(cell["minutes"])))))
        elif cell["state"] == "gap":
            marks.append(triangle(x + size / 2, y + size / 2, cell["day"], cell["day"]))
    footer = [{"name": f["name"], "picture": f["picture"],
               "line": f"{plural(f['days'], 'day')} on top{MIDDOT}{plural(f['plays'], 'play')}"}
              for f in data["footer"]]
    return {"footer": footer, "svg": {"w": 388, "h": 220, "marks": marks,
                                      "summary": "The album played most on each day of the last four weeks."}}


# -- 7: the year wheel ------------------------------------------------------------------


def view_year_wheel(data):
    width, height = 388, 284
    cx, cy = width / 2, height / 2
    r1 = height / 2 - 20
    r0, rl = r1 * 0.53, r1 + 11
    today = data["today"]

    def angle(d):
        days = 366 if d.year % 4 == 0 and (d.year % 100 or d.year % 400 == 0) else 365
        return -math.pi / 2 + 2 * math.pi * (d.timetuple().tm_yday - 1) / days

    def at(a, r):
        return cx + r * math.cos(a), cy + r * math.sin(a)

    a0 = angle(today.replace(month=5, day=1))
    a1 = angle(today.replace(month=9, day=1))
    p0, p1, p2, p3 = at(a0, r0), at(a0, r1), at(a1, r1), at(a1, r0)
    marks = [path(
        f"M{p0[0]:.1f},{p0[1]:.1f} L{p1[0]:.1f},{p1[1]:.1f} A{r1},{r1} 0 0 1 {p2[0]:.1f},{p2[1]:.1f} "
        f"L{p3[0]:.1f},{p3[1]:.1f} A{r0:.2f},{r0:.2f} 0 0 0 {p0[0]:.1f},{p0[1]:.1f} Z", "summer")]
    values = sorted((d["minutes"] or 0 for d in data["days"]), reverse=True)
    scale = values[2] or values[0] or 1
    for d in data["days"]:
        day, minutes = d["day"], d["minutes"]
        a = angle(day) + math.pi / 365
        if day == today:
            (x1, y1), (x2, y2) = at(a, r0 - 2), at(a, r1 + 2)
            marks.append(line(x1, y1, x2, y2, "s-ink", 2.6, cap="round",
                              tip=tip(f"{day:%a}, {date_long(day)}", ("Minutes", fmt_int(minutes or 0)))))
        elif minutes:
            (x1, y1), (x2, y2) = at(a, r0), at(a, r0 + (r1 - r0) * min(1, minutes / scale))
            marks.append(line(x1, y1, x2, y2, "s-accent", 1.5, cap="round",
                              tip=tip(f"{day:%a}, {date_long(day)}", ("Minutes", fmt_int(minutes)))))
    for first, last in data["gaps"]:
        g0, g1 = angle(first), angle(last) + 2 * math.pi / 365
        if g1 < g0:
            g1 += 2 * math.pi
        (x1, y1), (x2, y2) = at(g0, r0), at(g1, r0)
        marks.append(path(f"M{x1:.1f},{y1:.1f} A{r0:.2f},{r0:.2f} 0 {int(g1 - g0 > math.pi)} 1 "
                          f"{x2:.1f},{y2:.1f}", "s-muted", dash="2 4", width=1.2, cap="round"))
        x, y = at((g0 + g1) / 2, (r0 + r1) / 2)
        marks.append(triangle(x, y, first, last))
    for month, initial in enumerate("JFMAMJJASOND", 1):
        x, y = at(angle(today.replace(month=month, day=1)), rl)
        marks.append(text(x, y + 4, initial, 10, "f-muted", "middle"))
    base = angle(today.replace(month=1, day=1))
    (x1, y1), (tx, ty) = at(base + 0.07, rl), at(base + 0.27, rl)
    marks.append(path(f"M{x1:.1f},{y1:.1f} A{rl},{rl} 0 0 1 {tx:.1f},{ty:.1f}", "s-muted",
                      width=1.3, cap="round"))
    b = base + 0.27
    u, n = (-math.sin(b), math.cos(b)), (math.cos(b), math.sin(b))
    marks.append(path(
        f"M{tx - 4 * u[0] + 3 * n[0]:.1f},{ty - 4 * u[1] + 3 * n[1]:.1f} L{tx:.1f},{ty:.1f} "
        f"L{tx - 4 * u[0] - 3 * n[0]:.1f},{ty - 4 * u[1] - 3 * n[1]:.1f}", "s-muted",
        width=1.3, cap="round"))
    days = data["total"] / 1440
    marks += [
        text(cx, cy + 2, fmt_int(data["total"]), 26, "f-ink dnum", "middle", 600,
             tip=tip("Past 365 days", ("Minutes", fmt_int(data["total"])), ("Days", f"{days:.1f}"))),
        text(cx, cy + 20, "mins in 365 days", 11, "f-muted", "middle"),
        text(cx, cy + 36, f"{days:.1f} days", 11, "f-accent-text", "middle", 600),
    ]
    return {"svg": {"w": width, "h": height, "marks": marks,
                    "summary": f"Minutes each day of the past 365, {fmt_int(data['total'])} in all."}}


# -- 8: the current generation -------------------------------------------------------------


def view_generation(data):
    if data is None:
        return None
    songs = data["songs"]
    spacing = (388 - 130 - 26) / songs[0]["plays"]
    marks = []
    for i, song in enumerate(songs):
        y = i * 18 + 9
        marks.append(rect(-ROW_PAD, y - 9, 388 + 2 * ROW_PAD, 18, "hit", 7,
                          tip=tip(song["name"], song["artist"],
                                  (f"Plays in {data['name']}", fmt_int(song["plays"])),
                                  ("Since", date_short(data["since"])))))
        marks.append(text(0, y + 4, cut(song["name"], 18), 11, "f-ink", passive=True))
        for j in range(song["plays"]):
            marks.append(circle(130 + j * spacing, y, 2.5, "f-brand", passive=True))
        marks.append(text(130 + song["plays"] * spacing + 4, y + 4, fmt_int(song["plays"]), 10,
                          passive=True))
    return {"caption": f"Plays per song in {data['name']}", "gap": gap_tip(data["gaps"]),
            "svg": {"w": 388, "h": 260, "marks": marks,
                    "summary": f"Most played songs in {data['name']}: "
                               + ", ".join(f"{s['name']} {s['plays']}" for s in songs[:3])}}


# -- 9: weekly minutes ---------------------------------------------------------------------


def view_weekly(data):
    weeks = data["weeks"]
    step = 388 / len(weeks)
    base, top = 242, 26
    most = max((w["minutes"] or 0 for w in weeks), default=0) or 1
    marks = []
    for i, week in enumerate(weeks):
        if week["minutes"] is None:
            marks += gap_axis(i * step, (i + 1) * step, base, week["start"], week["end"])
            continue
        h = (base - top) * week["minutes"] / most
        change = [("Vs average", fmt_pct(week["minutes"] / data["average"] - 1, True))] if data["average"] else []
        marks.append(rect(i * step, top, step, base - top, "hit bars",
                          tip=tip(date_range(week["start"], week["end"]),
                                  ("Listening", fmt_duration(week["minutes"])), *change)))
        marks.append(rect(i * step + 2, base - h, step - 4, h,
                          "f-brand" if i == len(weeks) - 1 else "f-track", 4, passive=True))
    if data["average"]:
        ya = base - (base - top) * data["average"] / most
        marks.append(line(0, ya, 388 - step, ya, "s-ink", 1.5, dash="3 4"))
        marks.append(text(2, ya - 5, f"average {round(data['average'] / 60):,}h", 11, "f-ink"))
        marks.append(text(388, 16, fmt_pct(data["change"], True), 20,
                          ("f-brand" if data["change"] > 0 else "f-secondary") + " dnum", "end", 600))
    phrase = "busiest" if data["rank"] == 1 else f"{ordinal(data['rank'])} busiest"
    headline = f"{fmt_duration_short(data['this'])} this week{MIDDOT}{phrase} of {data['of']}"
    marks += [text(0, 12, headline, 12, "f-ink", weight=600),
              text(0, 258, date_short(weeks[0]["start"]), 11),
              text(388, 258, "this week", 11, anchor="end")]
    return {"caption": f"Weekly listening minutes, last 4 months{MIDDOT}Percent vs avg",
            "svg": {"w": 388, "h": 260, "marks": marks, "summary": headline}}


# -- 11, 12: the rank lines ------------------------------------------------------------------


def _columns(data):
    """The narrow drawing's columns: the first day, each day the final five change places,
    and the last."""
    def state(j):
        return tuple(min(e["ranks"][j] or 6, 6) for e in data["top"])

    columns = [0]
    for j in range(1, 30):
        if state(j) != state(columns[-1]):
            columns.append(j)
    if columns[-1] != 29:
        columns.append(29)
    return columns


def _rank_line(entry, columns, x_of, y_of, colour, width, dash=None):
    """The marks for one line: broken where a day has no rank, kept only where it touches
    the top five."""
    runs, run = [], []
    for i, j in enumerate(columns):
        rank = entry["ranks"][j]
        if rank is None:
            runs.append(run)
            run = []
        else:
            run.append((x_of(i), y_of(min(rank, 5.55)), rank))
    runs.append(run)
    hover = tip(entry["name"], ("Minutes", fmt_int(entry["total"])),
                ("Days in the top 5", fmt_int(entry["days"])))
    out = []
    for run in runs:
        if not run or min(r for _, _, r in run) > 5:
            continue
        if len(run) == 1:
            out.append(circle(run[0][0], run[0][1], 2.2, colour.replace("s-", "f-"), tip=hover))
            continue
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y, _ in run)
        out.append(path(d, colour + " rank", width=width, cap="round", dash=dash, tip=hover))
    return out


def view_ranks(data, kind, width):
    """828 (two columns) draws every day and the outsiders; 388 draws the final five at
    the days they changed places."""
    if data is None:
        return None
    narrow = width < 600
    cw = width - 14
    pw = cw - 190
    for entry in data["top"] + data["others"]:
        entry["kind"] = kind
    columns = _columns(data) if narrow else list(range(30))
    if narrow:
        def x_of(i):
            return pw * i / max(1, len(columns) - 1)
    else:
        def x_of(i):
            return pw * columns[i] / 29

    def y_of(rank):
        return 8 + 26 * (rank - 1)

    marks = []
    for r in range(1, 6):
        marks.append(text(-2, y_of(r) + 3.5, str(r), 11, "f-muted", "end"))
        marks.append(line(0, y_of(r), pw, y_of(r), "s-line", 1, dash="2 4"))
    if not narrow:
        for entry in data["others"]:
            marks += _rank_line(entry, columns, x_of, y_of, "s-six", 3.2, "2 7")
    for k, entry in reversed(list(enumerate(data["top"]))):
        marks += _rank_line(entry, columns, x_of, y_of, f"s-p{k + 1}", 4.2 if not k else 3.2)
        last = next((r for r in reversed(entry["ranks"]) if r), None)
        if last is None:
            continue
        y = y_of(min(last, 5.55))
        name = cut(entry["name"], 17)
        marks.append(circle(pw, y, 4.5, f"f-p{k + 1}"))
        marks.append(text(pw + 12, y + 5, name, 14, "f-ink", weight=600 if not k else 400))
        marks.append(text(cw, y + 5, fmt_int(entry["total"]), 13, "f-muted", "end", num=True))
    first = data["first"]
    marks.append(text(0, 136, date_short(first), 11))
    if not narrow:
        marks.append(text(pw * 14 / 29, 136, date_short(first + timedelta(days=14)), 11, anchor="middle"))
    marks.append(text(pw, 136, "Today", 11, anchor="end"))
    if not narrow:
        for a, b in data["gaps"]:
            i0, i1 = (a - first).days, (b - first).days
            marks += gap_axis(max(0, pw * (i0 - 0.5) / 29), min(pw, pw * (i1 + 0.5) / 29), 122, a, b)
    title = "Top artists" if kind == "artist" else "Top songs"
    return {"title": f"{title}{MIDDOT}past 30 days",
            "svg": {"w": width, "h": 138, "pad": 14, "marks": marks,
                    "summary": f"{title} over 30 days: " + ", ".join(e["name"] for e in data["top"])}}


# -- 13: sessions ----------------------------------------------------------------------------

_SESSION_LABELS = ("<15m", "15–30m", "30–60m", "1–2h", "2–3h", "3h+")


def view_sessions(data):
    sessions = data["sessions"]
    total = data["minutes"] or 1
    share = total / 9
    rows, acc = [[]], 0
    for s in sessions:
        if acc + s["minutes"] / 2 > share * len(rows) and len(rows) < 9:
            rows.append([])
        rows[-1].append(s)
        acc += s["minutes"]
    top, height = 34, (216 - 34) / 9
    marks = []
    for ri, row in enumerate(rows):
        row_total = sum(s["minutes"] for s in row) or 1
        x, y = 0, top + ri * height
        for s in row:
            w = 388 * s["minutes"] / row_total
            hover = tip(fmt_duration(s["minutes"]),
                        f"{date_short(s['day'])}, {clock_time(s['from'])} to {clock_time(s['to'])}")
            if w >= 1.6:
                marks.append(rect(x + 0.4, y + 1, w - 0.8, height - 2, f"f-s{s['bucket']}",
                                  min(4, (w - 0.8) / 2), tip=hover))
            else:
                marks.append(rect(x, y + 1, max(w - 0.3, 0.5), height - 2, f"f-s{s['bucket']}", tip=hover))
            x += w
    for row_i, buckets in enumerate((range(3), range(3, 6))):
        x = 0
        for b in buckets:
            label = f"{_SESSION_LABELS[b]}{MIDDOT}{fmt_int(data['counts'][b])}"
            marks.append(rect(x, row_i * 16, 10, 10, f"f-s{b}", 3))
            marks.append(text(x + 14, row_i * 16 + 9, label, 11))
            x += 14 + len(label) * 5.6 + 14
    window = date_range(data["first"], data["last"]) if data["backfilled"] else "Past 30 days"
    subtitle = f"{plural(len(sessions), 'session')}, {fmt_int(data['minutes'] // 60)} hours"
    return {"window": window, "subtitle": subtitle, "gap": gap_tip(data["gaps"]),
            "svg": {"w": 388, "h": 216, "marks": marks, "summary": f"{window}: {subtitle}."}}


# -- 15: relative listening ---------------------------------------------------------------------


def view_relative(data):
    step, mid, amp = 388 / 24, (216 - 24) / 2 + 16, (216 - 50) / 2
    most = max(abs(h["diff"]) for h in data["hours"]) or 1
    marks = [rect(0, 0, 10, 10, "f-brand", 3), text(14, 9, "More than usual"),
             rect(114, 0, 10, 10, "f-secondary", 3), text(128, 9, "Less than usual")]
    change = data["change"]
    marks.append(text(388, 14, fmt_pct(change, True), 20,
                      ("f-brand" if change > 0 else "f-secondary") + " dnum", "end", 600,
                      tip=tip("A day", ("This week", fmt_duration(data["week"])),
                              ("Usual", fmt_duration(data["usual"])))))
    marks.append(line(0, mid, 388, mid, "s-grid", 1.5))
    for i, hour in enumerate(data["hours"]):
        v = hour["diff"]
        h = amp * abs(v) / most
        x = i * step + 2
        marks.append(rect(i * step, 20, step, 180, "hit bars",
                          tip=tip(f"{hour_label(hour['hour'])} to {hour_label((hour['hour'] + 1) % 24)}",
                                  ("This week", f"{fmt_int(hour['week'])} min a day"),
                                  ("Usual", f"{fmt_int(hour['usual'])} min a day"))))
        if h < 1.5:
            marks.append(rect(x, mid - 1.5, step - 4, 3, "f-track", 1.5, passive=True))
        else:
            marks.append(rect(x, mid - h if v > 0 else mid, step - 4, h,
                              "f-brand" if v > 0 else "f-secondary", 4, passive=True))
    for i, label in ((0, "6a"), (6, "12p"), (12, "6p"), (18, "12a"), (23, "5a")):
        marks.append(text(i * step + step / 2, 214, label, 11, anchor="middle"))
    return {"gap": gap_tip(data["gaps"]),
            "svg": {"w": 388, "h": 216, "marks": marks,
                    "summary": f"Listening by hour against usual, {fmt_pct(change, True)} overall."}}


# -- 16: the top artists' share --------------------------------------------------------------------

_TIER_LABELS = ("top 5%", "next 5%", "next 15%", "next 25%", "the rest")


def view_share(data):
    cx, cy = 110, 108
    marks = []

    def hover(i):
        return tip(_TIER_LABELS[i], ("This week", fmt_pct(data["now"][i])),
                   ("Usual week", fmt_pct(data["usual"][i])), ("Artists", fmt_int(data["artists"][i])))

    def ring(values, r, width):
        a0 = -math.pi / 2
        for i, v in enumerate(values):
            a1 = a0 + 2 * math.pi * min(v, 1)
            if v > 0.002:
                large = int(a1 - a0 > math.pi)
                end = max(a0 + 0.001, a1 - 0.012)
                marks.append(path(
                    f"M{cx + r * math.cos(a0):.1f},{cy + r * math.sin(a0):.1f} A{r},{r} 0 {large} 1 "
                    f"{cx + r * math.cos(end):.1f},{cy + r * math.sin(end):.1f}",
                    f"s-t{i}", width=width, tip=hover(i)))
            a0 = a1

    ring(data["now"], 80, 22)
    ring(data["usual"], 52, 16)
    marks += [text(cx, cy + 2, fmt_pct(data["now"][0]), 22, "f-ink dnum", "middle", 600),
              text(cx, cy + 18, "top 5%", 10, anchor="middle"),
              text(388, 18, f"this week{MIDDOT}usual", 10, anchor="end")]
    for i, label in enumerate(_TIER_LABELS):
        y = 30 + i * 26
        marks += [rect(230, y, 10, 10, f"f-t{i}", 3),
                  text(246, y + 9, label, 11, "f-ink", tip=hover(i)),
                  text(388, y + 9, f"{fmt_pct(data['now'][i])}{MIDDOT}{fmt_pct(data['usual'][i])}", 11,
                       anchor="end")]
    return {"gap": gap_tip(data["gaps"]),
            "svg": {"w": 388, "h": 216, "marks": marks,
                    "summary": f"Your top 5% of artists took {fmt_pct(data['now'][0])} this week, "
                               f"usually {fmt_pct(data['usual'][0])}."}}


# -- 72: rising lately ------------------------------------------------------------------------------


def view_rising(data, borders):
    marks = []
    for i, song in enumerate(data["songs"]):
        y = i * 27
        hover = tip(song["name"], song["artist"], ("All time", round(song["all_time"])),
                    ("Lately", round(song["recent"])), ("Plays in 3 months", fmt_int(song["plays_90"])),
                    ("All plays", fmt_int(song["plays"])))
        marks.append(rect(-ROW_PAD, y, 388 + 2 * ROW_PAD, 27, "hit", 8, tip=hover))
        marks += tile(0, y + 2, 23, song["picture"], song["name"], borders, passive=True)
        marks += [text(31, y + 18, cut(clean(song["name"]), 26), 12.5, "f-ink", weight=600, passive=True),
                  text(326, y + 18, f"{round(song['all_time'])} all time", 11, anchor="end", passive=True),
                  text(388, y + 18, f"{round(song['recent'])} lately", 12, "f-brand", "end", 700,
                       passive=True)]
    return {"svg": {"w": 388, "h": 216, "marks": marks,
                    "summary": "Songs scoring higher lately than all time: "
                               + ", ".join(s["name"] for s in data["songs"][:3])}}


# -- 20: new against familiar ---------------------------------------------------------------------


def view_new_familiar(data):
    days = data["days"]
    step, base = 388 / 30, 210
    most = max(d["first"] + d["found"] + d["known"] for d in days) or 1
    marks = []
    x = 0
    for colour, label in (("f-n0", "first ever play"), ("f-n1", "found this month"), ("f-n2", "known before")):
        marks += [rect(x, 0, 10, 10, colour, 3), text(x + 14, 9, label)]
        x += 14 + len(label) * 5.6 + 16
    for i, d in enumerate(days):
        x = i * step + 1.5
        total = d["first"] + d["found"] + d["known"]
        marks.append(rect(i * step, 30, step, base - 30, "hit bars",
                          tip=tip(date_short(d["day"]), ("First ever play", fmt_int(d["first"])),
                                  ("Found this month", fmt_int(d["found"])),
                                  ("Known before", fmt_int(d["known"])))))
        segments, y = [], base
        for value, colour in ((d["known"], "f-n2"), (d["found"], "f-n1"), (d["first"], "f-n0")):
            h = (base - 34) * value / most
            if h > 0.2:
                segments.append(rect(x, y - h, step - 3, h, colour))
                y -= h
        if segments:
            marks.append({"t": "clip", "x": round(x, 1), "y": round(y, 1), "w": round(step - 3, 1),
                          "h": round(base - y, 1), "rx": 3, "items": segments})
    for i, anchor, x in ((0, "start", 0), (14, "middle", 14 * step + step / 2), (29, "end", 29 * step + step / 2)):
        marks.append(text(x, 228, date_short(days[i]["day"]), 11, anchor=anchor))
    for a, b in data["gaps"]:
        i0, i1 = (a - days[0]["day"]).days, (b - days[0]["day"]).days
        marks += gap_axis(max(0, i0) * step, min(30, i1 + 1) * step, base, a, b)
    subtitle = f"Past 30 days{MIDDOT}{plural(data['new'], 'song')} heard for the first time"
    return {"subtitle": subtitle,
            "svg": {"w": 388, "h": 230, "marks": marks, "summary": subtitle + "."}}


# -- 24: the clock over the years -----------------------------------------------------------------

_HOUR_MARKS = ((0, "6a"), (6, "12p"), (12, "6p"), (18, "12a"))


def _clock_cell(x, y, size, minutes, scale, month, hour):
    return rect(x, y, size + 0.3, size + 0.3, "f-brand", o=round(min(1, 0.08 + 0.92 * minutes / scale), 2),
                tip=tip(f"{month_year(month)}{MIDDOT}{hour_label(hour)}",
                        ("Avg", f"{minutes:.1f} min")))


def view_clock(data, tall):
    """Wide: months across, hours down, every month. Tall: hours across, the last 48."""
    if data is None:
        return None
    months = data["months"][-48:] if tall else data["months"]
    values = sorted(v for m in months for v in (m["hours"] or [0] * 24))
    scale = values[min(len(values) - 1, int(0.97 * len(values)))] or values[-1] or 1
    n = len(months)
    marks = []
    if not tall:
        width, height = 828, 262
        size = min(238 / 24, (width - 26) / n)
        x0 = (width - (26 + n * size)) / 2
        axis = 24 * size + 2
        for j, m in enumerate(months):
            x = x0 + 26 + j * size
            for h, v in enumerate(m["hours"] or []):
                if v > 0.3:
                    marks.append(_clock_cell(x, h * size, size, v, scale, m["month"], home_data.HOUR_ORDER[h]))
            number = m["month"].month
            if number == 5:
                span = next((k - j for k in range(j, n) if months[k]["month"].month == 9), n - j)
                marks.append(rect(x, axis + 1, span * size, 6, "f-brand", 3, o=0.22))
            if number == 1:
                marks.append(line(x, axis, x, axis + 10, "s-muted", 1.5))
                marks.append(text(x + 3, axis + 19, str(m["month"].year), 11))
            elif number in (5, 9):
                marks.append(line(x, axis, x, axis + 7, "s-muted", 1))
        marks += [text(x0, h * size + size, label, 10) for h, label in _HOUR_MARKS]
    else:
        width, height = 388, 596
        size = min((width - 34) / 24, (height - 16) / n)
        x0 = (width - (34 + 24 * size)) / 2 + 34
        for j, m in enumerate(months):
            y = 16 + j * size
            for h, v in enumerate(m["hours"] or []):
                if v > 0.3:
                    marks.append(_clock_cell(x0 + h * size, y, size, v, scale, m["month"],
                                             home_data.HOUR_ORDER[h]))
            number = m["month"].month
            if number == 1:
                marks.append(text(x0 - 34, y + size * 0.8, str(m["month"].year), 10))
            elif number in (5, 9):
                marks.append(line(x0 - 6, y, x0 - 2, y, "s-muted", 1))
            if number == 5:
                span = next((k - j for k in range(j, n) if months[k]["month"].month == 9), n - j)
                marks.append(rect(x0 - 8, y, 6, span * size, "f-brand", 3, o=0.22))
        marks += [text(x0 + h * size, 11, label, 10) for h, label in _HOUR_MARKS]
    return {"caption": "Average listening minutes at each hour of the day, by month",
            "gap": gap_tip(data["gaps"], years=True),
            "svg": {"w": width, "h": height, "marks": marks,
                    "summary": "Average minutes a day at each hour, by month since "
                               f"{month_year(months[0]['month'])}."}}


# -- G1a: the rotating cards (home-rest-G1.md §14) ----------------------------------------
#
# Each returns {"title", "subtitle", "gap", "svg"} and whatever else its template draws.

ARROW = "→"


def _titled(title, subtitle, svg, gap=None, **more):
    return {"title": title, "subtitle": subtitle, "gap": gap, "svg": svg, **more}


def _chart(marks, summary, width=388, height=216):
    return {"w": width, "h": height, "marks": marks, "summary": summary}


def _window_words(data, words="Past 30 days"):
    return date_range(data["first"], data["last"]) if data["backfilled"] else words


def _hit(y, height, hover, width=388):
    return rect(-ROW_PAD, y, width + 2 * ROW_PAD, height, "hit", 8, tip=hover)


def view_part_of_day(data, borders, kind):
    night = kind == "night"
    hours = "12-5am" if night else "5-9am"
    words = "12 and 5 am" if night else "5 and 9 am"
    title = "After midnight" if night else "Early morning"
    marks, usual = [], data["base"]
    for i, row in enumerate(data["rows"]):
        y = i * 43.2
        hover = tip(row["name"], row["artist"],
                    (f"Between {words}", f"{fmt_int(row['n'])} of {fmt_int(row['total'])} plays"),
                    ("Your usual", f"{row['lift']:.1f}{TIMES} your {fmt_pct(usual)}"))
        marks.append(_hit(y, 43.2, hover))
        marks += tile(0, y + 3, 30, row["picture"], clean(row["name"]), borders, 6, passive=True)
        marks += [text(38, y + 15, cut(clean(row["name"]), 17), 12, "f-ink", weight=600, passive=True),
                  text(38, y + 29, cut(row["artist"], 19), 10, passive=True),
                  rect(178, y + 13, 140, 8, "f-empty", 4, passive=True),
                  rect(178, y + 13, 140 * min(1, 2 * row["n"] / row["total"]), 8, "f-secondary", 4,
                       passive=True),
                  line(178 + 140 * min(1, 2 * usual), y + 9, 178 + 140 * min(1, 2 * usual), y + 25,
                       "s-ink", 1.5, passive=True),
                  text(388, y + 21, f"{fmt_int(row['n'])} of {fmt_int(row['total'])}", 11, "f-ink",
                       "end", 600, passive=True)]
    return _titled(title, f"{_window_words(data)}{MIDDOT}played from {hours} more than usual",
                   _chart(marks, f"Songs played from {hours} more than usual: "
                          + ", ".join(clean(r["name"]) for r in data["rows"])),
                   gap_tip(data["gaps"]), usual=f"Your usual, {fmt_pct(usual)}")


def view_scatter(data):
    dots = data["artists"]
    most = max(a["minutes"] for a in dots)
    x0, y1 = 30, 196

    def xs(days):
        return x0 + (388 - x0 - 8) * (min(days, 30) - 1) / 29

    def ys(minutes):
        return y1 - (y1 - 8) * math.sqrt(minutes / most)

    # The design's k, 4k, 9k with k the largest of 1, 2 or 5 times a power of ten that keeps
    # 9k under the most: a power of ten alone bunches all three at the bottom.
    k = max((m * 10 ** e for e in range(6) for m in (1, 2, 5) if 9 * m * 10 ** e <= most), default=1)
    marks = [text(0, ys(v) + 4, fmt_int(v), 10) for v in (k, 4 * k, 9 * k) if v <= most]
    marks += [text(xs(d), 212, str(d), 10, anchor="middle") for d in (1, 10, 20)]
    marks.append(text(388, 212, "30 days played", 10, anchor="end"))
    for words, x, y, anchor in (("recent binges", xs(2), 18, "start"),
                                ("steady favourites", 384, 18, "end"),
                                ("one-offs", xs(2), y1 - 12, "start"),
                                ("background regulars", 384, y1 - 34, "end")):
        marks.append(text(x, y, words, 15, "f-faint", anchor, 600, passive=True))
    for a in sorted(dots, key=lambda a: a["minutes"]):
        big = a["minutes"] >= 200
        marks.append(circle(xs(a["days"]), ys(a["minutes"]), 6 if big else 4, "f-brand",
                            o=0.9 if big else 0.4,
                            tip=tip(a["name"], ("Minutes", fmt_int(a["minutes"])),
                                    ("Days played", f"{a['days']} of 30"))))
    words = _window_words(data)
    return _titled("Short binges or steady favs", f"{words}{MIDDOT}each artist's minutes against days played",
                   _chart(marks, "Each artist's minutes against the days they were played."),
                   gap_tip(data["gaps"]))


def _runs(points):
    """Lists of consecutive points, split where one is None."""
    run = []
    for point in points:
        if point is None:
            if run:
                yield run
            run = []
        else:
            run.append(point)
    if run:
        yield run


def _d(points):
    return " L".join(f"{x:.1f},{y:.1f}" for x, y in points)


def view_lifelines(data, borders):
    width, height = 187, 42
    marks = []
    for i, song in enumerate(data["songs"]):
        x0, y0 = (i % 2) * (width + 14), (i // 2) * 72
        most = max((v for v in song["share"] if v is not None), default=0) or 1
        points = [None if v is None else (x0 + j * width / 29, y0 + 2 + height * (1 - v / most))
                  for j, v in enumerate(song["share"])]
        for run in _runs(points):
            base = y0 + 2 + height
            marks.append(path(f"M{run[0][0]:.1f},{base:.1f} L{_d(run)} L{run[-1][0]:.1f},{base:.1f} Z",
                              "f-brand", o=0.16, passive=True))
            marks.append(path("M" + _d(run), "s-brand", width=2, passive=True))
        for j, v in enumerate(song["share"]):
            if v is None:
                continue
            day, total = data["days"][j], song["totals"][j]
            marks.append(rect(x0 + (j - 0.5) * width / 29, y0, width / 29, height + 4, "hit",
                              tip=tip(clean(song["name"]), date_short(day),
                                      ("Share of the day",
                                       f"{fmt_pct(song['plays'][j] / total) if total else '0%'} "
                                       f"({plural(song['plays'][j], 'play')})"))))
        marks += [text(x0, y0 + height + 16, cut(clean(song["name"]), 13), 12, "f-ink", weight=600,
                       passive=True),
                  text(x0 + width, y0 + height + 16,
                       f"{fmt_int(song['age'])}d{MIDDOT}peak "
                       f"{fmt_pct(max((v for v in song['share'] if v is not None), default=0))}", 10,
                       anchor="end", passive=True)]
    return _titled("Song lifelines", "Share of each day's plays",
                   _chart(marks, "Share of each day's plays for six songs: "
                          + ", ".join(clean(s["name"]) for s in data["songs"])),
                   gap_tip(data["gaps"]))


_GREYS = 4
_HEXISH = re.compile(r"#[0-9A-Fa-f]{6}")


def _art_class(colour):
    return "art-" + colour.lstrip("#").upper()


def _smooth(points, a, b):
    """Catmull-Rom over points[a..b] as cubic Beziers, controls using the neighbours."""
    d = f"{points[a][0]:.1f},{points[a][1]:.1f}"
    for i in range(a, b):
        p0, p1 = points[max(i - 1, 0)], points[i]
        p2, p3 = points[i + 1], points[min(i + 2, len(points) - 1)]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += f" C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}"
    return d


def view_share30(data, borders):
    """The bands, one an artist, coloured from their cover. `colours` is the cover colours
    used, for the page's style block."""
    n = len(data["days"])
    colours, grey = set(), 0
    below = [0.0] * n
    bands = []
    for artist in data["artists"]:
        colour = next((borders[c]["light"][0] for c in artist["covers"] if c in borders), None)
        if colour and _HEXISH.fullmatch(colour):
            colours.add(colour.upper())
            cls = _art_class(colour)
        else:
            cls, grey = f"g{grey % _GREYS}", grey + 1
        shares = [v or 0 for v in artist["shares"]]
        top = [below[i] + shares[i] for i in range(n)]
        present = [i for i in range(n) if shares[i] > 0]
        runs = []
        for i in present:
            a, b = max(i - 1, 0), min(i + 1, n - 1)
            # A day with no data breaks the band.
            a = i if artist["shares"][a] is None else a
            b = i if artist["shares"][b] is None else b
            if runs and a <= runs[-1][1]:
                runs[-1][1] = max(runs[-1][1], b)
            else:
                runs.append([a, b])
        up = [(388 * i / (n - 1), 198 - 198 * min(1, top[i])) for i in range(n)]
        down = [(388 * i / (n - 1), 198 - 198 * min(1, below[i])) for i in range(n)]
        for a, b in runs:
            d = (f"M{_smooth(up, a, b)} L{_smooth(down[::-1], n - 1 - b, n - 1 - a)} Z")
            bands.append((artist, cls, d, shares))
        below = top
    marks = [rect(0, 0, 388, 198, "f-plot", 8)]
    for artist, cls, d, shares in bands:
        best = max(range(n), key=lambda i: shares[i])
        marks.append(path(d, cls + " band", tip=tip(artist["name"],
                          (date_short(data["days"][best]), f"{fmt_pct(shares[best])} of the week"))))
    for first, last in data["gaps"]:
        i0 = max(0, (first - data["days"][0]).days)
        i1 = min(n - 1, (last - data["days"][0]).days)
        marks += gap_axis(388 * i0 / (n - 1), 388 * i1 / (n - 1), 198, first, last)
    marks += [text(0, 214, date_short(data["days"][0]), 11), text(388, 214, "today", 11, anchor="end")]
    return _titled("Top 5% artists' share", "Past 30 days", _chart(marks, "Your top artists' share, day by day."),
                   gap_tip(data["gaps"]), hint=("hover for each artist", "tap for each artist"),
                   colours=sorted(colours))


def view_new_finds(data, borders):
    marks = [text(0, 10, "New artists", 12, "f-ink", weight=600),
             text(202, 10, "New songs", 12, "f-ink", weight=600)]
    for i, a in enumerate(data["artists"]):
        y = 20 + i * 39.2
        marks.append(rect(-ROW_PAD, y - 4, 194, 39.2, "hit", 8, tip=tip(
            a["name"], ("First heard", date_short(a["since"])), ("Minutes", fmt_int(a["minutes"])),
            ("First song", cut(clean(a["first_song"]), 24)))))
        if a["picture"]:
            marks.append(image(0, y, 30, 30, a["picture"], 15, passive=True))
        else:
            marks += [circle(15, y + 15, 15, "f-brand", o=0.18, passive=True),
                      text(15, y + 20, letter(a["name"]), 13, "f-brand", "middle", 600, passive=True)]
        marks += [text(38, y + 13, cut(a["name"], 16), 12, "f-ink", weight=600, passive=True),
                  text(38, y + 27, f"{fmt_int(a['minutes'])} min{MIDDOT}since {date_short(a['since'])}",
                       10, passive=True)]
    for i, song in enumerate(data["songs"]):
        y = 20 + i * 39.2
        marks.append(rect(198, y - 4, 194, 39.2, "hit", 8, tip=tip(
            song["name"], ("First heard", date_short(song["since"])), ("Plays", fmt_int(song["plays"])))))
        marks += tile(202, y, 30, song["picture"], clean(song["name"]), borders, 6, passive=True)
        marks += [text(240, y + 13, cut(clean(song["name"]), 17), 12, "f-ink", weight=600, passive=True),
                  text(240, y + 27, f"{cut(song['artist'], 12)}{MIDDOT}{plural(song['plays'], 'play')}",
                       10, passive=True)]
    return _titled("Your top new finds", f"Past 3 months{MIDDOT}first heard in that time",
                   _chart(marks, "New artists and songs of the past three months."), gap_tip(data["gaps"]))


def view_oldest(data, borders):
    marks = []
    for i, row in enumerate(data["rows"]):
        y = i * 36
        marks.append(_hit(y, 36, tip(
            row["name"], row["artist"], ("First played", date_long(row["first"])),
            ("Plays in 90 days", fmt_int(row["lately"])), ("All plays", fmt_int(row["total"])))))
        marks += tile(0, y + 2, 30, row["picture"], clean(row["name"]), borders, 6, passive=True)
        marks += [text(40, y + 14, cut(clean(row["name"]), 24), 12, "f-ink", weight=600, passive=True),
                  text(40, y + 28, f"{cut(row['artist'], 22)}{MIDDOT}{plural(row['lately'], 'play')} lately",
                       10, passive=True),
                  text(388, y + 14, month_year(row["first"]), 11, "f-ink", "end", 600, passive=True),
                  text(388, y + 28, "found", 10, anchor="end", passive=True)]
    return _titled("Oldest in rotation", "Old songs with comebacks in the last 90 days",
                   _chart(marks, "The longest-known songs still being played."), gap_tip(data["gaps"]))


def spread(ys, gap=14, hi=192):
    """Label heights pushed at least `gap` apart and kept above `hi` (handoff card 27)."""
    if not ys:
        return []
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    out = list(ys)
    for k in range(1, len(order)):
        if out[order[k]] - out[order[k - 1]] < gap:
            out[order[k]] = out[order[k - 1]] + gap
    over = out[order[-1]] - hi
    if over > 0:
        for i in order:
            out[i] -= over
        for k in range(len(order) - 2, -1, -1):
            if out[order[k + 1]] - out[order[k]] < gap:
                out[order[k]] = out[order[k + 1]] - gap
    return out


def view_slope(data):
    artists = data["artists"]
    most = max(max(a["before"], a["now"]) for a in artists) or 1

    def yv(v):
        return 8 + 178 * (1 - v / most)

    marks = [text(110, 212, "30 days before", 11, anchor="middle"),
             text(238, 212, "past 30 days", 11, anchor="middle")]
    for a in artists:
        colour = "s-brand" if a["up"] else "s-secondary"
        fill = "f-brand" if a["up"] else "f-secondary"
        hover = tip(a["name"], ("30 days before", f"{fmt_int(a['before'])} min"),
                    ("Past 30 days", f"{fmt_int(a['now'])} min"))
        marks += [line(110, yv(a["before"]), 238, yv(a["now"]), colour, 3, cap="round", tip=hover),
                  circle(110, yv(a["before"]), 4, fill, tip=hover),
                  circle(238, yv(a["now"]), 4, fill, tip=hover)]
    right = spread([yv(a["now"]) for a in artists])
    for a, y in zip(artists, right):
        change = a["now"] - a["before"]
        marks += [text(248, y + 4, cut(a["name"], 13), 11, "f-ink", weight=600),
                  text(388, y + 4, fmt_signed(change), 11, "f-brand" if a["up"] else "f-secondary",
                       "end", 600)]
    labelled = [a for a in artists if a["before"] >= 60]
    for a, y in zip(labelled, spread([yv(a["before"]) for a in labelled])):
        marks.append(text(100, y + 4, cut(a["name"], 14), 11, "f-ink", "end"))
    return _titled("Risers and fallers", "Listening minutes this month vs last",
                   _chart(marks, "Artists played more, and less, than the month before."),
                   gap_tip(data["gaps"]))


def view_cooling(data, borders):
    marks = []
    for i, row in enumerate(data["rows"]):
        y = i * 43.2
        marks.append(_hit(y, 43.2, tip(row["name"], row["artist"],
                          ("Best week", f"{date_short(row['peak_week'])}, {plural(row['peak'], 'play')}"),
                          ("Past week", plural(row["now"], "play")))))
        marks += tile(0, y + 3, 30, row["picture"], clean(row["name"]), borders, 6, passive=True)
        marks += [text(38, y + 15, cut(clean(row["name"]), 20), 12, "f-ink", weight=600, passive=True),
                  text(38, y + 29, cut(row["artist"], 22), 10, passive=True)]
        points = [None if v is None else (210 + 96 * j / 12, y + 31 - 26 * v / row["peak"])
                  for j, v in enumerate(row["weeks"])]
        for run in _runs(points):
            marks.append(path("M" + _d(run), "s-secondary", width=2, cap="round", passive=True))
        at = row["weeks"].index(row["peak"])
        marks.append(circle(210 + 96 * at / 12, y + 5, 3, "f-secondary", passive=True))
        for j, v in enumerate(row["weeks"]):
            if v is not None:
                start = data["starts"][j]
                marks.append(rect(210 + 96 * (j - 0.5) / 12, y + 2, 8, 34, "hit", tip=tip(
                    f"{date_range(start, start + timedelta(days=6))}", ("Plays", fmt_int(v)))))
        marks += [text(388, y + 15, f"{fmt_int(row['peak'])} {ARROW} {fmt_int(row['now'])}", 12,
                       "f-secondary", "end", 600, passive=True),
                  text(388, y + 29, "plays a week", 10, anchor="end", passive=True)]
    return _titled("Cooling off", f"Past 13 weeks{MIDDOT}songs well down from their best week",
                   _chart(marks, "Songs well down from their best week."), gap_tip(data["gaps"]))


def view_albums(data, borders):
    if not data["albums"]:
        return None
    marks = []
    for i, album in enumerate(data["albums"]):
        y = i * 54
        marks.append(rect(-ROW_PAD, y, 388 + 2 * ROW_PAD, 54, "hit", 8, tip=tip(
            album["name"], album["artist"], f"{fmt_int(album['left'])} to go of {fmt_int(album['total'])}")))
        marks += tile(0, y + 4, 44, album["picture"], clean(album["name"]), borders, 7, passive=True)
        marks += [text(56, y + 17, cut(clean(album["name"]), 36), 13, "f-ink", weight=600, passive=True),
                  text(388, y + 17, f"{fmt_int(album['left'])} to go", 12, "f-ink", "end", 600, passive=True),
                  text(56, y + 31, cut(album["artist"], 26), 11, passive=True)]
        pitch = min(15, 332 / len(album["songs"]))
        r = round(min(4.6, pitch * 0.34), 1)
        for k, song in enumerate(album["songs"]):
            x, cy = 56 + pitch * k + pitch / 2, y + 42
            state = {"heard": "heard", "lately": "recent", "never": "to go", "long": "to go"}[song["status"]]
            hover = tip(song["name"], f"{plural(song['plays'], 'play') if song['plays'] else 'never played'}"
                        + (f", {song['last'].year}" if song["plays"] == 1 else "") + f" ({state})")
            if song["status"] in ("never", "long"):
                marks.append(circle(x, cy, max(r - 0.7, 0.8), "s-muted", width=1.3, tip=hover))
            else:
                marks.append(circle(x, cy, r, "f-brand", o=0.35 if song["status"] == "lately" else 1,
                                    tip=hover))
    legend = [circle(5, 6, 4.6, "f-brand"), text(14, 10, "3+ plays", 11),
              circle(79.8, 6, 4.6, "f-brand", o=0.35), text(88.8, 10, "Recent", 11),
              circle(143.4, 6, 3.9, "s-muted", width=1.3), text(152.4, 10, "To go", 11)]
    return _titled("Albums to finish", None, _chart(marks, "Albums you know part of: "
                   + ", ".join(clean(a["name"]) for a in data["albums"])),
                   legend=_chart(legend, "3 or more plays, recent, still to go.", 388, 12))


def _span_words(days):
    years, months = days // 365, days % 365 // 30
    return f"{years}y {months}m" if years else f"{months}m"


def view_comebacks(data):
    rows = data["rows"]
    d0 = date(min(r["last"] for r in rows).year, 1, 1)
    d1 = date(data["today"].year + 1, 1, 1)

    def x(day):
        return 150 + 232 * (day - d0).days / (d1 - d0).days

    years = range(d0.year, d1.year)
    every = 2 if 232 / len(years) < 24 else 1
    marks = [text(x(date(y, 1, 1)), 214, f"'{y % 100:02d}", 10) for y in years[::every]]
    for i, row in enumerate(rows):
        y = i * 40 + 14
        hover = tip(row["name"], row["artist"], ("Away", plural(row["away"], "day")),
                    ("Last played", date_long(row["last"])), ("Back on", date_short(row["back"])),
                    ("Plays since", fmt_int(row["since"])))
        marks.append(_hit(y - 13, 40, hover))
        marks += [text(0, y, cut(clean(row["name"]), 18), 13, "f-ink", weight=600, passive=True),
                  text(0, y + 14, cut(row["artist"], 22), 11, passive=True),
                  line(x(row["last"]), y + 2, x(row["back"]), y + 2, "s-grid", 3, dash="2 6",
                       cap="round", passive=True),
                  circle(x(row["last"]), y + 2, 4.5, "f-grey", passive=True),
                  circle(x(row["back"]), y + 2, 5.5, "f-brand", passive=True),
                  text((x(row["last"]) + x(row["back"])) / 2, y - 5, _span_words(row["away"]), 10,
                       anchor="middle", passive=True)]
    return _titled("Comebacks", f"Past 30 days{MIDDOT}back after the longest breaks",
                   _chart(marks, "Songs back after the longest breaks."), gap_tip(data["gaps"]))


def view_known(data):
    rows = data["artists"]
    d0 = date(min([data["start"].year] + [r["first"].year for r in rows]), 1, 1)
    d1 = date(data["today"].year + 1, 1, 1)

    def x(day):
        return 110 + 272 * (day - d0).days / (d1 - d0).days

    step = 1 if d1.year - d0.year <= 4 else 2 if d1.year - d0.year <= 10 else 4
    marks = [text(x(date(y, 1, 1)), 214, str(y), 10, anchor="middle")
             for y in range(d0.year, d1.year, step)]
    for i, row in enumerate(rows):
        y = i * 25 + 12.5
        since = " (since your data begins)" if row["first"] == data["start"] else ""
        marks.append(_hit(y - 12.5, 25, tip(
            row["name"], ("First play", date_long(row["first"]) + since),
            ("First song", cut(clean(row["first_song"]), 24)), ("Minutes", fmt_int(row["minutes"])))))
        marks += [text(0, y + 4, cut(row["name"], 15), 12, "f-ink", weight=600, passive=True),
                  line(x(row["first"]), y, x(data["today"]), y, "s-brand", 4, cap="round", o=0.35,
                       passive=True),
                  circle(x(row["first"]), y, 5, "f-brand", passive=True)]
    return _titled("How long you've known them",
                   f"This month's top {len(rows)} artists{MIDDOT}since your first play",
                   _chart(marks, "Your top artists and when you first played them."), gap_tip(data["gaps"]))


# -- 41, its card and its spotlight chart --------------------------------------------------


def _odd_row(marks, x, y, row, part, size, name_chars, col, fonts, borders, hover):
    name_size, artist_size, value_size = fonts
    marks.append(rect(x - 4, y - 3, col + 8, size + 8, "hit", 8, **hover))
    marks += tile(x, y, size, row["picture"], clean(row["name"]), borders, 6, passive=True)
    marks += [text(x + size + 7, y + size / 2 - 2, cut(clean(row["name"]), name_chars), name_size, "f-ink",
                   weight=600, passive=True),
              text(x + size + 7, y + size / 2 + 11, cut(row["artist"], name_chars - 2), artist_size,
                   passive=True),
              text(x + col, y + size / 2 - 1, fmt_pct(row["share"]), value_size, "f-brand dnum", "end", 600,
                   passive=True),
              text(x + col, y + size / 2 + 11, f"of {fmt_int(row['total'])}", artist_size, anchor="end",
                   passive=True)]


def _part_hover(row, part):
    """The row's tooltip, and its plays by hour for the bars home.js draws in it: 24 of them
    from 5 am, where the first part starts, so each part is one run; `lit` is this part's."""
    _, _, first, end = home_data.PARTS[part]
    return {"tip": tip(row["name"], row["artist"],
                       (f"In the {home_data.PARTS[part][0].lower()}",
                        f"{fmt_int(row['n'])} of {fmt_int(row['total'])} plays"),
                       ("Your usual", f"{row['lift']:.1f}{TIMES}")),
            "hours": " ".join(str(n) for n in row["hours"][5:] + row["hours"][:5]),
            "lit": f"{first - 5} {end - 5}"}


def view_odd_all(data, borders, form):
    """The card: "wide" (828, four columns, five songs), "narrow" (388, two a part side by
    side) or "tall" (388, the parts stacked, for one column)."""
    marks = []
    names = [p[0] for p in home_data.PARTS]
    height, width = 216, 828 if form == "wide" else 388
    if form == "wide":
        col = 195
        for part, rows in enumerate(data["parts"]):
            x = part * (col + 16)
            marks += [text(x, 12, names[part], 13, "f-ink", weight=600),
                      text(x + col, 12, home_data.PARTS[part][1], 10, anchor="end")]
            for i, row in enumerate(rows[:5]):
                _odd_row(marks, x, 26 + i * 38.4, row, part, 32, 17, col, (12, 10, 12), borders,
                         _part_hover(row, part))
    elif form == "narrow":
        for part, rows in enumerate(data["parts"]):
            top = part * 54
            marks.append(text(0, top + 10, names[part], 11, "f-ink", weight=600))
            for i, row in enumerate(rows[:2]):
                _odd_row(marks, i * 198, top + 16, row, part, 30, 14, 190, (12, 10, 12), borders,
                         _part_hover(row, part))
    else:
        y = 0
        for part, rows in enumerate(data["parts"]):
            marks += [text(0, y + 11, names[part], 13, "f-ink", weight=600),
                      text(388, y + 11, home_data.PARTS[part][1], 10, anchor="end")]
            for i, row in enumerate(rows[:5]):
                _odd_row(marks, 0, y + 18 + i * 34, row, part, 28, 30, 388, (12, 10, 12), borders,
                         _part_hover(row, part))
            y += 18 + min(5, len(rows)) * 34 + 8
        height = y
    title = ("Songs out of their usual hours" if form == "narrow"
             else "Songs out of their usual hours, all time")
    shown = 2 if form == "narrow" else 5
    return _titled(title, f"All time{MIDDOT}top {shown} played more than usual in each part of the day",
                   _chart(marks, "Songs out of their usual hours, by part of the day.", width, height),
                   gap_tip(data["gaps"], years=True))


def _spot_rows(data, part, most):
    """The first `most` songs of a part, the one the text names always among them."""
    rows = data["parts"][part]
    best_part, best_row = data["best"]
    if part == best_part and best_row >= most:
        return rows[:most - 1] + [rows[best_row]]
    return rows[:most]


def _marker(k, x, y):
    return [circle(x, y, 12, "f-ink"), text(x, y + 4.5, str(k), 12, "f-marker", "middle", 700)]


def odd_points(data):
    """41's numbered markers that its data supports, in order: the rest drop out and these
    renumber (§8.1)."""
    out = ["share"]
    if data["parts"][data["best"][0]]:
        out.append("best")
    if data["parts"][3]:
        out.append("night")
    return out


def view_odd_spot(data, borders, width, markers):
    """The spotlight's chart at 1,158 by 470, at 808 (2 across) in the same shape with four
    songs a part, or at 392 (a phone, parts stacked, three). `markers` is the point names to
    number, in order."""
    marks = []
    names = [p[0] for p in home_data.PARTS]
    numbered = {name: i + 1 for i, name in enumerate(markers)}
    most = 6 if width > 1000 else 4 if width >= 800 else 3
    best_part, best_row = data["best"][0], min(data["best"][1], most - 1)
    if width >= 800:
        col = (width - 3 * 28) / 4
        # Two across, the hours and the share only just fit on one line, with no marker between.
        of_plays = "of your plays" if width > 1000 else "of plays"
        for part, rows in enumerate(data["parts"]):
            x = part * (col + 28)
            marks += [text(x, 16, names[part], 16, "f-ink", weight=700),
                      text(x, 36, home_data.PARTS[part][1], 12),
                      text(x + col, 36, f"{fmt_pct(data['base'][part])} {of_plays}", 12, anchor="end")]
            for i, row in enumerate(_spot_rows(data, part, most)):
                y = 56 + 66 * i
                chars = 21 if width > 1000 else 14
                bar = col - 54 - 44
                marks.append(rect(x - 4, y - 4, col + 8, 56, "hit", 8, **_part_hover(row, part)))
                marks += tile(x, y, 44, row["picture"], clean(row["name"]), borders, 7, passive=True)
                marks += [text(x + 54, y + 16, cut(clean(row["name"]), chars), 13, "f-ink", weight=600,
                               passive=True),
                          text(x + 54, y + 32, cut(row["artist"], chars + 1), 11, passive=True),
                          rect(x + 54, y + 40, bar, 7, "f-empty", 3.5, passive=True),
                          rect(x + 54, y + 40, bar * row["share"], 7, "f-brand", 3.5, passive=True),
                          line(x + 54 + bar * data["base"][part], y + 36, x + 54 + bar * data["base"][part],
                               y + 51, "s-ink", 1.6, passive=True),
                          text(x + col, y + 48, fmt_pct(row["share"]), 13, "f-brand dnum", "end", 600,
                               passive=True)]
        spots = {"share": (col - 122, 31) if width > 1000 else (col - 12, 11), "best": (best_part * (col + 28) + 2, 56 + best_row * 66 + 2),
                 "night": (3 * (col + 28) + 62, 11)}
        height = round(width * 470 / 1158)
    else:
        y = 0
        for part, rows in enumerate(data["parts"]):
            marks += [text(0, y + 16, names[part], 16, "f-ink", weight=700),
                      text(0, y + 36, home_data.PARTS[part][1], 12),
                      text(width, y + 36, f"{fmt_pct(data['base'][part])} of your plays", 12, anchor="end")]
            bar = width - 54 - 50
            for i, row in enumerate(_spot_rows(data, part, most)):
                top = y + 48 + 58 * i
                marks.append(rect(-4, top - 4, width + 8, 54, "hit", 8, **_part_hover(row, part)))
                marks += tile(0, top, 44, row["picture"], clean(row["name"]), borders, 7, passive=True)
                marks += [text(54, top + 16, cut(clean(row["name"]), 26), 14, "f-ink", weight=600,
                               passive=True),
                          text(54, top + 32, cut(row["artist"], 28), 12, passive=True),
                          rect(54, top + 40, bar, 7, "f-empty", 3.5, passive=True),
                          rect(54, top + 40, bar * row["share"], 7, "f-brand", 3.5, passive=True),
                          line(54 + bar * data["base"][part], top + 36, 54 + bar * data["base"][part],
                               top + 51, "s-ink", 1.6, passive=True),
                          text(width, top + 48, fmt_pct(row["share"]), 14, "f-brand dnum", "end", 600,
                               passive=True)]
            y += 48 + 58 * min(3, len(rows)) + 22
        night_top = sum(48 + 58 * min(3, len(r)) + 22 for r in data["parts"][:3])
        best_top = sum(48 + 58 * min(3, len(r)) + 22 for r in data["parts"][:best_part])
        spots = {"share": (width - 136, 11), "best": (2, best_top + 48 + 58 * best_row + 2),
                 "night": (64, night_top + 11)}
        height = y - 22
    for name, k in numbered.items():
        marks += _marker(k, *spots[name])
    return _chart(marks, "Songs out of their usual hours, by part of the day.", width, height)


# -- 33 --------------------------------------------------------------------------------------


def every_points(data):
    out = ["dot", "today"]
    if data["ge"]:
        out.append("generation")
    if data["dens"]:
        out.append("burst")
    return out


def view_every_spot(data, width, markers):
    """Card 33's scatter at 1,158 by 540, at 808 in the same shape, or at 392 by 420."""
    big = width >= 800
    height = round(width * 540 / 1158) if big else 420
    today = data["today"]
    d0 = data["start"].replace(day=1)
    d1 = date(today.year + 1, 1, 1)
    x0, y1 = 40, height - 22
    age = max((today - d0).days, 1)

    def xd(day):
        return x0 + (width - x0 - 6) * (day - d0).days / (d1 - d0).days

    def yd(days):
        return y1 - (y1 - 10) * days / age

    marks = []
    every = 1 if (width - x0 - 6) / max(1, d1.year - d0.year) >= 40 else 2
    marks += [text(xd(date(y, 1, 1)), height - 4, str(y), 12, anchor="middle")
              for y in range(d0.year + 1, d1.year, every)]
    marks += [text(0, yd(v) + 4, f"{v // 365}y", 11) for v in range(0, age, 365)]
    for start in data["generations"]:
        if start > d0:
            marks.append(line(x0, yd((start - d0).days), xd(start), yd(0), "s-secondary", 1, o=0.4,
                              passive=True))
    marks.append(line(x0, yd(age), xd(today), yd(0), "s-ink", 1.2, dash="3 4", o=0.5, passive=True))
    most = max(s["n"] for s in data["songs"])
    rmax = 10 if width >= 900 else 8 if width >= 800 else 6
    opacity = 0.25 if data["drawn"] >= 600 else 0.35
    # Every dot answers a hover, and the one drawn last is the one under the pointer, so the
    # most played go on top. They are all one colour and opacity: the order doesn't show.
    for s in sorted(data["songs"], key=lambda s: s["n"]):
        rows = [f"{fmt_int(s['n'])} plays, found {date_short(s['first'])}, {s['first'].year}"]
        if s["generation"]:
            rows.append(("Last in", f"{s['generation']}, {date_short(s['last'])}"))
        marks.append(circle(xd(s["first"]), yd(s["life"]), 1.6 + rmax * math.sqrt(s["n"] / most), "f-brand",
                            o=opacity, tip=tip(f"{s['name']}{MIDDOT}{s['artist']}", *rows)))
    numbered = {name: i + 1 for i, name in enumerate(markers)}
    if big and "dot" in numbered:
        marks += _marker(numbered["dot"], xd(data["big"]["first"]) + 24, yd(data["big"]["life"]) - 22)
    if big and "today" in numbered:
        at = d0 + timedelta(days=int((d1 - d0).days * 0.19))
        marks += _marker(numbered["today"], xd(at), yd(max((today - at).days, 0)))
    if big and "generation" in numbered:
        gs = data["ge"]["start"]
        up = min(420, max((gs - d0).days, 0))
        marks += _marker(numbered["generation"], xd(gs - timedelta(days=up)), yd(up))
    if big and "burst" in numbered:
        mid = data["dens"].replace(day=15)
        marks += _marker(numbered["burst"], xd(mid), yd(min((today - mid).days + 75, age)))
    return _chart(marks, f"Every song played 10 times or more, {fmt_int(data['drawn'])} songs.", width, height)


def ridge_paths(weeks):
    """(fill d, line d) for each week of the ridgelines, on a 1800 by 1184 box (handoff
    card 32 §7.2); a week with no minutes is a flat line."""
    n = len(weeks)
    top, width, height, pad = 40, 1800, 1184, 20
    spacing = (height - top - 6) / n
    amp = spacing * 3.6
    out = []
    for i, week in enumerate(weeks):
        base = top + (i + 1) * spacing
        w = [week[(h + 5) % 24] for h in range(24)]
        smooth = [sum(w[min(max(h + k, 0), 23)] * kw
                      for k, kw in ((-2, 0.1), (-1, 0.2), (0, 0.4), (1, 0.2), (2, 0.1))) for h in range(24)]
        most = max(smooth) or 1
        points = [(-40, base)]
        points += [(pad + h * (width - 2 * pad) / 23, base - amp * (smooth[h] / most) ** 1.3)
                   for h in range(24)]
        points.append((width + 40, base))
        line_d = "M" + _smooth(points, 0, len(points) - 1)
        out.append((f"{line_d} L{width + 40},{base + 4:.1f} L-40,{base + 4:.1f} Z", line_d))
    return out


# -- the page's colours ------------------------------------------------------------------------------

_HEX = re.compile(r"#[0-9A-F]{6}")


def palette_css(light):
    """The page's custom properties from the hero's five colours, or "" when there are
    none or any value is not a plain hex colour (§6.4: this text is written into a
    `<style>`, so nothing else may reach it)."""
    if not light or len(light) != 5 or not all(isinstance(c, str) and _HEX.fullmatch(c) for c in light):
        return ""
    dark = cover_colours.dark_pal(light, 4.0, 24)
    blocks = []
    for selector, mode, colours in ((":root", "light", light), ('[data-bs-theme="dark"]', "dark", dark)):
        card = cover_colours.THEME_CARD[mode]
        values = {
            "--home-accent": colours[0],
            "--home-accent-text": cover_colours.accent_text(colours[0], mode),
            "--home-ridge": cover_colours.ridge_line(colours[0], mode),
            "--home-six": cover_colours.sixth_colour(colours, card, light=mode == "light")[0],
            **{f"--home-p{i + 1}": c for i, c in enumerate(colours)},
        }
        body = "".join(f"{k}:{v};" for k, v in values.items() if _HEX.fullmatch(v))
        blocks.append(f"{selector}{{{body}}}")
    return "".join(blocks)


# -- assembly and the cache (§9.3; home-rest-G1.md §13) -----------------------------------

#: Band 1 and the rank pair, in page order; the rotating cards and the spotlights are placed
#: by `home_layout`.
ORDER = ("year", "week", "strips", "cloud", "grid", "wheel", "generation", "weekly", "once",
         "artist_ranks", "song_ranks")
BAND_ONE = ORDER[:9]
MOST_CURIOSITIES = 5
#: The curiosity of band 1.
ONCE = "once"
#: Each breakpoint of home.css and how many cards across it lays out.
BREAKPOINTS = ((None, 4), ("1779.98px", 3), ("1339.98px", 2), ("919.98px", 1))
#: CSS order values: band 1 and the ranks keep home.css's 10 to 110.
UPPER_SPOT, ABOVE, LOWER_SPOT, BELOW, BOTTOM = 95, 200, 300, 400, 900
SPOTLIGHTS = ("oddall", "every")
SPOT_WIDTHS = (1158, 808, 392)

BUILDERS = {
    "hero": lambda lib, conn, now: home_data.build_hero(lib, conn, now),
    "year": lambda lib, conn, now: home_data.build_minutes_year(lib, now),
    "week": lambda lib, conn, now: home_data.build_minutes_week(lib, now),
    "strips": lambda lib, conn, now: home_data.build_strips(lib, now),
    "cloud": lambda lib, conn, now: home_data.build_cloud(lib, now),
    "grid": lambda lib, conn, now: home_data.build_album_grid(lib, now),
    "wheel": lambda lib, conn, now: home_data.build_year_wheel(lib, now),
    "generation": lambda lib, conn, now: home_data.build_generation(lib, conn, now),
    "weekly": lambda lib, conn, now: home_data.build_weekly(lib, now),
    "artist_ranks": lambda lib, conn, now: home_data.build_ranks(lib, now, "artist"),
    "song_ranks": lambda lib, conn, now: home_data.build_ranks(lib, now, "song"),
    "sessions": lambda lib, conn, now: home_data.build_sessions(lib, now),
    "relative": lambda lib, conn, now: home_data.build_relative(lib, now),
    "share": lambda lib, conn, now: home_data.build_share(lib, now),
    "rising": lambda lib, conn, now: home_data.build_rising(lib, conn, now),
    "new": lambda lib, conn, now: home_data.build_new_familiar(lib, conn, now),
    "clock": lambda lib, conn, now: home_data.build_clock(lib, now),
    "night": lambda lib, conn, now: home_data.build_part_of_day(lib, now, home_data.NIGHT_HOURS),
    "early": lambda lib, conn, now: home_data.build_part_of_day(lib, now, home_data.EARLY_HOURS),
    "scatter": lambda lib, conn, now: home_data.build_scatter(lib, now),
    "life1": lambda lib, conn, now: home_data.build_lifelines(lib, now, 0),
    "life2": lambda lib, conn, now: home_data.build_lifelines(lib, now, 1),
    "life3": lambda lib, conn, now: home_data.build_lifelines(lib, now, 2),
    "share30": lambda lib, conn, now: home_data.build_share30(lib, now),
    "newfinds": lambda lib, conn, now: home_data.build_new_finds(lib, conn, now),
    "oldest": lambda lib, conn, now: home_data.build_oldest(lib, now),
    "slope": lambda lib, conn, now: home_data.build_slope(lib, now),
    "cool": lambda lib, conn, now: home_data.build_cooling(lib, now),
    "albums": lambda lib, conn, now: home_data.build_albums(lib, conn, now),
    "comeback": lambda lib, conn, now: home_data.build_comebacks(lib, now),
    "known": lambda lib, conn, now: home_data.build_known(lib, now),
    "oddall": lambda lib, conn, now: home_data.build_odd_all(lib, now),
    "every": lambda lib, conn, now: home_data.build_every(lib, conn, now),
    "weeks": lambda lib, conn, now: home_data.build_weeks(lib, now),
}
#: The builders that need a song or an album to exist at all, and fail on an empty library.
_NEEDS_PLAYS = frozenset(k for k in BUILDERS if k not in ("year", "week", "strips", "hero"))

_cache_lock = threading.Lock()
_cache = {}


def reset_cache():
    with _cache_lock:
        _cache.clear()
    curiosities.reset_cache()


def _cache_key(conn, now, zone):
    plays = conn.execute("SELECT MAX(id), COUNT(*) FROM play").fetchone()
    imported = conn.execute("SELECT MAX(id) FROM play_import WHERE error IS NULL").fetchone()[0]
    generation = tuple(tuple(r) for r in conn.execute(
        "SELECT ordinal, playlist_id FROM generation ORDER BY ordinal"))
    status = scoring.recompute_status()
    # The local hour: a half-hour zone's midnight is not on a UTC hour. The offset tells
    # apart the hour that repeats when the clocks go back.
    return (datetime.fromtimestamp(now, ZoneInfo(zone)).strftime("%Y-%m-%d %H %z"), zone,
            tuple(plays), imported, generation, db.get_meta(conn, "generations_enabled"),
            db.shared_version(conn), status.get("finished_at") if status else None)


class Data:
    """One account's loaded plays and each card's built data, built the first time a page
    asks for it and kept while the key holds (§13): a changed layout builds only what is
    new. It holds no connection, since two requests may share it: each passes its own."""

    def __init__(self, now, zone):
        self.now, self.zone = now, zone
        self.built = {}
        self._lib = None

    def lib(self, conn):
        if self._lib is None:
            self._lib = listening.Library(conn, self.zone)
        return self._lib

    def get(self, conn, name):
        if name not in self.built:
            lib = self.lib(conn)
            self.built[name] = (None if not lib.plays and name in _NEEDS_PLAYS
                                else BUILDERS[name](lib, conn, self.now))
        return self.built[name]

    def shows(self, conn, key):
        """Whether a card has what it needs: the builder's answer, and only it (§5.1)."""
        data = self.get(conn, key)
        if data is None:
            return False
        return bool(data["albums"]) if key == "albums" else True


def cached_data(conn, account_id, now, zone):
    key = _cache_key(conn, now, zone)
    with _cache_lock:
        held = _cache.get(account_id)
    if held and held[0] == key:
        return held[1]
    data = Data(now, zone)
    with _cache_lock:
        _cache[account_id] = (key, data)
    return data


def _pictures(value, out):
    """Every cover url anywhere in the built data."""
    if isinstance(value, dict):
        for k, v in value.items():
            if k in ("picture", "image", "album_cover", "palette_cover") and isinstance(v, str):
                out.add(v)
            elif k == "covers" and isinstance(v, list):
                out.update(u for u in v if isinstance(u, str))
            else:
                _pictures(v, out)
    elif isinstance(value, list):
        for v in value:
            _pictures(v, out)


class Page:
    """What a page's cards are drawn with: the built data, the palettes of every cover in
    it, and where the scrobbler stopped."""

    def __init__(self, data, conn):
        self.data, self.conn = data, conn
        self.palettes, self.stop = {}, None

    def load_colours(self):
        """Read on every load: a palette that lands shows on the next one, and a stop or
        a recovery needs no new play."""
        urls = set()
        _pictures(self.data.built, urls)
        self.palettes = covers.palettes(self.conn, urls)
        hero = self.data.built.get("hero")
        cover = hero["palette_cover"] if hero else None
        covers.request(sorted(urls, key=lambda u: u != cover))
        _, good = listening.poller_stop(self.conn)
        self.stop = (listening.Clock(self.data.zone).day(listening.parse(good["started_at"]))
                     if good else None)

    def get(self, name):
        return self.data.get(self.conn, name)

    def shows(self, key):
        return self.data.shows(self.conn, key)

    def card(self, key):
        """(template, card) for a card that can show, or None."""
        if not self.shows(key):
            return None
        data, b = self.get(key), self.palettes
        if key == "strips":
            return "strips", {"wide": view_strips(data, 828), "narrow": view_strips(data, 388), "gap": None}
        if key in ("artist_ranks", "song_ranks"):
            kind = key.split("_")[0]
            return key, {"wide": view_ranks(data, kind, 828), "narrow": view_ranks(data, kind, 388)}
        if key == "clock":
            return "clock", {"wide": view_clock(data, False), "narrow": view_clock(data, True)}
        if key == "oddall":
            return "oddall", {form: view_odd_all(data, b, form) for form in ("wide", "narrow", "tall")}
        views = {
            "year": lambda: view_minutes_year(data), "week": lambda: view_minutes_week(data, self.stop),
            "cloud": lambda: view_cloud(data), "grid": lambda: view_album_grid(data, b),
            "wheel": lambda: view_year_wheel(data), "generation": lambda: view_generation(data),
            "weekly": lambda: view_weekly(data), "sessions": lambda: view_sessions(data),
            "relative": lambda: view_relative(data), "share": lambda: view_share(data),
            "rising": lambda: view_rising(data, b), "new": lambda: view_new_familiar(data),
            "night": lambda: view_part_of_day(data, b, "night"),
            "early": lambda: view_part_of_day(data, b, "early"),
            "scatter": lambda: view_scatter(data),
            "life1": lambda: view_lifelines(data, b), "life2": lambda: view_lifelines(data, b),
            "life3": lambda: view_lifelines(data, b), "share30": lambda: view_share30(data, b),
            "newfinds": lambda: view_new_finds(data, b), "oldest": lambda: view_oldest(data, b),
            "slope": lambda: view_slope(data), "cool": lambda: view_cooling(data, b),
            "albums": lambda: view_albums(data, b), "comeback": lambda: view_comebacks(data),
            "known": lambda: view_known(data),
        }
        card = views[key]()
        template = {"night": "night", "early": "night", "life1": "life", "life2": "life",
                    "life3": "life"}.get(key, key)
        return template, card


def curiosity_card(row):
    return {"top": row["top"], "big": row["big"], "unit": row["unit"], "below": row["below"]}


def visual_values(key, data):
    """What `{name}` in a visual's file stands for (§9.1)."""
    if key == "oddall":
        part, row = data["best"]
        best = data["parts"][part][row]
        return {"morning_share": fmt_pct(data["morning"]), "best_song": clean(best["name"]),
                "best_plays": fmt_int(best["n"]), "best_total": fmt_int(best["total"]),
                "best_part": home_data.PARTS[part][0].lower(), "best_lift": f"{best['lift']:.1f}"}
    return {}


def visual_markers(key, data):
    return odd_points(data) if key == "oddall" else []


_HOVER = re.compile(r"\b([Hh])over\b")


def hover_words(words, values=None):
    """[(with a mouse, without one)] pieces of a spotlight's text: "hover" reads "tap" where
    there is no hover (§8.1), and CSS shows one of the two. The words are looked for before
    the names are filled, so a song called Hover keeps its title."""
    out, at = [], 0
    for m in _HOVER.finditer(words):
        out += [(words[at:m.start()], None), (m[0], "Tap" if m[1] == "H" else "tap")]
        at = m.end()
    out.append((words[at:], None))
    return [(visuals.fill(a, values or {}), b) for a, b in out if a]


def visual_spot(key, data, palettes, visual):
    """A visual's spotlight from its file: the text, filled, and its charts."""
    markers = visual_markers(key, data)
    values = visual_values(key, data)
    # A point whose rule fails drops out with its marker, and the rest renumber (§8.1).
    points = [p for p in visual.points if p.get("marker") in markers]
    shown = [p["marker"] for p in points]
    return {
        "title": visuals.fill(visual.title, values), "lede": hover_words(visual.lede, values),
        "facts": hover_words(visual.facts, values),
        "points": [{"n": i, "head": hover_words(p["head"], values), "body": hover_words(p["body"], values)}
                   for i, p in enumerate(points, 1)],
        "charts": {width: view_odd_spot(data, palettes, width, shown) for width in SPOT_WIDTHS},
    }


def every_spot(data):
    """Card 33's spotlight, with the design's sample text and the account's numbers."""
    markers = every_points(data)
    words = {
        "dot": ("One dot, one song.",
                "Across is the day you first played it, up is how long it kept getting plays. Bigger dots got "
                f"more plays; the biggest is {clean(data['big']['name'])}."),
        "today": ("The dashed line is today.",
                  "A dot can't go past it. Dots sitting on it are songs that are still going."),
    }
    if data["ge"]:
        words["generation"] = ("Each blue diagonal is a new playlist generation.",
                               f"Dots lined up on one ended when that generation started. {data['ge']['name']} "
                               f"({month_year(data['ge']['start'])}) ended {fmt_int(data['ge']['n'])} songs "
                               "within 3 weeks.")
    if data["dens"]:
        words["burst"] = ("Tall stacks are discovery bursts.",
                          f"Lots of songs found in one stretch, like {data['dens']:%B %Y}. See how high each "
                          "stack reaches to tell which finds lasted.")
    return {
        "title": "Every song you've loved",
        "lede": hover_words("Every song you've played 10 times or more, all on one chart. It's a map of how you "
                            "find music and how you wear it out, and it moves a little every day."),
        "facts": hover_words(f"{fmt_int(data['drawn'])} songs drawn. Hover any dot for its song; where dots "
                             "overlap, it's the most played one."),
        "points": [{"n": i, "head": [(words[m][0], None)], "body": [(words[m][1], None)]}
                   for i, m in enumerate(markers, 1)],
        "charts": {width: view_every_spot(data, width, markers) for width in SPOT_WIDTHS},
    }


def _vividness(colour):
    r, g, b = (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    _, light, sat = colorsys.rgb_to_hls(r, g, b)
    return sat * (1 - abs(light - 0.45) * 2)


def ridge_colour(key, data, palettes):
    """The upper ridgelines' colour: the most vivid of the palettes of the covers the chart
    leads with, or None for the home accent (§8.2)."""
    if key != "oddall":
        return None
    found = [c for rows in data["parts"] if rows and rows[0]["picture"] in palettes
             for c in palettes[rows[0]["picture"]]["light"]]
    found = [c for c in found if _HEXISH.fullmatch(c)]
    return max(found, key=_vividness) if found else None


def pick_spotlights(page, account_id, week, chosen):
    """(upper, lower) as {"key", "scheduled", "replaced"} or None (§8, §9)."""

    def pool(avoid):
        return [k for k in week.ended
                if k in SPOTLIGHTS and k != "every" and k != avoid and chosen.state(k) != "hidden"
                and page.shows(k)]

    lower = {"key": "every", "replaced": False} if page.shows("every") else None
    upper = None
    if week.key and week.key != (lower and lower["key"]) and page.shows(week.key):
        upper = {"key": week.key, "scheduled": week.scheduled, "replaced": False}
    else:
        key = visuals.stand_in(account_id, week.monday, pool(lower and lower["key"]))
        if key:
            upper = {"key": key, "scheduled": False, "replaced": bool(week.scheduled)}
    if lower is None:
        key = visuals.stand_in(account_id, week.monday + ":lower", pool(upper and upper["key"]))
        if key:
            lower = {"key": key, "replaced": False}
    return upper, lower


def spotlight_context(page, place, spot, week, chosen, upper_colour=False):
    if spot is None:
        return None
    key = spot["key"]
    data = page.get(key)
    if key == "every":
        text_block = every_spot(data)
    else:
        text_block = visual_spot(key, data, page.palettes, visuals.FILES[key])
    out = dict(text_block, key=key, place=place, label="Spotlight", note=spot["replaced"], keep=None,
               ridge=ridge_colour(key, data, page.palettes) if upper_colour else None)
    if place == "upper" and key != "every":
        if spot.get("scheduled"):
            out["label"] = f"Visual of the week{MIDDOT}{visuals.label(week.monday)}"
        out["keep"] = {"kept": "keep", "hidden": "hide"}.get(chosen.state(key), "rotate")
    return out


def _slot_css(key, placed, width_of, across):
    """One card's rules at one width: its order, its span, and which drawing shows."""
    if placed.hidden:
        return f".slot-{key}{{display:none}}"
    order = (ABOVE if placed.above else BELOW) + placed.order
    span = 1 if across == 1 else 2 * (1 if placed.narrow else width_of)
    out = f".slot-{key}{{display:block;order:{int(order)};grid-column:span {span}}}"
    if width_of == 2:
        if across == 1:
            show = "v-tall" if key in ("oddall", "clock") else "v-narrow"
        else:
            show = "v-narrow" if placed.narrow and key == "oddall" else "v-wide"
        out += f".slot-{key} .v-wide,.slot-{key} .v-narrow,.slot-{key} .v-tall{{display:none}}"
        # The clock has no `v-tall`: its `v-narrow` is the tall drawing.
        if key == "clock" and show == "v-tall":
            show = "v-narrow"
        out += f".slot-{key} .{show}{{display:block}}"
    return out


_SLOT_KEY = re.compile(r"[a-z0-9_]+|curio-[AB][0-9]")


def layout_css(plans, widths):
    """The `order` rules of the rotating section for every width (§3.4). Keys come from the
    closed list in code and orders are integers; both are checked before they are written
    into the `<style>` block."""
    out, only_three = [], []
    for breakpoint, across in BREAKPOINTS:
        rules = []
        for key, placed in plans[across].items():
            # What only 3 across moves (band 1's wheel and curiosity) keeps home.css's place
            # elsewhere, so its rule must not reach the narrower widths.
            alone = across == 3 and key not in plans[1]
            known = key in home_layout.CARDS or key in ORDER or re.fullmatch(r"curio-[AB][0-9]", key)
            if not known or not isinstance(placed.order, int):
                raise ValueError(f"refusing to write a style rule for {key!r}")
            (only_three if alone else rules).append(_slot_css(key, placed, widths.get(key, 1), across))
        block = "".join(rules)
        out.append(block if breakpoint is None else f"@media (max-width: {breakpoint}){{{block}}}")
    if only_three:
        out.append(f"@media (min-width: 1340px) and (max-width: 1779.98px){{{''.join(only_three)}}}")
    return "".join(out)


def colour_css(colours, spots):
    """The cover colours the cards draw with, and the ridgelines', light and dark. Every
    value is checked to be a hex colour first."""
    out = []
    for colour in sorted(colours):
        if _HEXISH.fullmatch(colour):
            name = _art_class(colour)
            dark = cover_colours.lift(colour.upper(), 3.0)
            out.append(f".{name}{{fill:{colour}}}")
            if _HEXISH.fullmatch(dark):
                out.append(f'[data-bs-theme="dark"] .{name}{{fill:{dark}}}')
    for spot in spots:
        if spot and spot["ridge"]:
            colour = spot["ridge"].upper()
            light = cover_colours.ridge_line(colour, "light")
            dark = cover_colours.ridge_line(cover_colours.lift(colour, 4.0), "dark")
            out.append(f".spot-{spot['place']}{{--ridge-line:{light}}}")
            out.append(f'[data-bs-theme="dark"] .spot-{spot["place"]}{{--ridge-line:{dark}}}')
    return "".join(out)


def _menu(key, chosen):
    if not home_layout.CARDS[key].rotating:
        return None
    return {"key": key, "kept": chosen.state(key) == "kept", **_offers(key, chosen)}


def _offers(key, chosen):
    speed = chosen.speed(key)
    return {"more": speed < home_layout.FAST, "less": speed > home_layout.SLOW}


def card_menu(conn, key):
    """What a rotating card's pin and menu are drawn from, as they are now."""
    return _menu(key, home_layout.Chosen(conn))


def speed_offers(conn, key):
    """Whether a card's menu offers *Show more often* and *Show less often* now (§5.5)."""
    return _offers(key, home_layout.Chosen(conn))


def _spot_keys(upper, lower):
    return tuple(s["key"] for s in (upper, lower) if s)


def day_for(conn, account_id, now=None, rng=None):
    """(page, the home day to act on, (upper, lower, week)): what the page and its actions
    share, so a card in a spotlight is left out of both."""
    now = datetime.now(timezone.utc).timestamp() if now is None else now
    zone = db.time_zone(conn)
    page = Page(cached_data(conn, account_id, now, zone), conn)
    chosen = home_layout.Chosen(conn)
    today = home_layout.home_day(now, zone)
    with closing(db.connect_catalog()) as cat:
        week = visuals.week(cat, today)
    upper, lower = pick_spotlights(page, account_id, week, chosen)
    day = home_layout.Day(conn, now, zone, page.shows, rng, _spot_keys(upper, lower), week.ended)
    return page, day, (upper, lower, week)


#: What a card needs before it can show, for the admin's page (§13).
NEEDS = {
    "year": "any plays", "week": "any plays", "strips": "any plays", "cloud": "plays in the past 30 days",
    "grid": "70% of the last four weeks", "wheel": "70% of the past 365 days",
    "generation": "generations on, and plays in the current one", "weekly": "70% of 17 weeks and of this week",
    "artist_ranks": "70% of the past 30 days", "song_ranks": "70% of the past 30 days",
    "sessions": "70% of the past 30 days", "relative": "70% of this week and of the weeks before it",
    "share": "70% of this week and of the 12 before", "rising": "3 songs scoring 50+ and higher lately",
    "new": "70% of the past 30 days and an export or a year of data", "clock": "12 months of plays",
    "night": "70% of the past 30 days; 3 songs played unusually often from 12 to 5 am",
    "early": "70% of the past 30 days; 3 songs played unusually often from 5 to 9 am",
    "scatter": "70% of the past 30 days; 8 artists with 10 minutes",
    "life1": "70% of the past 30 days; 16 songs with 3 plays",
    "life2": "70% of the past 30 days; 17 songs with 3 plays",
    "life3": "70% of the past 30 days; 18 songs with 3 plays",
    "share30": "70% of the past 30 days", "newfinds": "70% of 91 days, an export or 6 months, 2 new of each",
    "oldest": "70% of the past 90 days; 3 songs known for a year with 3 recent plays",
    "slope": "70% of both 30 day windows", "cool": "70% of 13 weeks; 3 songs well down from their best week",
    "albums": "12 months of plays; 2 albums with songs left, their tracklists stored",
    "comeback": "70% of the past 30 days; 3 songs back after 180 days",
    "known": "70% of the past 30 days and two years of plays",
    "oddall": "70% of all your history; three parts of the day with two songs over the bar",
    "every": "70% of all your history; 50 songs played 10 times",
}


def draw_all(conn, account_id, keys, now=None):
    """For the admin's pages: each card with its title (or why it has none), and the style
    text their colours need."""
    page = page_for(conn, account_id, now)
    drawn, css = draw(page, keys)
    return [{"key": key, "template": template, "card": card, "needs": NEEDS.get(key, ""),
             "title": home_layout.CARDS[key].title if key in home_layout.CARDS else key.replace("_", " ")}
            for key, template, card in drawn], css


def draw_spotlights(conn, account_id, now=None):
    """For the admin's page: each spotlight with the account's data (None for one with
    none), their style text and the ridgelines."""
    page = page_for(conn, account_id, now)
    shown = [k for k in SPOTLIGHTS if page.shows(k)]
    page.load_colours()
    spots = []
    for key in SPOTLIGHTS:
        spot = None
        if key in shown:
            data = page.get(key)
            body = every_spot(data) if key == "every" else visual_spot(key, data, page.palettes, visuals.FILES[key])
            spot = dict(body, key=key, place="lower" if key == "every" else "upper", label="Spotlight", note=False,
                        keep=None, ridge=ridge_colour(key, data, page.palettes))
        spots.append((key, spot, NEEDS[key]))
    ridges = ridge_paths(page.get("weeks")["weeks"]) if page.data.lib(conn).plays else None
    return spots, colour_css((), [s for _, s, _ in spots]), ridges


def preview(conn, account_id, visual, now=None):
    """A visual's spotlight with the file's text and its card, drawn with the admin's own
    data; (spotlight or None, cards, style text, ridges)."""
    page = page_for(conn, account_id, now)
    key = visual.card
    spot = None
    if page.shows(key):
        page.load_colours()
        data = page.get(key)
        spot = dict(visual_spot(key, data, page.palettes, visual), key=key, place="upper", label="Spotlight",
                    note=False, keep="rotate", ridge=ridge_colour(key, data, page.palettes))
    cards, css = draw_all(conn, account_id, [key], now)
    ridges = ridge_paths(page.get("weeks")["weeks"]) if page.data.lib(conn).plays else None
    return spot, cards, css + colour_css((), (spot,)), ridges


def build_page(conn, account_id, now=None, rng=None):
    """The template's `home`, the head's style text, and the albums to fetch.

    Two writes, through their owners only: the day's layout (`home_layout`) and the
    curiosities shown (`curiosities`)."""
    now = datetime.now(timezone.utc).timestamp() if now is None else now
    page, day, spots = day_for(conn, account_id, now, rng)
    upper, lower, week = spots
    data, zone, today = page.data, page.data.zone, day.today
    flow, chosen = day.layout()
    segments, _ = home_layout.fill_segments(flow, chosen, page.shows, day.excluded)

    # Band 1: a card that cannot show gives its place to a curiosity (§3.1), one whatever the
    # place's height: it takes the slot's own span, so the rows stay as full as with the card.
    band, missing = [], []
    for name in ORDER:
        if name == ONCE:
            missing.append(ONCE)
        elif not page.shows(name):
            if name in BAND_ONE:
                missing.append(name)
        else:
            band.append(name)
    curio_items = [i.key for side in ("A", "B") for i in segments[side] if i.curio]
    count = min(len(missing) + len(curio_items), MOST_CURIOSITIES)
    found = curiosities.slots(conn, account_id, data.lib(conn), now, zone, count, rng) if count else []
    queue = list(found)
    # Everything on the page is built by now; its covers' colours come next.
    page.get("hero")
    page.load_colours()

    slots = []
    for name in ORDER:
        if name in band:
            template, card = page.card(name)
            slots.append({"slot": name, "kind": template, "card": card, "menu": None})
    for name in missing:
        if queue:
            slots.append({"slot": name, "kind": "_curiosity", "card": curiosity_card(queue.pop(0)), "menu": None})
    for side in ("A", "B"):
        kept = []
        for item in segments[side]:
            if not item.curio:
                template, card = page.card(item.key)
                slots.append({"slot": item.key, "kind": template, "card": card,
                              "menu": _menu(item.key, chosen), "segment": side})
                kept.append(item)
            elif queue:
                slots.append({"slot": item.key, "kind": "_curiosity", "card": curiosity_card(queue.pop(0)),
                              "menu": None, "segment": side})
                kept.append(item)
        segments[side] = kept

    lead = [home_layout.Item("wheel"), home_layout.Item(ONCE, curio=True)]
    lead = [i for i in lead if any(s["slot"] == i.key for s in slots)]
    plans = {across: home_layout.plan(segments, across, lead if across == 3 else ())
             for _, across in BREAKPOINTS}
    for across in (4, 2, 1):
        for item in lead:
            plans[across].pop(item.key, None)
    widths = {k: c.width for k, c in home_layout.CARDS.items()}

    hero = view_hero(page.get("hero"), page.stop)
    upper_ctx = spotlight_context(page, "upper", upper, week, chosen, upper_colour=True)
    lower_ctx = spotlight_context(page, "lower", lower, week, chosen)
    light = None
    built_hero = data.built.get("hero")
    if built_hero and built_hero["palette_cover"] in page.palettes:
        light = page.palettes[built_hero["palette_cover"]]["light"]
    colours = set()
    for s in slots:
        card = s["card"]
        if isinstance(card, dict):
            colours.update(card.get("colours", ()))
    css = (palette_css(light) + layout_css(plans, widths)
           + colour_css(colours, (upper_ctx, lower_ctx)))
    ridges = None
    if upper_ctx or lower_ctx:
        ridges = ridge_paths(page.get("weeks")["weeks"]) if data.lib(conn).plays else None
    menus = [s["menu"] for s in slots if s["menu"]]
    home = {"hero": hero, "slots": slots, "upper": upper_ctx, "lower": lower_ctx, "ridges": ridges,
            "kept": sum(1 for m in menus if m["kept"]), "remaining": sum(1 for m in menus if not m["kept"]),
            # Held back by gaps in the plays, not by a rule of the card's own.
            "missing": sum(1 for k in home_layout.in_rotation(chosen, day.excluded, day.ended)
                           if not home_data.has_enough(k, data.lib(conn), now)),
            "hidden": len(chosen.hidden()),
            "today": today}
    albums = data.built.get("albums")
    return home, css, (albums or {}).get("wanted", [])


def page_for(conn, account_id, now=None):
    """A `Page` for drawing single cards: the hidden ones and the admin's."""
    now = datetime.now(timezone.utc).timestamp() if now is None else now
    return Page(cached_data(conn, account_id, now, db.time_zone(conn)), conn)


def draw(page, keys):
    """[(key, template, card or None)] with their covers' colours loaded, and the style text
    those colours need."""
    for key in keys:
        page.shows(key)
    page.load_colours()
    drawn = [(key, *(page.card(key) or (None, None))) for key in keys]
    colours = set()
    for _, _, card in drawn:
        if isinstance(card, dict):
            colours.update(card.get("colours", ()))
    return drawn, colour_css(colours, ())
