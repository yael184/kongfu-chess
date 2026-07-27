"""The shell home screen — a pure function over injected input/output, so no real terminal is
needed. Phase 2 asks for a username only."""
from kongfuchess.client.home_screen import prompt_username


def test_returns_the_entered_username():
    name = prompt_username(input_fn=lambda prompt: "alice", output_fn=lambda *_: None)
    assert name == "alice"


def test_strips_surrounding_whitespace():
    name = prompt_username(input_fn=lambda prompt: "  bob  ", output_fn=lambda *_: None)
    assert name == "bob"


def test_reasks_until_a_non_blank_name_is_given():
    answers = iter(["", "   ", "carol"])
    outputs = []
    name = prompt_username(input_fn=lambda prompt: next(answers), output_fn=outputs.append)
    assert name == "carol"
    assert any("empty" in str(line).lower() for line in outputs)   # it told the user why it re-asked
