"""LobbyClient: the client's pre-game state, updated from the socket thread and waited on from the
main/lobby thread — see client/lobby_client.py."""
from kongfuchess.client.lobby_client import LobbyClient
from kongfuchess.protocol.messages import ErrorFrame, LoginReply, RoomAssigned, RoomRoster, RoomsList


def test_login_reply_records_success_and_the_rating():
    lobby = LobbyClient()
    lobby.on_login_reply(LoginReply(None, "logged in", 1300))
    assert lobby.login_ok is True and lobby.elo == 1300
    assert lobby.wait_for_login(0) is True


def test_room_assigned_records_the_room_and_color():
    lobby = LobbyClient()
    lobby.on_room_assigned(RoomAssigned("ABC123", "black"))
    assert lobby.room_id == "ABC123" and lobby.color == "black"
    assert lobby.wait_for_room(0) is True


def test_match_timeout_wakes_the_room_wait_without_a_room():
    lobby = LobbyClient()
    lobby.on_match_timeout(object())
    assert lobby.match_timed_out is True
    assert lobby.room_id is None
    assert lobby.wait_for_room(0) is True


def test_an_error_before_login_fails_the_login_wait():
    lobby = LobbyClient()
    lobby.on_error(ErrorFrame("unauthenticated"))
    assert lobby.login_ok is False and lobby.last_error == "unauthenticated"
    assert lobby.wait_for_login(0) is True


def test_an_error_after_login_fails_the_room_wait_instead():
    lobby = LobbyClient()
    lobby.on_login_reply(LoginReply(None, "logged in", 1200))
    lobby.on_error(ErrorFrame("no_such_room"))
    assert lobby.last_error == "no_such_room"
    assert lobby.wait_for_room(0) is True


def test_room_roster_records_both_seats():
    lobby = LobbyClient()
    lobby.on_room_roster(RoomRoster("alice", None))
    assert lobby.roster == {"white": "alice", "black": None}


def test_request_room_resets_state_for_a_fresh_attempt():
    lobby = LobbyClient()
    lobby.on_match_timeout(object())
    lobby.request_room()
    assert lobby.match_timed_out is False
    assert lobby.last_error is None
    assert lobby.wait_for_room(0) is False   # the event was cleared; nothing has replied yet


def test_rooms_list_records_the_rooms_and_wakes_the_wait():
    lobby = LobbyClient()
    canned = [{"room_id": "ABC123", "white": "alice", "black": None, "spectators": 0}]
    lobby.on_rooms_list(RoomsList(canned))
    assert lobby.rooms == tuple(canned)
    assert lobby.wait_for_rooms(0) is True


def test_request_rooms_resets_state_for_a_fresh_attempt():
    lobby = LobbyClient()
    lobby.on_rooms_list(RoomsList([{"room_id": "ABC123"}]))
    lobby.request_rooms()
    assert lobby.wait_for_rooms(0) is False   # the event was cleared; nothing has replied yet
    assert lobby.rooms == ({"room_id": "ABC123"},)   # the stale list stays until a fresh reply
