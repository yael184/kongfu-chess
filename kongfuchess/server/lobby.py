# server/lobby.py
"""The pre-game coordinator: authenticates a connection once, then routes its Play/Create/Join/Cancel
requests and, once seated, its game commands to the right room's GameOrchestrator.

This is the layer that turns "one game" into "many rooms": a connection is authenticated exactly once
(via the injected AuthService, or accepted username-only when none is configured) into an `Identity`
(an opaque id + username + rating), which then either waits in the Matchmaker's queue or is seated
directly into a created/joined Room. Game commands (MoveCommand, JumpCommand, LegalMovesQuery) are
handed straight through to that room's orchestrator — the Lobby decides no chess of its own.

Transport-agnostic like GameOrchestrator: it speaks to Identities (which carry a `connection` with a
`send`), never to sockets, so it is driven in tests by fakes.
"""
import logging
import uuid
from dataclasses import dataclass

from kongfuchess.protocol import codec
from kongfuchess.protocol.errors import NO_SUCH_ROOM, NOT_IN_A_ROOM
from kongfuchess.protocol.messages import (CancelRequest, CreateRoomRequest, ErrorFrame,
                                           JoinRoomRequest, ListRoomsRequest, LoginReply,
                                           MatchTimeout, PlayRequest, RoomsList)


@dataclass
class Identity:
    """One authenticated connection, before (or regardless of) which room it ends up in."""
    id: str
    connection: object
    username: str
    user_id: object = None
    elo: object = None


class Lobby:
    def __init__(self, auth_service, matchmaker, room_manager, default_elo, logger=None):
        self._auth = auth_service              # None => accept any username, no rating on file
        self._matchmaker = matchmaker
        self._rooms = room_manager
        self._default_elo = default_elo         # rating used for matchmaking when auth is off
        self._waiting = {}                      # ticket_id (== identity.id) -> Identity
        self._room_of = {}                      # identity.id -> room_id
        self._session_of = {}                   # identity.id -> Session
        self._now_ms = 0
        self._log = logger or logging.getLogger(__name__)
        self._handlers = {
            PlayRequest: self._on_play,
            CancelRequest: self._on_cancel,
            CreateRoomRequest: self._on_create,
            JoinRoomRequest: self._on_join,
            ListRoomsRequest: self._on_list_rooms,
        }

    # --- authentication (once per connection, before any room exists) ------------------------
    async def authenticate(self, connection, username, password=""):
        """Log the connection in and return its Identity, or None (having sent an ErrorFrame) on a
        failed login. Success is acknowledged with a LoginReply carrying the player's rating."""
        if self._auth is not None:
            result = self._auth.login_or_register(username, password)
            if not result.ok:
                self._log.info("auth failed user=%s", username)
                await connection.send(codec.encode(ErrorFrame(result.reason)))
                return None
            identity = Identity(uuid.uuid4().hex, connection, username, result.user_id, result.elo)
        else:
            identity = Identity(uuid.uuid4().hex, connection, username)
        self._log.info("authenticated user=%s id=%s elo=%s", username, identity.id, identity.elo)
        await connection.send(codec.encode(LoginReply(None, "logged in", identity.elo)))
        return identity

    async def disconnect(self, identity):
        """Clean up whatever state this connection was holding — a queued ticket or a seat."""
        self._matchmaker.cancel(identity.id)
        self._waiting.pop(identity.id, None)
        room_id = self._room_of.pop(identity.id, None)
        session = self._session_of.pop(identity.id, None)
        if room_id is not None and session is not None:
            room = self._rooms.get(room_id)
            if room is not None:
                await room.orchestrator.leave(session)

    # --- inbound: lobby requests, or a game command routed to the player's room ---------------
    async def handle(self, identity, message):
        handler = self._handlers.get(type(message))
        if handler is not None:
            await handler(identity, message)
            return
        await self._route_to_room(identity, message)

    async def _route_to_room(self, identity, message):
        room_id = self._room_of.get(identity.id)
        if room_id is None:
            await identity.connection.send(codec.encode(ErrorFrame(NOT_IN_A_ROOM)))
            return
        room = self._rooms.get(room_id)
        await room.orchestrator.handle(self._session_of[identity.id], message)

    # --- matchmaking ("Play") ------------------------------------------------------------------
    async def _on_play(self, identity, message):
        elo = identity.elo if identity.elo is not None else self._default_elo
        match = self._matchmaker.enqueue(identity.id, elo, self._now_ms)
        if match is None:
            self._waiting[identity.id] = identity
            return
        opponent = self._waiting.pop(match.opponent_ticket_id)
        room = self._rooms.create_room()
        await self._seat(opponent, room)     # was already waiting -> White
        await self._seat(identity, room)     # just matched in -> Black

    async def _on_cancel(self, identity, message):
        if self._matchmaker.cancel(identity.id):
            self._waiting.pop(identity.id, None)

    async def _expire_matches(self):
        for ticket_id in self._matchmaker.expire(self._now_ms):
            identity = self._waiting.pop(ticket_id, None)
            if identity is not None:
                await identity.connection.send(codec.encode(MatchTimeout()))

    # --- custom rooms ---------------------------------------------------------------------------
    async def _on_create(self, identity, message):
        await self._seat(identity, self._rooms.create_room())

    async def _on_join(self, identity, message):
        room = self._rooms.get(message.room_id)
        if room is None:
            await identity.connection.send(codec.encode(ErrorFrame(NO_SUCH_ROOM)))
            return
        await self._seat(identity, room)

    async def _on_list_rooms(self, identity, message):
        rooms = [{"room_id": room.id, **room.orchestrator.roster()} for room in self._rooms.rooms()]
        await identity.connection.send(codec.encode(RoomsList(rooms)))

    async def _seat(self, identity, room):
        session = await room.orchestrator.join(identity.connection, identity.username,
                                               identity.user_id, identity.elo)
        self._room_of[identity.id] = room.id
        self._session_of[identity.id] = session

    # --- the authoritative tick, across every open room ----------------------------------------
    async def tick(self, dt_ms):
        self._now_ms += dt_ms
        await self._expire_matches()
        for room in self._rooms.rooms():
            room.orchestrator.tick(dt_ms)
        for room in self._rooms.rooms():
            await room.orchestrator.broadcast_state()
            await room.orchestrator.flush_events()
