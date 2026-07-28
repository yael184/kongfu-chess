# composition/app_factory.py
"""The composition root: the one place that names concrete classes and wires them together.

Every other module depends only on the abstractions it is handed. That is what makes the layers
swappable — to run a different rule set, a different time model, a different board representation
or a different surface, you change the wiring here and nothing else. If classes from two different
layers appear in an import list anywhere outside this package, the decoupling has sprung a leak
(tests/test_layer_boundaries.py guards that).

Note what is *not* here: any list of pieces. Which pieces exist, how they move, how they are
spelled and what wins the game all come from the config, so adding a piece reaches neither this
file nor any other.
"""
import logging
from pathlib import Path

from kongfuchess.bus.event_bus import EventBus
from kongfuchess.bus.events import (CaptureResolved, GameEnded, GameStarted, MoveResolved,
                                    PromotionResolved)
from kongfuchess.client.app import ClientApp
from kongfuchess.client.lobby_client import LobbyClient
from kongfuchess.client.net_bus_adapter import NetBusAdapter
from kongfuchess.client.remote_engine import RemoteEngineProxy
from kongfuchess.client.ws_client import WsClient
from kongfuchess.engine.game_engine import GameEngine
from kongfuchess.engine.settlement_detector import SettlementDetector
from kongfuchess.input.board_mapper import BoardMapper
from kongfuchess.persistence.users_repo import UsersRepo
from kongfuchess.server.auth.auth_service import AuthService
from kongfuchess.server.game_orchestrator import GameOrchestrator
from kongfuchess.server.lobby import Lobby
from kongfuchess.server.matchmaking.matchmaker import Matchmaker
from kongfuchess.server.rooms.room_manager import RoomManager
from kongfuchess.server.ws_server import ServerApp
from kongfuchess.input.controller import Controller
from kongfuchess.model.effects import EffectApplier
from kongfuchess.model.game_state import GameState
from kongfuchess.model.piece import Color, PieceKind, PieceState
from kongfuchess.realtime.collision_resolver import CollisionResolver
from kongfuchess.realtime.real_time_arbiter import RealTimeArbiter
from kongfuchess.rules.rule_factory import build_rule_set
from kongfuchess.text_io.board_parser import BoardParser
from kongfuchess.text_io.board_printer import BoardPrinter
from kongfuchess.text_io.piece_factory import PieceFactory
from kongfuchess.text_io.token_codec import codec_for
from kongfuchess.texttests.commands import duration_command, pixel_command, print_board_command
from kongfuchess.texttests.script_runner import ScriptRunner
from kongfuchess.view.events.observers.animation_observer import AnimationObserver
from kongfuchess.view.events.observers.moves_log_observer import MovesLogObserver
from kongfuchess.view.events.observers.score_observer import ScoreObserver
from kongfuchess.view.events.observers.sound_observer import SoundObserver
from kongfuchess.view.events.sinks import LoggingSink
from kongfuchess.view.game_loop import GameLoop
from kongfuchess.view.img import Img
from kongfuchess.view.rendering.board_renderer import BoardRenderer
from kongfuchess.view.rendering.board_scene import BoardScene
from kongfuchess.view.rendering.cv2_renderer import Cv2Renderer
from kongfuchess.view.rendering.move_feedback import MoveFeedback
from kongfuchess.view.rendering.overlay_renderer import OverlayRenderer
from kongfuchess.view.rendering.panel_renderer import PanelRenderer
from kongfuchess.view.rendering.piece_renderer import PieceRenderer
from kongfuchess.view.sprites.sprite_library import SpriteLibrary


def build_codec(cfg):
    """The token <-> piece codec for the configured pieces and empty cell."""
    return codec_for(cfg.pieces, cfg.empty_token)


def build_board_parser(cfg) -> BoardParser:
    """The text -> model.Board converter for the configured text format."""
    return BoardParser(PieceFactory(), build_codec(cfg))


