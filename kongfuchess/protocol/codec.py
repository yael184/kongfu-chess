# protocol/codec.py
"""The one place messages and game state are turned into wire bytes and back (DRY / encapsulation).

Every frame is an envelope ``{"v": version, "type": tag, "payload": {...}}`` encoded as JSON text.
`encode`/`decode` handle the small command/reply messages; `build_state`/`read_state` handle the big
game-state snapshot; `encode_event`/`decode_event` handle a forwarded bus event. Reconstruction lives
here (protocol may import model and bus) so neither the server nor the client re-implements it, and
`build_state` reads the engine only through its public interface — it never touches engine internals.
"""
import json
from dataclasses import asdict, dataclass

from kongfuchess.bus import events as bus_events
from kongfuchess.model.piece import Color, Piece, PieceKind, PieceState
from kongfuchess.model.position import Position
from kongfuchess.protocol import messages
from kongfuchess.protocol.errors import (BAD_VERSION, MALFORMED, MESSAGE_TOO_LARGE, ProtocolError,
                                         UNKNOWN_TYPE)
from kongfuchess.protocol.version import PROTOCOL_VERSION

_MESSAGES = {cls.TYPE: cls for cls in messages.ALL_MESSAGES}
# The bus events that may be forwarded to a client. FORWARDED_EVENTS is the public list a publisher
# subscribes a forwarder to; _EVENTS is the name->class lookup for decoding.
FORWARDED_EVENTS = (
    bus_events.MoveResolved, bus_events.CaptureResolved, bus_events.PromotionResolved,
    bus_events.GameStarted, bus_events.GameEnded,
)
_EVENTS = {cls.__name__: cls for cls in FORWARDED_EVENTS}


# --- cells ---------------------------------------------------------------------------------------
def cell_to_wire(position):
    """A Position -> the ``[row, col]`` pair that travels on the wire."""
    return [position.row, position.col]


def wire_to_cell(pair):
    """A ``[row, col]`` pair from the wire -> a Position."""
    return Position(pair[0], pair[1])


# --- envelope / messages -------------------------------------------------------------------------
def encode(message) -> str:
    """Wrap a message in a versioned envelope and serialize it to JSON text."""
    return json.dumps({"v": PROTOCOL_VERSION, "type": message.TYPE, "payload": asdict(message)})


def decode(raw, max_message_size=None):
    """Parse a wire frame back into its message. Raises ProtocolError(code) on any framing problem:
    too large, malformed JSON, a mismatched protocol version, or an unknown message type."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    if max_message_size is not None and len(raw) > max_message_size:
        raise ProtocolError(MESSAGE_TOO_LARGE)
    try:
        envelope = json.loads(raw)
        version, type_tag, payload = envelope["v"], envelope["type"], envelope["payload"]
    except (json.JSONDecodeError, KeyError, TypeError):
        raise ProtocolError(MALFORMED)
    if version != PROTOCOL_VERSION:
        raise ProtocolError(BAD_VERSION)
    message_cls = _MESSAGES.get(type_tag)
    if message_cls is None:
        raise ProtocolError(UNKNOWN_TYPE)
    try:
        return message_cls(**payload)
    except TypeError:
        raise ProtocolError(MALFORMED)


# --- bus events (forwarded to clients) -----------------------------------------------------------
def encode_event(event) -> messages.EventFrame:
    """A bus event -> the EventFrame that carries it to clients."""
    return messages.EventFrame(kind=type(event).__name__, payload=asdict(event))


def decode_event(event_frame):
    """An EventFrame -> the bus event it carries, or None if the kind is unknown."""
    event_cls = _EVENTS.get(event_frame.kind)
    if event_cls is None:
        return None
    return event_cls(**event_frame.payload)


# --- game state ----------------------------------------------------------------------------------
def build_state(engine) -> dict:
    """Read the engine's public render interface into a JSON-native state dict."""
    snapshot = engine.snapshot()
    return {
        "width": snapshot.width,
        "height": snapshot.height,
        "game_over": snapshot.game_over,
        "game_time_ms": engine.game_time_ms(),
        "pieces": [_piece_to_dict(p) for p in snapshot.pieces()],
        "motions": [_motion_to_dict(m) for m in engine.active_motions()],
        "rests": [{"cell": cell_to_wire(r.cell), "remaining": r.remaining}
                  for r in engine.rest_windows()],
        "airborne": [cell_to_wire(c) for c in engine.airborne_cells()],
    }


def read_state(state) -> "ReconstructedState":
    """A state dict -> reconstructed model objects the view can render directly."""
    pieces = [_piece_from_dict(d) for d in state["pieces"]]
    by_id = {piece.id: piece for piece in pieces}
    motions = tuple(
        MotionData(piece=by_id[d["piece_id"]],
                   source=wire_to_cell(d["source"]),
                   destination=wire_to_cell(d["destination"]),
                   progress=d["progress"])
        for d in state["motions"] if d["piece_id"] in by_id
    )
    rests = tuple(RestData(cell=wire_to_cell(d["cell"]), remaining=d["remaining"])
                  for d in state["rests"])
    airborne = frozenset(wire_to_cell(c) for c in state["airborne"])
    return ReconstructedState(
        width=state["width"], height=state["height"], game_over=state["game_over"],
        game_time_ms=state["game_time_ms"], pieces=tuple(pieces),
        motions=motions, rests=rests, airborne=airborne,
    )


def _piece_to_dict(piece) -> dict:
    return {"id": piece.id, "color": piece.color.value, "kind": piece.kind.name,
            "cell": cell_to_wire(piece.cell), "state": piece.state.value}


def _piece_from_dict(d) -> Piece:
    return Piece(id=d["id"], color=Color(d["color"]), kind=PieceKind(d["kind"]),
                 cell=wire_to_cell(d["cell"]), state=PieceState(d["state"]))


def _motion_to_dict(motion) -> dict:
    return {"piece_id": motion.piece.id, "source": cell_to_wire(motion.source),
            "destination": cell_to_wire(motion.destination), "progress": motion.progress}


@dataclass(frozen=True)
class MotionData:
    """A reconstructed in-flight motion, shaped exactly like realtime's MotionView so the piece
    renderer glides it unchanged (piece / source / destination / progress)."""
    piece: object
    source: object
    destination: object
    progress: float


@dataclass(frozen=True)
class RestData:
    """A reconstructed cooldown, shaped like realtime's RestView (cell / remaining)."""
    cell: object
    remaining: float


@dataclass(frozen=True)
class ReconstructedState:
    """Everything read_state produces from one state frame — the client wraps this for the view."""
    width: int
    height: int
    game_over: bool
    game_time_ms: int
    pieces: tuple
    motions: tuple
    rests: tuple
    airborne: frozenset
