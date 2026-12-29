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

import math
import re
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import cover_colours
import covers
import db
import home_data
import listening
import scoring

MINUS = "−"
TIMES = "×"
ELLIPSIS = "…"
MIDDOT = " · "

# -- formatting (handoff 07-data/formatting.md) -----------------------------------


def fmt_int(n):
    return f"{int(round(n)):,}"


def fmt_signed(n):
    n = int(round(n))
    if n > 0:
        return f"+{n:,}"
    return f"{MINUS}{-n:,}" if n < 0 else "0"


def fmt_pct(x, signed=False):
    p = round(100 * x)
    if not signed:
        return f"{p:,}%"
    if p > 0:
        return f"+{p:,}%"
    return f"{MINUS}{-p:,}%" if p < 0 else "0%"


def fmt_duration(minutes):
    h, m = divmod(int(round(minutes)), 60)
    if not h:
        return f"{m}min"
    return f"{h:,}hr {m}min" if m else f"{h:,}hr"


def fmt_duration_short(minutes):
    h, m = divmod(int(round(minutes)), 60)
    if not h:
        return f"{m}m"
    return f"{h:,}h {m}m" if m else f"{h:,}h"


def ordinal(n):
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def date_short(d):
    return f"{d:%b} {d.day}"


def date_long(d):
    return f"{d:%b} {d.day}, {d.year}"


def month_year(d):
    return f"{d:%b} {d.year}"


def date_range(a, b, years=False):
    """`years` adds the year when both dates share one; a range across two always has it."""
    if years and a.year == b.year:
        return f"{date_range(a, b)}, {b.year}"
    if a == b:
        return date_short(a)
    if (a.year, a.month) == (b.year, b.month):
        return f"{date_short(a)} to {b.day}"
    if a.year == b.year:
        return f"{date_short(a)} to {date_short(b)}"
    return f"{date_long(a)} to {date_long(b)}"


def clock_time(d):
    return f"{d.hour % 12 or 12}:{d.minute:02d} {'am' if d.hour < 12 else 'pm'}"


def hour_label(h):
    return f"{h % 12 or 12} {'am' if h < 12 else 'pm'}"


def cut(s, n):
    return s if len(s) <= n else s[:n - 1].rstrip() + ELLIPSIS


def clean(s):
    return re.split(r" - | \(| \| | \[", s)[0]


def plural(n, word, many=None):
    return f"{fmt_int(n)} {word if n == 1 else many or word + 's'}"


def letter(name):
    return next((c for c in name if c.isalnum()), "?").upper()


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


# -- 10, 17, 22: the curiosities ------------------------------------------------------------


def view_once(data):
    return data and {"top": "You've played", "big": fmt_int(data["songs"]),
                     "unit": "song" if data["songs"] == 1 else "songs", "below": "exactly once"}


def view_top_song(data):
    return data and {"top": f"{cut(clean(data['name']), 40)} has", "big": fmt_int(data["plays"]),
                     "unit": "plays", "below": "making it your #1 song"}


def view_biggest_day(data):
    return data and {"top": "Your biggest day ever", "big": fmt_int(data["minutes"]), "unit": "minutes",
                     "below": f"on {date_long(data['day'])}, over {int(data['minutes'] // 60)} hours"}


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
                        ("Average", f"{minutes:.1f} min a day")))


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
            "--home-six": cover_colours.sixth_colour(colours, card, light=mode == "light")[0],
            **{f"--home-p{i + 1}": c for i, c in enumerate(colours)},
        }
        body = "".join(f"{k}:{v};" for k, v in values.items() if _HEX.fullmatch(v))
        blocks.append(f"{selector}{{{body}}}")
    return "".join(blocks)


# -- assembly and the cache (§9.3) ---------------------------------------------------------------------

_cache_lock = threading.Lock()
_cache = {}


def reset_cache():
    with _cache_lock:
        _cache.clear()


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


