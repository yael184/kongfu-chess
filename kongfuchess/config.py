# config.py
# Access layer for the game configuration. The values themselves live in an external, non-code
# file (config.toml) so they can be changed without editing code.
#
# load() returns an immutable GameConfig rather than populating module globals: a configuration is
# a value that gets *injected* into the objects that need it (by composition/app_factory), not an
# ambient global that any layer can reach into. That is what lets a test — or a second game running
# in the same process — use different settings without disturbing anyone else.
import tomllib
from dataclasses import dataclass
from pathlib import Path

# The external config file, resolved relative to this module so it works regardless of the
# current working directory.
DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.toml")


@dataclass(frozen=True)
class PieceSpec:
    """One piece as configuration: what it is called, how it is spelled, how it moves.

    This is plain data — it names a movement *pattern* rather than describing one, and knows
    nothing about the rule classes that read it (rules/rule_factory.py turns a spec into a rule).
    Adding a piece is adding one of these.
    """
    name: str
    symbol: str
    movement: str
    directions: tuple = ()
    offsets: tuple = ()
    promotes_to: str = None
    victory_on_capture: bool = False
    flies_over: bool = False
    value: int = 0
    # How long this piece takes to cross one cell, in ms. None means "use the global ms_per_cell",
    # so a slow piece (the spec's drone) sets its own without affecting anyone else.
    ms_per_cell: int = None


@dataclass(frozen=True)
class AssetsConfig:
    """Where the OpenCV view finds its art, and the folder vocabulary it renders with.

    Paths are absolute (resolved against the package), so the view loads them regardless of the
    current working directory. Re-skinning is entirely here: no literal path or folder name lives
    in view/.
    """
    board_image: Path
    board_image_cells: int          # how many cells across the board artwork depicts
    pieces_dir: Path
    default_board: Path
    white_suffix: str
    black_suffix: str
    idle_state: str
    move_state: str
    jump_state: str
    short_rest_state: str
    long_rest_state: str


@dataclass(frozen=True)
class NetworkConfig:
    """The client/server transport settings for the networked surface.

    All injected — no layer but composition reads config, so the server and client are handed these
    values. The protocol *version* is not here: it is a code-level contract constant that lives in
    protocol/version.py (a single source of truth), not a per-deployment tunable.
    """
    host: str
    port: int
    ws_url: str
    max_message_size: int
    tick_interval_ms: int
    command_ack_timeout_ms: int
    connect_timeout_ms: int


@dataclass(frozen=True)
class LoggingConfig:
    """Where and how loudly each process logs. The spec requires logs on both server and client, so
    each side writes to its own file under `directory` (resolved from the process's working dir)."""
    level: str
    directory: str


@dataclass(frozen=True)
class DatabaseConfig:
    """The server's SQLite store of users. `path` is resolved from the server's working directory."""
    path: str
    busy_timeout_ms: int


@dataclass(frozen=True)
class AuthConfig:
    """Password-hashing parameters (PBKDF2-HMAC-SHA256). Secrets are never committed or logged."""
    hash_iterations: int
    salt_bytes: int


@dataclass(frozen=True)
class RatingConfig:
    """Elo rating parameters: the starting rating, the K-factor, the logistic scale and a floor."""
    initial: int
    k_factor: int
    scale: int
    floor: int


@dataclass(frozen=True)
class MatchmakingConfig:
    """The "Play" queue: the +-rating window an opponent must fall in, and how long to search."""
    rating_window: int
    timeout_ms: int


@dataclass(frozen=True)
class RoomsConfig:
    """Custom-room ids: how long they are and which characters they are drawn from."""
    id_length: int
    id_alphabet: str


@dataclass(frozen=True)
class GameConfig:
    """The game's tunables, loaded from config.toml.

    Add a new tunable here and in config.toml — never as a literal in business logic.
    """
    cell_size: int
    ms_per_cell: int
    jump_duration_ms: int
    long_rest_ms: int
    short_rest_ms: int
    rejection_flash_ms: int
    empty_token: str
    white_player: str = "White"
    black_player: str = "Black"
    panel_width: int = 0
    pieces: tuple = ()
    assets: AssetsConfig = None
    network: NetworkConfig = None
    logging: LoggingConfig = None
    database: DatabaseConfig = None
    auth: AuthConfig = None
    rating: RatingConfig = None
    matchmaking: MatchmakingConfig = None
    rooms: RoomsConfig = None


