# Kung-Fu-Chess → Server + Client + SQLite (websockets)

## Context

The game today is a single local process: one `GameEngine` (authoritative real-time
state), assembled by one composition root (`composition/app_factory.py`), consumed by two
surfaces — `main.py` (text/script) and `gui.py` (OpenCV). There is **no networking, async,
or DB anywhere** (verified). The course requirement (CTD 26 "The Server" slides +
`kungfu_chess_refactoring_plan`) is to split this into an **authoritative WebSocket server**,
a **lightweight client** (renders broadcast state, sends commands), and a **SQLite DB**
(users, hashed passwords, Elo), communicating over the standard `websockets` library.

The codebase is already ideally shaped for this: the engine is fully surface-agnostic and
duck-typed, the view depends only on the engine's read interface, config is injected (never
global), and `tests/test_layer_boundaries.py` enforces the layering by parsing imports. So
the split slots in as **new layers wired by the same composition root**, not a rewrite.

### Decisions locked with the user
- **No Docker** for now (local 2-player + file SQLite + OpenCV GUI). Optionally one
  headless-server `docker-compose.yml` much later; never containerize the OpenCV client.
- **Neutral bus, engine publishes.** Move the `EventBus` to a neutral `bus/` layer and make
  `GameEngine` the single publish point (the requirement says so literally), reusing today's
  snapshot-diff logic. Not the "keep it view-side" alternative.
- **First branch = a working local 2-player demo** (Phases 1–2 below). Auth/DB/Elo,
  matchmaking, rooms and disconnect-resign follow in later branches. This plan documents all
  five phases as the roadmap.
- All work on **new git branches**, one per phase, each commit = code + tests together.

### Engineering rules applied throughout (from the refactoring plan §5)
- **DRY:** every protocol message, error/reason code, rating formula, timeout and lifecycle
  transition defined **once**. Client and server import the *same* protocol DTOs. **No game
  validation duplicated on the client** — the server is the only validator.
- **SRP:** transport, auth, matchmaking, rooms, game orchestration, persistence, rendering,
  sound, logging and config are separate. WS handlers stay thin: deserialize → validate
  envelope → authenticate → dispatch to one service → serialize.
- **Zero hard-coded constants:** everything below goes in `config.toml` + `config.py`
  (precedence: committed default → env file → env var → CLI override; secrets never
  committed).
- **Strict encapsulation:** expose immutable snapshots / result objects / narrow interfaces;
  opaque IDs for games/connections/tickets/rooms; transport never touches engine privates.
- **Definition of done:** code + tests committed together; boundaries respected; logs carry
  context but no credentials; public interfaces typed and documented; `pytest` green
  (including `test_layer_boundaries`); the phase demo works.

---

## Target package layout under `kongfuchess/`

```
model/ rules/ realtime/ input/ text_io/ view/     (unchanged, except events/ move out)
engine/        game_engine.py  + settlement_detector.py  (relocated here; engine publishes)
bus/                NEW  neutral: event_bus.py, events.py (primitive DTOs only)
protocol/           NEW  neutral: version.py, envelope.py, messages.py, errors.py, codec.py
persistence/        NEW  users_repo.py (sqlite3), schema.py, passwords.py (hash+salt)
server/             NEW  transport/ session/ auth/ matchmaking/ rooms/ orchestration/
client/             NEW  remote_engine.py, ws_client.py, net_bus_adapter.py, home_screen.py
composition/   app_factory.py  + build_server_app, build_client_app, bus wiring
config.py, config.toml          + all networking/db/elo/log tunables
gui.py, main.py, server.py (NEW), client.py (NEW)
```

Sub-packages under `server/` all count as one `server` layer to the boundary test (it groups
by the first path segment under `kongfuchess/`); SRP inside is enforced by module split +
injection. **Logging is not a layer** — use stdlib `logging.getLogger(__name__)` everywhere,
configured once per entry point from injected config.

### `tests/test_layer_boundaries.py` edits (the checker is an allow-list)
Add/extend keys in `ALLOWED_IMPORTS` (a new layer is unchecked until it has a key):
```python
"bus":         {"bus"},
"protocol":    {"protocol", "model", "bus"},
"persistence": {"persistence"},
"engine":      {"model", "engine", "bus"},        # was {"model","engine"}
"view":        {"model", "view", "bus"},          # was {"model","view"}
"server":      {"server", "model", "protocol", "bus", "persistence"},
"client":      {"client", "model", "protocol", "bus"},
"composition": {<existing> , "bus", "protocol", "persistence", "server", "client"},
```
Note `server/` and `client/` do **not** import `engine`/`rules`/`realtime` — the `GameEngine`
is handed to the orchestrator as a duck-typed collaborator built by composition, exactly like
every other collaborator here. `realtime/` is untouched and still names no chess. Add
entry-point guard tests for `server.py`/`client.py` mirroring
`test_main_only_talks_to_the_composition_root` (each may import only `{composition, config}`).

