"""The engine as the single publish point: with a bus and a settlement detector injected, each
advance turns the new snapshot into events, bracketed by one GameStarted and one GameEnded.

Driven with a real Board + real SettlementDetector and a scripted arbiter that mutates the board on
cue, so the whole publish path is exercised without the real time model. A recording bus captures
exactly what was published, in order."""
import types

from kongfuchess.bus.events import CaptureResolved, GameEnded, GameStarted, MoveResolved
from kongfuchess.engine.game_engine import GameEngine
from kongfuchess.engine.settlement_detector import SettlementDetector
from kongfuchess.model.board import Board
from kongfuchess.model.game_state import GameState
from kongfuchess.model.piece import Color, Piece, PieceKind
from kongfuchess.model.position import Position

SYMBOLS = {"knight": "N", "rook": "R", "pawn": "P", "queen": "Q", "bishop": "B", "king": "K"}


class RecordingBus:
    """Captures every published event; subscribe is a no-op (the engine only publishes)."""

    def __init__(self):
        self.events = []

    def subscribe(self, event_type, handler):
        pass

    def publish(self, event):
        self.events.append(event)


class ScriptedArbiter:
    """Advances a server clock and runs one scripted board mutation per advance.

    `script` is a list of (mutate_or_None, game_over) applied in order — mutate(board) simulates what
    the real arbiter would settle on that tick (a move, a capture)."""

    def __init__(self, board, script):
        self._board = board
        self._script = list(script)
        self.now_ms = 0

    def advance_time(self, ms):
        self.now_ms += ms
        mutate, game_over = self._script.pop(0)
        if mutate is not None:
            mutate(self._board)
        return types.SimpleNamespace(game_over=game_over)


def _engine(board, script):
    bus = RecordingBus()
    detector = SettlementDetector(bus, SYMBOLS)
    engine = GameEngine(GameState(board=board), ScriptedArbiter(board, script), rules=None,
                        bus=bus, settlement_detector=detector)
    return engine, bus


def test_first_advance_publishes_game_started_stamped_at_the_opening():
    board = Board(8, 8)
    engine, bus = _engine(board, [(None, False)])
    engine.wait(1000)
    assert bus.events == [GameStarted(0)]     # stamped before the clock advanced; no moves yet


def test_a_settled_move_is_published_with_its_server_time():
    board = Board(8, 8)
    knight = Piece(id="n", color=Color.WHITE, kind=PieceKind.KNIGHT, cell=Position(7, 1))  # b1
    board.add_piece(knight)
    engine, bus = _engine(board, [
        (None, False),                                             # baseline tick
        (lambda b: b.move_piece(Position(7, 1), Position(5, 2)), False),  # b1 -> c3
    ])
    engine.wait(1000)
    engine.wait(1000)
    assert MoveResolved("white", "N b1-c3", 2000) in bus.events
    assert bus.events[0] == GameStarted(0)


def test_a_capture_and_the_end_are_published_once_each():
    board = Board(8, 8)
    rook = Piece(id="r", color=Color.WHITE, kind=PieceKind.ROOK, cell=Position(7, 0))   # a1
    pawn = Piece(id="p", color=Color.BLACK, kind=PieceKind.PAWN, cell=Position(4, 0))   # a4
    board.add_piece(rook)
    board.add_piece(pawn)

    def rook_takes_pawn(b):
        b.remove_piece(pawn)                       # victim off first, then the mover lands
        b.move_piece(Position(7, 0), Position(4, 0))

    engine, bus = _engine(board, [
        (None, False),
        (rook_takes_pawn, True),                   # the capture that ends the game
    ])
    engine.wait(1000)
    engine.wait(1000)

    assert CaptureResolved("black", "pawn") in bus.events
    assert MoveResolved("white", "R a1xa4", 2000) in bus.events
    assert bus.events.count(GameStarted(0)) == 1
    assert bus.events.count(GameEnded(2000)) == 1
    assert bus.events[-1] == GameEnded(2000)       # the end is published last


def test_nothing_is_published_when_no_bus_is_injected():
    board = Board(8, 8)
    engine = GameEngine(GameState(board=board), ScriptedArbiter(board, [(None, True)]), rules=None)
    engine.wait(1000)                              # must not raise despite no bus/detector
    assert engine.snapshot().game_over is True