def load(path=None) -> GameConfig:
    """Read the TOML config file and return the GameConfig it describes."""
    path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    with open(path, "rb") as f:
        data = tomllib.load(f)

    return GameConfig(
        cell_size=data["board"]["cell_size"],
        ms_per_cell=data["timing"]["ms_per_cell"],
        jump_duration_ms=data["timing"]["jump_duration_ms"],
        long_rest_ms=data["timing"].get("long_rest_ms", 2000),
        short_rest_ms=data["timing"].get("short_rest_ms", 500),
        rejection_flash_ms=data["timing"].get("rejection_flash_ms", 500),
        empty_token=data["tokens"]["empty"],
        white_player=data.get("players", {}).get("white", "White"),
        black_player=data.get("players", {}).get("black", "Black"),
        panel_width=data.get("panel", {}).get("width", 0),
        pieces=tuple(_piece_spec(entry) for entry in data.get("pieces", [])),
        assets=_assets_config(data.get("assets"), path.parent),
        network=_network_config(data.get("network")),
        logging=_logging_config(data.get("logging")),
        database=_database_config(data.get("database")),
        auth=_auth_config(data.get("auth")),
        rating=_rating_config(data.get("rating")),
        matchmaking=_matchmaking_config(data.get("matchmaking")),
        rooms=_rooms_config(data.get("rooms")),
    )


def _matchmaking_config(entry) -> "MatchmakingConfig":
    if entry is None:
        return None
    return MatchmakingConfig(rating_window=entry.get("rating_window", 100),
                             timeout_ms=entry.get("timeout_ms", 60000))


def _rooms_config(entry) -> "RoomsConfig":
    if entry is None:
        return None
    return RoomsConfig(id_length=entry.get("id_length", 6),
                       id_alphabet=entry.get("id_alphabet", "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"))


def _logging_config(entry) -> "LoggingConfig":
    if entry is None:
        return None
    return LoggingConfig(level=entry.get("level", "INFO"), directory=entry.get("dir", "logs"))


def _database_config(entry) -> "DatabaseConfig":
    if entry is None:
        return None
    return DatabaseConfig(path=entry.get("path", "kongfuchess.db"),
                          busy_timeout_ms=entry.get("busy_timeout_ms", 5000))


def _auth_config(entry) -> "AuthConfig":
    if entry is None:
        return None
    return AuthConfig(hash_iterations=entry.get("hash_iterations", 200000),
                      salt_bytes=entry.get("salt_bytes", 16))


def _rating_config(entry) -> "RatingConfig":
    if entry is None:
        return None
    return RatingConfig(initial=entry.get("initial", 1200), k_factor=entry.get("k_factor", 32),
                        scale=entry.get("scale", 400), floor=entry.get("floor", 100))


def _network_config(entry) -> "NetworkConfig":
    """The client/server transport settings, or None when no [network] table is present."""
    if entry is None:
        return None
    return NetworkConfig(
        host=entry.get("host", "localhost"),
        port=entry.get("port", 8765),
        ws_url=entry.get("ws_url", "ws://localhost:8765"),
        max_message_size=entry.get("max_message_size", 262144),
        tick_interval_ms=entry.get("tick_interval_ms", 50),
        command_ack_timeout_ms=entry.get("command_ack_timeout_ms", 2000),
        connect_timeout_ms=entry.get("connect_timeout_ms", 10000),
    )


def _assets_config(entry, base_dir) -> "AssetsConfig":
    """Resolve the view's asset paths relative to the config file's directory (the package root)."""
    if entry is None:
        return None
    return AssetsConfig(
        board_image=base_dir / entry["board_image"],
        board_image_cells=entry["board_image_cells"],
        pieces_dir=base_dir / entry["pieces_dir"],
        default_board=base_dir / entry["default_board"],
        white_suffix=entry["white_suffix"],
        black_suffix=entry["black_suffix"],
        idle_state=entry["idle_state"],
        move_state=entry["move_state"],
        jump_state=entry["jump_state"],
        short_rest_state=entry["short_rest_state"],
        long_rest_state=entry["long_rest_state"],
    )


def _piece_spec(entry) -> PieceSpec:
    return PieceSpec(
        name=entry["name"],
        symbol=entry["symbol"],
        movement=entry["movement"],
        directions=tuple(tuple(step) for step in entry.get("directions", [])),
        offsets=tuple(tuple(step) for step in entry.get("offsets", [])),
        promotes_to=entry.get("promotes_to"),
        victory_on_capture=entry.get("victory_on_capture", False),
        flies_over=entry.get("flies_over", False),
        value=entry.get("value", 0),
        ms_per_cell=entry.get("ms_per_cell"),
    )
