# AGENTS.md

Working guidelines for AI agents collaborating on **Mist**.

## Authority Order
1. [`DESIGN.md`](DESIGN.md) — Locked architecture, Rain `0.11.0` contracts, trust boundary, and non-goals.
2. [`docs/roadmap.md`](docs/roadmap.md) — Strictly dependency-ordered phases and exit gates.
3. Rain `0.11.0` reference (`rain doc <Module>`, `rain audit --json`, and `robertguss/rain` `docs/REFERENCE.md`).

Do not violate any locked decision in `DESIGN.md` without explicit human approval. Keep documentation lean and living—update `DESIGN.md` and `docs/roadmap.md` whenever behavior or phase status changes so docs always match code truth.

## Code & Hygiene Rules
- **Pinned toolchain:** Rain **`0.11.0`** (`clang`, `ar`, `python3 3.11+`).
- **Zero code comments:** Never write comments in `.rain`, `.py`, `.js`, `.css`, `.html`, or any source file. Enforce `rain check --forbid-comments` and `rain format --check --forbid-comments` on `.rain` files and language-specific lexical comment scans on `bin/` (allowing only byte-0 `#!/usr/bin/env python3` on executable `bin/mist`) and `engine/web/`. Put rationale in Markdown docs, executable tests, and commit messages.
- **Zero repository build or binary bloat:** Never commit binaries, build artifacts, or generated PNG/snapshot captures. Rain caches live under `~/.cache/rain`; local pin PNGs, mesh caches, lockfile, control descriptor, and `.snap.json` snapshots live under gitignored `.mist/`. Use `/tmp` for throwaway scratch.
- **Minimum error surface (KISS / YAGNI):** Prefer one clean, composable path over duplicate knobs or speculative abstractions. Keep modules focused and functions short.
- **Pre-1.0 SemVer (`0.<minor>.<patch>`):** Single canonical version string (`0.1.0-dev` synced across root `rain.toml`, `engine/rain.toml`, and `MIST_VERSION`); never bump to `1.0.0` without explicit human approval.
- **Pure determinism in simulation:** `Geometry`, `Ecs`, `Sdf`, `Physics`, and `GameApp.step` declare zero OS effects, never call ambient `print_*` builtins (enforced lexically by `mist check` and pre-`mcp` launch), never iterate unordered `Map`/`Set`, normalize `-0.0 -> +0.0` via `canon_f64`, and guard every normalization with `safe_norm3`.
- **Avoid Rain `0.11.0` stdlib module collisions:** Never name local modules `Math` or `Cli` (use `Geometry`, `MistCli`); log any newly discovered compiler/stdlib defects in [`docs/rain_feedback.md`](docs/rain_feedback.md).

## Required Verification Gates

Because Rain `0.11.0`'s no-file `rain check` / `rain sim` / `rain audit` hardcodes `<src_dir>/main.rain` (`RF-09`), always pass explicit module/fixture paths for library-only `engine/`:
```bash
(cd engine && rain check --forbid-comments src/mist.rain)
(cd engine && rain format --check --forbid-comments)
(cd engine && rain test --sanitize)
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
(cd examples/courier && rain check --forbid-comments && rain format --check --forbid-comments && rain test --sanitize && rain audit --json --forbid-comments src/main.rain)
(cd examples/courier && rain sim --jobs 4 --seeds 50 --max-events 65536 --max-file-bytes 4194304 --faults oom,files --sanitize src/main.rain)
./bin/mist check engine
./bin/mist check examples/courier
./bin/mist check tests/fixtures/owned_game
./bin/mist test examples/courier --json
./bin/mist --project examples/courier model check 1 --res preview --workers 4 --json
./bin/mist --project examples/courier model check 2 --res preview --workers 4 --json
./bin/mist --project examples/courier model check 5 --res preview --workers 4 --json
python3 tests/test_phase1.py
python3 tests/test_phase2a.py
python3 tests/test_phase2b.py
python3 tests/test_phase3.py
python3 tests/test_phase4.py
python3 tests/test_phase5.py
```
Every feature must ship positive and negative tests proving real behavior.
