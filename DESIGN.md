# Mist — Design Specification (`0.1.0-dev`)

**Mist** is an AI-agent-first, deterministic 3D game engine written in pure [Rain `0.11.0`](https://github.com/robertguss/rain), with baked-in procedural SDF/CSG 3D modeling and native Vercel Preview / Figma-style spatial and temporal Review Pins.

---

## 1. Users, Roles & Core Workflow

| Role | Primary Interface | Owns |
| --- | --- | --- |
| **AI Coding Agent** *(primary user)* | Headless CLI (`mist ...`) + stdio **MCP** server + pure Rain & JSON files | Writing game logic, authoring procedural 3D models, stepping simulations, visually inspecting renders, running deterministic replay tests, and resolving Review Pins |
| **Human Game Designer** | Thin local browser player & review viewport (`mist play`) | Directing game feel, playing live at 60 FPS (macOS, Linux, remote Linux VMs via private tunnel, iPhone), scrubbing replays, and dropping spatial Review Pins on entities and named 3D sub-parts |

### The Closed Agent-Human Loop

```text
  1. Human plays in thin local browser viewport and drops a Spatial Review Pin
        │
        ▼
  2. Agent edits pure Rain game logic / SDF 3D model recipes / JSON scene
        │
        ▼
  3. Agent runs headless verification loop (zero browser, zero GPU required):
       mist check            -> rain check/format + lexical print_*/comment + schema checks
       mist model sheet      -> 4-angle orthographic PNG contact sheet (CPU raster)
       mist step / shot      -> deterministic 60 Hz sim + headless CPU PNG
       mist test             -> replay regression tapes + field-level divergence diff
       mist pins resolve     -> attaches before/after PNG proofs + replay status
        │
        ▼
  4. Human plays live in browser viewport (mist play) & inspects before/after pin diff
```

---

## 2. Package Layout & AOT Execution Model (Rain `0.11.0`)

Rain `0.11.0` is strictly AOT-compiled with zero dynamic linking, zero runtime reflection, no escaping closures (`R105`), no closures inside `when` (`R606`), real OS capability handlers restricted to the entry module (`R501`), `rain lock` forbidding a package from containing its own consumer (`tools/rain_pkg.py:255`), and no `subdir` field on `{ git, rev }` dependencies (`tools/rain_pkg.py:243`). Mist's layout satisfies both in-repo siblings and external `{ git, rev }` consumers cleanly:

### Dual-Manifest Repository & Consumer Layout
A 6-line root `rain.toml` (`src_dir = "engine/src"`) serves external `{ git, rev }` consumers, while `engine/rain.toml` (`src_dir = "src"`) serves in-repo sibling consumers (`examples/courier/` depending on `../../engine`) with identical `import mist.Mist` syntax:

```text
mist/
├── rain.toml                   # package "mist", src_dir = "engine/src" (for external git rev deps)
├── bin/mist                    # thin Python 3 CLI launcher (inherited stdio exec + OS flock)
├── engine/
│   ├── rain.toml               # package "mist", src_dir = "src" (for in-repo path siblings)
│   ├── src/                    # engine modules (Mist, Geometry, Ecs, Sdf, Mesher, ...)
│   └── web/                    # minimal WebGL2 + Review Pin browser client
├── examples/
│   └── courier/                # v0.1 showcase game depending on ../../engine
└── docs/
```

A consumer game project mirrors `examples/courier/`:

```text
my_game/
├── rain.toml                   # [dependencies] mist = { path = "../../engine" } or { git, rev }
├── rain.lock                   # pinned Rain inputs
├── src/
│   ├── main.rain               # installs 6 OS handlers, implements GameApp, calls Mist.run_app
│   ├── game.rain               # pure deterministic 60 Hz gameplay rules
│   └── models/
│       ├── robot.rain          # named SDF/CSG parts + rigid animated sub-part groups
│       └── stone_arch.rain     # parametric architectural prop
├── scenes/
│   └── island.scene.json       # entity placements, lights, camera, tuning (hot-reloadable)
├── replays/
│   ├── recordings/             # immutable raw human play recordings
│   └── regressions/            # approved regression tapes (inputs + digests + keyframes)
├── pins/
│   └── pins.json               # tracked lightweight Review Pin metadata
└── .mist/                      # gitignored local caches, lock, pin PNGs, and .snap.json snapshots
```

### Static Trait Control Flow, Linear Game Cleanup & Launcher Contract
1. **Engine Library Contract (`engine/`):** `engine/src/mist.rain` (`module Mist`) exports `pub trait GameApp` with static monomorphized methods:
   - `fn init(app: inout Self, world: inout World) -> Result(Unit, MistError)`
   - `fn step(app: inout Self, world: inout World, input: read TickInput) -> Unit`
   - `fn visit_state(app: read Self, v: inout StateVisitor) -> Unit`
   - `fn restore_state(app: inout Self, r: inout StateReader) -> Result(Unit, MistError)`
   - `fn build_model(app: read Self, model_id: Int, out: inout SdfBuilder) -> Result(Unit, MistError)`
   - `fn close_app(app: take Self) -> Unit`
   Because any game struct holding `List`, `Map`, `Set`, or `ByteBuf` is `Linear` (`R201`), trait-qualified `close GameApp.close_app(...)` fails `R204`, `try` inside `-> Int` fails `R306`, and cross-package generic monomorphization typechecks inside the consumer module (`R308`/`R402`/`R403`):
   - `Mist` exports `pub fn close_generic_app[G: GameApp](app: take G) -> Unit { GameApp.close_app(take app) }` plus public non-generic delegates (`Mist.new_world`, `Mist.free_world`, etc.) wrapping `Ecs.*` so consumer entry modules only need `import mist.Mist` (avoiding `R401` on cross-module calls inside monomorphized generics).
   - `pub fn run_app[G: GameApp](app: take G) -> Int with Env, Stdio, Files, Clock, Net, Entropy` delegates to `Mist.run_app_result(take app)` (type parameter inferred at call sites; explicit `[G]` fails `R002`) returning `Result(Int, MistError)` and matches its `Result` into an integer exit code.
   - Inside `Mist.run_app_result`, `with cown app_c = app { ... } close Mist.close_generic_app(take app_c)` is the **outermost** statement (preceding every `try`), followed by `let w = try Mist.new_world()` inside `with cown world_c = w { ... } close Mist.free_world(take world_c)`, calling only `Mist.*` module-qualified `pub fn` helpers.
   - `my_game/src/main.rain` installs the 6 entry-module handlers (`OsEnv`, `OsStdio`, `OsFiles`, `OsClock`, `OsEntropy`, `Evented`) in `fn main() -> Int` and calls `Mist.run_app(MyGame { ... })`.
2. **Thin `bin/mist` Development Launcher:** Because Rain's `proc_run` supplies an empty stdin and buffers stdout/stderr (`REFERENCE.md`), and Rain `0.11.0` lacks `O_EXCL` / advisory file locks (`runtime/rain_rt_sys.c:676`, `rain_rt_os.c:335`), `bin/mist` is a thin zero-dependency Python 3 launcher (matching `bin/rain` itself) that:
   - Discovers the project's `rain.toml`, verifies version parity between root `rain.toml` and `engine/rain.toml`, and refreshes local `rain.lock` when a sibling `engine/` path changes.
   - Runs `rain check --forbid-comments`, `rain format --check --forbid-comments`, `rain test --sanitize`, language-specific zero-comment scans on `bin/` and `engine/web/`, and a **string/char-literal-aware lexical `.rain` token scanner** rejecting ambient `print_int`, `print_float`, `bytes_print`, and `slice_print` calls (since `rain inspect --json` omits compiler builtins; `RF-08`)—even when game code currently fails to compile.
   - Exports `MIST_WEB_DIR=<mist_root>/engine/web` (overridable via `--web-dir` on `bin/mist`), keeps all build/compiler messages strictly on `stderr`, re-runs the ambient `print_*` guard before `mist mcp`, and **`exec`s the compiled game executable with inherited stdin/stdout/stderr**.
   - Owns all writable project sessions: creates `.mist/` with mode `0700`, acquires a kernel-released OS advisory lock (`fcntl.flock` on `.mist/project.lock`), marks the lock FD explicitly inheritable (`os.set_inheritable(lock_fd, True)`, overriding Python PEP 446 `FD_CLOEXEC`) immediately before `exec`, and sets `os.umask(0o077)` (or pre-creates `0600` `.mist/play.control.json`) before launching `mist play`, offline `mist pins` mutations, and `mist mcp` write sessions—eliminating multi-writer races and stale-PID heuristics cleanly. Direct `rain run -- play` without launcher-owned lock inheritance runs strictly **read-only** (no control descriptor and no pin writes).
3. **AOT Edit & Hot-Reload Lifecycle:**
   - **JSON scene/tuning edits (`scenes/*.scene.json`):** Validated off-thread and staged at the next tick boundary in-process without restarting `mist play`, retaining the prior scene on validation error. On reload, the host either resets cleanly to tick 0 or persists a restorable segment-0 `.snap.json` baseline plus an immutable copy of the staged scene JSON under `.mist/segments/` so the new tape segment is independently replayable.
   - **Rain source edits (`src/**/*.rain`):** Rebuilt by `bin/mist` via `~/.cache/rain`. Running `mist play` or `mist mcp` sessions report `build_id` (SHA-256 of compiled binary inputs) and cleanly restart/reject stale sessions when code changes.

---

## 3. Architectural Pillars

### Pillar 1 — Deterministic 60 Hz Simulation, Generational ECS & Field-Level Replay Diffs
- **Fixed timestep & host clock:** Strictly 60 Hz (`dt = 1.0 / 60.0` seconds) with zero dependence on wall-clock delta inside simulation. In live `mist play`, a monotonic integer-ms host accumulator (`elapsed_ms * 60`, consuming `1000` units per tick, bounded catch-up, explicit pause on overload) advances ticks and records quantized accepted input per tick (including touch controls, focus-loss release, and input sequence numbers).
- **Pure simulation boundary:** `Geometry`, `Ecs`, `Sdf`, `Physics`, and `GameApp.step` declare **zero OS effects**. `bin/mist` lexically bans ambient `print_int`, `print_float`, `bytes_print`, and `slice_print` calls across engine and game `.rain` modules (and `sim_*` calls outside `test "..."` blocks / explicit fault-aware helpers).
- **Generational ECS (`engine/src/ecs.rain`):** Rain `0.11.0`'s `Pool(T)` / `PoolHandle(T, r)` cannot live inside a `World` struct field (`R302`/`R109`), cannot be stored in `List` (`R303`), and lacks an iteration API (`RF-02`). Mist instead uses a region-free `Free` value ID:
  ```text
  derive(Eq, Hash, Ord)
  pub value struct EntityId { slot: u32, gen: u32 }
  ```
  backed inside `pub linear struct World` by dense `List(SlotMeta)` (`gen: u32, alive: Bool, dense_row: u32`), a reverse `List(EntityId)` for swap-remove repair, a deterministic free-slot `List(Int)` (retiring a slot if `u32` generation exhausts), a monotonic `next_spawn_serial: Int`, and flat dense `List(T)` component arrays (never iterated via unordered `Map`/`Set`). Saved scene/pin references use stable scene entity keys + deterministic spawn serials.
- **Canonical Floating-Point Hygiene (`engine/src/geometry.rain`):** Because `rain_float_to_bits(-0.0)` preserves the sign bit while JSON writes `0.0` (`RF-05`), every `Float64` written to state visitors, digests, JSON, or `RenderPacket` passes through `canon_f64` (`-0.0 -> +0.0`; non-finite `NaN`/`Inf` in ECS state fails tick invariant checks loudly). All normalizations use `safe_norm3(v, fallback)` with `len_sq > 1.0e-18`.
- **Zero-Alloc Per-Tick Digests, Inverse State Snapshots & Field Blame (`engine/src/replay.rain`):**
  - `GameApp.visit_state(read Self, inout StateVisitor)` and its fallible inverse `GameApp.restore_state(inout Self, inout StateReader) -> Result(Unit, MistError)` emit and restore versioned typed records in deterministic sorted order `(owner_id, component_id, field_id)` covering all live ECS entities, **dead-slot generations, free-list order, `next_spawn_serial`, RNG state, contact cache, timers, and custom game state**. Hashing, `mist inspect`, snapshots, and diffing all consume this single canonical schema so they can never drift.
  - Every 60 Hz tick computes a **zero-allocation stack 64-bit tick digest** (`fnv1a64` + SplitMix64 finalizer using `(lo63 | (1 << 63))` signed literal construction and masked logical `ushr64` with wrapping `(1 << (64 - k)) -% 1` for Wuffs `R503`, formatted as 16-char SSO `Bytes` with `0` heap allocs and `0` VOPR events).
  - Full `Crypto.sha256_hex` (64 hex chars) hashes content-addressed assets (scenes, SDF recipes, meshes), keyframe checkpoints, pin captures, and final replay digests.
  - Approved regression tapes (`replays/regressions/*.json`, separate from raw human recordings in `replays/recordings/`) store RLE quantized inputs, per-tick 64-bit digests, and canonical `StateVisitor` field snapshots at keyframes (every 60 ticks + assertion ticks + final tick). On divergence, `mist test` always reports the exact `first_diverging_tick` via per-tick digests, plus `sample_tick` and `(owner, field, expected, actual)` whenever an observed field difference exists at a sampled tick (or exact tick when comparing two runnable baselines), returning `mode: "tick_only"` for unsampled transient differences between keyframes or untraced tapes (distinguishing first observable difference from root cause).
  - **Seek contract (`v0.1`):** Replay seek replays deterministically from tick `0` (capped at `36,000` ticks = 10 minutes in `v0.1`) or restores from a saved `.snap.json` state snapshot via `Ecs.restore_world` + `GameApp.restore_state`. General arbitrary-tick checkpoint/rollback restore is deferred to `v0.2+`.

### Pillar 2 — Baked-In Procedural 3D Modeling & Parallel Manifold Surface Nets (No Blender, No Tripo3D)
LLMs fail on raw triangle vertex soup and excel at compact relational geometric programs paired with visual feedback.
- **Bounded Solid SDF/CSG Recipes (`engine/src/sdf.rain`):**
  - **Primitives (strictly bounded solids):** `sphere`, `rounded_box`, `capsule`, `cylinder`, `cone`, `torus`. Infinite `plane` is excluded from meshable models (optional analytical ground height lives only in scene collision if needed).
  - **Operations:** `union`, `smooth_union(k)`, `subtract`, `smooth_subtract(k)`, `intersect`.
  - **Transforms & Modifiers:** `translate`, `rotate`, `uniform_scale(s > 0)` (no non-uniform scale on SDFs—use primitive extents), `mirror_x/y/z`, `radial_array`.
  - **Named Semantic Parts, Rigid Animated Groups & Authored Layout Frames:**
    - Every part has a stable hierarchical path including mirror side and array index (e.g., `robot/arm_L/hand`, `arch/keystone`).
    - Independently animated rigid sub-parts (robot torso, head, arms, legs, spinning beacon crystal) are declared as **separate rigid child meshes** attached via named `Socket` frames—never fused into one monolithic static mesh.
    - Every part maintains two distinct bounds in a declared right-handed Y-up, `-Z`-forward local frame:
      1. **`outer_aabb`** (for meshing domain and broadphase): exact analytical support bounds for each rotated primitive plus `+k/4` margin on `smooth_union(k)` and a verified `>= 2`-cell exterior halo.
      2. **`layout_box` & named `Socket`s** (for relational placement `on_top_of`, `under`, `flush_front`, `centered_on`, `attach_socket`): deterministic authored/primitive frames with an optional 1D axis surface probe when seating onto a CSG-carved surface; duplicate paths, cycles, and non-finite transforms are rejected at recipe compile time.
- **Rain-Safe Parallel Manifold Surface Nets (`engine/src/mesher.rain`):**
  - Compiled SDF graphs live in bounded postorder value records (`List(SdfNode)` with validated integer operand indices, `depth <= 64`, acyclic), avoiding `Arena`/`FrozenArena` `R303` traps (`RF-03`).
  - Meshing passes `nodes: read List(SdfNode)` as a parameter into a bounded Z-slab launcher (`const MESHER_WORKERS: Int = 4` via `scope { spawn }`) evaluating **rolling 2-slice Z-slab planes** with a **1-cell Z-halo `[z0 - 1, z1)`** per slab (so `1`-worker and `4`-worker seams match identically, and no `List` ever exceeds Rain's `1,048,576` cap; `MAX_GRID_DIM = 128`: `preview = 64`, `high = 96`, `hard_max = 128`, `sim = 16`, Wuffs-proved local `let` bounds).
  - To respect Rain `0.11.0`'s `R303` (`List(ChunkMesh)` cannot hold linear `List`/`ByteBuf` fields), `R601` (no moving owned bytes built outside `when`), `R306` (no `ok`/`err` inside non-`Result` functions), and `R606` (no `Sort.sort_by` inside `when`), the 4 statically launched workers write `SlabOut { ok_flag: Bool, data: Bytes }` into **4 dedicated output cowns (`out0`..`out3`, cloning bytes inside `when`)**, read back via value-producing `when (...) { ... yield ... }` requiring all 4 slabs to succeed before deterministic canonical `(z, y, x)` welding in fixed `0..3` slab order.
  - **Manifold Quality & Feature-Capture Gate:** Explicit inside convention (`f(p) <= 0`), **Manifold Surface Nets** 8-bit connected-component dual vertices (`1..4` vertices per active cell with fixed face-diagonal tie-breaking, preventing diagonal-saddle pinch non-manifold failures on carved arches), 2 steps of guarded true Newton projection (`v <- clamp(v - f(v) * grad / dot(grad, grad), cell_min + 0.05*h, cell_max - 0.05*h)` with `dot(grad, grad) > 1.0e-18` and `5%` cell-inset clamping preventing zero-area degenerate triangles), and crease-angle display-vertex normal/material splitting (`dot(n1, n2) < cos(45°)` or `flat_shaded`) keeping identical bitwise XYZ vertex positions (zero T-junction cracks). Before shading splits, an automated **manifold half-edge validator** verifies every half-edge `(u, v)` has an opposite `(v, u)`, single-cycle vertex links, `0` `NaN`s, and `0` degenerate triangles. After per-triangle provenance assignment, a **feature-coverage gate** combines a `>= 1.5 * h` bounding-volume precheck with an **actual output coverage check** requiring every required visible named part (excluding intentionally hidden construction operands) to own `>= 1` non-degenerate triangle in its rigid group—returning typed errors (`UnderResolved`, `AmbiguousCell`, `EmptyMesh`, `BudgetExceeded`).
  - **Content Caching & Streaming Export:** Meshes are cached under `.mist/cache/` by SHA-256 of normalized graph, parameters, transforms, domain, resolution, material table, and mesher revision. Exports (`.obj` in Phase 2A, `.glb` in Phase 5) stream to disk via `file_open` + `<= 64 KiB` `file_write_chunk` loops that advance strictly by acknowledged `ok(written)` bytes (handling short writes cleanly and never hitting Rain's `16 MiB` `ByteBuf` cap).
- **Deterministic Part Provenance & Single Authoritative Picker (`engine/src/picking.rain`):**
  - SDF evaluation returns `(dist: Float64, part_id: u16, mat: Material)`.
    - `union` / `smooth_union(k)`: material blends smoothly on `smooth_union`; discrete `part_id` picks the closer branch (`d_left < d_right`, breaking exact ties by stable hierarchical path) and records `seam_runner_up` whenever `|d_left - d_right| < max(k, 1.0e-4)`.
    - `intersect`: discrete `part_id` picks the active max-distance boundary branch (`d_left > d_right`, tie-broken by stable path) and records `seam_runner_up` within `1.0e-4`.
    - `subtract` / `smooth_subtract(k)`: unnamed cutters (`part_id == 0`) inherit the target's `part_id` so carved faces belong to the carved object unless explicitly named.
  - Each extracted triangle stores discrete `part_id` and `seam_runner_up` evaluated at its zero-projected centroid; display attributes split across `part_id` seams while preserving identical XYZ positions.
  - `engine/src/picking.rain` is the **single authoritative ray-to-triangle picker** over the exact visible `RenderPacket` camera and meshes for both headless CLI and browser clicks (`POST /api/pick` / `POST /api/pins`), breaking equal-depth hits deterministically by `(entity_id, part_group_id, tri_index)` and returning `entity`, `part_path`, `seam_runner_up`, `world_pos`, `local_pos`, `world_normal`, `barycentric`, and `tri_index` (background clicks emit `mode: "view"` pins).
- **Aesthetic Target:** Cohesive, stylized sculptural 3D (*Tunic*, *Monument Valley*, *Superhot*)—explicitly not photorealistic AAA scan meshes.

### Pillar 3 — Conservative 3-Sphere Kinematic + SDF Collision (`engine/src/physics.rain`)
CSG operations such as `intersect` (`max(d1, d2)`) yield conservative signed implicit bounds rather than exact Euclidean distances. Mist specifies an explicit conservative solver:
- **Broadphase & Transforms:** Swept AABB broadphase over entities sorted deterministically by `EntityId`. Collidable SDF entities require `uniform_scale > 0` (falling back to AABB proxies where bounds are unknown).
- **3-Sphere Capsule Spine & Combined-Motion Substepping:** Character capsule is approximated by a vertical 3-sphere spine (`foot`, `waist`, `head`). Both platform carry (linear + angular delta at the rider's offset) and character velocity are combined into a single relative motion vector substepped in `1..8` bounded steps so per-substep displacement `<= 0.25 * sphere_radius` (preventing thin-arch or fast-carry tunneling), with an explicit max combined displacement/speed cap (clamping or failing loudly in diagnostics on excess motion).
- **Crease Slide & Grounding:** 4-iteration Gauss-Seidel depenetration with **two-plane crease projection** (projecting velocity onto `safe_norm3(n1 x n2)` when normals meet at a crease, or retaining pure tangential slide when planes are parallel/antiparallel with `|n1 x n2| < 1.0e-6`), `safe_norm3` zero-gradient fallback, explicit max walkable slope angle, coyote-time counter, and downward ground-snap applied only when descending outside jump grace.
- **Locked Per-Tick Order:**
  `(1) Quantized input decode -> (2) Advance moving platforms & rigid sub-parts + compute linear/angular deltas -> (3) Substepped combined platform-carry + character move-and-slide + ground-snap -> (4) GameApp.step -> (5) Stack 64-bit tick digest`.

### Pillar 4 — Single Visual Oracle, `RenderPacket` Wire Stream & Pluggable Viewports
Simulation never touches rendering or browser APIs. Each frame serializes a versioned binary **`RenderPacket`** into a bounded `ByteBuf` using sequential fixed-size `wire(le) struct` records (respecting Rain's `R303` rule on `wire` structs):
- `PacketHeaderWire` (magic, major/minor version, byte_len, tick, seq, scene_rev, instance_count, light_count, pin_count, checked section spans)
- `CameraWire` (explicit right-handed view & projection matrices, `fov_y_deg`/`ortho_height`, `near`, `far`, `viewport_w`, `viewport_h`, projection kind)
- `N × InstanceWire` (`entity_slot: u32, entity_gen: u32, mesh_sha256_prefix/id, part_group_id: u16, flags: u16, m00..m33: f32`)
- `L × LightWire` + `M × PinAnchorWire`

Only the `wire_view` decode path is zero-copy; meshes/part tables are fetched once by immutable SHA-256 content ID.

**One Shared Visual Oracle (Zero Raymarcher Drift):**
We intentionally **omit** a separate CPU SDF raymarcher renderer in `v0.1.0` so AI agents and humans always inspect the exact same Surface Nets geometry (and `-O0 --sanitize` tests stay fast):
1. **`HeadlessRenderer` (`engine/src/render_cpu.rain`, Pure Rain CPU, `v0.1.0`):** Tiled software triangle rasterizer consuming `RenderPacket` + extracted Surface Nets meshes with the exact same simple opaque lighting model (hemisphere + directional sun + depth fog), coordinate handedness, winding, culling, and near/far clip rules as WebGL2. Writes valid PNGs (`engine/src/png.rain`: PNG signature, IHDR, filter-0 scanlines, stored DEFLATE blocks `<= 65,535` B, Adler-32, CRC-32, IEND; capped at `768x768` default / `1024x1024` max for 4-angle contact sheets and `640x360` default / `1280x720` max for `mist shot`, well below Rain's `16 MiB` `ByteBuf` cap).
2. **`BrowserViewport` (`engine/web/`, WebGL2 `GLSL ES 3.00` Only, `v0.1.0`):** Minimal WebGL2 canvas + mobile-responsive controls + calm editorial Review Pin overlay consuming the exact same meshes, `RenderPacket`, and lighting equation. Dual WebGPU maintenance is cut from `v0.1.0`.
3. **`NativeGpuRenderer` (`v0.2+`):** Future standalone desktop GPU window via Rain's audited C-ABI FFI (`with Ffi` + `sokol_gfx`/`SDL3`) dropping cleanly behind `RenderPacket` (with its own future asset-upload, input, and shutdown contract).

### Pillar 5 — Concurrent `Evented` WebSocket Server & Browser Trust Boundary (`mist play`)
Because Rain `0.11.0`'s high-level `std.Http.serve` handles connections serially, hardcodes `text/plain`, and rejects `Connection`/`Transfer-Encoding` in `Http.write_response_headers` (`RF-06`), `engine/src/server.rain` runs directly over `Evented` `TcpListener`:
- **Concurrency, Asset Limits & Streaming:** Bounded `tcp_accept_for` loop spawning scoped connection fibers (`scope { spawn [take stream, ...] }`) with explicit client cap, per-connection timeouts, `Http.parse_request_head` / `Http.parse_request` + `Http.write_response_headers` for static `web/` assets (loaded via CWE-22-safe `Dir` opened on `MIST_WEB_DIR` / `--web-dir`), immutable `/api/meshes/<sha256>` blobs (header + body capped `< 15 MiB` or streamed in raw TCP chunks with explicit `Content-Length`), and JSON REST endpoints (`/api/session`, `/api/pick`, `/api/pins`).
- **Live 60 FPS Binary WebSockets (`engine/src/ws.rain`):** For `/ws`, verify comma-tokenized `Connection` header (e.g., `keep-alive, Upgrade`) and `Upgrade: websocket`, bypass `Http.write_response_headers`, and write raw `HTTP/1.1 101 Switching Protocols` into `ByteBuf` + `tcp_send_buf` using a self-contained ~80-line pure-Rain `sha1` helper + `std.Base64.encode`. Push binary RFC 6455 frames (`opcode 0x02`) carrying `RenderPacket` (dropping only queued **unsent** frames for slow clients, sending outside locks, and closing + resynchronizing immediately on any incomplete `tcp_send_buf` timeout/error so framing is never corrupted) and read 16-byte client `InputWire` frames.
- **Real-Browser Trust Boundary & Anti-Prompt-Injection Security:** Because an AI coding agent reads Review Pin notes and edits `.rain` code, unauthenticated local or LAN endpoints expose Cross-Site WebSocket Hijacking (CSWSH) and drive-by prompt injection:
  - Bind via `tcp_listen_addr("127.0.0.1", 7420)` by default (`tcp_listen` hardcodes loopback); expose explicit `--host <addr>` and `--public-origin <scheme://host[:port]>` (requiring an explicit interface IP or `--public-origin` instead of wildcard `Host: 0.0.0.0`, and documenting an authenticated private HTTPS tunnel such as Tailscale / `exe.dev` proxy to loopback for iPhone and remote VMs with no cloud account required).
  - Generate a 128-bit per-launch session secret via `OsEntropy` (`entropy_fill`) and print `<public-origin>/#token=<hex>` (defaulting `<public-origin>` to `http://<host>:<port>`). The launch token stays valid for the `mist play` process lifetime so both desktop and iPhone can pair cleanly. Because URL fragments (`#...`) are never transmitted in HTTP requests or server logs, browser JS reads `location.hash`, strips it via `history.replaceState`, and exchanges it via `POST /api/session` (`Content-Type: application/json`, verified in constant time with `Crypto.ct_eq`) for a host-only cookie:
    `Set-Cookie: mist_session=<hex>; Path=/; HttpOnly; SameSite=Strict[; Secure]` (adding `; Secure` when `<public-origin>` uses `https://`, never trusting unauthenticated `X-Forwarded-Proto`; explicit `Path=/` ensures `/ws` receives the cookie per RFC 6265 §5.1.4).
  - **RFC-compliant header & cookie checks:**
    - Scan **all** `Cookie:` header lines in `req.headers_block` (not only the first via `Http.header_get`, supporting multi-header HTTP/2→HTTP/1.1 proxies and multi-cookie localhost jars) and split `;`-delimited `name=value` pairs to verify `mist_session` via `Crypto.ct_eq`.
    - Pin `Host` to `<public-origin>`'s authority.
    - Require exact matching `Origin` AND reject `Sec-Fetch-Site: cross-site` on all `POST` mutations and `/ws` upgrades.
    - On private `GET`/`HEAD` reads (`/api/meshes/*`, `/api/pins`), require the valid `mist_session` cookie, reject `Sec-Fetch-Site: cross-site`, and validate `Origin` **only when present** (respecting WHATWG Fetch, where browsers omit `Origin` on same-origin `GET` requests).
  - Serve static files strictly through CWE-22-safe `Dir` capabilities; enforce strict request-size caps; expose zero browser routes for arbitrary CLI commands, file paths, or processes; render pin notes strictly as plain text and tag them as untrusted human-feedback data when returned to agents.

### Pillar 6 — Spatial & Temporal Review Pins (Vercel Preview / Figma for 3D Games)
The human designer's primary collaboration workflow—zero heavyweight visual editor:
- In `mist play`, pausing locks onto a confirmed authoritative tick packet before picking; clicking any entity/part (or clicking a standalone model in model-review mode) calls `POST /api/pins`, which runs `engine/src/picking.rain` and captures an immutable, versioned Review Pin.
- Lightweight metadata lives in tracked `pins/pins.json`; binary before/after PNGs and **per-pin full restorable `.snap.json` state snapshots** (matching `Ecs.restore_world` + `GameApp.restore_state` and carrying an explicit `state_schema_version` decoupled from `game_build_sha256`) live under gitignored `.mist/pins/` (keeping git 100% binary-free while allowing local recovery of `pin_002` even after fixing `pin_001` diverges the replay tape; if `.mist/pins/` artifacts are absent on a fresh checkout or the state schema changed incompatibly, Mist reports explicit `missing_snapshot` or `incompatible_schema` statuses rather than failing silently).

```json
{
  "schema_version": 1,
  "id": "pin_001",
  "mode": "scene",
  "status": "open",
  "revisions": {
    "state_schema_version": 1,
    "game_build_sha256": "e3b0c442...",
    "scene_sha256": "9f86d081...",
    "recipe_sha256": "4b227777...",
    "mesh_sha256": "ef2d127d..."
  },
  "playback": {
    "tick": 284,
    "tick_digest_64": "a91f0c4e82b1d703",
    "replay_path": "replays/recordings/session_04.json",
    "snapshot_path": ".mist/pins/pin_001.snap.json"
  },
  "target": {
    "entity": "stone_arch_03",
    "part": "arch/keystone",
    "seam_runner_up": "arch/left_pillar",
    "tri_index": 1482,
    "world_pos": [4.2, 3.1, -1.8],
    "local_pos": [0.0, 1.4, 0.0],
    "world_normal": [0.0, -0.94, 0.34],
    "screen_uv": [0.52, 0.44],
    "barycentric": [0.31, 0.48, 0.21]
  },
  "camera": {
    "projection": "perspective",
    "pos": [8.0, 5.5, 6.2],
    "look_at": [4.2, 3.1, -1.8],
    "up": [0.0, 1.0, 0.0],
    "fov_y_deg": 55.0,
    "near": 0.1,
    "far": 200.0,
    "viewport_px": [1280, 720]
  },
  "note": "Make this arch thicker and fix the robot's foot clipping on the inner curve.",
  "before_screenshot": ".mist/pins/pin_001_before.png",
  "resolution": null
}
```

- For `mode: "model"`, `playback` is `null` and `model_review: { model_id, params_json, view_preset }` replaces it.
- **Single-Writer Locking & Atomic Persistence:**
  - `bin/mist` creates `.mist/` (`0700`), holds a kernel-released OS advisory lock (`fcntl.flock` on `.mist/project.lock`, marked `os.set_inheritable(lock_fd, True)` right before `exec`) for `mist play` and offline pin mutations (auto-released by the OS if any process dies), and sets `os.umask(0o077)` (or pre-creates `0600` `.mist/play.control.json`) so control credentials are never created `0644`. Direct `rain run -- play` without launcher ownership runs read-only (no control file, no pin writes).
  - While launcher-owned `mist play` holds the lock, it publishes `0600` `.mist/play.control.json` (loopback port + separate per-run CLI control token, removed on clean shutdown); CLI and MCP pin mutations detect the active lock, authenticate to that loopback control route, and serialize through the running server (or fail cleanly with `busy` if unreachable).
  - Every pin write stages and `file_sync`s immutable generated artifacts under `.mist/pins/` before atomically `file_rename`ing `pins/pins.json` with expected manifest revision + idempotency key.
- Resolving a pin recomputes the captured state digest before rendering with updated assets, records `{ resolved_revision, after_tick_digest_64, first_divergence, replay_status, reply, after_screenshot }`, and reports stale/missing targets cleanly rather than silently retargeting.

---

## 4. Agent CLI & Stdio MCP Surface

Every capability shares structured `--json` schemas between the CLI (`mist ...`) and Mist's built-in stdio **MCP server** (`mist mcp`):

| Command / Tool | Purpose |
| --- | --- |
| `mist check [dir]` | Launcher-driven check: `rain check/format --forbid-comments`, lexical ambient `print_*` ban, `bin/` & `engine/web/` comment scan, dual `rain.toml` version parity, JSON schema + duplicate-key checks (`Json.obj_entry_at`), and model/replay ref validation (in-process MCP `mist_check` runs scene/schema/model validators directly without requiring `Process` capability, or bridges through `bin/mist` when launched via it) |
| `mist step [scene] --ticks N [--replay FILE]` | Run deterministic 60 Hz headless simulation; return tick, 64-bit digest, checkpoint SHA-256, and entity summary |
| `mist inspect <entity> [--at TICK \| --pin ID]` | Return structured transform, components, custom `StateVisitor` fields, and part bounds |
| `mist shot [scene] [--at TICK \| --pin ID] [--camera ...] --out FILE` | Render deterministic headless PNG via `engine/src/render_cpu.rain` |
| `mist model sheet <model_id> --out FILE` | Render 4-angle orthographic contact sheet (`front, right, top, iso`) + manifold/triangle stats |
| `mist model export <model_id> --format obj\|glb --out FILE` | Stream validated Surface Nets mesh to `.obj` (Phase 2A) or `.glb` (Phase 5) |
| `mist test [dir]` | Replay approved `replays/regressions/*.json`; return `first_diverging_tick` plus `(sample_tick, owner, field, expected, actual)` or `mode: "tick_only"` |
| `mist pins list\|show\|resolve` | *(Activated in Phase 4)* Inspect open Review Pins, jump via tape or `.snap.json`, and attach verified after-shots |
| `mist play [scene] [--host 127.0.0.1] [--port 7420] [--public-origin URL] [--web-dir DIR]` | Serve authenticated WebGL2 player + spatial Review Pin viewport (launcher/supervised process, never blocking stdio MCP) |
| `mist mcp` | Expose the non-blocking tool surface over **newline-delimited UTF-8 JSON-RPC 2.0** (`protocolVersion: "2024-11-05"`+) |

- **MCP Framing Hygiene:** `bin/mist` enforces the ambient `print_*` lexical check before `exec`ing `mist mcp` and keeps all compiler/build output on `stderr`. Inside `engine/src/mcp.rain`, accumulate `stdio_read_line` chunks up to `\n` within a bounded max frame size (draining/terminating cleanly on overflow, rejecting partial EOF), flush one JSON line per response checking `stdio_write` return values, write all logs strictly to `stderr`, return artifact paths/IDs rather than huge inline PNGs, and factor `Mcp.parse_and_route(req: Slice(r))` / `Mcp.handle_json_line(req: Slice(r), out: inout ByteBuf)` as pure functions so unit tests bypass `MockStdio`'s 1024-byte line cap. CLI parsing uses `Cli.*_with` schemas with explicit exit codes.

---

## 5. North-Star `v0.1.0` Showcase Game

Every `v0.1.0` milestone builds incrementally toward one playable stylized 3D mini-platformer: **Courier of the Arches** (`examples/courier/`)—a small articulated SDF robot hopping across carved floating stone arches and moving platforms to activate glowing beacons.

It proves all pillars simultaneously:
- Sibling two-package (`path = "../../engine"`) AND external (`{ git, rev }`) Rain `0.11.0` `GameApp` composition (including linear game state)
- Multi-part parametric SDF models with separate rigid animated limbs and carved stone arches
- Conservative 3-sphere SDF + combined moving-platform collision and 3rd-person camera
- Deterministic 60 Hz replay regression tests + cross-arch checksum parity (`aarch64-macos` == `x86_64-linux`)
- Live desktop & iPhone playtesting with at least 5 real spatial Review Pins resolved end-to-end

---

## 6. Constraints, Rain `0.11.0` Pinning & Explicit Non-Goals

### Constraints (Minimum Error Surface)
- **Pinned toolchain:** Rain **`0.11.0`** (`clang`, `ar`, `python3 3.11+`), leveraging `rain audit --json` trust receipts and Rain `0.11.0`'s structured `R503`/`R504`/`R505` Wuffs proof diagnostics.
- **Zero code comments:** Strictly enforced across `.rain` (`rain check/format --forbid-comments`) and `bin/` + `engine/web/*.{html,js,css}` via language-specific lexical comment scanning in `mist check` (permitting only byte-0 `#!/usr/bin/env python3` on executable `bin/mist`, string/URL-aware `/*` in `.css`, `//`+`/*` in `.js`, and `<!--` in `.html`).
- **Avoid Rain `0.11.0` stdlib module-name collision:** Do not name local modules `Math` or `Cli` (`RF-01`); use `Geometry` (`geometry.rain`) and `MistCli` (`mist_cli.rain`).
- **Zero repository build or binary bloat:** Rain caches stay in `~/.cache/rain`; generated pin PNGs, mesh caches, lockfile, control descriptor, and `.snap.json` snapshots stay in gitignored `.mist/`.
- **100% local, zero telemetry:** No accounts, no cloud dependencies, no external API keys required.
- **Pre-1.0 SemVer (`0.<minor>.<patch>`):** Single canonical version string (`0.1.0-dev` synced across `rain.toml`, `engine/rain.toml`, and `MIST_VERSION`); never bump to `1.0.0` without explicit human sign-off.
- **Platform targets:** macOS (Apple Silicon) + Linux for the engine; modern desktop & iPhone Safari/Chrome for the local browser viewport.

### Intentionally Left Out of `v0.1.0` (Deferred to `v0.2+`)
- **Audio & open-source music/SFX generation** (`v0.2`)
- **Native desktop GPU player via Audited C-ABI FFI** (`SDL3`/`sokol_gfx` behind `RenderPacket` with its own future asset/input/shutdown contract, `v0.2+`)
- **WebGPU dual browser backend** (WebGL2 `GLSL ES 3.00` only in `v0.1.0`)
- **CPU SDF raymarcher renderer** (unified on tiled CPU triangle rasterizer in `v0.1.0`)
- **Arbitrary-tick snapshot/rollback restore & multiplayer rollback netcode** (`v0.2+`)
- **Full rigid-body physics stacks/ragdolls & smooth skeletal skinning** (`v0.3+`)
- **Heavy visual scene editor UI**, photorealistic PBR texture baking, and Windows support
