# AGENTS.md — Courier of the Arches

Working guide for AI agents modifying **Courier of the Arches** (`examples/courier/`), the reference Mist 3D platformer.

## Project Map
- `src/main.rain` — Entry point wiring the 6 OS capability handlers (`Env`, `Stdio`, `Files`, `Clock`, `Net`, `Entropy`) into `Mist.run_app`.
- `src/game.rain` — `CourierGame` (`GameApp` impl), deterministic 60 Hz gameplay, `ColliderAtlas` SDF physics, and `StateVisitor`/`StateReader` serialization.
- `src/models/robot.rain` — `model_id = 1`: 6-group articulated Courier robot (`torso`, `head`, `arm_L`, `arm_R`, `leg_L`, `leg_R`).
- `src/models/stone_arch.rain` — `model_id = 2`: Carved stone arch with mirrored pillars, cylindrical cutout, and keystone.
- `src/models/props.rain` — `model_id = 3` (moving platform) and `model_id = 4` (glowing beacon).
- `scenes/island.scene.json` + `replays/regressions/courier_600.json` — Locked 600-tick deterministic regression tape.
- `scenes/arches_playtest.scene.json` + `replays/recordings/arches_playtest.json` — 420-tick 3-sphere SDF physics playtest crossing both carved stone arches and riding the oscillating moving platform to light the beacon.

## Verification Commands
```bash
../../bin/mist check .
../../bin/mist test . --json
../../bin/mist --project . model check 1 --res preview --workers 4 --json
../../bin/mist --project . model check 2 --res preview --workers 4 --json
../../bin/mist --project . step scenes/arches_playtest.scene.json --replay replays/recordings/arches_playtest.json --json
../../bin/mist --project . shot scenes/arches_playtest.scene.json --replay replays/recordings/arches_playtest.json --at 325 --out /tmp/courier_ride.png
```

## Rules
- Zero comments in `.rain` files; zero ambient `print_*` calls.
- Preserve bit-identical determinism on `replays/regressions/courier_600.json` whenever making non-gameplay changes.
- Verify any SDF model edit visually with `mist model sheet` and any level/physics edit visually with `mist shot`.
