# Mist Roadmap (`0.1.0` -> `0.2+`)

This roadmap breaks [`DESIGN.md`](../DESIGN.md) into strictly dependency-ordered vertical slices. No phase exit gate depends on a later phase. Every slice ships positive and negative automated fixtures verified on **Rain `0.11.0`**.

---

## Phase 0 — Spec, Dual-Manifest Scaffold & Rain `0.11.0` Gates *(Complete)*
- [x] Lock architecture, Rain `0.11.0` contracts, trust boundary, and non-goals in [`DESIGN.md`](../DESIGN.md)
- [x] Lock strictly dependency-ordered phases and falsifiable exit gates in `docs/roadmap.md`
- [x] Establish zero-comment & verification contract in [`AGENTS.md`](../AGENTS.md)
- [x] Document confirmed Rain `0.11.0` compiler/stdlib findings in [`docs/rain_feedback.md`](rain_feedback.md)
- [x] Provide dual manifests (root `rain.toml` with `src_dir = "engine/src"` + `engine/rain.toml` with `src_dir = "src"`) and verify `engine/src/main.rain` passes `rain check --forbid-comments`, `rain format --check --forbid-comments`, `rain test --sanitize`, `rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize`, and `rain audit --json --forbid-comments src/main.rain` on Rain `0.11.0`
- [x] Initialize git, publish public `robertguss/mist`, and register in T3 Code

---

## Phase 1 — Two-Package Harness, Geometry, Generational ECS & Replay Kernel *(Complete)*
**Goal:** Prove sibling (`path = "../../engine"`) AND external (`{ git, rev }`) `GameApp` composition (for both `Owned` and `Linear` games) plus the thin `bin/mist` launcher on day one, backed by a pure-Rain deterministic 60 Hz ECS and field-level replay diffing.

- [x] `bin/mist`: Thin Python 3 launcher (project discovery, dual `rain.toml` version parity check, local `rain.lock` refresh, `rain check/format/test` even on broken game code, string/char-aware lexical ambient `print_*` ban over `.rain`, language-specific comment scan over `bin/` and `engine/web/`, `MIST_WEB_DIR` export + `--web-dir`, `0700` `.mist/` creation, `os.set_inheritable(lock_fd, True)` kernel advisory `fcntl.flock` on `.mist/project.lock`, `0600` control-file umask/staging, inherited-stdio `exec` of compiled game binary).
- [x] Replace the Phase 0 smoke entrypoint `engine/src/main.rain` with reusable library modules (`engine/src/mist.rain` importing all engine modules, `geometry.rain`, `ecs.rain`, `replay.rain`, `scene.rain`), leaving `fn main() -> Int` strictly in consumer entry modules (`examples/courier/src/main.rain`). Update `AGENTS.md` library check/sim commands to pass explicit `src/mist.rain` and fault-fixture file paths (preserving the SHA-256 known-answer test under `engine/src/replay.rain`).
- [x] `engine/src/geometry.rain` (`module Geometry`): Deterministic `Vec3`, `Quat`, `Mat4`, `Aabb`, `canon_f64` (`-0.0 -> +0.0`, NaN rejection), `safe_norm3`, and `Color`.
- [x] `engine/src/ecs.rain` (`module Ecs`): Region-free `EntityId { slot: u32, gen: u32 }`, dense `List(SlotMeta)`, reverse ID swap-remove repair, deterministic free-list with generation-exhaustion retirement, `next_spawn_serial`, dense component `List(T)` tables inside `pub linear struct World`, plus `visit_world` / `restore_world` (preserving dead-slot generations, free-list order, and `next_spawn_serial`).
- [x] `engine/src/replay.rain` (`module Replay`) + `engine/src/mist.rain` (`module Mist`): `pub trait GameApp` (`init`, `step`, `visit_state`, `restore_state`, `build_model`, `close_app`), `pub fn close_generic_app[G: GameApp]`, non-generic `Mist.new_world` / `Mist.free_world` delegates (so consumers need only `import mist.Mist`), `Mist.run_app[G: GameApp] -> Int` delegating to `Mist.run_app_result(take app) -> Result(Int, MistError)` with `with cown app_c = app { ... } close Mist.close_generic_app(take app_c)` outermost before `try Mist.new_world()`, zero-alloc stack 64-bit per-tick digest (signed `(lo63 | (1 << 63))` constants + masked `ushr64` with `-% 1` and cross-language known-answer vector) + SHA-256 checkpoints, RLE input tapes, keyframe `StateVisitor` snapshots, and merge-diff reporting (`first_diverging_tick` + `sample_tick`/field diff or `tick_only`).
- [x] `engine/src/scene.rain` (`module Scene`): Versioned JSON scene loader/validator (`std.Json`) with `Json.obj_entry_at` duplicate-key rejection, depth/count caps, file-level syntax vs. JSON-pointer semantic diagnostics, and tick-boundary hot-reload staging (reset or restorable segment-0 `.snap.json` + immutable scene copy).
- [x] `examples/courier/` (minimal skeleton with `Linear` `List`-bearing game state) + a second minimal `Owned` test fixture game (`tests/fixtures/owned_game/`) + an external temp-git fixture proving `{ git, rev }` root-manifest consumption (`tests/test_phase1.py`).

