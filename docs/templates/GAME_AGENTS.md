# AGENTS.md

Working guidelines for AI coding agents collaborating on a **Mist** game project.

## Core Rules
- **Engine authority:** Import only `mist.Mist` in game modules unless you explicitly need a pure `std.*` helper such as `std.Math`. Never duplicate engine subsystems or bypass `GameApp`.
- **Zero code comments:** Never write comments in `.rain` source files. Enforce `mist check` (which runs `rain check --forbid-comments`, `rain format --check --forbid-comments`, and lexical comment/print scans). Put rationale in Markdown docs, tests, and commit messages.
- **Pure deterministic simulation:** Keep `GameApp.init`, `GameApp.step`, `GameApp.visit_state`, and `GameApp.restore_state` free of OS effects and ambient `print_*` calls. Canonicalize floats with `Mist.canon_f64`, keep SDF collider scales strictly uniform (`> 0`), and register every custom gameplay field in `StateVisitor` and `StateReader`.
- **No committed build/render bloat:** Keep generated PNGs, `.obj` exports, snapshots, and mesh caches in `.mist/` (gitignored) or `/tmp`.

## Agent Development Loop
1. **Validate assets & compile:** `mist check`
2. **Author or edit SDF models:** Implement procedural solid SDF recipes in `GameApp.build_model` with named parts, rigid groups, and sockets; verify manifold & feature-coverage gates via `mist model check <id> --res preview --workers 4 --json`.
3. **Visual model inspection:** Render 4-angle orthographic contact sheets with `mist model sheet <id> --out /tmp/model_<id>.png` and visually inspect the PNG before moving on.
4. **Simulate & inspect state:** Step scenes deterministically with `mist step <scene> --ticks N --json` (or `--replay <tape>`) and query fields with `mist inspect world --scene <scene> --at N --json`.
5. **Visual scene verification:** Render deterministic CPU shots with `mist shot <scene> --at N --out /tmp/shot_N.png`.
6. **Lock regressions:** Record verified replays with `--record-tape replays/regressions/<name>.json` and run `mist test --json`.
7. **Stdio MCP integration:** Run `mist mcp` for newline-delimited UTF-8 JSON-RPC 2.0 (`protocolVersion: "2024-11-05"`) access to `mist_check`, `mist_step`, `mist_inspect`, `mist_shot`, `mist_model_check`, `mist_model_sheet`, `mist_model_export`, and `mist_test`.
