"""The pre-game coordinator: authenticate once, then route Play/Create/Join/Cancel and game commands
to the right room — see server/lobby.py. Driven by fake connections and a `FakeOrchestrator` so these
tests isolate the Lobby's own routing logic from the real GameOrchestrator (covered separately in
test_game_orchestrator.py) and from real matchmaking timing subtleties (covered in test_matchmaker.py,
reused here as-is since it is already pure logic)."""
import asyncio

from kongfuchess.protocol import codec
from kongfuchess.protocol.errors import NO_SUCH_ROOM, NOT_IN_A_ROOM, UNAUTHENTICATED
from kongfuchess.protocol.messages import (CancelRequest, CreateRoomRequest, ErrorFrame,
                                           JoinRoomRequest, ListRoomsRequest, LoginReply,
                                           MatchTimeout, MoveCommand, PlayRequest, RoomAssigned,
                                           RoomsList)
from kongfuchess.server.auth.auth_service import AuthResult
from kongfuchess.server.lobby import Lobby
from kongfuchess.server.matchmaking.matchmaker import Matchmaker
from kongfuchess.server.rooms.room_manager import RoomManager


class FakeConnection:
    def __init__(self):
        self.sent = []

    async def send(self, text):
        self.sent.append(codec.decode(text))


class FakeSession:
    def __init__(self, connection, username):
        self.connection = connection
        self.username = username


class FakeOrchestrator:
    """Records every call the Lobby makes on a room's orchestrator. `join` also sends a RoomAssigned
    frame, matching the real GameOrchestrator (see server/game_orchestrator.py), since that is how a
    caller learns the room id the Lobby generated."""

    def __init__(self, room_id):
        self.room_id = room_id
        self.joined = []
        self.left = []
        self.handled = []
        self.ticked = 0
        self.broadcasts = 0
        self.flushes = 0

    async def join(self, connection, username, user_id=None, elo=None):
        session = FakeSession(connection, username)
        self.joined.append(session)
        await connection.send(codec.encode(RoomAssigned(self.room_id, "white")))
        return session

    async def leave(self, session):
        self.left.append(session)

    def roster(self):
        white = self.joined[0].username if self.joined else None
        black = self.joined[1].username if len(self.joined) > 1 else None
        return {"white": white, "black": black, "spectators": max(0, len(self.joined) - 2)}

    async def handle(self, session, message):
        self.handled.append((session, message))

    def tick(self, dt_ms):
        self.ticked += dt_ms

    async def broadcast_state(self):
        self.broadcasts += 1

    async def flush_events(self):
        self.flushes += 1


class FakeAuth:
    """Accepts only the password 'right', returning a rating; rejects everything else."""

    def login_or_register(self, username, password):
        if password == "right":
            return AuthResult(True, user_id=7, username=username, elo=1300)
        return AuthResult(False, reason=UNAUTHENTICATED)


def _lobby(auth_service=None, rating_window=100, timeout_ms=60000, default_elo=1200):
    matchmaker = Matchmaker(rating_window, timeout_ms)
    orchestrators = {}

    def game_factory(room_id):
        orch = FakeOrchestrator(room_id)
        orchestrators[room_id] = orch
        return orch

    room_manager = RoomManager(6, "ABCDEFGHJKLMNPQRSTUVWXYZ23456789", game_factory)
    return Lobby(auth_service, matchmaker, room_manager, default_elo), orchestrators


def _login(lobby, conn, username, password=""):
    return asyncio.run(lobby.authenticate(conn, username, password))


# --- authentication -------------------------------------------------------------------------------
def test_authenticate_without_an_auth_service_accepts_any_username():
    lobby, _ = _lobby()
    conn = FakeConnection()
    identity = _login(lobby, conn, "alice")
    assert identity is not None and identity.username == "alice" and identity.elo is None
    assert isinstance(conn.sent[0], LoginReply)


def test_authenticate_with_a_wrong_password_sends_an_error_and_returns_none():
    lobby, _ = _lobby(auth_service=FakeAuth())
    conn = FakeConnection()
    identity = _login(lobby, conn, "alice", "wrong")
    assert identity is None
    assert conn.sent == [ErrorFrame(UNAUTHENTICATED)]


# --- rooms -----------------------------------------------------------------------------------------
def test_create_room_seats_the_creator_and_reports_the_room_id():
    lobby, orchestrators = _lobby()
    conn = FakeConnection()
    identity = _login(lobby, conn, "alice")
    asyncio.run(lobby.handle(identity, CreateRoomRequest()))
    assigned = [m for m in conn.sent if isinstance(m, RoomAssigned)][-1]
    assert assigned.room_id in orchestrators
    assert orchestrators[assigned.room_id].joined[-1].username == "alice"


def test_join_an_unknown_room_sends_no_such_room():
    lobby, _ = _lobby()
    conn = FakeConnection()
    identity = _login(lobby, conn, "alice")
    asyncio.run(lobby.handle(identity, JoinRoomRequest("NOPE")))
    assert conn.sent[-1] == ErrorFrame(NO_SUCH_ROOM)


