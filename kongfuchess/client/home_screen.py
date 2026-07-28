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
_ROOM_PROMPT_WITH_LIST = "Room number to join, or type a room ID: "
_NO_OPEN_ROOMS = "(No open rooms right now.)"
_OPEN_ROOMS_HEADER = "Open rooms:"
_EMPTY_SEAT = "(empty)"
_FULL_LABEL = "FULL "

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


def prompt_lobby_action(input_fn=input, output_fn=print, rooms=()):
    """Ask how to start playing; return (action, room_id) with room_id set only for JOIN_ROOM.

    A numbered menu rather than a Windows popup — consistent with the shell-only login above.
    `rooms` (each a {"room_id", "white", "black", "spectators"} dict, as ClientApp fetches fresh
    before every prompt) is shown before the menu so "Join a room" is a pick, not a guess; with the
    default empty tuple this behaves exactly as before.
    """
    output_fn(_LOBBY_MENU)
    _print_rooms(rooms, output_fn)
    while True:
        choice = input_fn(_LOBBY_PROMPT).strip()
        if choice == "1":
            return PLAY, None
        if choice == "2":
            return CREATE_ROOM, None
        if choice == "3":
            return JOIN_ROOM, _choose_room_id(rooms, input_fn, output_fn)
        output_fn("Please enter 1, 2, or 3.")


def _print_rooms(rooms, output_fn):
    if not rooms:
        output_fn(_NO_OPEN_ROOMS)
        return
    output_fn(_OPEN_ROOMS_HEADER)
    for index, room in enumerate(rooms, start=1):
        output_fn(f"  {index}) {_room_line(room)}")


def _room_line(room) -> str:
    white = room["white"] or _EMPTY_SEAT
    black = room["black"] or _EMPTY_SEAT
    full = _FULL_LABEL if room["white"] and room["black"] else ""
    return (f"{room['room_id']} — {full}white: {white}, black: {black}, "
           f"{room['spectators']} watching")


def _choose_room_id(rooms, input_fn, output_fn) -> str:
    """A typed id (upper-cased, the original behavior) or a list number resolved to that room's id."""
    prompt = _ROOM_PROMPT_WITH_LIST if rooms else _ROOM_ID_PROMPT
    typed = _ask(input_fn, prompt, output_fn, "Room ID cannot be empty.", strip=True)
    if typed.isdigit():
        index = int(typed)
        if 1 <= index <= len(rooms):
            return rooms[index - 1]["room_id"]
    return typed.upper()


def _ask(read_fn, prompt, output_fn, complaint, strip):
    while True:
        value = read_fn(prompt)
        if strip:
            value = value.strip()
        if value:
            return value
        output_fn(complaint)
