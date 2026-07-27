"""The shell home screen — a pure function over injected input/password/output, so no real terminal
is needed. It asks for a username and a password."""
from kongfuchess.client.home_screen import prompt_credentials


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
