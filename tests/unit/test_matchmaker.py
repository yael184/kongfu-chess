"""The "Play" queue: pure logic over an injected now_ms, no sockets, no real clock — see
server/matchmaking/matchmaker.py."""
from kongfuchess.server.matchmaking.matchmaker import Match, Matchmaker


def test_a_lone_ticket_waits_and_returns_no_match():
    mm = Matchmaker(rating_window=100, timeout_ms=60000)
    assert mm.enqueue("a", 1200, now_ms=0) is None


def test_two_tickets_within_the_window_match_immediately():
    mm = Matchmaker(rating_window=100, timeout_ms=60000)
    mm.enqueue("a", 1200, now_ms=0)
    assert mm.enqueue("b", 1250, now_ms=10) == Match("b", "a")


def test_a_ticket_outside_the_window_keeps_both_waiting_until_a_closer_one_arrives():
    mm = Matchmaker(rating_window=100, timeout_ms=60000)
    mm.enqueue("a", 1200, now_ms=0)
    assert mm.enqueue("b", 1400, now_ms=10) is None   # 200 apart — outside the window
    assert mm.enqueue("c", 1210, now_ms=20) == Match("c", "a")   # first fit, still just "a"


def test_cancel_removes_a_waiting_ticket():
    mm = Matchmaker(rating_window=100, timeout_ms=60000)
    mm.enqueue("a", 1200, now_ms=0)
    assert mm.cancel("a") is True
    assert mm.cancel("a") is False   # already gone


def test_expire_sweeps_out_only_the_tickets_past_the_timeout():
    mm = Matchmaker(rating_window=100, timeout_ms=1000)
    mm.enqueue("a", 1200, now_ms=0)
    mm.enqueue("b", 1500, now_ms=500)   # far enough from "a" that they never match
    assert mm.expire(now_ms=1000) == ["a"]
    assert mm.expire(now_ms=1000) == []       # "a" is already gone
    assert mm.expire(now_ms=1500) == ["b"]
