# server/rooms/room_manager.py
"""Custom rooms: an opaque id, generated fresh per room, mapping to its own GameOrchestrator.

`game_factory(room_id) -> GameOrchestrator` is injected (composition builds a fresh board + engine +
bus per room), so this class knows nothing about chess — only id generation and a dict. `id_generator`
is injectable too, so tests get deterministic ids instead of real randomness.
"""
import random


class Room:
    """A created room: its id and the GameOrchestrator running inside it."""

    def __init__(self, room_id, orchestrator):
        self.id = room_id
        self.orchestrator = orchestrator


class RoomManager:
    def __init__(self, id_length, id_alphabet, game_factory, id_generator=None):
        self._length = id_length
        self._alphabet = id_alphabet
        self._game_factory = game_factory
        self._id_generator = id_generator or self._random_id
        self._rooms = {}

    def create_room(self) -> Room:
        """Create a fresh room with a unique id and its own orchestrator, and return it."""
        room_id = self._unique_id()
        room = Room(room_id, self._game_factory(room_id))
        self._rooms[room_id] = room
        return room

    def get(self, room_id):
        return self._rooms.get(room_id)

    def rooms(self):
        """Every room currently open, for a caller that ticks/broadcasts all of them."""
        return tuple(self._rooms.values())

    def _unique_id(self):
        room_id = self._id_generator()
        while room_id in self._rooms:
            room_id = self._id_generator()
        return room_id

    def _random_id(self):
        return "".join(random.choices(self._alphabet, k=self._length))