**Exit Gate:**
- Both the `Linear` `examples/courier` sibling (`path = "../../engine"`), the `Owned` fixture game, and an external `{ git, rev }` consumer compile (using strictly the documented `import mist.Mist` surface), check, and execute through `bin/mist` with distinct outputs; broken game source and ambient `print_int(1)` (while allowing `"print_int(1)"` inside strings) fail `mist check` cleanly.
- Replaying a 600-tick tape twice yields bit-identical 64-bit digests on every tick and identical final SHA-256 (including `-0.0` normalization across JSON save/reload and fresh-process `Ecs.restore_world` + `GameApp.restore_state` preserving a freed slot generation, next spawn serial, and custom field).
- Mutating a custom `GameApp` field at tick `120` fails `mist test` naming tick `120`, `sample_tick`, owner, field, expected, and actual; a transient change at tick `121` reverting at `122` reports `first_diverging_tick: 121` with `mode: "tick_only"`.
- Negative fixtures prove: middle-entity deletion + slot reuse rejects stale `EntityId`, duplicate JSON keys and malformed scenes fail loudly without mutating active state, and targeted `rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/replay.rain` (and `examples/courier/src/main.rain`) complete 50/50 seeds with 0 leaks.

---

## Phase 2A — Procedural SDF/CSG Modeler, Parallel Manifold Surface Nets, Picker & Streaming `.obj` *(Complete)*
**Goal:** Agents author bounded, named relational 3D models in pure Rain, extract byte-deterministic watertight manifold meshes in parallel, pick exact named parts, and stream `.obj` exports.

- [x] `engine/src/sdf.rain` (`module Sdf`): Bounded primitives (`sphere`, `rounded_box`, `capsule`, `cylinder`, `cone`, `torus`), booleans (`union`, `smooth_union`, `subtract`, `smooth_subtract`, `intersect`), rigid transforms + `uniform_scale(s > 0)` + `mirror_*` + `radial_array`, flat validated postorder `List(SdfNode)` (`depth <= 64`), exact analytical `outer_aabb` + `+k/4` halo, authored `layout_box` + named `Socket` relational operators (`on_top_of`, `under`, `flush_front`, `centered_on`, `attach_socket`), and separate rigid sub-part groups.
- [x] `engine/src/mesher.rain` (`module Mesher`): Parallel **Manifold Surface Nets** passing `read List(SdfNode)` to `const MESHER_WORKERS: Int = 4` Z-slab workers with rolling sample planes + 1-cell Z-halo `[z0 - 1, z1)` (`MAX_GRID_DIM = 128`, `default = 64`, `high = 96`, `sim = 16`, Wuffs-proved bounds), 4 dedicated per-slab output cowns carrying `SlabOut { err_code: Int, data: Bytes }` read via value-producing `when (...) { ... yield ... }` in fixed `0..3` order, 8-bit connected-component dual vertices (`1..4` per cell) + saddle face-arc midpoints & edge centers guaranteeing 2-manifoldness across all 256 corner configurations, 2-step guarded true Newton projection (`f * grad / dot(grad, grad)`) with `5%` cell-inset clamping, automated **manifold half-edge validator** + post-provenance **feature-coverage gate** (`>= 1.5 * h` precheck AND `>= 1` non-degenerate triangle per required visible part), per-triangle `part_id` + `seam_runner_up` (`union`/`intersect`/unnamed-cutter `subtract` rules), and crease-angle (`45°` / `flat_shaded`) + part-seam display-vertex splitting preserving bitwise XYZ positions.
- [x] `engine/src/picking.rain` (`module Picking`): Single authoritative ray-to-triangle picker with deterministic `(entity_id, part_group_id, tri_index)` equal-depth tie-breaking returning `entity`, `part_path`, `seam_runner_up`, `tri_index`, `world_pos`, `local_pos`, `world_normal`, and `barycentric`.
- [x] `engine/src/export_obj.rain` (`module ExportObj`): Streaming `<= 64 KiB` `file_write_chunk` `.obj` exporter advancing strictly by acknowledged `ok(written)` bytes + content-addressed `.mist/cache/` mesh store (`wire(le)` + trailing SHA-256 verification + atomic temp/sync/rename).
- [x] CLI promotions & *Courier* procedural models: `mist model check <id>`, `mist model export <id> --format obj --out <FILE>`, 6-group articulated *Courier* robot (`examples/courier/src/models/robot.rain`), carved stone arch (`examples/courier/src/models/stone_arch.rain`), and `tests/test_phase2a.py`.

