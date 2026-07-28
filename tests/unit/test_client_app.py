"""ClientApp's lobby handshake: log in, fetch the open-room list, run the Play/Create/Join menu, and
only then start the game loop. A FakeWsClient simulates an instant server round-trip by feeding
replies straight back into the same (real) LobbyClient, so these tests exercise ClientApp's own
decisions with no real sockets or threads."""
from kongfuchess.client.app import ClientApp
from kongfuchess.client.home_screen import CREATE_ROOM, JOIN_ROOM, PLAY
from kongfuchess.client.lobby_client import LobbyClient
from kongfuchess.protocol.messages import (CreateRoomRequest, ErrorFrame, JoinRoomRequest,
                                           ListRoomsRequest, LoginReply, PlayRequest, RoomAssigned,
                                           RoomsList)


class FakeWsClient:
    def __init__(self, lobby, elo=1200, room_id="ROOM1", rooms=()):
        self._lobby = lobby
        self._elo = elo
        self._room_id = room_id
        self._rooms = rooms
        self.started = False
        self.sent = []

    def start(self):
        self.started = True
        self._lobby.on_login_reply(LoginReply(None, "ok", self._elo))

    def send(self, message):
        self.sent.append(message)
        if isinstance(message, ListRoomsRequest):
            self._lobby.on_rooms_list(RoomsList(list(self._rooms)))
        elif isinstance(message, JoinRoomRequest):
            self._lobby.on_room_assigned(RoomAssigned(message.room_id, "black"))
        else:
            self._lobby.on_room_assigned(RoomAssigned(self._room_id, "white"))


class FakeProxy:
    def __init__(self, has_state=True):
        self._has_state = has_state

    def wait_for_state(self, timeout):
        return self._has_state


class FakeGameLoop:
    def __init__(self):
        self.ran = False

    def run(self):
        self.ran = True


class FakeController:
    def __init__(self):
        self.my_color_calls = []

    def set_my_color(self, color):
        self.my_color_calls.append(color)


def _app(ws_client, lobby, action, room_id=None, proxy=None, game_loop=None, controller=None,
         output_fn=None):
    return ClientApp(ws_client, proxy or FakeProxy(), lobby, game_loop or FakeGameLoop(),
                     controller or FakeController(), connect_timeout_ms=100, match_timeout_ms=100,
                     prompt_lobby_action=lambda rooms=None: (action, room_id),
                     output_fn=output_fn or (lambda *_: None))


def test_play_sends_a_play_request_and_reaches_the_game_loop():
    lobby = LobbyClient()
    ws_client = FakeWsClient(lobby)
    game_loop = FakeGameLoop()
    _app(ws_client, lobby, PLAY, game_loop=game_loop).run()
    assert ws_client.started
    assert isinstance(ws_client.sent[-1], PlayRequest)
    assert game_loop.ran


def test_create_room_sends_a_create_request_and_reports_the_room_id():
    lobby = LobbyClient()
    ws_client = FakeWsClient(lobby, room_id="ABCDEF")
    outputs = []
    _app(ws_client, lobby, CREATE_ROOM, output_fn=outputs.append).run()
    assert isinstance(ws_client.sent[-1], CreateRoomRequest)
    assert any("ABCDEF" in str(line) for line in outputs)


def test_join_room_sends_the_typed_room_id_and_gets_seated_black():
    lobby = LobbyClient()
    ws_client = FakeWsClient(lobby)
    _app(ws_client, lobby, JOIN_ROOM, room_id="ABC123").run()
    assert ws_client.sent[-1] == JoinRoomRequest("ABC123")
    assert lobby.color == "black"


def test_a_failed_login_never_reaches_the_lobby_menu_or_the_game_loop():
    lobby = LobbyClient()

    class RejectingWsClient(FakeWsClient):
        def start(self):
            self.started = True
            self._lobby.on_error(ErrorFrame("unauthenticated"))

    ws_client = RejectingWsClient(lobby)
    game_loop = FakeGameLoop()
    _app(ws_client, lobby, PLAY, game_loop=game_loop).run()
    assert ws_client.sent == []
    assert not game_loop.ran


def test_a_match_timeout_reprompts_instead_of_giving_up():
    lobby = LobbyClient()

    class TimeoutOnceWsClient(FakeWsClient):
        def __init__(self, lobby):
            super().__init__(lobby)
            self._first = True

        def send(self, message):
            self.sent.append(message)
            if isinstance(message, ListRoomsRequest):
                self._lobby.on_rooms_list(RoomsList([]))
            elif self._first:
                self._first = False
                self._lobby.on_match_timeout(object())
            else:
                self._lobby.on_room_assigned(RoomAssigned(self._room_id, "white"))

    ws_client = TimeoutOnceWsClient(lobby)
    game_loop = FakeGameLoop()
    _app(ws_client, lobby, PLAY, game_loop=game_loop).run()
    assert len([m for m in ws_client.sent if isinstance(m, PlayRequest)]) == 2
    assert game_loop.ran


