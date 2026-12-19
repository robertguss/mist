# Mist

**An AI-agent-first, deterministic 3D game engine written in pure [Rain `0.11.0`](https://github.com/robertguss/rain)—with baked-in procedural SDF/CSG 3D modeling and Figma/Vercel-style Spatial Review Pins.**

> **Status:** `0.1.0-dev` (Phase 0 complete — architecture & roadmap cross-reviewed against Rain `0.11.0`). Core engine modules, browser viewport, and showcase game are **planned** for Phases 1–5; see [`DESIGN.md`](DESIGN.md) and [`docs/roadmap.md`](docs/roadmap.md).

## Planned Architecture (`v0.1.0` Target)

- **AI agent as primary operator:** Games and parametric 3D models are authored in pure Rain (`pub trait GameApp`) + versioned JSON scenes, driven headlessly through a thin `bin/mist` launcher and built-in newline JSON-RPC **MCP** (`check`, `step`, `inspect`, `shot`, `model sheet`, `test`, and `pins` in Phase 4).
- **Deterministic 60 Hz replay & field-level diffing:** Built on Rain `0.11.0`'s deterministic IEEE-754 `Float64`, generational `EntityId` ECS, zero-alloc 64-bit per-tick digests, SHA-256 checkpoints, and `StateVisitor` / `StateReader` keyframe & pin snapshots.
- **Baked-in 3D modeling (no Blender, no Tripo3D):** Bounded **SDF + CSG** trees with **Named Relational Parts** (`on_top_of`, `mirror_x`, named `Socket`s), parallel pure-Rain **Manifold Surface Nets** extraction with automated manifold + feature-resolution verification, unified CPU triangle rasterization (`mist model sheet` / `mist shot`), and streaming `.obj` / `.glb` export.
- **Authenticated Local Browser Player & Spatial Review Pins:** Play live at 60 FPS in a thin WebGL2 browser viewport (`mist play`, desktop & iPhone via loopback or authenticated private HTTPS tunnel). Pause on an authoritative tick, click any entity or named 3D sub-part, and drop a Review Pin capturing the tick, replay tape, per-pin restorable `.snap.json` snapshot, part name, camera frustum, and annotated screenshot for your coding agent to resolve with before/after proof.

## Requirements

- [Rain `0.11.0`](https://github.com/robertguss/rain) (`clang`, `ar`, `python3 3.11+`) on macOS (Apple Silicon) or Linux.

## What Works Today (Phase 0 Scaffold)

```bash
cd engine
rain check --forbid-comments src/main.rain
rain format --check --forbid-comments
rain test --sanitize
rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/main.rain
rain audit --json --forbid-comments src/main.rain
rain run -- version
```

## License

MIT — see [`LICENSE`](LICENSE).