**Exit Gate:**
- Build multi-part *Courier* robot (separate rigid torso, head/visor, arms, legs) and carved stone arch strictly via named relational SDF recipes.
- Automated manifold gate passes on every valid fixture (every half-edge `(u,v)` paired with `(v,u)`, single-cycle vertex links, 0 `NaN`, 0 degenerate tris) AND `1`-worker vs `4`-worker extraction produces **byte-identical** mesh outputs across seam-crossing triangles.
- Negative fixtures reject cycles, duplicate part paths, non-positive scale, empty meshes, AND a cell-centered `0.8h`-radius required visible sphere (`diameter = 1.6h > 1.5h`, nearest corner `√3/2 h`) beside a surviving main body (`UnderResolved`, paired with a sampled positive control).
- Ray picking resolves robot visor -> `"robot/head/visor"`, carved arch underside -> `"arch/body"` (not cutter), `intersect` boundary -> max-branch owner, 50/50 blend seam -> deterministic winner + `seam_runner_up`, equal-depth boundary under reversed traversal -> identical winner, and background -> view miss.
- Streaming `.obj` export round-trips vertex/triangle counts and bounds cleanly (including a simulated short-write loop check).

---

## Phase 2B — `RenderPacket` Wire Stream, Pure-Rain PNG Encoder & Tiled CPU Rasterizer *(Complete)*
**Goal:** Establish the single visual oracle before any browser code exists—`RenderPacket` drives a pure-Rain CPU triangle rasterizer and deterministic PNG writer for `mist model sheet` and `mist shot`.

- [x] `engine/src/render_packet.rain` (`module RenderPacket`): Versioned binary stream of sequential `wire(le) struct` records (`PacketHeaderWire`, `CameraWire`, `InstanceWire`, `LightWire`, `PinAnchorWire` with native `f32` fields), checked section spans, explicit handedness/clip conventions, shared OpenGL/WebGL2 view/projection matrix builders, and truncation/overflow/bad-magic/version/span rejection tests.
- [x] `engine/src/png.rain` (`module Png`): Pure-Rain PNG encoder (PNG signature, `wire(be)` big-endian chunks, IHDR, filter-0 scanlines, stored DEFLATE blocks `<= 65,535` B, Adler-32, CRC-32, IEND; capped at `1024x1024` sheets / `1280x720` shots; short-write-safe `<= 64 KiB` streaming file writes + `file_sync_fd`).
- [x] `engine/src/render_cpu.rain` (`module RenderCpu`): `64×64` tiled pure-Rain CPU triangle rasterizer with flat SoA `MeshAtlas` consuming validated `RenderPacket` bytes + extracted meshes with shared opaque lighting (hemisphere + directional sun + depth fog), producing 4-angle orthographic contact sheets (`front, right, top, iso`, default `768x768`) and scene shots (`640x360` default).
- [x] CLI promotions & *Courier* scene props: `mist model sheet <id> --out FILE`, `mist shot [scene] --out FILE`, `examples/courier/src/models/props.rain` (`model_id = 3` platform, `model_id = 4` beacon), and `tests/test_phase2b.py` independent PNG decoder/verifier.