def test_joining_a_nonexistent_room_reprompts_instead_of_giving_up():
    lobby = LobbyClient()

    class RejectFirstJoinWsClient(FakeWsClient):
        def __init__(self, lobby):
            super().__init__(lobby)
            self._first = True

        def send(self, message):
            self.sent.append(message)
            if isinstance(message, ListRoomsRequest):
                self._lobby.on_rooms_list(RoomsList([]))
            elif self._first:
                self._first = False
                self._lobby.on_error(ErrorFrame("no_such_room"))
            else:
                self._lobby.on_room_assigned(RoomAssigned(self._room_id, "black"))

    ws_client = RejectFirstJoinWsClient(lobby)
    game_loop = FakeGameLoop()
    _app(ws_client, lobby, JOIN_ROOM, room_id="NOPE", game_loop=game_loop).run()
    assert len([m for m in ws_client.sent if isinstance(m, JoinRoomRequest)]) == 2
    assert game_loop.ran


def test_no_initial_state_from_the_server_never_starts_the_game_loop():
    lobby = LobbyClient()
    ws_client = FakeWsClient(lobby)
    game_loop = FakeGameLoop()
    _app(ws_client, lobby, PLAY, proxy=FakeProxy(has_state=False), game_loop=game_loop).run()
    assert not game_loop.ran


# --- restricting the controller to the seated color ---
def test_being_seated_white_restricts_the_controller_to_white():
    lobby = LobbyClient()
    ws_client = FakeWsClient(lobby)
    controller = FakeController()
    _app(ws_client, lobby, CREATE_ROOM, controller=controller).run()
    assert controller.my_color_calls == ["white"]


def test_being_seated_black_restricts_the_controller_to_black():
    lobby = LobbyClient()
    ws_client = FakeWsClient(lobby)
    controller = FakeController()
    _app(ws_client, lobby, JOIN_ROOM, room_id="ABC123", controller=controller).run()
    assert controller.my_color_calls == ["black"]


def test_a_spectator_restricts_the_controller_to_no_color():
    lobby = LobbyClient()

    class SpectatorWsClient(FakeWsClient):
        def send(self, message):
            self.sent.append(message)
            if isinstance(message, ListRoomsRequest):
                self._lobby.on_rooms_list(RoomsList([]))
            else:
                self._lobby.on_room_assigned(RoomAssigned(self._room_id, None))

    ws_client = SpectatorWsClient(lobby)
    controller = FakeController()
    _app(ws_client, lobby, PLAY, controller=controller).run()
    assert controller.my_color_calls == [None]


def test_a_failed_login_never_touches_the_controller():
    lobby = LobbyClient()

    class RejectingWsClient(FakeWsClient):
        def start(self):
            self.started = True
            self._lobby.on_error(ErrorFrame("unauthenticated"))

    controller = FakeController()
    _app(RejectingWsClient(lobby), lobby, PLAY, controller=controller).run()
    assert controller.my_color_calls == []


# --- the room list (Branch: feat/room-list) -----------------------------------------------------
def test_the_prompt_is_given_the_rooms_the_server_reports():
    lobby = LobbyClient()
    canned = [{"room_id": "ABC123", "white": "alice", "black": None, "spectators": 0}]
    ws_client = FakeWsClient(lobby, rooms=canned)
    seen = []

    def prompt(rooms=None):
        seen.append(rooms)
        return PLAY, None

    ClientApp(ws_client, FakeProxy(), lobby, FakeGameLoop(), FakeController(),
             connect_timeout_ms=100, match_timeout_ms=100, prompt_lobby_action=prompt,
             output_fn=lambda *_: None).run()
    assert seen == [tuple(canned)]


def test_a_room_list_timeout_falls_back_to_an_empty_list_without_failing():
    lobby = LobbyClient()

    class SilentOnListWsClient(FakeWsClient):
        def send(self, message):
            self.sent.append(message)
            if not isinstance(message, ListRoomsRequest):
                super().send(message)   # still answers login/room requests normally

    ws_client = SilentOnListWsClient(lobby)
    game_loop = FakeGameLoop()
    _app(ws_client, lobby, PLAY, game_loop=game_loop).run()
    assert game_loop.ran   # no hang, and the lobby menu still proceeded with an empty list