def build_printer(cfg) -> BoardPrinter:
    """The model -> text renderer for the configured text format."""
    return BoardPrinter(build_codec(cfg))


def build_rules(cfg):
    """The rules in play — how each piece moves, what an arrival does, and what wins.

    This is the swap point for a different game: a variant, a custom ruleset, or plain
    non-real-time chess is a different rule set built here, and no other layer notices.
    """
    return build_rule_set(cfg.pieces)


def build_speed_for(cfg):
    """A per-piece 'ms to cross one cell' lookup for the arbiter, from the configured speeds.

    Pieces that name their own ms_per_cell (the drone) get it; everyone else falls back to the global
    speed. This is the one place a piece's kind is turned into a duration — the arbiter is handed a
    plain piece -> ms function and never learns what kind a piece is.
    """
    per_piece = {PieceKind(spec.name): spec.ms_per_cell
                 for spec in cfg.pieces if spec.ms_per_cell is not None}
    return lambda piece: per_piece.get(piece.kind, cfg.ms_per_cell)


def build_engine(board, cfg, rules=None, bus=None) -> GameEngine:
    """The game itself: state + the real-time model + the rules.

    The arbiter is handed the same rule set, because it must ask what an arrival means; that is the
    only thing it ever asks about chess.

    When a bus is supplied, the engine is also given a settlement detector (built from the configured
    piece symbols) so it becomes the single publish point for move/capture/promotion + start/end
    events. With no bus the engine publishes nothing — the text surface and most tests pass none.
    """
    rules = rules if rules is not None else build_rules(cfg)
    arbiter = RealTimeArbiter(
        rules=rules,
        effect_applier=EffectApplier(),
        ms_per_cell=cfg.ms_per_cell,
        jump_duration_ms=cfg.jump_duration_ms,
        long_rest_ms=cfg.long_rest_ms,
        short_rest_ms=cfg.short_rest_ms,
        collision_resolver=CollisionResolver(rules, EffectApplier()),
        speed_for=build_speed_for(cfg),
    )
    detector = None
    if bus is not None:
        detector = SettlementDetector(bus, {spec.name: spec.symbol for spec in cfg.pieces})
    return GameEngine(GameState(board=board), arbiter, rules,
                      bus=bus, settlement_detector=detector)


def build_controller(engine, cfg) -> Controller:
    """The click -> command surface."""
    return Controller(engine, BoardMapper(cfg.cell_size))


def build_command_table(engine, controller, printer):
    """The text-surface command vocabulary. A new command is a new entry here."""
    return {
        "click": pixel_command(controller.handle_click),
        "jump": pixel_command(controller.handle_jump),
        "wait": duration_command(engine.wait),
        "print": print_board_command(engine, printer),
    }


def build_script_runner(board, cfg, rules=None) -> ScriptRunner:
    """The full text surface, wired end to end around an already-parsed board."""
    engine = build_engine(board, cfg, rules)
    controller = build_controller(engine, cfg)
    return ScriptRunner(build_command_table(engine, controller, build_printer(cfg)))


def build_piece_folders(cfg):
    """Map each (kind, color) to its sprite folder, from the configured symbols and color suffixes.

    This is the one place the on-disk piece naming (<symbol><suffix>, e.g. QW/KB) is spelled out;
    the view is handed resolved folders and never names a piece or a color.
    """
    assets = cfg.assets
    folders = {}
    for spec in cfg.pieces:
        kind = PieceKind(spec.name)
        folders[(kind, Color.WHITE)] = assets.pieces_dir / f"{spec.symbol}{assets.white_suffix}"
        folders[(kind, Color.BLACK)] = assets.pieces_dir / f"{spec.symbol}{assets.black_suffix}"
    return folders


