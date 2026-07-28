# client/ws_client.py
"""The client's socket side, run on a daemon thread with its own asyncio loop (the render thread owns
the main thread and the blocking OpenCV loop, so the socket cannot share it).

Inbound: each decoded frame is routed to the proxy (state / move-ack / legal reply), the bus adapter
(forwarded events), or the lobby client (login reply / room assigned / match timeout / error — the
pre-game handshake). Outbound: `send` is called from the render thread and hops onto the socket loop
via run_coroutine_threadsafe. The proxy's atomic state swap is what keeps the two threads consistent
without locks.
"""
import asyncio
import logging
import threading

import websockets

from kongfuchess.protocol import codec
from kongfuchess.protocol.errors import ProtocolError
from kongfuchess.protocol.messages import (ErrorFrame, EventFrame, LegalMovesReply, LoginReply,
                                           LoginRequest, MatchTimeout, MoveAck, RoomAssigned,
                                           RoomRoster, RoomsList, StateFrame)


class WsClient:
    def __init__(self, ws_url, username, password, proxy, bus_adapter, lobby_client,
                max_message_size, logger=None):
        self._url = ws_url
        self._username = username
        self._password = password
        self._proxy = proxy
        self._adapter = bus_adapter
        self._lobby = lobby_client
        self._max = max_message_size
        self._log = logger or logging.getLogger(__name__)
        self._loop = None
        self._ws = None
        self._thread = None
        self._routes = {
            StateFrame: lambda m: self._proxy.apply_state(m.state),
            MoveAck: lambda m: self._proxy.on_ack(m),
            LegalMovesReply: lambda m: self._proxy.on_legal_reply(m.cell, m.destinations),
            EventFrame: lambda m: self._adapter.handle(m),
            LoginReply: self._lobby.on_login_reply,
            RoomAssigned: self._lobby.on_room_assigned,
            MatchTimeout: self._lobby.on_match_timeout,
            RoomRoster: self._lobby.on_room_roster,
            RoomsList: self._lobby.on_rooms_list,
            ErrorFrame: self._lobby.on_error,
        }

    def start(self):
        """Launch the socket loop on a daemon thread and return immediately."""
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)
        self._thread.start()

    def send(self, message):
        """Thread-safe outbound: schedule the encoded frame on the socket loop. Fire-and-forget."""
        if self._loop is None or self._ws is None:
            self._log.warning("socket not ready; dropping %s", type(message).__name__)
            return
        asyncio.run_coroutine_threadsafe(self._ws.send(codec.encode(message)), self._loop)

    async def _main(self):
        self._loop = asyncio.get_running_loop()
        try:
            async with websockets.connect(self._url, max_size=self._max) as ws:
                self._ws = ws
                self._log.info("connected to %s as %s", self._url, self._username)
                await ws.send(codec.encode(LoginRequest(self._username, self._password)))
                async for raw in ws:
                    self._route(raw)
        except OSError as error:
            self._log.error("connection failed: %s", error)

    def _route(self, raw):
        try:
            message = codec.decode(raw, self._max)
        except ProtocolError as error:
            self._log.warning("dropping bad frame: %s", error.code)
            return
        handler = self._routes.get(type(message))
        if handler is not None:
            handler(message)
