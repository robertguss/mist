# Mist

**An AI-agent-first, deterministic 3D game engine written in pure [Rain `0.12.0`](https://github.com/robertguss/rain)—with baked-in procedural SDF/CSG 3D modeling and Figma/Vercel-style Spatial Review Pins.**

> **Status:** `0.1.0` (pre-1.0 alpha — Phases 1–5 complete and verified bit-identical across `linux-x86_64` and `darwin-arm64` on Rain `0.12.0`: two-package `GameApp` harness, `bin/mist` launcher with live control delegation, `Geometry`, generational `Ecs`, `Replay` digests/snapshots/field-level diffing, `Scene` loader with follow-player camera, pure-Rain `Sdf` procedural modeler, parallel 4-worker Manifold Surface Nets `Mesher`, `Picking`, streaming `ExportObj` + `ExportGlb` binary glTF 2.0 + `.mist/cache/`, `RenderPacket`, pure-Rain `Png` encoder, `64×64` tiled `RenderCpu` rasterizer, conservative 3-sphere SDF `Physics` solver, `MistCli`, newline JSON-RPC 2.0 stdio `Mcp` server with 11 executable tools, concurrent `Evented` RFC 6455 WebSocket `Server` + real-browser session auth, zero-comment desktop & iPhone WebGL2 Studio Player in `engine/web/`, Spatial + Temporal Review Pins with atomic `pins/pins.json` + `.mist/pins/` before/after captures, and the playable *Courier of the Arches* showcase dogfooded through 5 resolved Review Pins). See [`DESIGN.md`](DESIGN.md) and [`docs/roadmap.md`](docs/roadmap.md).

## Architecture (`v0.1.0` Target)

- **AI agent as primary operator:** Games and parametric 3D models are authored in pure Rain (`pub trait GameApp`) + versioned JSON scenes, driven headlessly through a thin `bin/mist` launcher and built-in newline JSON-RPC **MCP** (`check`, `step`, `inspect`, `shot`, `model check|sheet|export`, `test`, and `pins list|show|resolve` — 11 tools; `play` stays strictly interactive CLI).
- **Deterministic 60 Hz replay & field-level diffing:** Built on Rain `0.12.0`'s deterministic IEEE-754 `Float64`, generational `EntityId` ECS, zero-alloc 64-bit per-tick digests, SHA-256 checkpoints, and `StateVisitor` / `StateReader` keyframe & pin snapshots.
- **Baked-in 3D modeling (no Blender, no Tripo3D):** Bounded **SDF + CSG** trees with **Named Relational Parts** (`on_top_of`, `mirror_x`, named `Socket`s), parallel pure-Rain **Manifold Surface Nets** extraction with automated manifold + feature-resolution verification, unified CPU triangle rasterization (`mist model sheet` / `mist shot`), and streaming `.obj` + binary glTF 2.0 `.glb` export.
- **Authenticated Local Browser Player & Spatial Review Pins:** Play live at 60 FPS in a thin WebGL2 browser viewport (`mist play`, desktop & iPhone via loopback or authenticated private HTTPS tunnel). Pause on an authoritative tick, click any entity or named 3D sub-part, and drop a Review Pin capturing the tick, immutable per-pin replay tape, restorable `.snap.json` snapshot, part name, camera frustum, and before/after screenshots for your coding agent to resolve with visual proof.

## Release Benchmarks (`rain build --release`, `x86_64-linux`)

| Metric | Target | Measured |
| --- | --- | --- |
| Full 60 Hz showcase step (`courier_showcase_win.json`, 600 ticks) | `< 2 ms` p95 | **`0.0317 ms` p95** (`16.20 ms` p50 for 600 ticks) |
| `64³` Surface Nets extraction (`stone_arch` / `floating_island` / `beacon`) | `< 100 ms` | **`74.01 ms` / `84.25 ms` / `58.31 ms` p50** |
| `768×768` 4-angle `mist model sheet` (`stone_arch` / `floating_island` / `robot`) | `< 150 ms` | **`76.14 ms` / `81.96 ms` / `124.23 ms` p50** |
| Streaming binary `.glb` export (`model 1`, 6 groups, `2.60 MiB`) | — | **`58.49 ms` p50** (`59.04 ms` p95) |

## Requirements

- [Rain `0.12.0`](https://github.com/robertguss/rain) (`clang`, `ar`, `python3 3.11+`) on macOS (Apple Silicon) or Linux.

## What Works Today (Phases 1–5)

```bash
./bin/mist check engine
./bin/mist check examples/courier
./bin/mist check tests/fixtures/owned_game
./bin/mist test examples/courier --json
./bin/mist --project examples/courier step scenes/courier_showcase.scene.json --replay replays/regressions/courier_showcase_win.json --json
./bin/mist --project examples/courier inspect world --scene scenes/courier_showcase.scene.json --replay replays/regressions/courier_showcase_win.json --at 600 --json
./bin/mist --project examples/courier model check 1 --res preview --workers 4 --json
./bin/mist --project examples/courier model check 2 --res preview --workers 4 --json
./bin/mist --project examples/courier model check 5 --res preview --workers 4 --json
./bin/mist --project examples/courier model export 1 --format glb --out /tmp/courier_robot.glb --json
./bin/mist --project examples/courier model sheet 1 --out /tmp/courier_robot_sheet.png --json
./bin/mist --project examples/courier shot scenes/courier_showcase.scene.json --replay replays/regressions/courier_showcase_win.json --at 600 --out /tmp/courier_victory.png --json
./bin/mist --project examples/courier play scenes/courier_showcase.scene.json
./bin/mist --project examples/courier pins list --json
./bin/mist --project examples/courier mcp
python3 tests/test_phase1.py
python3 tests/test_phase2a.py
python3 tests/test_phase2b.py
python3 tests/test_phase3.py
python3 tests/test_phase4.py
python3 tests/test_phase5.py

(cd engine && rain check --forbid-comments && rain format --check --forbid-comments && rain test --sanitize)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/ws.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/pins.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/play_ops.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/physics.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/mist_cli.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/mcp.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/png.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/mesher.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/export_obj.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/export_glb.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/replay.rain)
(cd examples/courier && rain check --forbid-comments && rain test --sanitize && rain audit --json --forbid-comments src/main.rain)
(cd examples/courier && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/main.rain)
```

## License

MIT — see [`LICENSE`](LICENSE).
