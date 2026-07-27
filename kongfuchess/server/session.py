# server/session.py
"""One connected client, behind an opaque id (encapsulation: the transport hands out a token, never a
raw socket, and never lets game code reach into connection internals).

A session pairs a player's identity (username, assigned color) with the connection to send frames on.
`color` is "white"/"black" for the two seated players and None for a spectator. `send` is the single
outbound path — the orchestrator writes already-encoded frames through it and knows nothing about the
socket underneath.
"""
import uuid


class Session:
    def __init__(self, connection, username, color=None):
        self.id = uuid.uuid4().hex
        self.connection = connection
        self.username = username
        self.color = color

    @property
    def is_spectator(self) -> bool:
        return self.color is None

    async def send(self, text):
        await self.connection.send(text)
