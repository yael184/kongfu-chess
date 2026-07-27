# bus/events.py
"""The domain events consumers react to (final_plan §7.6). Plain data — a color as its string value,
a captured piece's kind name, a ready-to-print move text, a server timestamp — so a consumer never
touches the model. They live in the neutral bus/ layer because the engine publishes them and several
surfaces (the side panel, a sound player, start/end animations, and — over a wire — the server)
consume them; keeping them primitive-only lets the same DTOs double as a serializable payload.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class MoveResolved:
    """A piece finished travelling to a new cell.

    `at_ms` is the server clock when the move settled — the same time base collisions are ordered by
    (the spec's server-time), so the panel can stamp each move with when it happened.
    """
    color: str          # "white" / "black"
    text: str           # display string, e.g. "N b1-c3" (or "N b1xc3" for a capture)
    at_ms: int = 0      # server-time of the settlement, in ms


@dataclass(frozen=True)
class CaptureResolved:
    """A piece was taken off the board (a capture or a dodge)."""
    victim_color: str
    victim_kind: str    # kind name, e.g. "rook"


@dataclass(frozen=True)
class PromotionResolved:
    """A piece changed kind on arrival (a pawn reaching the far rank becomes a queen). This scores on
    its own — the spec credits a promotion even when it captures nothing — so it is a distinct event
    from a capture, published whenever a piece's kind changes between two snapshots."""
    color: str          # the promoting side, "white" / "black"
    new_kind: str       # what it became, e.g. "queen"


@dataclass(frozen=True)
class GameStarted:
    """The game began — the engine's first advance. A start-animation/sound consumer reacts to it.

    `at_ms` is the server clock at the start (0 at the opening), for symmetry with the other events.
    """
    at_ms: int = 0


@dataclass(frozen=True)
class GameEnded:
    """The game ended (the arbiter reported the victory condition). An end-animation/sound consumer
    reacts to it. `at_ms` is the server clock when it ended. Which event ended the game is a rules
    decision the engine never sees, so this carries no winner — only that it is over."""
    at_ms: int = 0
