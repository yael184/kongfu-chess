"""The shell home screen — a pure function over injected input/password/output, so no real terminal
is needed. It asks for a username and a password, and (once logged in) how to start playing."""
from kongfuchess.client.home_screen import CREATE_ROOM, JOIN_ROOM, PLAY, prompt_credentials, prompt_lobby_action


def test_returns_the_entered_credentials():
    creds = prompt_credentials(input_fn=lambda prompt: "alice",
                               password_fn=lambda prompt: "s3cret",
                               output_fn=lambda *_: None)
    assert creds == ("alice", "s3cret")


def test_strips_the_username_but_leaves_the_password_verbatim():
    creds = prompt_credentials(input_fn=lambda prompt: "  alice  ",
                               password_fn=lambda prompt: " pw ",
                               output_fn=lambda *_: None)
    assert creds == ("alice", " pw ")


def test_reasks_until_both_are_non_blank():
    usernames = iter(["", "alice"])
    passwords = iter(["", "pw"])
    outputs = []
    creds = prompt_credentials(input_fn=lambda prompt: next(usernames),
                               password_fn=lambda prompt: next(passwords),
                               output_fn=outputs.append)
    assert creds == ("alice", "pw")
    assert any("empty" in str(line).lower() for line in outputs)   # it explained the re-ask


def test_choice_1_means_play():
    action, room_id = prompt_lobby_action(input_fn=lambda prompt: "1", output_fn=lambda *_: None)
    assert (action, room_id) == (PLAY, None)


def test_choice_2_means_create_a_room():
    action, room_id = prompt_lobby_action(input_fn=lambda prompt: "2", output_fn=lambda *_: None)
    assert (action, room_id) == (CREATE_ROOM, None)


def test_choice_3_asks_for_and_uppercases_the_room_id():
    inputs = iter(["3", "  abc123  "])
    action, room_id = prompt_lobby_action(input_fn=lambda prompt: next(inputs),
                                          output_fn=lambda *_: None)
    assert (action, room_id) == (JOIN_ROOM, "ABC123")


def test_an_invalid_choice_reasks():
    inputs = iter(["9", "1"])
    outputs = []
    action, room_id = prompt_lobby_action(input_fn=lambda prompt: next(inputs),
                                          output_fn=outputs.append)
    assert (action, room_id) == (PLAY, None)
    assert any("1, 2, or 3" in str(line) for line in outputs)
