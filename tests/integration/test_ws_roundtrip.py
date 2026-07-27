"""End-to-end over a real WebSocket: a server on an ephemeral port, two real WsClients + proxies (no
GUI). Proves the Phase-2 demo path — server starts, clients connect, the first is White and its move
is validated by the server, and the same resulting state is broadcast to both clients.

The move speed is turned up (ms_per_cell) so the test settles in a fraction of a second."""
import socket
import threading
import time
from dataclasses import replace

import kongfuchess.config as config
from kongfuchess.bus.event_bus import EventBus
from kongfuchess.client.net_bus_adapter import NetBusAdapter
from kongfuchess.client.remote_engine import RemoteEngineProxy
from kongfuchess.client.ws_client import WsClient
from kongfuchess.composition import app_factory
from kongfuchess.model.position import Position


def _free_port():
    with socket.socket() as s:
        s.bind(("localhost", 0))
        return s.getsockname()[1]


def _wait_port(port, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection(("localhost", port), 0.2):
                return True
        except OSError:
            time.sleep(0.05)
    return False


def _until(predicate, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def _make_client(cfg, username, password="pw"):
    proxy = RemoteEngineProxy(cfg.network.command_ack_timeout_ms)
    ws_client = WsClient(cfg.network.ws_url, username, password, proxy, NetBusAdapter(EventBus()),
                         cfg.network.max_message_size)
    proxy.bind_sender(ws_client)
    return ws_client, proxy


def test_two_clients_play_through_the_real_server():
    base = config.load()
    port = _free_port()
    net = replace(base.network, host="localhost", port=port, ws_url=f"ws://localhost:{port}")
    database = replace(base.database, path=":memory:")               # no db file in the repo
    cfg = replace(base, network=net, database=database, ms_per_cell=100, logging=None)  # fast moves

    board = app_factory.build_board_parser(cfg).parse(
        cfg.assets.default_board.read_text(encoding="utf-8"))
    threading.Thread(target=lambda: app_factory.build_server_app(board, cfg).run(),
                     daemon=True).start()
    assert _wait_port(port), "server did not start"

    # First client connects and is seated White; wait for its initial state before the second joins.
    white_ws, white = _make_client(cfg, "alice")
    white_ws.start()
    assert white.wait_for_state(3.0), "white got no initial state"
    assert len(white.snapshot().pieces()) == 32

    black_ws, black = _make_client(cfg, "bob")
    black_ws.start()
    assert black.wait_for_state(3.0), "black got no initial state"

    # White moves a pawn forward; being seated White, the server accepts it.
    ack = white.request_move(Position(6, 4), Position(5, 4))
    assert ack.is_accepted, f"server refused white's move: {ack.reason}"

    # The move settles (~100 ms) and the resulting state reaches BOTH clients.
    def pawn_arrived(proxy):
        piece = proxy.snapshot().piece_at(Position(5, 4))
        return piece is not None and piece.kind.name == "pawn"

    assert _until(lambda: pawn_arrived(white)), "white never saw its pawn arrive"
    assert _until(lambda: pawn_arrived(black)), "black never saw white's pawn move"
