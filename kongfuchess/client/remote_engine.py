# client/remote_engine.py
"""The client's stand-in for the GameEngine: it satisfies the exact duck-typed interface the view and
controller call, but is backed by the last state received over the wire instead of a live engine.

Reads (`snapshot`/`active_motions`/`rest_windows`/`airborne_cells`/`game_time_ms`) return whatever the
most recent StateFrame decoded to; the socket thread swaps in a whole new `ReconstructedState` with a
single atomic reference assignment, so the render thread never sees a half-updated board. Commands go
the other way: `request_move`/`request_jump` send messages (the server is the only authority), and
`legal_destinations` asks the server too — there is *no* chess on the client (DRY 5.1).
"""
import logging
import queue
import threading

from kongfuchess.model.board import BoardSnapshot
from kongfuchess.protocol import codec
from kongfuchess.protocol.messages import JumpCommand, LegalMovesQuery, MoveAck, MoveCommand

_OPTIMISTIC_ACK = MoveAck(True, "ok")   # if the ack never arrives (slow link) don't flash a refusal


class ClientSnapshot:
    """A read-only board view rebuilt from the wire, shaped like the engine's GameSnapshot so the
    renderers and the controller work unchanged. Delegates the grid to a model BoardSnapshot."""

    def __init__(self, board_snapshot, game_over):
        self._board = board_snapshot
        self._game_over = game_over

    @property
    def width(self):
        return self._board.width

    @property
    def height(self):
        return self._board.height

    @property
    def game_over(self):
        return self._game_over

    def is_within_bounds(self, position):
        return self._board.is_within_bounds(position)

    def piece_at(self, position):
        return self._board.piece_at(position)

    def pieces(self):
        return self._board.pieces()

    def rows(self):
        return self._board.rows()


class RemoteEngineProxy:
    def __init__(self, command_ack_timeout_ms, logger=None):
        self._timeout = command_ack_timeout_ms / 1000
        self._sender = None                 # bound after the ws client exists (avoids a cycle)
        self._latest = None                 # the most recent ReconstructedState
        self._legal_cache = {}              # Position -> tuple of legal Position destinations
        self._ack = queue.Queue(maxsize=1)  # hands a MoveAck from the socket thread to request_move
        self._first_state = threading.Event()
        self._log = logger or logging.getLogger(__name__)

    def bind_sender(self, sender):
        """Give the proxy its outbound channel (an object with `send(message)`)."""
        self._sender = sender

    # --- inbound, called on the socket thread ------------------------------------------------
    def apply_state(self, state):
        self._latest = codec.read_state(state)      # atomic reference swap
        self._first_state.set()

    def on_ack(self, move_ack):
        _drain(self._ack)
        self._ack.put(move_ack)

    def on_legal_reply(self, cell, destinations):
        self._legal_cache[codec.wire_to_cell(cell)] = tuple(codec.wire_to_cell(d)
                                                            for d in destinations)

    def wait_for_state(self, timeout) -> bool:
        return self._first_state.wait(timeout)

    # --- the engine interface, called on the render thread -----------------------------------
    def snapshot(self) -> ClientSnapshot:
        state = self._latest
        if state is None:
            return ClientSnapshot(BoardSnapshot(0, 0, {}), False)
        board = BoardSnapshot(state.width, state.height, {p.cell: p for p in state.pieces})
        return ClientSnapshot(board, state.game_over)

    def active_motions(self):
        return self._latest.motions if self._latest is not None else ()

    def rest_windows(self):
        return self._latest.rests if self._latest is not None else ()

    def airborne_cells(self):
        return self._latest.airborne if self._latest is not None else frozenset()

    def game_time_ms(self):
        return self._latest.game_time_ms if self._latest is not None else 0

    def legal_destinations(self, cell):
        if cell is None:
            return ()
        if cell in self._legal_cache:
            return self._legal_cache[cell]
        self._legal_cache[cell] = ()                # placeholder: don't re-ask until the reply lands
        self._send(LegalMovesQuery(codec.cell_to_wire(cell)))
        return ()

    def request_move(self, source, destination):
        """Send the move and block briefly for the server's verdict, so the refused-move flash still
        works. Returns a MoveAck (it has `is_accepted`/`reason`, all the view reads)."""
        _drain(self._ack)
        self._send(MoveCommand(codec.cell_to_wire(source), codec.cell_to_wire(destination)))
        try:
            return self._ack.get(timeout=self._timeout)
        except queue.Empty:
            self._log.warning("move ack timed out after %ss", self._timeout)
            return _OPTIMISTIC_ACK

    def request_jump(self, cell):
        self._send(JumpCommand(codec.cell_to_wire(cell)))

    def wait(self, ms):
        """The server owns time; nothing to advance locally. Present only to complete the interface."""
        return None

    def _send(self, message):
        if self._sender is None:
            self._log.warning("no sender bound; dropping %s", type(message).__name__)
            return
        self._sender.send(message)


def _drain(a_queue):
    try:
        a_queue.get_nowait()
    except queue.Empty:
        pass
