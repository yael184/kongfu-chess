# client/home_screen.py
"""The command-line home screen (the slides: "login in a shell, not via GUI").

Phase 2 asks only for a username, for presentation. Kept a pure function over injected input/output
callables so it is testable without a real terminal and so a later step (username + password) extends
it in one place. It performs no networking — it just returns the name the caller logs in with.
"""
_TITLE = "=== Kung Fu Chess ==="
_PROMPT = "Enter username: "


def prompt_username(input_fn=input, output_fn=print) -> str:
    """Ask for a non-empty username and return it (stripped). Re-asks on blank input."""
    output_fn(_TITLE)
    while True:
        name = input_fn(_PROMPT).strip()
        if name:
            return name
        output_fn("Username cannot be empty.")
