# server/matchmaking/matchmaker.py
"""The "Play" queue: pure logic, no sockets, no clock of its own — every method takes `now_ms` so it
is deterministically testable and the caller (the lobby) decides what a match or a timeout does.

A ticket is identified by an opaque `ticket_id` (the lobby uses the session id) and carries only a
rating and when it queued. `enqueue` matches immediately against any waiting ticket within the
rating window (first fit — good enough for a two/few-player demo; a priority queue by wait time would
be the scale-up path); otherwise the ticket waits. `expire` sweeps out tickets that have waited past
the timeout, so the lobby can tell those players no opponent was found.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Match:
    """Two tickets paired up."""
    ticket_id: str
    opponent_ticket_id: str


@dataclass
class _Ticket:
    ticket_id: str
    rating: int
    queued_at_ms: int


class Matchmaker:
    def __init__(self, rating_window, timeout_ms):
        self._window = rating_window
        self._timeout = timeout_ms
        self._waiting = []

    def enqueue(self, ticket_id, rating, now_ms):
        """Add a ticket to the queue. Returns a Match if it immediately pairs with a waiting ticket
        within the rating window, else None (the ticket is now waiting)."""
        for i, other in enumerate(self._waiting):
            if abs(other.rating - rating) <= self._window:
                del self._waiting[i]
                return Match(ticket_id, other.ticket_id)
        self._waiting.append(_Ticket(ticket_id, rating, now_ms))
        return None

    def cancel(self, ticket_id) -> bool:
        """Remove a waiting ticket (the player gave up). Returns whether one was found."""
        for i, ticket in enumerate(self._waiting):
            if ticket.ticket_id == ticket_id:
                del self._waiting[i]
                return True
        return False

    def expire(self, now_ms):
        """Remove and return the ticket_ids that have waited longer than the configured timeout."""
        expired = [t.ticket_id for t in self._waiting
                  if now_ms - t.queued_at_ms >= self._timeout]
        self._waiting = [t for t in self._waiting if t.ticket_id not in expired]
        return expired
