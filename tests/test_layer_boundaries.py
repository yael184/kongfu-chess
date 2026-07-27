# tests/test_layer_boundaries.py
"""Guards the layering itself.

Decoupling is easy to achieve once and easy to lose silently: one convenient import re-couples two
layers and nothing fails. This test reads every module's imports and checks them against the
dependency edges the architecture allows, so a leak breaks the build instead of rotting quietly.

The rules that matter, in the language of the design:
  - `realtime/` must not import `rules/`. What an arrival *means* is a rules decision; the arbiter
    only owns time. This is the edge that used to exist and must never come back.
  - `engine/`, `input/`, `text_io/` name no other layer either — they get their collaborators
    injected.
  - `model/` depends on nobody: it is the core.
  - only `composition/` (and main.py) may see across layers, because wiring is its entire job.
  - only `composition/` and main.py may read `config`; every other layer takes values injected.
"""
import ast
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Source now lives in the kongfuchess/ package; imports are namespaced as kongfuchess.<layer>.<...>.
SRC = ROOT / "kongfuchess"
PACKAGE = "kongfuchess"

# The layers, and the project modules each is allowed to import. A layer may always import itself.
ALLOWED_IMPORTS = {
    "model": {"model"},
    # The bus is neutral — a pub/sub channel and its plain-data events. It imports nobody, like the
    # model, so the engine (publisher) and any surface (subscriber) can both depend on it.
    "bus": {"bus"},
    "rules": {"model", "rules"},
    "realtime": {"model", "realtime"},
    # The engine is the single publish point, so it may name the bus and its events.
    "engine": {"model", "engine", "bus"},
    "input": {"model", "input"},
    "text_io": {"model", "text_io"},
    "texttests": {"texttests"},
    # The wire protocol: the shared message/state (de)serialization. Neutral like the bus — both the
    # server and the client import it. It reconstructs model objects and bus events, so it names those.
    "protocol": {"protocol", "model", "bus"},
    # Persistence: the SQLite user store + password hashing. Self-contained — it stores and fetches,
    # it decides nothing, and it names no other layer.
    "persistence": {"persistence"},
    # The server owns transport + orchestration + authentication. It drives a GameEngine handed to it
    # (built by composition, injected), so it names neither engine nor rules nor realtime.
    "server": {"server", "model", "protocol", "bus", "persistence"},
    # The client renders server state through a proxy that satisfies the engine interface; it holds
    # no chess and no engine — only the model types it rebuilds, the protocol and the bus.
    "client": {"client", "model", "protocol", "bus"},
    # The view reads the model (piece kinds/colors/states) and draws; it holds no chess and no
    # timing, gets its engine and controller injected, and never reads config.
    "view": {"model", "view"},
    # The composition root exists precisely to know everyone.
    "composition": {"composition", "config", "bus", "client", "engine", "input", "model", "protocol",
                    "persistence", "realtime", "rules", "server", "text_io", "texttests", "view"},
}
MAIN_ALLOWED = {"composition", "config", "text_io", "texttests"}
# The server/client entry points (server/__main__.py, client/__main__.py) are entry points like
# main.py, not layer internals: they wire via composition and read config. The client entry also
# calls its own home screen; the server entry translates board-parse errors.
SERVER_ENTRY_ALLOWED = {"composition", "config", "text_io"}
CLIENT_ENTRY_ALLOWED = {"composition", "config", "client"}

PROJECT_MODULES = set(ALLOWED_IMPORTS) | {"config", "main"}


def _layer_of(dotted):
    """The project layer a dotted import names, e.g. kongfuchess.model.board -> 'model'.

    Everything lives under the kongfuchess package, so the layer is the component after it.
    """
    parts = dotted.split(".")
    if parts[0] != PACKAGE or len(parts) < 2:
        return None
    return parts[1]


def imported_project_modules(path):
    """The project (non-stdlib) layers a source file imports."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(_layer_of(alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(_layer_of(node.module))
    return (imported - {None}) & PROJECT_MODULES


def source_files(layer):
    # Recursive: layers may have subpackages (e.g. view/rendering, view/sprites).
    # __init__.py and __main__.py are excluded: package markers and entry points are checked
    # separately (an entry point wires via composition, which a layer's internals may not).
    return sorted(p for p in (SRC / layer).rglob("*.py")
                  if p.name not in ("__init__.py", "__main__.py"))


@pytest.mark.parametrize("layer", sorted(ALLOWED_IMPORTS))
def test_layer_only_imports_what_it_is_allowed_to(layer):
    allowed = ALLOWED_IMPORTS[layer]
    for path in source_files(layer):
        forbidden = imported_project_modules(path) - allowed
        assert not forbidden, (
            f"{path.relative_to(ROOT)} imports {sorted(forbidden)}, which {layer}/ may not depend "
            f"on. Depend on an abstraction and have composition/app_factory inject it."
        )


def identifiers(path):
    """Every name the code actually uses — prose in docstrings and comments does not count."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


# Chess vocabulary the time model is not allowed to speak.
CHESS_VOCABULARY = {"KING", "QUEEN", "ROOK", "BISHOP", "KNIGHT", "PAWN",
                    "PieceKind", "promotion_kind", "king_captured"}


def test_realtime_does_not_know_what_a_king_is():
    """The headline invariant: the time model holds no chess.

    It may not import the rules, and its code may not name a piece kind, a promotion or a king —
    those are outcomes, and it only owns timing. It states the situation to the injected rule set
    and applies the effects it gets back.
    """
    for path in source_files("realtime"):
        assert "rules" not in imported_project_modules(path), (
            f"{path.name} imports rules/: changing the game's rules would force an edit here."
        )
        spoken = identifiers(path) & CHESS_VOCABULARY
        assert not spoken, (
            f"{path.name} names {sorted(spoken)} in its code: that is a rules decision, not a "
            f"timing one. Ask the injected rule set instead."
        )


def test_only_the_composition_root_reads_config():
    """Every other layer is handed its values. config is not ambient state to reach into."""
    for layer in ALLOWED_IMPORTS:
        if layer == "composition":
            continue
        for path in source_files(layer):
            assert "config" not in imported_project_modules(path), (
                f"{path.relative_to(ROOT)} imports config directly. Inject the value instead."
            )


def test_main_only_talks_to_the_composition_root():
    forbidden = imported_project_modules(SRC / "main.py") - MAIN_ALLOWED
    assert not forbidden, f"main.py imports {sorted(forbidden)}; it should wire via composition/."


def test_server_entry_only_talks_to_the_composition_root():
    forbidden = imported_project_modules(SRC / "server" / "__main__.py") - SERVER_ENTRY_ALLOWED
    assert not forbidden, (
        f"server/__main__.py imports {sorted(forbidden)}; it should wire via composition/."
    )


def test_client_entry_only_talks_to_the_composition_root():
    forbidden = imported_project_modules(SRC / "client" / "__main__.py") - CLIENT_ENTRY_ALLOWED
    assert not forbidden, (
        f"client/__main__.py imports {sorted(forbidden)}; it should wire via composition/."
    )
