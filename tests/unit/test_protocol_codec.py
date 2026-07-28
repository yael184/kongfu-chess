"""The wire protocol: messages and game state survive an encode/decode round trip, and the codec
rejects a bad version, an oversize frame, malformed JSON and an unknown type. No sockets here — just
the pure (de)serialization that both ends share."""
import json

import pytest

from kongfuchess.bus.events import CaptureResolved, GameEnded, MoveResolved
from kongfuchess.model.piece import Color, Piece, PieceKind, PieceState
from kongfuchess.model.position import Position
from kongfuchess.protocol import codec
from kongfuchess.protocol.errors import (BAD_VERSION, MALFORMED, MESSAGE_TOO_LARGE, ProtocolError,
                                         UNKNOWN_TYPE)
from kongfuchess.protocol.messages import (ErrorFrame, JumpCommand, LegalMovesQuery, LegalMovesReply,
                                           ListRoomsRequest, LoginReply, LoginRequest, MoveAck,
                                           MoveCommand, RoomRoster, RoomsList)
from kongfuchess.protocol.version import PROTOCOL_VERSION


# --- message round trips -----------------------------------------------------------------------
@pytest.mark.parametrize("message", [
    LoginRequest("alice"),
    MoveCommand([7, 1], [5, 2]),
    JumpCommand([4, 4]),
    LegalMovesQuery([0, 0]),
    LoginReply("white", "seated as white"),
    LoginReply(None, "seated as spectator"),
    MoveAck(True, "ok"),
    MoveAck(False, "piece_busy"),
    LegalMovesReply([0, 0], [[0, 1], [0, 2]]),
    RoomRoster("alice", None),
    RoomRoster("alice", "bob"),
    ListRoomsRequest(),
    RoomsList([{"room_id": "ABC123", "white": "alice", "black": None, "spectators": 0}]),
    RoomsList([]),
    ErrorFrame("not_your_piece"),
])
def test_message_survives_a_round_trip(message):
    assert codec.decode(codec.encode(message)) == message


def test_the_envelope_carries_the_protocol_version_and_type():
    envelope = json.loads(codec.encode(MoveCommand([1, 2], [3, 4])))
    assert envelope["v"] == PROTOCOL_VERSION
    assert envelope["type"] == MoveCommand.TYPE
    assert envelope["payload"] == {"source": [1, 2], "destination": [3, 4]}


# --- framing failures --------------------------------------------------------------------------
def test_a_mismatched_version_is_rejected():
    frame = json.dumps({"v": PROTOCOL_VERSION + 1, "type": "move",
                        "payload": {"source": [0, 0], "destination": [0, 1]}})
    with pytest.raises(ProtocolError) as error:
        codec.decode(frame)
    assert error.value.code == BAD_VERSION


def test_an_oversize_frame_is_rejected_before_parsing():
    frame = codec.encode(LoginRequest("x" * 100))
    with pytest.raises(ProtocolError) as error:
        codec.decode(frame, max_message_size=10)
    assert error.value.code == MESSAGE_TOO_LARGE


def test_malformed_json_is_rejected():
    with pytest.raises(ProtocolError) as error:
        codec.decode("{not json")
    assert error.value.code == MALFORMED


def test_an_unknown_message_type_is_rejected():
    frame = json.dumps({"v": PROTOCOL_VERSION, "type": "no_such_type", "payload": {}})
    with pytest.raises(ProtocolError) as error:
        codec.decode(frame)
    assert error.value.code == UNKNOWN_TYPE


def test_a_payload_missing_a_field_is_malformed():
    frame = json.dumps({"v": PROTOCOL_VERSION, "type": "move", "payload": {"source": [0, 0]}})
    with pytest.raises(ProtocolError) as error:
        codec.decode(frame)
    assert error.value.code == MALFORMED


# --- bus event round trips ---------------------------------------------------------------------
@pytest.mark.parametrize("event", [
    MoveResolved("white", "N b1-c3", 1500),
    CaptureResolved("black", "rook"),
    GameEnded(4200),
])
def test_a_forwarded_event_survives_a_round_trip(event):
    assert codec.decode_event(codec.encode_event(event)) == event


def test_an_unknown_forwarded_event_kind_decodes_to_none():
    from kongfuchess.protocol.messages import EventFrame
    assert codec.decode_event(EventFrame("NopeEvent", {})) is None


# --- game state round trip ---------------------------------------------------------------------
class _Snap:
    def __init__(self, pieces):
        self._pieces = pieces
        self.width, self.height, self.game_over = 8, 8, False

    def pieces(self):
        return self._pieces


class _Motion:
    def __init__(self, piece, source, destination, progress):
        self.piece, self.source, self.destination, self.progress = piece, source, destination, progress


class _Rest:
    def __init__(self, cell, remaining):
        self.cell, self.remaining = cell, remaining


class _Engine:
    def __init__(self, pieces, motions, rests, airborne, now):
        self._snap = _Snap(pieces)
        self._motions, self._rests, self._airborne, self._now = motions, rests, airborne, now

    def snapshot(self):
        return self._snap

    def active_motions(self):
        return self._motions

    def rest_windows(self):
        return self._rests

    def airborne_cells(self):
        return self._airborne

    def game_time_ms(self):
        return self._now


def test_build_state_then_read_state_reconstructs_the_model_objects():
    rook = Piece(id=1, color=Color.WHITE, kind=PieceKind.ROOK, cell=Position(7, 0))
    mover = Piece(id=2, color=Color.BLACK, kind=PieceKind.KNIGHT, cell=Position(0, 1),
                  state=PieceState.MOVING)
    engine = _Engine(
        pieces=[rook, mover],
        motions=[_Motion(mover, Position(0, 1), Position(2, 2), 0.5)],
        rests=[_Rest(Position(7, 0), 0.25)],
        airborne=frozenset({Position(4, 4)}),
        now=1234,
    )

    reconstructed = codec.read_state(codec.build_state(engine))

    assert reconstructed.width == 8 and reconstructed.height == 8
    assert reconstructed.game_over is False and reconstructed.game_time_ms == 1234
    # pieces: identity preserved by value (id/color/kind/cell/state)
    by_id = {p.id: p for p in reconstructed.pieces}
    assert by_id[1].kind == PieceKind.ROOK and by_id[1].color == Color.WHITE
    assert by_id[2].state == PieceState.MOVING and by_id[2].cell == Position(0, 1)
    # motion points at the same reconstructed piece and keeps its endpoints + progress
    motion = reconstructed.motions[0]
    assert motion.piece is by_id[2]
    assert motion.source == Position(0, 1) and motion.destination == Position(2, 2)
    assert motion.progress == 0.5
    # rest + airborne
    assert reconstructed.rests[0].cell == Position(7, 0) and reconstructed.rests[0].remaining == 0.25
    assert reconstructed.airborne == frozenset({Position(4, 4)})
