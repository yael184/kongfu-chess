# client/app.py
"""The client runtime: start the socket thread, log in, get seated in a room (Play/Create/Join), wait
for the server's first state, then run the blocking OpenCV GameLoop on the main thread.

It owns no game logic and no wiring — composition builds and hands it the socket client, the proxy,
the lobby state and the game loop. The lobby handshake (menu + waiting for the server's reply) happens
here rather than in __main__, because it needs the live connection composition just built. Waiting for
the first StateFrame before starting the loop guarantees the renderer never draws an empty board.
"""
import logging

from kongfuchess.client.home_screen import CREATE_ROOM, JOIN_ROOM, PLAY, prompt_lobby_action
from kongfuchess.protocol.messages import (CreateRoomRequest, JoinRoomRequest, ListRoomsRequest,
                                           PlayRequest)

# One request type per lobby menu choice (client/home_screen.PLAY/CREATE_ROOM/JOIN_ROOM) — the only
# place those two vocabularies (menu action -> wire request) are tied together.
_REQUEST_FOR = {
    PLAY: lambda room_id: PlayRequest(),
    CREATE_ROOM: lambda room_id: CreateRoomRequest(),
    JOIN_ROOM: lambda room_id: JoinRoomRequest(room_id),
}


class ClientApp:
    def __init__(self, ws_client, proxy, lobby_client, game_loop, controller, connect_timeout_ms,
                match_timeout_ms, prompt_lobby_action=prompt_lobby_action, output_fn=print,
                logger=None):
        self._ws_client = ws_client
        self._proxy = proxy
        self._lobby = lobby_client
        self._game_loop = game_loop
        self._controller = controller
        self._timeout = connect_timeout_ms / 1000
        self._match_timeout = match_timeout_ms / 1000
        self._prompt_lobby_action = prompt_lobby_action
        self._output = output_fn
        self._log = logger or logging.getLogger(__name__)

    def run(self):
        self._ws_client.start()
        if not self._log_in():
            return
        if not self._enter_room():
            return
        self._controller.set_my_color(self._lobby.color)
        if not self._proxy.wait_for_state(self._timeout):
            self._log.error("no initial state from the server within %ss — is it running?",
                            self._timeout)
            return
        self._game_loop.run()

    def _log_in(self) -> bool:
        """Block for the server's LoginReply/ErrorFrame. False on a timeout or a rejected login."""
        if not self._lobby.wait_for_login(self._timeout):
            self._log.error("no login reply from the server within %ss — is it running?",
                            self._timeout)
            return False
        if not self._lobby.login_ok:
            self._output(f"Login failed: {self._lobby.last_error}")
            return False
        self._output(f"Logged in (rating {self._lobby.elo})" if self._lobby.elo is not None
                     else "Logged in")
        return True

    def _list_rooms(self):
        """The open rooms right now, for the lobby menu — an empty tuple (never a hang) if the
        server doesn't answer in time."""
        self._lobby.request_rooms()
        self._ws_client.send(ListRoomsRequest())
        if not self._lobby.wait_for_rooms(self._timeout):
            self._log.warning("no room list within %ss; showing none", self._timeout)
            return ()
        return self._lobby.rooms

    def _enter_room(self) -> bool:
        """Menu -> send the matching request -> wait for RoomAssigned, re-prompting on a timed-out
        match or a rejected create/join (e.g. no such room) instead of giving up outright."""
        while True:
            action, room_id = self._prompt_lobby_action(rooms=self._list_rooms())
            self._lobby.request_room()
            self._ws_client.send(_REQUEST_FOR[action](room_id))
            # A "Play" wait spans the server's own matchmaking timeout plus network slack; create/join
            # is answered near-instantly, so the plain connect timeout is enough.
            timeout = self._match_timeout + self._timeout if action == PLAY else self._timeout
            if not self._lobby.wait_for_room(timeout):
                self._log.error("no room assignment within %ss", timeout)
                return False
            if self._lobby.match_timed_out:
                self._output("No opponent found in time — try again.")
                continue
            if self._lobby.last_error is not None:
                self._output(f"Could not join: {self._lobby.last_error}")
                continue
            self._output(f"Room {self._lobby.room_id} — you are "
                         f"{self._lobby.color or 'a spectator'}")
            return True
