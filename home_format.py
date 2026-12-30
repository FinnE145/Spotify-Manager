"""How home writes numbers, dates and names (docs/specs/home-new-look-F.md §9, the handoff's
07-data/formatting.md). Pure: imports nothing project-level, so `home_view` and
`curiosities` share it without importing each other."""

import re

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
