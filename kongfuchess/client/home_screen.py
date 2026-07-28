# client/home_screen.py
"""The command-line home screen (the slides: "login in a shell, not via GUI").

Asks for a username and a password (the server authenticates them against its database — a first-seen
username is registered). Kept a pure function over injected input/password/output callables so it is
testable without a real terminal; the password is read through getpass so it is not echoed. It does no
networking — it just returns the credentials the client logs in with.
"""
import getpass

_TITLE = "=== Kung Fu Chess ==="
_USERNAME_PROMPT = "Username: "
_PASSWORD_PROMPT = "Password: "

_LOBBY_MENU = (
    "=== Lobby ===\n"
    "1) Play — find an opponent near your rating\n"
    "2) Create a room\n"
    "3) Join a room"
)
_LOBBY_PROMPT = "Choice [1-3]: "
_ROOM_ID_PROMPT = "Room ID: "

# The three actions prompt_lobby_action can return, each a (action, room_id) pair.
PLAY = "play"
CREATE_ROOM = "create"
JOIN_ROOM = "join"


def prompt_credentials(input_fn=input, password_fn=getpass.getpass, output_fn=print):
    """Ask for a non-empty username and password; return them as a (username, password) tuple."""
    output_fn(_TITLE)
    username = _ask(input_fn, _USERNAME_PROMPT, output_fn, "Username cannot be empty.", strip=True)
    password = _ask(password_fn, _PASSWORD_PROMPT, output_fn, "Password cannot be empty.", strip=False)
    return username, password


def prompt_lobby_action(input_fn=input, output_fn=print):
    """Ask how to start playing; return (action, room_id) with room_id set only for JOIN_ROOM.

    A numbered menu rather than a Windows popup — consistent with the shell-only login above; the
    room id the player types is upper-cased to match the server's generated ids.
    """
    output_fn(_LOBBY_MENU)
    while True:
        choice = input_fn(_LOBBY_PROMPT).strip()
        if choice == "1":
            return PLAY, None
        if choice == "2":
            return CREATE_ROOM, None
        if choice == "3":
            room_id = _ask(input_fn, _ROOM_ID_PROMPT, output_fn, "Room ID cannot be empty.",
                          strip=True)
            return JOIN_ROOM, room_id.upper()
        output_fn("Please enter 1, 2, or 3.")


def _ask(read_fn, prompt, output_fn, complaint, strip):
    while True:
        value = read_fn(prompt)
        if strip:
            value = value.strip()
        if value:
            return value
        output_fn(complaint)
