"""The server's per-room orchestrator, driven by fake connections (no real sockets). Covers the
Phase-2 demo contract: first joiner is White, second Black, the rest spectate; a seated player may
only move their own color; state is broadcast to everyone; and bus events are forwarded to the room.

Authentication moved to the Lobby (see test_lobby.py) — the orchestrator only ever seats an
already-identified player, so these tests call `join` directly with no password.

Async methods are exercised with asyncio.run inside plain tests, matching the repo's fake-based style
without a pytest-asyncio dependency."""
import asyncio

import kongfuchess.config as config
from kongfuchess.bus.event_bus import EventBus
from kongfuchess.bus.events import GameStarted
from kongfuchess.composition import app_factory
from kongfuchess.protocol import codec
from kongfuchess.protocol.errors import NOT_YOUR_PIECE, SPECTATOR
from kongfuchess.protocol.messages import (ErrorFrame, EventFrame, MoveAck, MoveCommand, RoomAssigned,
                                           RoomRoster, StateFrame)


class FakeConn:
    """Captures every frame the server sends it (as decoded messages)."""

    def __init__(self):
        self.sent = []

    async def send(self, text):
        self.sent.append(codec.decode(text))


def _orchestrator():
    cfg = config.load()
    board = app_factory.build_board_parser(cfg).parse(
        cfg.assets.default_board.read_text(encoding="utf-8"))
    bus = EventBus()
    engine = app_factory.build_engine(board, cfg, bus=bus)
    from kongfuchess.server.game_orchestrator import GameOrchestrator
    return GameOrchestrator("R1", engine, bus)


def _types(conn):
    return [type(m) for m in conn.sent]


def test_players_are_seated_white_then_black_then_spectator():
    orch = _orchestrator()

    async def scenario():
        white = await orch.join(FakeConn(), "alice")
        black = await orch.join(FakeConn(), "bob")
        viewer = await orch.join(FakeConn(), "carol")
        return white, black, viewer

    white, black, viewer = asyncio.run(scenario())
    assert (white.color, black.color, viewer.color) == ("white", "black", None)


def test_a_new_player_gets_a_room_assignment_then_the_current_state():
    orch = _orchestrator()
    conn = FakeConn()
    asyncio.run(orch.join(conn, "alice"))
    assert _types(conn) == [RoomAssigned, StateFrame, RoomRoster]
    assert conn.sent[0].room_id == "R1"
    assert conn.sent[0].color == "white"


def test_a_seated_player_may_move_their_own_colour_and_gets_an_ack():
    orch = _orchestrator()
    conn = FakeConn()

    async def scenario():
        white = await orch.join(conn, "alice")
        await orch.handle(white, MoveCommand([6, 4], [5, 4]))   # a white pawn steps forward

    asyncio.run(scenario())
    ack = conn.sent[-1]
    assert isinstance(ack, MoveAck) and ack.is_accepted and ack.reason == "ok"


def test_moving_an_opponents_piece_is_refused_as_not_your_piece():
    orch = _orchestrator()
    conn = FakeConn()

    async def scenario():
        white = await orch.join(conn, "alice")
        await orch.handle(white, MoveCommand([1, 4], [2, 4]))   # a BLACK pawn — not white's to move

    asyncio.run(scenario())
    assert conn.sent[-1] == ErrorFrame(NOT_YOUR_PIECE)


def test_a_spectator_command_is_refused():
    orch = _orchestrator()
    spectator_conn = FakeConn()

    async def scenario():
        await orch.join(FakeConn(), "alice")               # white
        await orch.join(FakeConn(), "bob")                 # black
        viewer = await orch.join(spectator_conn, "carol")  # spectator
        await orch.handle(viewer, MoveCommand([6, 4], [5, 4]))

    asyncio.run(scenario())
    assert spectator_conn.sent[-1] == ErrorFrame(SPECTATOR)


def test_broadcast_state_reaches_every_session():
    orch = _orchestrator()
    a, b = FakeConn(), FakeConn()

    async def scenario():
        await orch.join(a, "alice")
        await orch.join(b, "bob")
        before_a, before_b = len(a.sent), len(b.sent)
        await orch.broadcast_state()
        return before_a, before_b

    before_a, before_b = asyncio.run(scenario())
    assert isinstance(a.sent[-1], StateFrame) and isinstance(b.sent[-1], StateFrame)
    assert len(a.sent) == before_a + 1 and len(b.sent) == before_b + 1


def test_bus_events_published_during_a_tick_are_forwarded_to_the_room():
    orch = _orchestrator()
    conn = FakeConn()

    async def scenario():
        await orch.join(conn, "alice")
        orch.tick(1)              # the engine publishes GameStarted on its first advance
        await orch.flush_events()

    asyncio.run(scenario())
    events = [m for m in conn.sent if isinstance(m, EventFrame)]
    assert any(e.kind == GameStarted.__name__ for e in events)


# --- roster (Branches: feat/panel-shows-identity, feat/room-list) -------------------------------
def test_roster_of_a_fresh_room_has_empty_seats():
    orch = _orchestrator()
    assert orch.roster() == {"white": None, "black": None, "spectators": 0}


def test_roster_reports_seat_usernames_and_spectator_count():
    orch = _orchestrator()

    async def scenario():
        await orch.join(FakeConn(), "alice")
        await orch.join(FakeConn(), "bob")
        await orch.join(FakeConn(), "carol")   # spectator

    asyncio.run(scenario())
    assert orch.roster() == {"white": "alice", "black": "bob", "spectators": 1}


def test_a_second_join_broadcasts_the_updated_roster_to_the_first_player():
    orch = _orchestrator()
    alice_conn = FakeConn()

    async def scenario():
        await orch.join(alice_conn, "alice")
        await orch.join(FakeConn(), "bob")

    asyncio.run(scenario())
    rosters = [m for m in alice_conn.sent if isinstance(m, RoomRoster)]
    assert rosters[-1] == RoomRoster("alice", "bob")


def test_a_leave_broadcasts_the_updated_roster_to_the_remaining_player():
    orch = _orchestrator()
    alice_conn = FakeConn()

    async def scenario():
        await orch.join(alice_conn, "alice")
        black_session = await orch.join(FakeConn(), "bob")
        await orch.leave(black_session)

    asyncio.run(scenario())
    rosters = [m for m in alice_conn.sent if isinstance(m, RoomRoster)]
    assert rosters[-1] == RoomRoster("alice", None)


def test_leave_removes_the_session_from_future_broadcasts():
    orch = _orchestrator()
    conn = FakeConn()

    async def scenario():
        session = await orch.join(conn, "alice")
        await orch.leave(session)
        before = len(conn.sent)
        await orch.broadcast_state()
        return before

    before = asyncio.run(scenario())
    assert len(conn.sent) == before   # nothing new arrived — the session is gone