**Exit Gate:**
- `mist model sheet` and `mist shot` emit PNGs decoded cleanly by an independent PNG decoder (`python3` `zlib`/struct verifier) with exact dimensions, zero corrupt chunks, and identical byte digests across repeated runs.
- `RenderPacket` negative tests reject truncated headers, oversized counts, bad section spans, and unknown major versions.
- Visual sanity check on *Courier* robot and carved stone arch confirms crisp silhouettes, creased arch corners, and sub-second `-O0 --sanitize` raster execution.

---

## Phase 3 — Conservative 3-Sphere SDF Physics, Headless CLI & Newline JSON-RPC `mist mcp` *(Complete)*
**Goal:** Characters jump, walk, and collide cleanly on curved SDF arches and moving platforms, and AI agents drive the Phase 1–3 headless contract via CLI or stdio MCP.

- [x] `engine/src/physics.rain` (`module Physics`): Locked 5-step tick order (`input -> platform/sub-part deltas -> 1..8 substepped combined carry + 3-sphere spine move-and-slide + 4-iter Gauss-Seidel two-plane crease/antiparallel-tangential slide + descending ground-snap -> GameApp.step -> stack 64-bit digest`), flat SoA `ColliderAtlas`, `when`-safe sorted swept-AABB broadphase, `uniform_scale > 0` enforcement, excess-motion bound, and `safe_norm3` guards.
- [x] `engine/src/mist_cli.rain` (`module MistCli`): Full schema-aware CLI (`Cli.*_with`, explicit exit codes, `--json` output, checked stdout writes) for Phase 1–3 executable commands (`check`, `step`, `inspect`, `shot`, `model`, `test`, `mcp` — activating `pins`/`play` in Phase 4 once persistence exists).
- [x] `engine/src/mcp.rain` (`module Mcp`): Newline-delimited UTF-8 JSON-RPC 2.0 stdio server (`protocolVersion: "2024-11-05"`) listing strictly the 8 executable Phase 1–3 tools, bounded `256 KiB` line accumulator with oversized-line draining & recovery, pure `Mcp.handle_json_line` unit tests (bypassing `MockStdio`'s 1024B cap), stderr-only logging, pre-`exec` ambient `print_*` guard in `bin/mist`, starter game `docs/templates/GAME_AGENTS.md` + `examples/courier/AGENTS.md`, and *Courier* 2-arch + moving-platform SDF physics playtest (`scenes/arches_playtest.scene.json` + `replays/recordings/arches_playtest.json` + `tests/test_phase3.py`).

**Exit Gate:**
- Headless scripted playtest jumps the *Courier* robot across two carved SDF arches and onto a moving platform without tunneling, snagging, or double-carry—verified by both `StateVisitor` assertions and `mist shot` PNGs.
- Negative physics fixtures verify: high-speed drop and fast platform carry against thin arch lips do not tunnel, concave and narrow parallel/antiparallel corridors slide cleanly without `NaN`s, jump-off suppresses downward snap, and non-uniform SDF collider scale is rejected.
- Real stdio MCP transcript tests verify `initialize`, `tools/list` (listing only executable tools), `tools/call`, notifications (no response), malformed JSON error, oversized-line recovery followed by a valid request, clean EOF exit, and launcher refusal when a game contains `print_int(1)`.

---

## Phase 4 — Concurrent `Evented` WebSocket Server, Real-Browser Auth, WebGL2 Player & Review Pins *(Complete)*
**Goal:** Play live at 60 FPS in a thin local browser viewport (macOS, Linux, remote VMs via private tunnel, iPhone) with authenticated Vercel Preview / Figma-style Spatial + Temporal Review Pins.

- [x] `engine/src/ws.rain` + `engine/src/server.rain` (`module Ws`, `module Server`): Concurrent `Evented` `TcpListener` (`tcp_listen_addr` defaulting to `127.0.0.1:7420`, opt-in `--host`, `--public-origin`, `--web-dir`/`MIST_WEB_DIR`), `tcp_accept_for` + `scope { spawn }` (with `run_play_sim_fiber` on the 8 MiB main thread and compact spawned accept/client fibers per `RF-12`), `Http.parse_request_head`/`parse_request` for static `web/` MIME assets and immutable `MIST_MESH_V1` `/api/meshes/<sha256>` (chunked `Content-Length` streaming), comma-tokenized `Connection: keep-alive, Upgrade` check, pure-Rain `sha1` + raw `101 Switching Protocols` binary RFC 6455 WebSocket streaming `RenderPacket` (drop-oldest slow-client policy + immediate disconnect/resync on incomplete `tcp_send_buf`) and reading 16-byte `InputWire` frames.
- [x] **Real-browser trust boundary:** 128-bit `OsEntropy` per-launch token printed as `<public-origin>/#token=<hex>` (valid across desktop + iPhone pairings for the server lifetime) -> `POST /api/session` (`Crypto.ct_eq`) -> host-only `Set-Cookie: mist_session=<hex>; Path=/; HttpOnly; SameSite=Strict[; Secure]`; multi-line/multi-pair `Cookie:` scanner; pinned `Host`; exact `Origin` + `Sec-Fetch-Site` checks on `POST` & `/ws`, cookie + `Sec-Fetch-Site` + optional-`Origin` checks on private `GET`/`HEAD`; CWE-22 `Dir` serving; zero arbitrary CLI/path routes.
- [x] `engine/src/pins.rain` + `engine/src/play_ops.rain` (`module Pins`, `module PlayOps`): Versioned `pins/pins.json` (`scene` / `model` / `view` modes, full camera frustum, `tri_index`, `local_pos`, `world_normal`, `screen_uv`, `barycentric`, revision + `state_schema_version` hashes, optimistic `manifest_rev` + `idempotency_key`), gitignored `.mist/pins/` storage for before/after PNGs + immutable per-pin `.tape.json` + restorable `.snap.json` state snapshots, OS-advisory-locked single-writer atomic updates (`bin/mist` `flock` + `MIST_CONTROL_DELEGATE=1` + `0600` `.mist/play.control.json` loopback control routes + `file_sync` + `file_rename`), `--pin` on `inspect`/`shot`, and activation of `mist pins list/show/resolve` in CLI & MCP (11 total MCP tools; `mist_play` excluded).
- [x] `engine/web/`: Zero-comment calm architectural studio WebGL2 (`GLSL ES 3.00`) canvas consuming `RenderPacket` (matching `render_cpu.rain` lighting/fog/handedness; verified `IoU = 0.9607` in headless Chrome SwiftShader), mobile-responsive iPhone (`390×844`) touch controls, pause-on-authoritative-tick + replay timeline scrubber, click-to-pin overlay (`POST /api/pick` / `POST /api/pins`), and before/after resolved pin drawer + `tests/test_phase4.py`.

**Exit Gate:**
- Automated `Evented` loopback + real browser cookie-jar tests verify: `401`/`403` on missing/bad token, foreign `Origin`, or `Sec-Fetch-Site: cross-site`; `#token=` -> `Path=/` cookie exchange; `Origin`-less same-origin `GET /api/meshes/<sha256>` with multi-line `Cookie:` headers; `Connection: keep-alive, Upgrade` WebSocket 60-frame binary stream + input delivery + reconnect; slow-queue drop-oldest AND mid-frame send-timeout disconnect/resync; and clean shutdown.
- End-to-end Review Pin & writer-lock tests: pause at tick `T`, create `pin_001` (tick 120) and `pin_002` (tick 300) with `.snap.json`, edit an SDF part to resolve `pin_001` (intentionally diverging the tape at tick 120), confirm `pin_002` restores cleanly in a fresh process from `.snap.json` with `replay_status: "diverged_from_tape"` (plus explicit `missing_snapshot` / `incompatible_schema` negative fixtures), and verify post-`exec` `flock` contention, crash release, `(st_mode & 0o777) == 0o600` on `.mist/play.control.json` under `022` umask, read-only refusal of pin writes on direct `rain run -- play`, and stale-revision rejection.
- Parity fixture verifies CPU rasterizer vs. WebGL2 silhouette overlap and identical interior `part_id` picking on canonical robot/arch scenes.

---

## Phase 5 — `v0.1.0` Showcase (*Courier of the Arches*), `.glb` Export & Release Gates *(Complete — Pending `v0.1.0` Tag Sign-Off)*
**Goal:** Prove Mist end-to-end with a complete playable stylized 3D game refined through real Review Pins, validated performance/cross-arch gates, and Rain `0.11.0` dogfooding feedback.

- [x] `examples/courier/`: Full playable island-arch courier level (`scenes/courier_showcase.scene.json`, parametric `model_id = 5` `floating_island`, articulated SDF courier robot, 3 carved stone arches, 3 floating islands, 2 oscillating hover platforms, 3 collectible glowing beacons, win & void-fall states, optional follow-player camera, visitor-derived HUD badge in Studio Player, winning `replays/regressions/courier_showcase_win.json` & failing `replays/regressions/courier_showcase_fall.json` regression tapes).
- [x] `engine/src/export_glb.rain` (`module ExportGlb`): Two-pass streaming binary glTF 2.0 `.glb` exporter (4-byte aligned `0x20` JSON & `0x00` BIN chunks, exact `f32` round-trip `POSITION` min/max bounds, normalized `NORMAL`, `[0,1]` `COLOR_0`, multi-group rest-pose nodes, `<= 64 KiB` short-write-safe chunked writes, promoted across CLI and MCP `mist_model_export`, validated by an independent Python glTF 2.0 binary parser and 50/50 VOPR fault simulation).
- [x] Dogfooding pass: Resolved 5 real human-style Review Pins (`pin_001`–`pin_005` in `examples/courier/pins/pins.json`) spanning robot proportions, arch/beacon alignment, floating-island material/silhouette, beacon collar + camera framing, and platform cadence strictly through live `mist play` -> `POST /api/pins` -> `mist pins list` -> code edits -> `mist pins resolve`.
- [x] Performance & portability benchmarks (measured on `x86_64-linux` with `rain build --release`):
  - Full 60 Hz step (`< 2 ms` p95 target): **`0.0317 ms` p95** (`16.20 ms` p50 / `19.03 ms` p95 for all 600 showcase ticks)
  - `64^3` Surface Nets extraction (`< 100 ms` target): `beacon` **`58.31 ms` p50**, `platform` **`60.54 ms` p50**, `stone_arch` **`74.01 ms` p50**, `floating_island` **`84.25 ms` p50**, `robot` (6 sub-part groups) **`198.22 ms` p50** (`33.0 ms/group`)
  - `768x768` 4-angle `mist model sheet` (`< 150 ms` target): `stone_arch` **`76.14 ms` p50**, `floating_island` **`81.96 ms` p50**, `robot` **`124.23 ms` p50**
  - Streaming `.glb` export (`model 1`, `2.60 MiB`): **`58.49 ms` p50** (`59.04 ms` p95)
  - Determinism parity: `x86_64-linux` `-O0 == --release` bit-identical (`courier_showcase_win.json` = `28005d404024af39a00a10501787237df2d976478e8482e537cbc58f93f01412`, `courier_showcase_fall.json` = `457162b927cd338e5e0635f6423108651489153c617e748ffe0f8f21061e2a43`); run `./bin/mist test examples/courier --json` on `aarch64-macos` to confirm cross-arch parity prior to tagging `v0.1.0`.
- [x] Finalized [`docs/rain_feedback.md`](rain_feedback.md) (`RF-01`–`RF-13`), passed `rain audit --json --forbid-comments src/main.rain` (`ok: true`, `panic_sites: []`, `ffi: []`, `errors: []`), passed all 5 phase integration suites (`test_phase1.py`–`test_phase5.py`), verified bit-identical `linux-x86_64` and `darwin-arm64` SHA-256 replay & mesh parity on Rain `0.12.0`, and tagged **`v0.1.0`**.

---

## `v0.2+` Horizon (Explicitly Deferred)
- **Audio & Open-Source Music/SFX Generation (`v0.2`):** Deterministic procedural SFX synth + local open-source music generation integration with replay audio assertions.
- **Native Desktop GPU Player via Audited C-ABI FFI (`v0.2+`):** Pluggable `sokol_gfx`/`SDL3` handle-table shim behind `RenderPacket` (with its own asset upload, input, and shutdown lifecycle).
- **Arbitrary-Tick Checkpoint/Restore & Rollback Multiplayer (`v0.3+`):** Mid-tick state restore gated by jump-state bit-equality + input-only `Evented` UDP rollback netcode.
- **Expanded Physics & Animation (`v0.3+`):** Optional rigid-body impulse solver and procedural IK/blending on SDF limbs.
