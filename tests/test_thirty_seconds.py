"""A play counts from 30 seconds (docs/specs/home-new-look-F.md §8, §15)."""

import pytest

import db
import entities
import play_context
import scoring
from builders import days_ago, make_membership, make_play, make_playlist, make_track

CONTEXT = "spotify:playlist:pl-x"


@pytest.fixture
def two_plays(conn):
    """One song, played for 29,999 ms and for 30,000 ms from one playlist."""
    make_playlist(conn, "pl-x", name="X")
    make_membership(conn, "pl-x", "t1")
    make_play(conn, "t1", ts=days_ago(1), ms_played=29_999, context_uri=CONTEXT)
    make_play(conn, "t1", ts=days_ago(2), ms_played=30_000, context_uri=CONTEXT)
    conn.execute("INSERT INTO play_context (uri, first_seen_at) VALUES (?, ?)", (CONTEXT, days_ago(2)))
    conn.commit()


def test_the_entity_counts_start_at_thirty_seconds(conn, two_plays):
    # source: home-new-look-F.md §15 -- "A 29,999 ms play and a 30,000 ms one on the same song: every
    # one of those counts one"
    assert entities.play_stats(conn, ["t1"])["total"] == 1
    assert entities.context_stats(conn, "playlist", "pl-x")["total"] == 1
    assert [r["plays"] for r in entities.track_contexts(conn, "t1")] == [1]


def test_v1_counts_start_at_thirty_seconds_and_the_log_and_timeline_count_every_row(client, two_plays):
    # source: home-new-look-F.md §15 -- "the log lists two, the timeline counts two, and
    # min_played_ms=0 counts two. An entity page and its v1 detail agree."
    def get(path):
        response = client.get("/api/v1" + path)
        assert response.status_code == 200, response.get_json()
        return response.get_json()

    detail = get("/tracks/t1")
    assert detail["plays"]["total"] == 1
    assert get("/tracks?min_plays=2")["items"] == []
    assert get("/tracks?min_plays=2&min_played_ms=0")["items"][0]["metrics"]["plays"]["total"] == 2
    assert get("/tracks/t1?min_played_ms=0")["plays"]["total"] == 2
    assert get("/contexts")["items"][0]["plays"]["total"] == 1
    assert len(get("/plays")["items"]) == 2
    assert sum(b["plays"] for b in get("/plays/timeline?bucket=day")["buckets"]) == 2
    page = client.get("/track/t1").get_data(as_text=True)
    assert " 1 play\n" in page and "2 plays" not in page


def test_a_score_does_not_use_the_thirty_second_rule(conn, two_plays, monkeypatch):
    # source: home-new-look-F.md §15 -- "A score is the same with and without the short play's
    # threshold."
    def scores():
        scoring.recompute(conn)
        return [tuple(r) for r in conn.execute("SELECT * FROM score ORDER BY tier, group_id")]

    with_rule = scores()
    monkeypatch.setattr(play_context, "MIN_COUNTED_MS", 0)
    assert with_rule and scores() == with_rule
