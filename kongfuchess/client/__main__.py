# client/__main__.py
"""Entry point for the lightweight client (`python -m kongfuchess.client`).

It runs the shell home screen (username + password login, per the slides), sets up logging, then hands
off to the composition root, which builds the socket client + the OpenCV surface. The board and player
colors are the server's business — the client only renders what it is sent and sends what it clicks.

Like main.py/gui.py this is an entry point, not part of the client layer's internals — it is allowed
to see the composition root and config (the layer-boundary test guards it separately).
"""
import kongfuchess.config as config
from kongfuchess.client.home_screen import prompt_credentials
from kongfuchess.composition import app_factory

WINDOW_TITLE = "Kung Fu Chess"


def main():
    cfg = config.load()
    app_factory.configure_logging(cfg.logging, "client")

    username, password = prompt_credentials()
    app_factory.build_client_app(cfg, username, password, WINDOW_TITLE).run()


if __name__ == "__main__":
    main()
