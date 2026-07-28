# Kong-Fu-Chess ♟️

A **real-time, no-turns** chess engine in Python, with both a text surface and an OpenCV GUI.
There are no turns: any idle piece can be commanded at any moment, moves take physical **travel
time**, pieces **rest** after acting, and pieces that meet in flight resolve through a real
**collision model**. You win by actually capturing the enemy king — there is no check or checkmate.

> **Status:** the product vision is described in [kong_fu_chess_requirements.md](kong_fu_chess_requirements.md),
> and the GUI architecture follows [final_plan.md](final_plan.md). Implemented: parallel real-time
> moves, post-move/post-jump cooldown, the collision model, jump/dodge, pawn two-step, promotion,
> a configurable victory condition, the OpenCV GUI (gliding pieces, animations, resizable window),
> a side panel with player names, live score and a moves log, and a **client/server split over
> WebSockets** with **SQLite authentication** and **matchmaking + rooms** (an authoritative server +
> lightweight clients, username/password login, salted password hashing, Elo ratings, a "Play" queue
> matched by rating and custom rooms joined by id — Phases 2–4 of
> [SERVER_REFACTOR_PLAN.md](SERVER_REFACTOR_PLAN.md)). **Not yet** implemented: disconnect handling
> (Phase 5).

## Installation

```bash
pip install -r requirements-dev.txt   # dev + test dependencies (pytest, pytest-cov)
pip install opencv-python             # only needed for the GUI
```

## Running

### Graphical (OpenCV) surface

```bash
python -m kongfuchess.gui                       # loads the standard starting position
python -m kongfuchess.gui my_board.txt          # or a board grid of your own
python -m kongfuchess.gui --white Alice --black Bob   # name the players for this game
```

- **Left-click** selects a piece, then a destination. A second click on your own piece switches the
  selection; a click outside the board cancels it. The selected piece's **legal destinations** are
  shaded green, and a **refused move flashes the target cell red** (an illegal move, a busy piece, or
  a click after the game is over) so you can see the click was rejected.
- **Right-click** makes a piece jump in place (a dodge).
- Moves are **parallel** — many pieces travel at once — and each piece **rests** after acting, so it
  cannot be commanded again until it settles. A resting cell is shaded yellow, **draining from the
  top down like an hourglass** until the piece is ready again.
- Pieces **glide** between cells over their travel time and animate per state
  (idle / move / jump / short rest / long rest).
- A **side panel** shows each player's name and live score in their own column, the **score gap**
  between them, and a **per-player moves log** — each move stamped with its server-time and written
  with an `x` when it captured (e.g. `12.3s  R a1xa4`). Player names default to `[players]` in config
  and can be overridden per game with `--white`/`--black`.
- The **window is resizable** — clicks land on the right square at any zoom. <kbd>Esc</kbd> or the window's X button ends the game.

The art lives under `kongfuchess/assets/` and is entirely config-driven
(`[assets]` in [config.toml](kongfuchess/config.toml)) — re-skinning changes files, not code.

### Networked play (client / server)

The same game runs split across an authoritative server and one or more clients over WebSockets
(needs `websockets`, installed with the dev requirements):

```bash
python -m kongfuchess.server                    # authoritative server (address in [network])
python -m kongfuchess.client                    # a client — username + password, then a lobby menu
```

Each client logs in with a **username and password** in the shell; the server authenticates them
against a **SQLite** database (`[database].path`), registering a first-seen username and hashing the
password with salted PBKDF2. Every player has an **Elo rating** starting at 1200.

After logging in, a client picks how to start playing:

1. **Play** — join a matchmaking queue; the server pairs you with another waiting player whose rating
   is within `[matchmaking].rating_window`, or tells you no opponent was found after
   `[matchmaking].timeout_ms`.
2. **Create a room** — get a fresh room with a short id (shown on screen) to share with an opponent.
3. **Join a room** — enter a room id someone else created.

Within a room, the first player seated is **White**, the second **Black**, and any further joiners are
**spectators** — each room runs its own independent game, so many pairs can play at once. A client then
renders exactly the state its room's server broadcasts and only sends what you click; the server is the
sole validator (clients contain no chess). Both sides write logs under `[logging].dir` (`server.log` /
`client.log`). Address, tick rate, database, hashing, rating, matchmaking and room-id settings live in
`[network]`/`[database]`/`[auth]`/`[rating]`/`[matchmaking]`/`[rooms]` in
[config.toml](kongfuchess/config.toml). This is through Phase 4 of a five-phase plan
([SERVER_REFACTOR_PLAN.md](SERVER_REFACTOR_PLAN.md)); disconnect handling comes next.

