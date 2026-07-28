"""Custom rooms: id generation + a dict, with the game itself injected — see
server/rooms/room_manager.py. `FakeOrchestrator` stands in for a real GameOrchestrator since id
bookkeeping is all this class does."""
from kongfuchess.server.rooms.room_manager import RoomManager


class FakeOrchestrator:
    def __init__(self, room_id):
        self.room_id = room_id


def test_create_room_builds_a_fresh_orchestrator_via_the_injected_factory():
    rm = RoomManager(6, "ABC123", FakeOrchestrator)
    room = rm.create_room()
    assert room.orchestrator.room_id == room.id
    assert rm.get(room.id) is room


def test_get_returns_none_for_an_unknown_id():
    rm = RoomManager(6, "ABC123", FakeOrchestrator)
    assert rm.get("NOPE") is None


def test_rooms_lists_every_open_room():
    rm = RoomManager(6, "ABC123", FakeOrchestrator)
    a = rm.create_room()
    b = rm.create_room()
    assert set(rm.rooms()) == {a, b}


def test_a_colliding_generated_id_is_retried():
    ids = iter(["DUP", "DUP", "UNIQUE"])
    rm = RoomManager(6, "ABC123", FakeOrchestrator, id_generator=lambda: next(ids))
    first = rm.create_room()
    second = rm.create_room()
    assert first.id == "DUP" and second.id == "UNIQUE"