def build_state_folders(cfg):
    """Map each engine PieceState to the sprite-state folder it animates as (config-driven)."""
    assets = cfg.assets
    return {
        PieceState.IDLE: assets.idle_state,
        PieceState.MOVING: assets.move_state,
        PieceState.JUMPING: assets.jump_state,
        PieceState.SHORT_REST: assets.short_rest_state,
        PieceState.LONG_REST: assets.long_rest_state,
    }


def build_board_view(cfg, panel_renderer=None) -> BoardScene:
    """The frame coordinator: background + animated piece sprites + overlays (+ optional panel)."""
    assets = cfg.assets
    library = SpriteLibrary(build_piece_folders(cfg), cfg.cell_size, image_loader=Img)
    return BoardScene(
        BoardRenderer(assets.board_image, cfg.cell_size, assets.board_image_cells),
        PieceRenderer(library, cfg.cell_size, build_state_folders(cfg)),
        OverlayRenderer(cfg.cell_size),
        panel_renderer,
    )


def build_bus_and_observers(cfg, white_name, black_name, identity=None):
    """The Observer pipeline: one EventBus and the four consumers the spec names subscribed to it —
    the score and the moves log (which the side panel reads), plus a sound player and a start/end
    animator. Returns (bus, panel).

    The bus is created here and handed to the engine (via build_engine) so the engine is the single
    publisher; this pipeline is only the reading half. The score's point table and the move symbols
    come from config (no magic numbers or hard-coded piece letters); the sound/animation sinks are
    placeholder logging sinks, swappable for real backends without touching the observers. The player
    names are passed in so a caller (the GUI entry point) can override the configured defaults.

    `identity` (a LobbyClient, for the networked client) lets the panel show which seat is "you" and
    who the other seat's occupant is; hot-seat/text callers pass none and get the plain names as-is.
    """
    bus = EventBus()
    score = ScoreObserver({spec.name: spec.value for spec in cfg.pieces})
    moves_log = MovesLogObserver()
    sound = SoundObserver(LoggingSink("kongfuchess.sound"))
    animation = AnimationObserver(LoggingSink("kongfuchess.animation"))
    bus.subscribe(CaptureResolved, score.on_capture)
    bus.subscribe(PromotionResolved, score.on_promotion)
    bus.subscribe(MoveResolved, moves_log.on_move)
    bus.subscribe(CaptureResolved, sound.on_capture)
    bus.subscribe(PromotionResolved, sound.on_promotion)
    bus.subscribe(GameStarted, animation.on_game_started)
    bus.subscribe(GameEnded, animation.on_game_ended)
    panel = PanelRenderer(cfg.panel_width, white_name, black_name, score, moves_log, identity)
    return bus, panel


def build_gui_app(board, cfg, window_title, rules=None,
                  white_name=None, black_name=None) -> GameLoop:
    """The full real-time OpenCV surface, wired end to end around an already-parsed board.

    The swap point for the graphical surface, exactly as build_script_runner is for the text one:
    same engine, same controller, a different way in (mouse) and out (pixels). A configured
    panel_width adds the names/score/moves-log side panel and its event pipeline.

    Player names default to the configured ones, but a caller may pass its own (the GUI accepts them
    on the command line) — so switching players is easy today and wiring a name-entry screen later
    touches only the entry point.
    """
    white_name = white_name if white_name is not None else cfg.white_player
    black_name = black_name if black_name is not None else cfg.black_player

    bus = panel = None
    if cfg.panel_width and cfg.panel_width > 0:
        bus, panel = build_bus_and_observers(cfg, white_name, black_name)

    engine = build_engine(board, cfg, rules, bus=bus)
    controller = build_controller(engine, cfg)

    return GameLoop(engine, controller, build_board_view(cfg, panel), Cv2Renderer(window_title),
                    move_feedback=MoveFeedback(cfg.rejection_flash_ms))