### Text surface

The text surface reads a single document from stdin containing a starting board and a command list.
It shares the whole engine with the GUI; only the way time enters (a `wait` command instead of a real
clock) and the way state leaves (text instead of sprites) differ:

```bash
python -m kongfuchess.main < input.txt
```

#### Input format

```
Board:
wK . bK
. . .
Commands:
click 50 50
click 150 50
print board
```

- Both the `Board:` and `Commands:` sections are **required**.
- All board rows must have the same width.
- Each cell is either `.` (empty) or `<color><piece>`, where color is `w`/`b` and the piece letter is
  one the configured pieces declare — `K R B Q N P` as shipped (see [Adding a piece](#adding-a-piece)).

#### Supported commands

| Command | Meaning |
|---------|---------|
| `click x y` | Click on pixel `(x, y)` — selects a piece, switches selection, starts a move/capture, or clears the selection |
| `jump x y` | The piece on cell `(x, y)` jumps in place (a dodge) |
| `wait <ms>` | Advances the game clock by milliseconds, settling anything that finished in that span |
| `print board` | Prints the current board state |

## How the game plays

> **Moves take time, and they run in parallel.** A move takes `cells × ms_per_cell` (1000 ms per
> cell; a diagonal square counts as **one** cell). The piece stays on its origin cell until it
> arrives, so `print board` is deterministic. **Any number of pieces may be moving at once** — the
> only restriction is per piece: a piece that is moving, jumping or resting is **busy**, and a
> command for it is rejected with `piece_busy`.

> **Cooldown.** After a move a piece enters a **long rest** (`long_rest_ms`, 2000 ms). After a jump
> it enters a **short rest** (`short_rest_ms`, 500 ms) and then returns to idle. A resting piece is
> busy and cannot be commanded.

> **Jump / dodge.** `jump x y` makes the piece jump in place for `jump_duration_ms` (1000 ms)
> without leaving its cell; it does not lock the board. Throughout the jump **and** the short rest
> that follows, the piece **protects its cell**: anyone who finishes a move onto that cell is
> captured instead — friend or foe. A jump is only refused if the piece itself is busy.

> **Collisions.** Because moves overlap in time, the board can change while a piece is travelling:
> - **On arrival** — an empty cell: it lands. An enemy: captured, and it takes the cell. A friend:
>   the move **fails silently** (nobody moves, nothing is captured). A **protected** cell (its
>   occupant is jumping or short-resting): the *arriver* is captured.
> - **Mid-path** — a stationary friend stops the slide one cell short (or cancels it); a stationary
>   enemy is captured and the slide stops there; a jumping/short-resting piece redirects the slide
>   onto it, so the protection above applies.
> - **Two movers meeting** — between enemies the one that **started first** survives and the later
>   one is captured; between friends the later one stops and both survive.
> - The **knight is exempt from all of it** (`flies_over`) — it flies over collisions, and it is the
>   only piece that may capture a friendly piece by arriving on it.
>
> Requesting a move is still validated normally against the board at that moment: a destination
> occupied by a friend, or a path already blocked, is rejected up front.

> **Pawns.** One step forward into an empty cell, or a **two-step first move** from the start rank;
> capture one diagonal step forward; reaching the last rank **promotes** to a queen — or to whatever
> `promotes_to` names in [config.toml](kongfuchess/config.toml). (No en passant.)

> **Victory.** Capturing a piece marked `victory_on_capture` (the king) ends the game; later moves
> are ignored, though `print board` still works.

> **Heads up:** click coordinates are `(x, y)` in pixels, while the board is indexed by `(row, col)`.
> The conversion is `row = y // cell_size`, `col = x // cell_size` (cell size = 100).

## Code structure

The engine is layered, and every collaborator is **injected** — no class builds its own
dependencies, and only [composition/app_factory.py](kongfuchess/composition/app_factory.py) knows
more than one layer. Each kind of change therefore has exactly one home.

All source lives in the [kongfuchess/](kongfuchess/) package, separated from `.venv`, tests and other
project files at the root.

| Layer | Responsibility |
|------|----------------|
| [model/](kongfuchess/model/) | Domain core: `Position`, `Piece` (`PieceKind` is an open value object, not an enum), the `BoardView`/`MutableBoard` ports, `Board`, `GameState`, and the neutral vocabulary the layers above talk in — `Effect`s plus the `ArrivalContext`/`BlockContext`/`CrossContext` questions |
| [rules/](kongfuchess/rules/) | **The only layer that knows what chess is.** `PieceRule` strategies (`SlidingRule`, `LeapingRule`, `PawnRule`, …) built from config by `rule_factory.py`; `ChessRuleSet` answers "is this legal?", "what does this arrival do?" and "what does this collision mean?" — always as data, never by mutating |
| [realtime/](kongfuchess/realtime/) | `Motion`, `RealTimeArbiter` (many parallel motions + each piece's timed jump/rest lifecycle) and `CollisionResolver` (who is where, who started first). **No chess at all**: it states the situation to the injected rule set and applies the effects it gets back |
| [bus/](kongfuchess/bus/) | The neutral **pub/sub channel** (`EventBus`) and its plain-data events (`MoveResolved`/`CaptureResolved`/`PromotionResolved`/`GameStarted`/`GameEnded`) — the sole link between the game logic and its consumers. Imports nobody, so publisher and subscribers never depend on each other |
| [engine/](kongfuchess/engine/) | `GameEngine` — the public command boundary (`request_move`, `request_jump`, `wait`, `snapshot`, `active_motions`, `airborne_cells`) and the **single event publisher** (a `wait` publishes the game's start/end and the settlement events the `SettlementDetector` reads off each new snapshot) |
| [input/](kongfuchess/input/) | `BoardMapper` (pixels → cells) and `Controller` (click selection → `request_move`) |
| [text_io/](kongfuchess/text_io/) | `TokenCodec` (the token format, symbols injected from config), `PieceFactory` (stable ids), `BoardParser`, `BoardPrinter` |
| [texttests/](kongfuchess/texttests/) | `ScriptParser` (document → board + commands) and `ScriptRunner` (dispatches through an injected command table) |
| [view/](kongfuchess/view/) | The **OpenCV surface**, built to `final_plan.md`'s State/Strategy/Observer/DI design: `sprites/` (`SpriteState`/`AnimatedSprite` + the `SpriteLibrary` asset Strategy), `rendering/` (a `BoardScene` coordinator over `BoardRenderer`/`PieceRenderer`/`OverlayRenderer`/`PanelRenderer`, the `Renderer` port and the resizable `Cv2Renderer`), `events/` (the four bus consumers — score, moves-log, sound and animation observers — subscribed to the engine's bus), and the real-time `GameLoop`. Holds no chess and no timing |
| [protocol/](kongfuchess/protocol/) | The **wire protocol** shared by server and client (DRY): `version.py`, `errors.py`, the message DTOs (`messages.py`) and the single `codec.py` ((de)serializes messages, game state and forwarded bus events). Neutral — imports only `model`/`bus`, never the engine |
| [persistence/](kongfuchess/persistence/) | The server's **SQLite user store**: salted PBKDF2 password hashing (`passwords.py`), the `users` schema, and a `UsersRepo` returning immutable `UserRecord`s. Stores and fetches; decides nothing |
| [server/](kongfuchess/server/) | The **authoritative WebSocket server**: a `Lobby` (authenticates once via `AuthService`, routes Play/Create/Join to a `Matchmaker`/`RoomManager`) in front of many per-room `GameOrchestrator`s (seats White/Black/spectators, validates + applies commands on the injected `GameEngine`, ticks the clock, broadcasts state, forwards events) behind the thin `ServerApp` transport, plus `auth/` and pure Elo `rating.py`. Single-writer on one asyncio loop, no locks |
| [client/](kongfuchess/client/) | The **lightweight client**: a `RemoteEngineProxy` (satisfies the engine interface from the last state received; asks the server for legal moves — no client-side chess), a `LobbyClient` (block-wait bridge for the login/lobby handshake), a `WsClient` (socket on a daemon thread), a `NetBusAdapter` (forwarded events → local bus) and the shell `home_screen` (username + password, then the Play/Create/Join menu). `ClientApp` runs login → lobby → game. Renders through the same `view/` |
| [composition/](kongfuchess/composition/) | The composition root — builds and wires everything (text, GUI **and** the client/server/DB split) from a `GameConfig`. The swap point for a different rule set, time model, board or surface |
| [main.py](kongfuchess/main.py) / [gui.py](kongfuchess/gui.py) / [server](kongfuchess/server/__main__.py) / [client](kongfuchess/client/__main__.py) | The entry points: stdin document (text), a board file + OpenCV window (GUI), and `python -m kongfuchess.server` / `python -m kongfuchess.client` (networked play) |
| [config.py](kongfuchess/config.py) / [config.toml](kongfuchess/config.toml) | Tunables, **the pieces themselves**, the GUI assets/panel settings, and the `[network]`/`[logging]`/`[database]`/`[auth]`/`[rating]` client-server settings, loaded from an external file |

## Configuration

Game constants live in [config.toml](kongfuchess/config.toml), not in code — including **the
pieces**. Edit the file and run again; no code changes needed.

```toml
[board]
cell_size = 100          # pixels per square

[timing]
ms_per_cell = 1000       # time to cross one cell
jump_duration_ms = 1000  # how long a jump lasts
long_rest_ms = 2000      # cooldown after a move
short_rest_ms = 500      # cooldown after a jump
rejection_flash_ms = 500 # how long a refused move flashes red (0 disables it)

[players]
white = "White"          # default names on the side panel (override with --white / --black)
black = "Black"

[panel]
width = 300              # side-panel width in pixels (0 hides it)
```

`[assets]` holds the GUI's board image, sprite folder, default starting board, the white/black folder
suffixes and the sprite-state folder names — so re-skinning the game is configuration only.

### Adding a piece

A piece is a `[[pieces]]` block: what it is called, the letter it is spelled with, how it moves, what
it is worth, and whether taking it wins the game. Adding one is **configuration only — no code**:

```toml
[[pieces]]
name = "archbishop"
symbol = "A"
value = 7                                                # score-panel points
movement = "combined"                                    # bishop + knight
directions = [[1, 1], [1, -1], [-1, 1], [-1, -1]]
offsets = [[2, 1], [2, -1], [-2, 1], [-2, -1], [1, 2], [1, -2], [-1, 2], [-1, -2]]
```

Movement patterns: `slide` (travels along `directions` until blocked), `leap` (jumps to fixed
`offsets`), `combined` (both), and `pawn`. Optional keys: `promotes_to = "<name>"`,
`victory_on_capture = true`, `flies_over = true` (exempt from collisions and allowed to capture a
friendly piece, like the knight), and `ms_per_cell = <int>` (this piece's own per-cell travel time —
a slow "drone" that leaps but crawls — falling back to `[timing].ms_per_cell` when omitted). Only a
movement pattern that does not exist yet needs code — one
`PieceRule` subclass plus one entry in
[rules/rule_factory.py](kongfuchess/rules/rule_factory.py), and nothing outside `rules/`. See
[tests/integration/test_custom_game.py](tests/integration/test_custom_game.py) for whole games (an
invented piece, a different promotion, a different victory condition) defined purely in config.

To make a new piece appear in the **GUI**, add its sprite folders under `assets.pieces_dir`:
`<symbol><white_suffix>/` and `<symbol><black_suffix>/` (e.g. `AW`/`AB`), each with
`states/<idle|move|jump|short_rest|long_rest>/sprites/*.png` and a `config.json`. Still no code.

[config.py](kongfuchess/config.py) reads the file via the standard-library `tomllib` and returns an
immutable `GameConfig`, which the composition root injects wherever it is needed — the values are
never module-level globals for a layer to reach into.

## Tests

The suite lives in [tests/](tests/): `tests/unit/` (per-layer) and `tests/integration/` (end-to-end).
Every GUI test runs **headless** — no window is ever opened.
[tests/test_layer_boundaries.py](tests/test_layer_boundaries.py) parses every module's imports and
fails the build if a layer reaches across a boundary it is not allowed to — so the decoupling is an
enforced invariant, not a good intention.

```bash
pytest                                      # run all tests
pytest --cov=. --cov-report=term-missing    # coverage in the terminal
pytest --cov=. --cov-report=html            # coverage as a report in htmlcov/index.html
pytest tests/unit/test_collision_resolver.py  # a single file
pytest -k pawn                              # by expression
```
