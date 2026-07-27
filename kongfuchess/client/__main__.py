# client/__main__.py
"""Entry point for the lightweight client (`python -m kongfuchess.client [--user NAME]`).

It runs the shell home screen (username login, per the slides), sets up logging, then hands off to the
composition root, which builds the socket client + the OpenCV surface. The board and player colors are
the server's business — the client only renders what it is sent and sends what the player clicks.

Like main.py/gui.py this is an entry point, not part of the client layer's internals — it is allowed
to see the composition root and config (the layer-boundary test guards it separately).
"""
import argparse
import sys

import kongfuchess.config as config
from kongfuchess.client.home_screen import prompt_username
from kongfuchess.composition import app_factory

WINDOW_TITLE = "Kung Fu Chess"


def _parse_args(argv):
    parser = argparse.ArgumentParser(prog="kongfuchess.client", description="Kung Fu Chess client.")
    parser.add_argument("--user", default=None, help="username (otherwise asked on the home screen)")
    return parser.parse_args(argv)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = _parse_args(argv)
    cfg = config.load()
    app_factory.configure_logging(cfg.logging, "client")

    username = args.user if args.user else prompt_username()
    app_factory.build_client_app(cfg, username, WINDOW_TITLE).run()


if __name__ == "__main__":
    main()