def test_a_game_command_before_joining_a_room_is_refused():
    lobby, _ = _lobby()
    conn = FakeConnection()
    identity = _login(lobby, conn, "alice")
    asyncio.run(lobby.handle(identity, MoveCommand([6, 4], [5, 4])))
    assert conn.sent[-1] == ErrorFrame(NOT_IN_A_ROOM)


def test_a_game_command_after_joining_is_routed_to_the_rooms_orchestrator():
    lobby, orchestrators = _lobby()
    conn = FakeConnection()
    identity = _login(lobby, conn, "alice")
    asyncio.run(lobby.handle(identity, CreateRoomRequest()))
    room_id = [m for m in conn.sent if isinstance(m, RoomAssigned)][-1].room_id
    move = MoveCommand([6, 4], [5, 4])
    asyncio.run(lobby.handle(identity, move))
    _, handled_message = orchestrators[room_id].handled[-1]
    assert handled_message is move


# --- listing rooms -------------------------------------------------------------------------------
def test_list_rooms_reports_every_open_room_with_its_roster():
    lobby, _ = _lobby()
    alice_conn, bob_conn = FakeConnection(), FakeConnection()
    alice = _login(lobby, alice_conn, "alice")
    bob = _login(lobby, bob_conn, "bob")

    async def scenario():
        await lobby.handle(alice, CreateRoomRequest())
        await lobby.handle(bob, CreateRoomRequest())
        await lobby.handle(alice, ListRoomsRequest())

    asyncio.run(scenario())
    listing = [m for m in alice_conn.sent if isinstance(m, RoomsList)][-1]
    assert len(listing.rooms) == 2
    assert {"alice", "bob"} == {room["white"] for room in listing.rooms}


def test_list_rooms_with_no_open_rooms_returns_an_empty_list():
    lobby, _ = _lobby()
    conn = FakeConnection()
    identity = _login(lobby, conn, "alice")
    asyncio.run(lobby.handle(identity, ListRoomsRequest()))
    listing = [m for m in conn.sent if isinstance(m, RoomsList)][-1]
    assert listing.rooms == []


# --- matchmaking -------------------------------------------------------------------------------
def test_two_players_within_the_rating_window_are_matched_into_one_room():
    lobby, orchestrators = _lobby()
    alice = _login(lobby, FakeConnection(), "alice")
    bob = _login(lobby, FakeConnection(), "bob")

    async def scenario():
        await lobby.handle(alice, PlayRequest())   # queues, no room yet
        await lobby.handle(bob, PlayRequest())     # matches immediately

    asyncio.run(scenario())
    assert len(orchestrators) == 1
    usernames = {s.username for s in next(iter(orchestrators.values())).joined}
    assert usernames == {"alice", "bob"}


def test_cancel_removes_a_waiting_ticket_so_a_later_play_does_not_match_it():
    lobby, orchestrators = _lobby()
    alice = _login(lobby, FakeConnection(), "alice")
    bob = _login(lobby, FakeConnection(), "bob")

    async def scenario():
        await lobby.handle(alice, PlayRequest())
        await lobby.handle(alice, CancelRequest())
        await lobby.handle(bob, PlayRequest())

    asyncio.run(scenario())
    assert orchestrators == {}   # bob is still waiting alone; no room was created


def test_tick_expires_an_unmatched_play_request_after_the_timeout():
    lobby, orchestrators = _lobby(timeout_ms=1000)
    conn = FakeConnection()
    identity = _login(lobby, conn, "alice")

    async def scenario():
        await lobby.handle(identity, PlayRequest())
        await lobby.tick(1500)

    asyncio.run(scenario())
    assert conn.sent[-1] == MatchTimeout()
    assert orchestrators == {}


def test_tick_advances_and_broadcasts_every_open_room():
    lobby, orchestrators = _lobby()
    identity = _login(lobby, FakeConnection(), "alice")

    async def scenario():
        await lobby.handle(identity, CreateRoomRequest())
        await lobby.tick(50)

    asyncio.run(scenario())
    orch = next(iter(orchestrators.values()))
    assert orch.ticked == 50 and orch.broadcasts == 1 and orch.flushes == 1


# --- disconnect --------------------------------------------------------------------------------
def test_disconnect_while_waiting_removes_the_matchmaking_ticket():
    lobby, orchestrators = _lobby()
    alice = _login(lobby, FakeConnection(), "alice")
    bob = _login(lobby, FakeConnection(), "bob")

    async def scenario():
        await lobby.handle(alice, PlayRequest())
        await lobby.disconnect(alice)
        await lobby.handle(bob, PlayRequest())

    asyncio.run(scenario())
    assert orchestrators == {}   # alice's ticket is gone, so bob is only waiting, not matched


def test_disconnect_after_seating_tells_the_room_the_player_left():
    lobby, orchestrators = _lobby()
    identity = _login(lobby, FakeConnection(), "alice")

    async def scenario():
        await lobby.handle(identity, CreateRoomRequest())
        await lobby.disconnect(identity)

    asyncio.run(scenario())
    orch = next(iter(orchestrators.values()))
    assert len(orch.left) == 1
