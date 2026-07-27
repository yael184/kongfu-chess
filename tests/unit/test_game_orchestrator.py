"""The server's per-room orchestrator, driven by fake connections (no real sockets). Covers the
Phase-2 demo contract: first joiner is White, second Black, the rest spectate; a seated player may
only move their own color; state is broadcast to everyone; and bus events are forwarded to the room.

Async methods are exercised with asyncio.run inside plain tests, matching the repo's fake-based style
without a pytest-asyncio dependency."""
import asyncio

import kongfuchess.config as config
from kongfuchess.bus.event_bus import EventBus
from kongfuchess.bus.events import GameStarted
from kongfuchess.composition import app_factory
from kongfuchess.protocol import codec
from kongfuchess.protocol.errors import NOT_YOUR_PIECE, SPECTATOR
from kongfuchess.protocol.messages import (ErrorFrame, EventFrame, LoginReply, MoveAck, MoveCommand,
                                           StateFrame)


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
    return GameOrchestrator(engine, bus)


def _types(conn):
    return [type(m) for m in conn.sent]


def test_players_are_seated_white_then_black_then_spectator():
    orch = _orchestrator()

    async def scenario():
        white = await orch.register(FakeConn(), "alice")
        black = await orch.register(FakeConn(), "bob")
        viewer = await orch.register(FakeConn(), "carol")
        return white, black, viewer

    white, black, viewer = asyncio.run(scenario())
    assert (white.color, black.color, viewer.color) == ("white", "black", None)


def test_a_new_player_gets_a_login_reply_then_the_current_state():
    orch = _orchestrator()
    conn = FakeConn()
    asyncio.run(orch.register(conn, "alice"))
    assert _types(conn) == [LoginReply, StateFrame]
    assert conn.sent[0].color == "white"


def test_a_seated_player_may_move_their_own_colour_and_gets_an_ack():
    orch = _orchestrator()
    conn = FakeConn()

    async def scenario():
        white = await orch.register(conn, "alice")
        await orch.handle(white, MoveCommand([6, 4], [5, 4]))   # a white pawn steps forward

    asyncio.run(scenario())
    ack = conn.sent[-1]
    assert isinstance(ack, MoveAck) and ack.is_accepted and ack.reason == "ok"


def test_moving_an_opponents_piece_is_refused_as_not_your_piece():
    orch = _orchestrator()
    conn = FakeConn()

    async def scenario():
        white = await orch.register(conn, "alice")
        await orch.handle(white, MoveCommand([1, 4], [2, 4]))   # a BLACK pawn — not white's to move

    asyncio.run(scenario())
    assert conn.sent[-1] == ErrorFrame(NOT_YOUR_PIECE)


def test_a_spectator_command_is_refused():
    orch = _orchestrator()
    spectator_conn = FakeConn()

    async def scenario():
        await orch.register(FakeConn(), "alice")               # white
        await orch.register(FakeConn(), "bob")                 # black
        viewer = await orch.register(spectator_conn, "carol")  # spectator
        await orch.handle(viewer, MoveCommand([6, 4], [5, 4]))

    asyncio.run(scenario())
    assert spectator_conn.sent[-1] == ErrorFrame(SPECTATOR)


def test_broadcast_state_reaches_every_session():
    orch = _orchestrator()
    a, b = FakeConn(), FakeConn()

    async def scenario():
        await orch.register(a, "alice")
        await orch.register(b, "bob")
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
        await orch.register(conn, "alice")
        orch.tick(1)              # the engine publishes GameStarted on its first advance
        await orch.flush_events()

    asyncio.run(scenario())
    events = [m for m in conn.sent if isinstance(m, EventFrame)]
    assert any(e.kind == GameStarted.__name__ for e in events)
