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


def prompt_credentials(input_fn=input, password_fn=getpass.getpass, output_fn=print):
    """Ask for a non-empty username and password; return them as a (username, password) tuple."""
    output_fn(_TITLE)
    username = _ask(input_fn, _USERNAME_PROMPT, output_fn, "Username cannot be empty.", strip=True)
    password = _ask(password_fn, _PASSWORD_PROMPT, output_fn, "Password cannot be empty.", strip=False)
    return username, password


def _ask(read_fn, prompt, output_fn, complaint, strip):
    while True:
        value = read_fn(prompt)
        if strip:
            value = value.strip()
        if value:
            return value
        output_fn(complaint)
