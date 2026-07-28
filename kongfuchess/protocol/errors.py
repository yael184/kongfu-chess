# protocol/errors.py
"""Every protocol-level error/reason code, defined once (DRY). Both the server (which raises them)
and the client (which reacts to them) import these constants — no error string is spelled twice.

These are the *transport/authorization* codes. The game's own move reasons ("ok"/"piece_busy"/
"illegal_piece_move"/...) travel through a MoveAck as plain strings straight from the engine, so they
are not duplicated here.
"""

# Envelope / framing problems (raised while decoding a frame).
BAD_VERSION = "bad_version"              # the frame's protocol version is not ours
MESSAGE_TOO_LARGE = "message_too_large"  # the frame exceeds the configured max size
MALFORMED = "malformed"                  # not valid JSON, or missing envelope fields
UNKNOWN_TYPE = "unknown_type"            # the frame's type is not a known message

# Authorization problems (raised while dispatching a decoded command).
UNAUTHENTICATED = "unauthenticated"      # a command arrived before a successful login
NOT_YOUR_PIECE = "not_your_piece"        # a player tried to move a piece that is not their color
SPECTATOR = "spectator"                  # a read-only viewer tried to issue a command

# Lobby / room problems.
NO_SUCH_ROOM = "no_such_room"            # join asked for a room id that does not exist
NOT_IN_A_ROOM = "not_in_a_room"          # a game command arrived before joining a room


class ProtocolError(Exception):
    """A framing/authorization failure carrying a machine-readable `code` (one of the above)."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code
