# protocol/messages.py
"""The wire messages, defined once and shared verbatim by the server and the client (DRY).

Each message is a frozen dataclass of JSON-native primitives (str/int/bool/list/dict) with a `TYPE`
tag. Cells travel as ``[row, col]`` lists — the structured truth of the wire — so the "WQe2e5"
shorthand seen in the slides is only presentation the client would parse into a MoveCommand. The
codec turns any of these into an envelope and back; nothing here knows about sockets or the engine.
"""
from dataclasses import dataclass, field


# --- client -> server ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LoginRequest:
    """A player announces themselves with a username and password (the server authenticates against
    its user database; a first-seen username is registered). `password` defaults to empty so older
    username-only callers and tests still construct it."""
    TYPE = "login"
    username: str
    password: str = ""


@dataclass(frozen=True)
class MoveCommand:
    """Request to move the piece on `source` to `destination` (both ``[row, col]``)."""
    TYPE = "move"
    source: list
    destination: list


@dataclass(frozen=True)
class JumpCommand:
    """Request the piece on `cell` (``[row, col]``) to jump in place (a dodge)."""
    TYPE = "jump"
    cell: list


@dataclass(frozen=True)
class LegalMovesQuery:
    """Ask the server (the only validator) for the legal destinations of `cell`."""
    TYPE = "legal_query"
    cell: list


@dataclass(frozen=True)
class PlayRequest:
    """Join the matchmaking queue to be paired with an opponent of similar rating."""
    TYPE = "play"


@dataclass(frozen=True)
class CancelRequest:
    """Leave the matchmaking queue (the player gave up waiting)."""
    TYPE = "cancel"


@dataclass(frozen=True)
class CreateRoomRequest:
    """Create a new custom room; the creator is seated White."""
    TYPE = "create_room"


@dataclass(frozen=True)
class JoinRoomRequest:
    """Join an existing custom room by id (second joiner Black, the rest spectators)."""
    TYPE = "join_room"
    room_id: str


@dataclass(frozen=True)
class ListRoomsRequest:
    """Ask the lobby for every currently open room, so a player can pick one instead of typing an
    id blindly."""
    TYPE = "list_rooms"


# --- server -> client ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LoginReply:
    """The outcome of a login: the color the player was assigned ("white"/"black"), or None for a
    spectator/not-yet-seated viewer, a human-readable message, and the player's Elo rating (None when
    the server runs without a user database)."""
    TYPE = "login_reply"
    color: object          # "white" | "black" | None
    message: str = ""
    elo: object = None


@dataclass(frozen=True)
class MoveAck:
    """The engine's verdict on a MoveCommand, carried back to the requester so its refused-move flash
    still works. `reason` is the engine's own reason string ("ok"/"piece_busy"/…), not duplicated."""
    TYPE = "move_ack"
    is_accepted: bool
    reason: str


@dataclass(frozen=True)
class LegalMovesReply:
    """The legal destinations of `cell`, each a ``[row, col]`` — the answer to a LegalMovesQuery."""
    TYPE = "legal_reply"
    cell: list
    destinations: list


@dataclass(frozen=True)
class StateFrame:
    """A full snapshot of the game for rendering: `state` is the dict the codec builds from the
    engine (pieces, in-flight motions, cooldowns, airborne cells, the server clock, game-over)."""
    TYPE = "state"
    state: dict


@dataclass(frozen=True)
class EventFrame:
    """A domain event forwarded from the server's bus. `kind` is the event class name and `payload`
    its fields, so the client's adapter rebuilds the very same bus event and republishes it."""
    TYPE = "event"
    kind: str
    payload: dict = field(default_factory=dict)


@dataclass(frozen=True)
class RoomAssigned:
    """The player was seated in a room (via create, join or a match): the room's id and the color
    they got ("white"/"black", or None for a spectator). A StateFrame follows. The client shows the
    room id at the top of the screen."""
    TYPE = "room_assigned"
    room_id: str
    color: object


@dataclass(frozen=True)
class MatchTimeout:
    """Matchmaking gave up: no opponent in range was found within the time limit."""
    TYPE = "match_timeout"


@dataclass(frozen=True)
class RoomRoster:
    """Who is seated in a room right now: the username in each seat, or None if it's still empty.
    Broadcast to everyone already in the room whenever a join or a leave changes it, so a player who
    was seated first still learns who joined after them."""
    TYPE = "room_roster"
    white: object
    black: object


@dataclass(frozen=True)
class RoomsList:
    """Every currently open room, so a player can pick one instead of typing an id blindly. Each
    entry is a JSON-native dict: {"room_id", "white", "black", "spectators"} — "white"/"black" are
    the seated username or None, matching GameOrchestrator.roster()."""
    TYPE = "rooms_list"
    rooms: list = field(default_factory=list)


@dataclass(frozen=True)
class ErrorFrame:
    """A protocol-level failure, carrying one of protocol.errors' codes."""
    TYPE = "error"
    code: str


# Every message type, for the codec's registry. Adding a message is adding it here.
ALL_MESSAGES = (
    LoginRequest, MoveCommand, JumpCommand, LegalMovesQuery,
    PlayRequest, CancelRequest, CreateRoomRequest, JoinRoomRequest, ListRoomsRequest,
    LoginReply, MoveAck, LegalMovesReply, StateFrame, EventFrame, RoomAssigned, MatchTimeout,
    RoomRoster, RoomsList, ErrorFrame,
)
