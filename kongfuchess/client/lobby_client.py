# client/lobby_client.py
"""The client's pre-game state: whether login succeeded (and at what rating), and the outcome of a
Play/Create/Join request (a room + color, a match timeout, or an error). Plain state with two
threading.Events so the render/lobby thread can block-wait on the socket thread's replies — the same
bridge shape as RemoteEngineProxy, just for the lobby handshake instead of live game state.
"""
import threading


class LobbyClient:
    def __init__(self):
        self._login_event = threading.Event()
        self._room_event = threading.Event()
        self._rooms_event = threading.Event()
        self.login_ok = None
        self.elo = None
        self.room_id = None
        self.color = None
        self.roster = {"white": None, "black": None}
        self.match_timed_out = False
        self.last_error = None
        self.rooms = ()

    # --- inbound, called on the socket thread ------------------------------------------------
    def on_login_reply(self, message):
        self.login_ok = True
        self.elo = message.elo
        self._login_event.set()

    def on_room_assigned(self, message):
        self.room_id = message.room_id
        self.color = message.color
        self._room_event.set()

    def on_match_timeout(self, message):
        self.match_timed_out = True
        self._room_event.set()

    def on_room_roster(self, message):
        """Not part of the login/room handshake — no Event to wake, the panel just reads whatever
        is current each frame (the same pull style as the score/moves-log observers)."""
        self.roster = {"white": message.white, "black": message.black}

    def on_error(self, message):
        self.last_error = message.code
        if not self._login_event.is_set():
            self.login_ok = False
            self._login_event.set()
        else:
            self._room_event.set()

    def on_rooms_list(self, message):
        self.rooms = tuple(message.rooms)
        self._rooms_event.set()

    # --- outbound-side waits, called on the main/lobby thread --------------------------------
    def wait_for_login(self, timeout_s) -> bool:
        return self._login_event.wait(timeout_s)

    def request_room(self):
        """Call right before sending a Play/Create/Join request, to reset the wait for its reply."""
        self.match_timed_out = False
        self.last_error = None
        self._room_event.clear()

    def wait_for_room(self, timeout_s) -> bool:
        return self._room_event.wait(timeout_s)

    def request_rooms(self):
        """Call right before sending a ListRoomsRequest, to reset the wait for its reply."""
        self._rooms_event.clear()

    def wait_for_rooms(self, timeout_s) -> bool:
        return self._rooms_event.wait(timeout_s)