---

## The three hard mechanisms (build these carefully)

### 1. Async/sync bridge

**Server — single-threaded asyncio, no engine lock.** asyncio is cooperatively
single-threaded and every engine method (`request_move`, `request_jump`, `wait`) is a fast
synchronous mutation. If the tick loop and all command handlers live in the **same event
loop**, mutations are serialized for free — single writer, zero locks. Per active game
(`GameOrchestrator`):
- A tick `asyncio.Task`: `await asyncio.sleep(cfg.tick_interval_ms/1000)` → `engine.wait(dt)`
  (sole authoritative advance; this is where the engine publishes bus events) → build the
  wire `StateFrame` synchronously → `await broadcast(...)`.
- A connection coroutine per socket: `async for raw` → (sync block: decode → validate
  envelope version/size → authenticate via session registry → dispatch to **one** service →
  mutate engine) → `await send(ack)`.
- **Invariant to document and hold:** no engine call is ever `await`ed, and no `await` sits
  between reading and mutating engine state; the snapshot is serialized to a frame *before*
  any `await send`, so a slow client can't interleave a half-view. Bus events from
  `engine.wait` are captured synchronously into a per-tick outbound list, forwarded after the
  tick.
- Fallback (document, don't build): if `engine.wait` ever became slow, move the engine to a
  dedicated thread fed by an `asyncio.Queue`. Not needed for the demo.

**Client — OpenCV on main thread, asyncio on a daemon thread.** `Cv2Renderer`/`GameLoop.run()`
are blocking and want the main thread; `websockets` needs a running loop → two threads.
- Socket thread decodes each state frame into one immutable `ClientState` bundle
  (`snapshot, motions, rests, airborne, game_time_ms, game_over`) and does
  `proxy._latest = bundle` — a single reference swap, atomic under the GIL, so the render
  thread always reads a **consistent whole frame**. Bundling everything into one object makes
  consistency free. Forwarded event-frames are decoded back into the `bus/` DTOs and
  published on the client's **local** `EventBus`.
- Outbound: `RemoteEngineProxy.request_move/request_jump` run on the main thread but send via
  `asyncio.run_coroutine_threadsafe(ws.send(...), loop)`. `request_jump` is fire-and-forget.
  `request_move` blocks briefly on the server's `MoveAck` (localhost RTT sub-ms) so the
  existing synchronous refused-move flash in `GameLoop._flash_if_refused` keeps working.
- `proxy.wait(ms)` advances **no** simulation (server is authoritative); returns
  `AdvanceResult(game_over=self._latest.game_over)`. Smoothness comes from the server
  broadcasting at `cfg.broadcast_hz`; the client renders the last-known `progress`.

### 2. Bus relocation so the engine publishes (Phase 1)
1. Move `view/events/event_bus.py` + `events.py` → **`bus/`** (`EventBus`, `MoveResolved`,
   `CaptureResolved`, `PromotionResolved`, + new primitive `GameStarted`, `GameEnded`).
   `bus/` imports nobody, like `model/`.
2. Move `view/events/settlement_detector.py` → **`engine/`** (it reads only generic snapshot
   fields — `piece.id/kind.name/color.value/cell` — no rules). It becomes an engine-side
   collaborator, reused verbatim (the DRY hinge for the whole event pipeline).
3. Inject `bus` + `SettlementDetector` into `GameEngine`. In `wait()`, after
   `arbiter.advance_time`, the engine takes its own `snapshot()`, calls
   `detector.observe(snapshot, game_time_ms())` (publishes move/capture/promotion), and
   publishes `GameEnded` when `game_over` flips; `GameStarted` at first tick. `GameLoop` loses
   its `settlement_detector` param.
4. The **4 required consumers** subscribe to the bus (single-process *and* networked, same
   DTOs): `ScoreObserver`, `MovesLogObserver` (existing) + new `SoundObserver` (on
   capture/promotion) + new `AnimationObserver` (on `GameStarted`/`GameEnded`). Networked:
   the server subscribes an adapter that forwards each event as a protocol event-frame; the
   client's `net_bus_adapter` decodes frames back into the same DTOs and republishes on its
   local bus, where its 4 consumers listen. `realtime/` never imports `bus/`.

### 3. `RemoteEngineProxy` + protocol (Phase 2)
**Duck-typed contract the client view needs** (from `GameLoop._view_state`, `Controller`,
`BoardView`): `snapshot()` (→ width/height/game_over/is_within_bounds/piece_at/pieces/rows),
`active_motions()`, `rest_windows()`, `airborne_cells()`, `legal_destinations(cell)`,
`game_time_ms()`, `request_move(src,dst)→MoveResult`, `request_jump(cell)→None`,
`wait(ms)→AdvanceResult`.

**`RemoteEngineProxy`** (`client/remote_engine.py`) backed by `_latest: ClientState` +
`_legal_cache`:
- `snapshot()` rebuilds a read-only `ClientSnapshot` over lightweight pieces reconstructed
  from `{id,color,kind,cell,state}` using model `Position/Color/PieceKind/PieceState`, so
  `piece_renderer` and `Controller.is_ally_of` work unchanged.
- `legal_destinations(cell)` does **no client-side chess**: returns `_legal_cache.get(cell,())`
  and, on a miss for a newly selected cell, fires a `LegalMovesQuery(cell)` to the server;
  the `LegalMovesReply` fills the cache (highlights appear a frame later). Server stays the
  only validator.
- `request_move` sends a `MoveCommand`, blocks briefly on `MoveAck`, returns the server's
  `MoveResult` (the alternative — optimistic accept + a `MoveRejected` event — is a localized
  swap in this one method if wanted later).

**`protocol/` — single source of truth (DRY 5.1)**, imported by both `server/` and `client/`
(`{protocol, model, bus}`; never imports `engine`, treats it as a duck-typed reader):
- `version.py` — `PROTOCOL_VERSION`.
- `envelope.py` — `Envelope(version, type, payload)`; codec rejects bad version / oversize
  (`cfg.max_message_size`).
- `messages.py` — frozen DTOs defined once: **C→S** `LoginRequest`, `MoveCommand`
  (the "WQe2e5" shorthand is parsed at the transport edge into this structured DTO — the
  string is UI sugar, the DTO is the wire truth), `JumpCommand`, `LegalMovesQuery`,
  `PlayRequest`, `CreateRoomRequest`, `JoinRoomRequest`, `CancelRequest`; **S→C** `LoginReply`,
  `StateFrame`, `EventFrame(kind,payload)` (wraps the bus DTOs), `MoveAck`, `LegalMovesReply`,
  `AssignedColor`, `RoomCreated`, `MatchFound`, `MatchTimeout`, `OpponentDisconnected`,
  `ResignResult`, `ErrorFrame`.
- `errors.py` — every reason/error code once: reuse the engine's `REASON_OK/GAME_OVER/
  PIECE_BUSY` + rule reasons, plus `bad_version`, `unauthenticated`, `not_your_piece`,
  `room_full`, `no_such_room`, …
- `codec.py` — the one (de)serialization point. `encode_state(engine)` reads only the public
  interface and emits JSON: `Piece → {id,color,kind,cell:[r,c],state}`, `Position → [r,c]`,
  `MotionView → {piece_id,src,dst,progress}`, `RestView → {cell,remaining}`.
  **`Piece.id` is already a deterministic creation-order int** (`text_io/piece_factory.py`) —
  JSON-native, wire-stable, no change needed.

---

## Composition root growth (`composition/app_factory.py` stays the only cross-layer wirer)
- `build_bus_and_observers(cfg, white, black) → (bus, panel, sound, animation)` — extends
  today's `build_scoreboard`; subscribes the 4 consumers.
- `build_engine(...)` gains `bus` + `SettlementDetector(bus, symbols)` injection.
- `build_server_app(cfg) → ServerApp`: wires `persistence.UsersRepo(cfg.db_path)`,
  `AuthService`, `Matchmaker(cfg.match_window_elo, cfg.match_timeout_ms)`,
  `RoomService(cfg.room_id_length)`, a per-game `GameOrchestrator` factory (reuses
  `build_engine` + subscribes the wire-forwarding adapter), `WsServer(cfg.host, cfg.port,
  cfg.max_message_size, cfg.heartbeat_ms)`. `.run()` → `asyncio.run(serve())`.
- `build_client_app(cfg, username) → ClientApp`: wires `WsClient(cfg.ws_url)`, a local
  `EventBus` + 4 consumers, `RemoteEngineProxy`, `build_controller(proxy, cfg)`,
  `build_board_view(cfg, panel)`, `Cv2Renderer`, the same `GameLoop`. `.run()` starts the
  socket thread then `GameLoop.run()` on main.
- Entry points `server.py` / `client.py`: `config.load()` → `build_*_app(...).run()`. The CLI
  home screen (`client/home_screen.py`, shell only) runs before the GUI.

### New config tunables (`config.toml` + `config.py`)
`host, port, ws_url, protocol_version, max_message_size, heartbeat_ms, tick_interval_ms,
broadcast_hz, command_ack_timeout_ms, match_window_elo (±100), match_timeout_ms (60000),
disconnect_grace_ms (20000), elo_k, elo_start (1200), room_id_length, db_path,
hash_iterations, salt_bytes, log_level, log_file, ui labels`. Secrets never committed.

---

## Phased branch sequence (each commit = code + tests; `pytest` incl. boundaries must stay green)
Tests mirror repo style: **hand-rolled fakes, no mock library**; the boundary test is AST-based.

**Phase 1 — `feat/bus` (in the first-branch scope).** Create `bus/`; move DTOs + EventBus;
relocate `SettlementDetector` to `engine/`; engine publishes in `wait()`; add
`GameStarted/GameEnded`; drop detector from `GameLoop`; add `SoundObserver`/`AnimationObserver`.
Boundary keys `bus`, `engine`+bus, `view`+bus. Tests: `FakeBus` records events; scripted board
→ assert the right move/capture/promotion published; observer unit tests like `ScoreObserver`.

**Phase 2 — `feat/net` (completes the first-branch demo).** Create `protocol/` with
round-trip tests (`decode(encode(state)) == state`, `"WQe2e5"` parse, version/size rejection).
`server/` transport + orchestration tested with a `FakeWebSocket` (async iterator yielding
queued frames, capturing sends) + `FakeClock`: two fakes connect → first White / second Black
→ `MoveCommand` → assert `MoveAck` + broadcast `StateFrame`. `client/` `RemoteEngineProxy` +
`ws_client` + `net_bus_adapter`: proxy unit tests over decoded frames (snapshot/motions/
legal-cache/move ack), bridge test asserting atomic bundle-swap consistency. CLI `home_screen`
tested as a pure function over injected stdin/stdout. **Logging on both ends from here** —
assert records via a capturing handler.

**Phase 3 — `feat/auth`.** `persistence/UsersRepo` (sqlite `:memory:` in tests), `passwords`
(hash+salt, params from config), users table, Elo start 1200. `AuthService` tests:
register/login, wrong password → `ErrorFrame(unauthenticated)`. Home screen upgraded to
username + password.

**Phase 4 — `feat/matchmaking`.** `Matchmaker` (±elo window, 60 s timeout via injected clock):
two tickets in window → `MatchFound`; timeout → `MatchTimeout`. `RoomService` (opaque room IDs,
first=White/second=Black/rest=spectators), room ID shown on screen. OS popup is an entry-point
concern; the service stays UI-free and unit-tested.

**Phase 5 — `feat/resign`.** On socket drop, orchestrator starts a `disconnect_grace_ms`
countdown (injected clock), broadcasts `OpponentDisconnected(grace)` (client shows the visual
countdown); on expiry applies an Elo forfeit via `UsersRepo` and broadcasts `ResignResult`.
Tests: fake disconnect + fake clock advance → countdown frames then Elo delta.

---

## Verification (end-to-end)
- **Unit/integration:** `pytest` (esp. `tests/test_layer_boundaries.py` — proves no layer
  leaks and the new layers are constrained), plus the protocol round-trip, server two-fake
  handshake+move, and client proxy/bridge tests described per phase. The user runs the suite.
- **Phase-1 sanity:** run the existing GUI (`python -m kongfuchess.gui`) — score/moves panel
  and new sound/animation observers now fire off the engine's bus, unchanged behavior.
- **Phase-2 demo (the headline):** three terminals — `python -m kongfuchess.server`, then two
  `python -m kongfuchess.client` (each logs in with a username in its shell). First client is
  White, second Black; a move on one window travels through the server and appears on both;
  both server and client write logs. Confirms: WS server starts, clients connect, white/black
  assignment, server-validated moves, identical broadcast state, bus events forwarded to
  clients — the requirement checklist.
- **Later phases** each add their own runnable demo (login+password, Play matchmaking, room
  create/join, disconnect countdown → Elo change).
- Keep `CLAUDE.md` + `README.md` layer tables in sync as each layer lands (project convention
  enforced by the `remind_tests` hook).