def build_data(conn, now, zone):
    lib = listening.Library(conn, zone)
    return {
        "today": lib.clock.day(now),
        "hero": home_data.build_hero(lib, conn, now),
        "year": home_data.build_minutes_year(lib, now),
        "week": home_data.build_minutes_week(lib, now),
        "strips": home_data.build_strips(lib, now),
        "cloud": home_data.build_cloud(lib, now),
        "grid": home_data.build_album_grid(lib, now),
        "wheel": home_data.build_year_wheel(lib, now),
        "generation": home_data.build_generation(lib, conn, now),
        "weekly": home_data.build_weekly(lib, now),
        "once": home_data.build_once(lib),
        "artist_ranks": home_data.build_ranks(lib, now, "artist"),
        "song_ranks": home_data.build_ranks(lib, now, "song"),
        "sessions": home_data.build_sessions(lib, now),
        "relative": home_data.build_relative(lib, now),
        "share": home_data.build_share(lib, now),
        "rising": home_data.build_rising(lib, conn, now),
        "new": home_data.build_new_familiar(lib, conn, now),
        "clock": home_data.build_clock(lib, now),
        "top_song": home_data.build_top_song(lib),
        "biggest": home_data.build_biggest_day(lib),
    }


def cached_data(conn, account_id, now, zone):
    key = _cache_key(conn, now, zone)
    with _cache_lock:
        held = _cache.get(account_id)
    if held and held[0] == key:
        return held[1]
    data = build_data(conn, now, zone)
    with _cache_lock:
        _cache[account_id] = (key, data)
    return data


def _pictures(value, out):
    """Every cover url anywhere in the built data."""
    if isinstance(value, dict):
        for k, v in value.items():
            if k in ("picture", "image", "album_cover", "palette_cover") and isinstance(v, str):
                out.add(v)
            else:
                _pictures(v, out)
    elif isinstance(value, list):
        for v in value:
            _pictures(v, out)


#: The page's order (§10): the slot a missing card leaves is the third curiosity's.
ORDER = ("year", "week", "strips", "cloud", "grid", "wheel", "generation", "weekly", "once",
         "artist_ranks", "song_ranks", "sessions", "relative", "share", "rising", "new", "clock",
         "top_song")


def build_page(conn, account_id, now=None):
    """The template's `home` variable and the head's colour block."""
    now = datetime.now(timezone.utc).timestamp() if now is None else now
    zone = db.time_zone(conn)
    data = cached_data(conn, account_id, now, zone)
    # Read on every load: a palette that lands shows on the next one, and a stop or a
    # recovery needs no new play.
    urls = set()
    _pictures(data, urls)
    palettes = covers.palettes(conn, urls)
    hero_cover = data["hero"]["palette_cover"] if data["hero"] else None
    covers.request(sorted(urls, key=lambda u: u != hero_cover))
    _, good = listening.poller_stop(conn)
    stop = listening.Clock(zone).day(listening.parse(good["started_at"])) if good else None

    cards = {
        "year": view_minutes_year(data["year"]),
        "week": view_minutes_week(data["week"], stop),
        "strips": {"wide": view_strips(data["strips"], 828), "narrow": view_strips(data["strips"], 388),
                   "gap": None},
        "cloud": data["cloud"] and view_cloud(data["cloud"]),
        "grid": data["grid"] and view_album_grid(data["grid"], palettes),
        "wheel": data["wheel"] and view_year_wheel(data["wheel"]),
        "generation": view_generation(data["generation"]),
        "weekly": data["weekly"] and view_weekly(data["weekly"]),
        "once": view_once(data["once"]),
        "artist_ranks": data["artist_ranks"] and {
            "wide": view_ranks(data["artist_ranks"], "artist", 828),
            "narrow": view_ranks(data["artist_ranks"], "artist", 388)},
        "song_ranks": data["song_ranks"] and {
            "wide": view_ranks(data["song_ranks"], "song", 828),
            "narrow": view_ranks(data["song_ranks"], "song", 388)},
        "sessions": data["sessions"] and view_sessions(data["sessions"]),
        "relative": data["relative"] and view_relative(data["relative"]),
        "share": data["share"] and view_share(data["share"]),
        "rising": data["rising"] and view_rising(data["rising"], palettes),
        "new": data["new"] and view_new_familiar(data["new"]),
        "clock": data["clock"] and {"wide": view_clock(data["clock"], False),
                                    "narrow": view_clock(data["clock"], True)},
        "top_song": view_top_song(data["top_song"]),
    }
    # A card that cannot show gives its place to the third curiosity (§10).
    slots, spare = [], view_biggest_day(data["biggest"])
    for name in ORDER:
        if cards[name]:
            slots.append({"slot": name, "kind": name, "card": cards[name]})
        elif spare:
            slots.append({"slot": name, "kind": "biggest", "card": spare})
            spare = None
    hero = view_hero(data["hero"], stop)
    light = None
    if hero_cover and hero_cover in palettes:
        light = palettes[hero_cover]["light"]
    return {"hero": hero, "slots": slots}, palette_css(light)
