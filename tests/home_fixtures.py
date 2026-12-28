"""Fixtures for the home page's tests (docs/specs/home-new-look-F.md §15): a plain module,
not a conftest. The clock is conftest's: Monday 2026-06-15 12:00 UTC."""

import conftest
import listening
from builders import make_play, make_track

NOW = conftest.FROZEN_NOW.timestamp()


def at(month, day, hour=0, minute=0, second=0, year=2026):
    return f"{year}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}Z"


def cover(conn, start, end):
    """A successful import whose range is [start, end]: that stretch counts as covered."""
    conn.execute(
        "INSERT INTO play_import (kind, folder, range_start, range_end) VALUES ('upload', 'f', ?, ?)",
        (start, end))
    conn.commit()


def cover_all(conn):
    cover(conn, at(1, 1, year=2024), at(6, 15, 12))


def track(conn, ident, artists=None, album=None, name=None):
    make_track(conn, ident, name=name or ident.upper(), album_id=album or f"al-{ident}",
               artists=artists or [f"ar-{ident}"])
    return ident


def play(conn, track_id, stop, minutes=3, **more):
    """A play that stopped at `stop` and ran `minutes`."""
    return make_play(conn, track_id, ts=stop, ms_played=int(round(minutes * 60000)), **more)


def library(conn, zone="UTC"):
    return listening.Library(conn, zone)
