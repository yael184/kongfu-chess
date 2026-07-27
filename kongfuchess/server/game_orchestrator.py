# server/game_orchestrator.py
"""The authoritative game for one room: seats players, validates and applies commands through the
engine, advances the clock, and broadcasts state + forwarded events. Transport-agnostic — it speaks
to sessions (which own the sending), never to sockets, so it is driven in tests by fake connections.

The single-writer invariant that makes it lock-free: every engine call here (`request_move`,
`request_jump`, `wait`) is synchronous and complete before any `await`, and the whole thing runs on
one event loop, so a command and a tick never interleave mid-mutation. State is serialized to a frame
*before* any send, so a slow client never sees a half-built board.
"""
import logging

from kongfuchess.protocol import codec
from kongfuchess.protocol.errors import NOT_YOUR_PIECE, SPECTATOR
from kongfuchess.protocol.messages import (ErrorFrame, JumpCommand, LegalMovesQuery, LegalMovesReply,
                                           LoginReply, MoveAck, MoveCommand, StateFrame)
from kongfuchess.server.session import Session

# Seats in the order players fill them: the first to join is white, the second black, the rest watch.
_SEATS = ("white", "black")


class GameOrchestrator:
    def __init__(self, engine, bus, auth_service=None, logger=None):
        self._engine = engine
        self._auth = auth_service              # None => no authentication (username-only seating)
        self._sessions = []
        self._pending_events = []
        self._log = logger or logging.getLogger(__name__)
        self._handlers = {
            MoveCommand: self._on_move,
            JumpCommand: self._on_jump,
            LegalMovesQuery: self._on_legal,
        }
        for event_type in codec.FORWARDED_EVENTS:
            bus.subscribe(event_type, self._queue_event)

    # --- membership --------------------------------------------------------------------------
    async def register(self, connection, username, password="") -> Session:
        """Authenticate the player, then seat them (white, then black, then spectator), greet them
        with their color + rating and the current state, and return their session. On a failed login
        it sends an ErrorFrame and returns None (the caller drops the connection)."""
        auth = self._auth.login_or_register(username, password) if self._auth is not None else None
        if auth is not None and not auth.ok:
            self._log.info("auth failed user=%s", username)
            await connection.send(codec.encode(ErrorFrame(auth.reason)))
            return None

        seated = sum(1 for s in self._sessions if not s.is_spectator)
        color = _SEATS[seated] if seated < len(_SEATS) else None
        user_id = auth.user_id if auth is not None else None
        elo = auth.elo if auth is not None else None
        session = Session(connection, username, color, user_id=user_id, elo=elo)
        self._sessions.append(session)
        self._log.info("register user=%s session=%s seat=%s elo=%s", username, session.id,
                       color or "spectator", elo)
        await session.send(codec.encode(
            LoginReply(color, f"seated as {color or 'spectator'}", elo)))
        await session.send(codec.encode(StateFrame(codec.build_state(self._engine))))
        return session

    async def unregister(self, session):
        if session in self._sessions:
            self._sessions.remove(session)
            self._log.info("unregister session=%s", session.id)

    # --- inbound commands (thin handlers: authorize -> one engine call -> reply) --------------
    async def handle(self, session, message):
        handler = self._handlers.get(type(message))
        if handler is not None:
            await handler(session, message)

    async def _on_move(self, session, message):
        source = codec.wire_to_cell(message.source)
        if not self._owns(session, source):
            await self._deny(session)
            return
        result = self._engine.request_move(source, codec.wire_to_cell(message.destination))
        self._log.info("move session=%s %s->%s accepted=%s reason=%s", session.id,
                       message.source, message.destination, result.is_accepted, result.reason)
        await session.send(codec.encode(MoveAck(result.is_accepted, result.reason)))

    async def _on_jump(self, session, message):
        cell = codec.wire_to_cell(message.cell)
        if not self._owns(session, cell):
            await self._deny(session)
            return
        self._engine.request_jump(cell)
        self._log.info("jump session=%s %s", session.id, message.cell)

    async def _on_legal(self, session, message):
        destinations = [codec.cell_to_wire(d)
                        for d in self._engine.legal_destinations(codec.wire_to_cell(message.cell))]
        await session.send(codec.encode(LegalMovesReply(message.cell, destinations)))

    def _owns(self, session, cell) -> bool:
        """Whether `session` may command the piece on `cell` — a seated player's own-color piece."""
        if session.is_spectator:
            return False
        piece = self._engine.snapshot().piece_at(cell)
        return piece is not None and piece.color.value == session.color

    async def _deny(self, session):
        code = SPECTATOR if session.is_spectator else NOT_YOUR_PIECE
        await session.send(codec.encode(ErrorFrame(code)))

    # --- the authoritative tick + broadcast --------------------------------------------------
    def tick(self, dt_ms):
        """Advance the one authoritative clock; the engine publishes settlement events as it goes."""
        self._engine.wait(dt_ms)

    def _queue_event(self, event):
        self._pending_events.append(event)

    async def broadcast_state(self):
        """Serialize the current state once, then send it to everyone in the room."""
        await self._broadcast(codec.encode(StateFrame(codec.build_state(self._engine))))

    async def flush_events(self):
        """Forward every event published during the last tick, then clear the queue."""
        if not self._pending_events:
            return
        events, self._pending_events = self._pending_events, []
        for event in events:
            await self._broadcast(codec.encode(codec.encode_event(event)))

    async def _broadcast(self, frame):
        for session in list(self._sessions):
            try:
                await session.send(frame)
            except Exception:                       # a broken client must not sink the whole room
                self._log.warning("broadcast failed session=%s", session.id)
