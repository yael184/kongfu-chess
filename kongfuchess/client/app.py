# client/app.py
"""The client runtime: start the socket thread, wait for the server's first state, then run the
blocking OpenCV GameLoop on the main thread.

It owns no game logic and no wiring — composition builds and hands it the socket client, the proxy and
the game loop. Waiting for the first StateFrame before starting the loop guarantees the renderer never
draws an empty board.
"""
import logging


class ClientApp:
    def __init__(self, ws_client, proxy, game_loop, connect_timeout_ms, logger=None):
        self._ws_client = ws_client
        self._proxy = proxy
        self._game_loop = game_loop
        self._timeout = connect_timeout_ms / 1000
        self._log = logger or logging.getLogger(__name__)

    def run(self):
        self._ws_client.start()
        if not self._proxy.wait_for_state(self._timeout):
            self._log.error("no initial state from the server within %ss — is it running?",
                            self._timeout)
            return
        self._game_loop.run()
