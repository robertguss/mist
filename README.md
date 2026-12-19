# Mist

**An AI-agent-first, deterministic 3D game engine written in pure [Rain `0.11.0`](https://github.com/robertguss/rain)—with baked-in procedural SDF/CSG 3D modeling and Figma/Vercel-style Spatial Review Pins.**

> **Status:** `0.1.0-dev` (Phases 1, 2A, 2B & 3 complete — two-package `GameApp` harness, `bin/mist` launcher, `Geometry`, generational `Ecs`, `Replay` digests/snapshots/field-level diffing, `Scene` loader, pure-Rain `Sdf` procedural modeler, parallel 4-worker Manifold Surface Nets `Mesher`, `Picking`, streaming `ExportObj` + `.mist/cache/`, `RenderPacket`, pure-Rain `Png` encoder, `64×64` tiled `RenderCpu` rasterizer for `mist model sheet` and `mist shot`, conservative 3-sphere SDF `Physics` solver with moving-platform carry, `MistCli`, newline JSON-RPC 2.0 stdio `Mcp` server with 8 executable tools, and *Courier* 2-arch + moving-platform playtest verified on Rain `0.11.0`). Live WebGL2 `mist play` and Spatial Review Pins are planned for Phases 4–5; see [`DESIGN.md`](DESIGN.md) and [`docs/roadmap.md`](docs/roadmap.md).

## Planned Architecture (`v0.1.0` Target)

- **AI agent as primary operator:** Games and parametric 3D models are authored in pure Rain (`pub trait GameApp`) + versioned JSON scenes, driven headlessly through a thin `bin/mist` launcher and built-in newline JSON-RPC **MCP** (`check`, `step`, `inspect`, `shot`, `model sheet`, `test`, and `pins` in Phase 4).
- **Deterministic 60 Hz replay & field-level diffing:** Built on Rain `0.11.0`'s deterministic IEEE-754 `Float64`, generational `EntityId` ECS, zero-alloc 64-bit per-tick digests, SHA-256 checkpoints, and `StateVisitor` / `StateReader` keyframe & pin snapshots.
- **Baked-in 3D modeling (no Blender, no Tripo3D):** Bounded **SDF + CSG** trees with **Named Relational Parts** (`on_top_of`, `mirror_x`, named `Socket`s), parallel pure-Rain **Manifold Surface Nets** extraction with automated manifold + feature-resolution verification, unified CPU triangle rasterization (`mist model sheet` / `mist shot`), and streaming `.obj` / `.glb` export.
- **Authenticated Local Browser Player & Spatial Review Pins:** Play live at 60 FPS in a thin WebGL2 browser viewport (`mist play`, desktop & iPhone via loopback or authenticated private HTTPS tunnel). Pause on an authoritative tick, click any entity or named 3D sub-part, and drop a Review Pin capturing the tick, replay tape, per-pin restorable `.snap.json` snapshot, part name, camera frustum, and annotated screenshot for your coding agent to resolve with before/after proof.

## Requirements

- [Rain `0.11.0`](https://github.com/robertguss/rain) (`clang`, `ar`, `python3 3.11+`) on macOS (Apple Silicon) or Linux.

## What Works Today (Phases 1–3)

```bash
./bin/mist check engine
./bin/mist check examples/courier
./bin/mist check tests/fixtures/owned_game
./bin/mist test examples/courier --json
./bin/mist --project examples/courier step scenes/arches_playtest.scene.json --replay replays/recordings/arches_playtest.json --json
./bin/mist --project examples/courier inspect world --scene scenes/arches_playtest.scene.json --replay replays/recordings/arches_playtest.json --at 420 --json
./bin/mist --project examples/courier model check 1 --res preview --workers 4 --json
./bin/mist --project examples/courier model check 2 --res preview --workers 4 --json
./bin/mist --project examples/courier model export 1 --format obj --out /tmp/courier_robot.obj --json
./bin/mist --project examples/courier model sheet 1 --out /tmp/courier_robot_sheet.png --json
./bin/mist --project examples/courier shot scenes/arches_playtest.scene.json --replay replays/recordings/arches_playtest.json --at 325 --out /tmp/courier_ride.png --json
./bin/mist --project examples/courier mcp
python3 tests/test_phase1.py
python3 tests/test_phase2a.py
python3 tests/test_phase2b.py
python3 tests/test_phase3.py

(cd engine && rain check --forbid-comments src/mist.rain && rain format --check --forbid-comments && rain test --sanitize)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/physics.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/mist_cli.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/mcp.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/png.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/mesher.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/export_obj.rain)
(cd engine && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/replay.rain)
(cd examples/courier && rain check --forbid-comments && rain test --sanitize && rain audit --json --forbid-comments src/main.rain)
(cd examples/courier && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/main.rain)
```

## License

MIT — see [`LICENSE`](LICENSE).
