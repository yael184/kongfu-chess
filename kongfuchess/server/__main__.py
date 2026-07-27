# server/__main__.py
"""Entry point for the authoritative WebSocket server (`python -m kongfuchess.server [board-file]`).

With no board argument it serves the configured starting position. It only reads config, parses a
board, sets up logging and hands off to the composition root, which builds the whole server. The
first client to connect is seated White, the second Black, and any further clients are spectators.

Like main.py/gui.py this is an entry point, not part of the server layer's internals — it is allowed
to see the composition root and config (the layer-boundary test guards it separately).
"""
import sys
from pathlib import Path

import kongfuchess.config as config
from kongfuchess.composition import app_factory
from kongfuchess.text_io.board_parser import BoardParseError


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cfg = config.load()
    app_factory.configure_logging(cfg.logging, "server")

    board_arg = argv[0] if argv else None
    board_path = Path(board_arg) if board_arg else cfg.assets.default_board
    try:
        board = app_factory.build_board_parser(cfg).parse(board_path.read_text(encoding="utf-8"))
    except BoardParseError as error:
        print(f"ERROR {error.code}")
        sys.exit(0)

    app_factory.build_server_app(board, cfg).run()


if __name__ == "__main__":
    main()
