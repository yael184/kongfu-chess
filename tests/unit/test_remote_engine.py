"""The client's RemoteEngineProxy: it reconstructs the view interface from a wire state, asks the
server for legal moves (no client-side chess), and blocks briefly for a move ack. Fakes stand in for
the socket sender."""
from kongfuchess.client.remote_engine import RemoteEngineProxy
from kongfuchess.model.piece import Color, PieceKind, PieceState
from kongfuchess.model.position import Position
from kongfuchess.protocol.messages import JumpCommand, LegalMovesQuery, MoveAck, MoveCommand

STATE = {
    "width": 8, "height": 8, "game_over": False, "game_time_ms": 500,
    "pieces": [
        {"id": 1, "color": "white", "kind": "rook", "cell": [7, 0], "state": "idle"},
        {"id": 2, "color": "black", "kind": "knight", "cell": [0, 1], "state": "moving"},
    ],
    "motions": [{"piece_id": 2, "source": [0, 1], "destination": [2, 2], "progress": 0.5}],
    "rests": [{"cell": [7, 0], "remaining": 0.25}],
    "airborne": [[4, 4]],
}


class FakeSender:
    """Records sent messages; optionally replies to a MoveCommand with a canned ack (as the server
    would), so request_move returns without any threading."""

    def __init__(self, proxy=None, ack=None):
        self.sent = []
        self.proxy = proxy
        self.ack = ack

    def send(self, message):
        self.sent.append(message)
        if isinstance(message, MoveCommand) and self.proxy is not None and self.ack is not None:
            self.proxy.on_ack(self.ack)


def _proxy(timeout_ms=2000):
    return RemoteEngineProxy(timeout_ms)


# --- reads reconstructed from a state frame ----------------------------------------------------
def test_snapshot_rebuilds_pieces_from_the_wire():
    proxy = _proxy()
    proxy.apply_state(STATE)
    snap = proxy.snapshot()
    assert (snap.width, snap.height, snap.game_over) == (8, 8, False)
    piece = snap.piece_at(Position(7, 0))
    assert piece.kind == PieceKind.ROOK and piece.color == Color.WHITE
    assert snap.piece_at(Position(0, 1)).state == PieceState.MOVING


def test_active_motions_and_rests_and_clock_come_from_the_state():
    proxy = _proxy()
    proxy.apply_state(STATE)
    motion = proxy.active_motions()[0]
    assert motion.piece.kind == PieceKind.KNIGHT
    assert motion.source == Position(0, 1) and motion.destination == Position(2, 2)
    assert motion.progress == 0.5
    assert proxy.rest_windows()[0].cell == Position(7, 0)
    assert proxy.airborne_cells() == frozenset({Position(4, 4)})
    assert proxy.game_time_ms() == 500


def test_reads_are_safe_before_any_state_arrives():
    proxy = _proxy()
    assert proxy.snapshot().width == 0
    assert proxy.active_motions() == () and proxy.rest_windows() == ()
    assert proxy.game_time_ms() == 0


# --- legal moves: asked of the server, cached, never computed locally ---------------------------
def test_legal_destinations_of_none_is_empty_and_sends_nothing():
    proxy = _proxy()
    sender = FakeSender()
    proxy.bind_sender(sender)
    assert proxy.legal_destinations(None) == ()
    assert sender.sent == []


def test_a_selection_asks_the_server_once_then_serves_the_cached_reply():
    proxy = _proxy()
    sender = FakeSender()
    proxy.bind_sender(sender)

    assert proxy.legal_destinations(Position(7, 0)) == ()          # miss: query the server
    assert proxy.legal_destinations(Position(7, 0)) == ()          # still pending: no second query
    assert sender.sent == [LegalMovesQuery([7, 0])]

    proxy.on_legal_reply([7, 0], [[7, 1], [7, 2]])                 # the server answers
    assert proxy.legal_destinations(Position(7, 0)) == (Position(7, 1), Position(7, 2))
    assert sender.sent == [LegalMovesQuery([7, 0])]                # still just the one query


# --- commands ----------------------------------------------------------------------------------
def test_request_move_sends_the_command_and_returns_the_servers_ack():
    proxy = _proxy()
    sender = FakeSender(proxy=proxy, ack=MoveAck(False, "illegal_piece_move"))
    proxy.bind_sender(sender)

    result = proxy.request_move(Position(6, 4), Position(5, 4))
    assert sender.sent == [MoveCommand([6, 4], [5, 4])]
    assert result.is_accepted is False and result.reason == "illegal_piece_move"


def test_request_move_falls_back_to_optimistic_when_no_ack_arrives():
    proxy = _proxy(timeout_ms=20)          # a fake sender that never acks -> brief wait, then accept
    proxy.bind_sender(FakeSender())
    result = proxy.request_move(Position(6, 4), Position(5, 4))
    assert result.is_accepted is True      # don't flash a refusal on a slow link


def test_request_jump_sends_a_jump_command():
    proxy = _proxy()
    sender = FakeSender()
    proxy.bind_sender(sender)
    proxy.request_jump(Position(4, 4))
    assert sender.sent == [JumpCommand([4, 4])]
