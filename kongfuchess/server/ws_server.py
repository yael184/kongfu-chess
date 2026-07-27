# server/ws_server.py
"""The thin WebSocket transport: accept connections, run one authoritative tick loop, and pump frames
between each socket and the orchestrator. It holds no game logic — a handler only deserializes,
authenticates the very first frame as a login, and forwards decoded commands to the one orchestrator.

Concurrency model (see the orchestrator): a single asyncio loop runs the tick task and every
connection handler, so the synchronous engine calls are serialized without a lock. The tick loop
measures real elapsed time (like the GUI's GameLoop) so the server clock tracks the wall clock.
"""
import asyncio
import logging
import time

import websockets
from websockets.exceptions import ConnectionClosed

from kongfuchess.protocol import codec
from kongfuchess.protocol.errors import ProtocolError, UNAUTHENTICATED
from kongfuchess.protocol.messages import ErrorFrame, LoginRequest


class ServerApp:
    def __init__(self, host, port, orchestrator, max_message_size, tick_interval_ms,
                 clock=time.perf_counter, logger=None):
        self._host = host
        self._port = port
        self._orchestrator = orchestrator
        self._max = max_message_size
        self._tick_ms = tick_interval_ms
        self._clock = clock
        self._log = logger or logging.getLogger(__name__)

    def run(self):
        """Block, serving forever (the process entry point)."""
        asyncio.run(self.serve())

    async def serve(self):
        self._log.info("server listening on ws://%s:%s", self._host, self._port)
        async with websockets.serve(self._handle, self._host, self._port, max_size=self._max):
            await self._tick_loop()

    async def _tick_loop(self):
        last = self._clock()
        while True:
            await asyncio.sleep(self._tick_ms / 1000)
            now = self._clock()
            dt_ms = int((now - last) * 1000)
            last = now
            if dt_ms > 0:
                self._orchestrator.tick(dt_ms)
            await self._orchestrator.broadcast_state()
            await self._orchestrator.flush_events()

    async def _handle(self, websocket):
        session = None
        try:
            session = await self._login(websocket)
            if session is None:
                return
            async for raw in websocket:
                await self._dispatch(session, raw)
        except ConnectionClosed:
            pass
        finally:
            if session is not None:
                await self._orchestrator.unregister(session)

    async def _login(self, websocket):
        """The first frame must be a LoginRequest; anything else is rejected unauthenticated."""
        raw = await websocket.recv()
        try:
            message = codec.decode(raw, self._max)
        except ProtocolError as error:
            await websocket.send(codec.encode(ErrorFrame(error.code)))
            return None
        if not isinstance(message, LoginRequest):
            await websocket.send(codec.encode(ErrorFrame(UNAUTHENTICATED)))
            return None
        return await self._orchestrator.register(websocket, message.username, message.password)

    async def _dispatch(self, session, raw):
        try:
            message = codec.decode(raw, self._max)
        except ProtocolError as error:
            await session.send(codec.encode(ErrorFrame(error.code)))
            return
        await self._orchestrator.handle(session, message)