def build_game_factory(board_text, cfg, rules=None):
    """A `room_id -> GameOrchestrator` factory: each room gets its own fresh board (re-parsed from the
    same starting text) + engine + bus, so many rooms run independently and none share state.

    The engine publishes to a plain per-room bus whose only subscriber is the orchestrator's event
    forwarder — the score/moves/sound observers live on the *clients*, so the server keeps a bare bus
    and forwards every event over the wire.
    """
    parser = build_board_parser(cfg)

    def factory(room_id):
        board = parser.parse(board_text)
        bus = EventBus()
        engine = build_engine(board, cfg, rules, bus=bus)
        return GameOrchestrator(room_id, engine, bus)

    return factory


def build_server_app(board_text, cfg, rules=None) -> ServerApp:
    """The authoritative WebSocket server: a Lobby (authentication, matchmaking, rooms) in front of
    many independent rooms, each created fresh from `board_text` by build_game_factory, behind the
    thin ServerApp transport.
    """
    net, matchmaking, rooms_cfg = cfg.network, cfg.matchmaking, cfg.rooms
    game_factory = build_game_factory(board_text, cfg, rules)
    room_manager = RoomManager(rooms_cfg.id_length, rooms_cfg.id_alphabet, game_factory)
    matchmaker = Matchmaker(matchmaking.rating_window, matchmaking.timeout_ms)
    default_elo = cfg.rating.initial if cfg.rating is not None else 1200
    lobby = Lobby(build_auth_service(cfg), matchmaker, room_manager, default_elo)
    return ServerApp(net.host, net.port, lobby, net.max_message_size, net.tick_interval_ms)


def build_auth_service(cfg):
    """The server's authentication service over a SQLite user store, or None when no database is
    configured (the server then seats by username only). New users start at rating.initial."""
    if cfg.database is None or cfg.auth is None or cfg.rating is None:
        return None
    repo = UsersRepo(cfg.database.path, cfg.database.busy_timeout_ms)
    return AuthService(repo, cfg.auth.hash_iterations, cfg.auth.salt_bytes, cfg.rating.initial)


def build_client_app(cfg, username, password, window_title) -> ClientApp:
    """The lightweight client: a RemoteEngineProxy fed by the socket thread stands in for the engine,
    the same view renders it, and forwarded bus events drive a local Observer pipeline.

    The proxy and the socket client are bound after both exist (the proxy sends through the client,
    the client routes state into the proxy). The four bus consumers subscribe to the *client's* local
    bus, which the net adapter republishes forwarded events onto. The credentials authenticate the
    player on connect.
    """
    net = cfg.network
    lobby_client = LobbyClient()
    bus, panel = build_bus_and_observers(cfg, cfg.white_player, cfg.black_player,
                                         identity=lobby_client)
    proxy = RemoteEngineProxy(net.command_ack_timeout_ms)
    ws_client = WsClient(net.ws_url, username, password, proxy, NetBusAdapter(bus), lobby_client,
                         net.max_message_size)
    proxy.bind_sender(ws_client)

    controller = build_controller(proxy, cfg)
    panel = panel if (cfg.panel_width and cfg.panel_width > 0) else None
    game_loop = GameLoop(proxy, controller, build_board_view(cfg, panel), Cv2Renderer(window_title),
                         move_feedback=MoveFeedback(cfg.rejection_flash_ms))
    match_timeout_ms = cfg.matchmaking.timeout_ms if cfg.matchmaking is not None else net.connect_timeout_ms
    return ClientApp(ws_client, proxy, lobby_client, game_loop, controller, net.connect_timeout_ms,
                     match_timeout_ms)


def configure_logging(logging_config, side):
    """Set up file + console logging for a process (the spec's "log all activity on both sides").

    Each side writes to <dir>/<side>.log and echoes to the console. Called once per entry point; a
    None config leaves logging at its defaults. No credentials are ever logged (Phase 3 keeps
    passwords out of the records)."""
    if logging_config is None:
        return
    directory = Path(logging_config.directory)
    directory.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, logging_config.level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.FileHandler(directory / f"{side}.log", encoding="utf-8"),
                  logging.StreamHandler()],
    )
