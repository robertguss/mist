import fcntl
import io
import json
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tokenize
import unittest

sys.dont_write_bytecode = True

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
MIST_BIN = REPO_ROOT / "bin" / "mist"
COURIER_DIR = REPO_ROOT / "examples" / "courier"
OWNED_DIR = REPO_ROOT / "tests" / "fixtures" / "owned_game"


def run_cmd(args, cwd=REPO_ROOT, env=None):
    return subprocess.run(
        args,
        cwd=str(cwd),
        env=env,
        text=True,
        capture_output=True,
    )


class Phase1ExitGateTests(unittest.TestCase):
    def test_01_zero_comments_in_tests_py(self):
        raw = pathlib.Path(__file__).read_text(encoding="utf-8")
        for tok in tokenize.generate_tokens(io.StringIO(raw).readline):
            self.assertNotEqual(tok.type, tokenize.COMMENT, f"comment at {tok.start}")

    def test_02_three_consumers_compile_check_and_run_distinctly(self):
        c_chk = run_cmd([str(MIST_BIN), "check", str(COURIER_DIR), "--json"])
        self.assertEqual(c_chk.returncode, 0, c_chk.stderr)
        o_chk = run_cmd([str(MIST_BIN), "check", str(OWNED_DIR), "--json"])
        self.assertEqual(o_chk.returncode, 0, o_chk.stderr)

        c_step = run_cmd([str(MIST_BIN), "--project", str(COURIER_DIR), "step", "scenes/island.scene.json", "--ticks", "30", "--json"])
        self.assertEqual(c_step.returncode, 0, c_step.stderr)
        c_data = json.loads(c_step.stdout)

        o_step = run_cmd([str(MIST_BIN), "--project", str(OWNED_DIR), "step", "--ticks", "30", "--json"])
        self.assertEqual(o_step.returncode, 0, o_step.stderr)
        o_data = json.loads(o_step.stdout)

        head_res = run_cmd(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT)
        self.assertEqual(head_res.returncode, 0, head_res.stderr)
        head_sha = head_res.stdout.strip()
        self.assertEqual(len(head_sha), 40)

        with tempfile.TemporaryDirectory(prefix="mist-ext-git-") as td:
            ext_dir = pathlib.Path(td) / "ext_game"
            (ext_dir / "src").mkdir(parents=True)
            (ext_dir / "rain.toml").write_text(
                '[package]\nname = "ext_game"\nversion = "0.1.0-dev"\nsrc_dir = "src"\n\n'
                f'[dependencies]\nmist = {{ git = "file://{REPO_ROOT}", rev = "{head_sha}" }}\n',
                encoding="utf-8",
            )
            (ext_dir / "src" / "main.rain").write_text(
                'module Main\n\nimport mist.Mist\n\n'
                'pub struct ExtGame {\n    pulse: Int\n}\n\n'
                'impl GameApp for ExtGame {\n'
                '    fn init(app: inout ExtGame, world: inout World) -> Result(Unit, MistError) {\n'
                '        app.pulse = 999\n'
                '        _ = try Mist.spawn_entity(inout world, "ext_beacon", Mist.transform_at(Mist.vec3(-3.0, 2.0, 1.0)), Mist.vec3_zero(), 7, 9)\n'
                '        return ok(())\n'
                '    }\n'
                '    fn step(app: inout ExtGame, world: inout World, input: read TickInput) -> Unit {\n'
                '        app.pulse = app.pulse +% 11 +% input.buttons\n'
                '    }\n'
                '    fn visit_state(app: read ExtGame, v: inout StateVisitor) -> Unit {\n'
                '        Mist.visit_int(inout v, str_slice("game"), str_slice("ext"), str_slice("pulse"), app.pulse)\n'
                '    }\n'
                '    fn restore_state(app: inout ExtGame, r: inout StateReader) -> Result(Unit, MistError) {\n'
                '        app.pulse = try Mist.read_int(inout r, str_slice("game"), str_slice("ext"), str_slice("pulse"))\n'
                '        return ok(())\n'
                '    }\n'
                '    fn build_model(app: read ExtGame, model_id: Int, out: inout SdfBuilder) -> Result(Unit, MistError) {\n'
                '        _ = model_id\n'
                '        return ok(())\n'
                '    }\n'
                '    fn close_app(app: take ExtGame) -> Unit {\n'
                '        let ExtGame { pulse: _ } = app\n'
                '    }\n'
                '}\n\n'
                'fn main() -> Int {\n'
                '    handle Env with OsEnv {\n'
                '        handle Stdio with OsStdio {\n'
                '            handle Files with OsFiles {\n'
                '                handle Clock with OsClock {\n'
                '                    handle Net with Evented {\n'
                '                        handle Entropy with OsEntropy {\n'
                '                            let app = ExtGame { pulse: 0 }\n'
                '                            return Mist.run_app(take app)\n'
                '                        }\n'
                '                    }\n'
                '                }\n'
                '            }\n'
                '        }\n'
                '    }\n'
                '}\n\n'
                'test "ext git game runs" {\n'
                '    expect(true)\n'
                '}\n',
                encoding="utf-8",
            )
            lock_res = run_cmd(["rain", "lock", str(ext_dir)], cwd=ext_dir)
            self.assertEqual(lock_res.returncode, 0, lock_res.stderr)
            e_chk = run_cmd([str(MIST_BIN), "check", str(ext_dir), "--json"])
            self.assertEqual(e_chk.returncode, 0, e_chk.stderr)
            e_step = run_cmd([str(MIST_BIN), "--project", str(ext_dir), "step", "--ticks", "30", "--json"])
            self.assertEqual(e_step.returncode, 0, e_step.stderr)
            e_data = json.loads(e_step.stdout)

        digests = {c_data["tick_digest_64"], o_data["tick_digest_64"], e_data["tick_digest_64"]}
        shas = {c_data["final_sha256"], o_data["final_sha256"], e_data["final_sha256"]}
        self.assertEqual(len(digests), 3)
        self.assertEqual(len(shas), 3)

    def test_03_negative_check_broken_code_ambient_print_comments_and_strings(self):
        with tempfile.TemporaryDirectory(prefix="mist-neg-") as td:
            proj = pathlib.Path(td) / "neg_game"
            shutil.copytree(OWNED_DIR, proj)
            eng_abs = (REPO_ROOT / "engine").resolve()
            (proj / "rain.toml").write_text(
                f'[package]\nname = "neg_game"\nversion = "0.1.0-dev"\nsrc_dir = "src"\n\n'
                f'[dependencies]\nmist = {{ path = "{eng_abs}" }}\n',
                encoding="utf-8",
            )
            (proj / "rain.lock").unlink(missing_ok=True)
            main_p = proj / "src" / "main.rain"
            orig_src = main_p.read_text(encoding="utf-8")

            main_p.write_text(
                orig_src.replace('"owned-fixture"', '"print_int(1)"'),
                encoding="utf-8",
            )
            ok_str = run_cmd([str(MIST_BIN), "check", str(proj), "--json"])
            self.assertEqual(ok_str.returncode, 0, ok_str.stderr)

            main_p.write_text(
                orig_src.replace("app.counter = 100", "print_int(1)\n        app.counter = 100"),
                encoding="utf-8",
            )
            bad_print = run_cmd([str(MIST_BIN), "check", str(proj), "--json"])
            self.assertNotEqual(bad_print.returncode, 0)
            self.assertIn("print_int", bad_print.stderr)

            bad_mcp = run_cmd([str(MIST_BIN), "--project", str(proj), "mcp"])
            self.assertNotEqual(bad_mcp.returncode, 0)
            self.assertIn("print_int", bad_mcp.stderr)

            main_p.write_text("module Main\nfn broken(\n", encoding="utf-8")
            bad_syntax = run_cmd([str(MIST_BIN), "check", str(proj)])
            self.assertNotEqual(bad_syntax.returncode, 0)

            main_p.write_text(orig_src, encoding="utf-8")
            (proj / "web").mkdir()
            (proj / "web" / "app.js").write_text('const u = "http://example.com";\n// bad\n', encoding="utf-8")
            bad_js = run_cmd([str(MIST_BIN), "check", str(proj)])
            self.assertNotEqual(bad_js.returncode, 0)
            self.assertIn("forbidden JS comment", bad_js.stderr)
            (proj / "web" / "app.js").unlink()

            (proj / "scenes").mkdir()
            (proj / "scenes" / "dup.scene.json").write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
            bad_scene = run_cmd([str(MIST_BIN), "check", str(proj)])
            self.assertNotEqual(bad_scene.returncode, 0)
            self.assertIn("duplicate JSON object key", bad_scene.stderr)

    def test_04_600_tick_determinism_and_fresh_process_snapshot_restore(self):
        r1 = run_cmd([
            str(MIST_BIN), "--project", str(COURIER_DIR), "step",
            "scenes/island.scene.json", "--ticks", "600",
            "--replay", "replays/regressions/courier_600.json", "--json",
        ])
        self.assertEqual(r1.returncode, 0, r1.stderr)
        r2 = run_cmd([
            str(MIST_BIN), "--project", str(COURIER_DIR), "step",
            "scenes/island.scene.json", "--ticks", "600",
            "--replay", "replays/regressions/courier_600.json", "--json",
        ])
        self.assertEqual(r2.returncode, 0, r2.stderr)
        d1 = json.loads(r1.stdout)
        d2 = json.loads(r2.stdout)
        self.assertEqual(len(d1["tick_digests_64"]), 600)
        self.assertEqual(d1["tick_digests_64"], d2["tick_digests_64"])
        self.assertEqual(d1["final_sha256"], d2["final_sha256"])

        with tempfile.TemporaryDirectory(prefix="mist-snap-") as td:
            proj = pathlib.Path(td) / "snap_game"
            (proj / "src").mkdir(parents=True)
            eng_abs = (REPO_ROOT / "engine").resolve()
            (proj / "rain.toml").write_text(
                f'[package]\nname = "snap_game"\nversion = "0.1.0-dev"\nsrc_dir = "src"\n\n'
                f'[dependencies]\nmist = {{ path = "{eng_abs}" }}\n',
                encoding="utf-8",
            )
            (proj / "src" / "main.rain").write_text(
                'module Main\n\nimport mist.Mist\n\n'
                'pub linear struct SnapGame {\n    custom_val: Int,\n    log: List(Int)\n}\n\n'
                'impl GameApp for SnapGame {\n'
                '    fn init(app: inout SnapGame, world: inout World) -> Result(Unit, MistError) {\n'
                '        app.custom_val = 77\n'
                '        list_clear(inout app.log)\n'
                '        let e0 = try Mist.spawn_entity(inout world, "temp_zero", Mist.transform_at(Mist.vec3(-0.0, 1.0, -0.0)), Mist.vec3(-0.0, 0.0, 0.0), 1, 1)\n'
                '        _ = try Mist.spawn_entity(inout world, "keeper", Mist.transform_at(Mist.vec3(2.0, -0.0, 3.0)), Mist.vec3(0.5, 0.0, 0.0), 2, 2)\n'
                '        try Mist.despawn_entity(inout world, e0)\n'
                '        _ = try map_err(list_push(inout app.log, 404), |_| => MistError.Oom)\n'
                '        return ok(())\n'
                '    }\n'
                '    fn step(app: inout SnapGame, world: inout World, input: read TickInput) -> Unit {\n'
                '        app.custom_val = app.custom_val +% 3 +% input.buttons\n'
                '        if Mist.world_tick(read world) == 20 {\n'
                '            _ = Mist.spawn_entity(inout world, "reused", Mist.transform_at(Mist.vec3(9.0, 0.0, 0.0)), Mist.vec3_zero(), 3, 3)\n'
                '        }\n'
                '    }\n'
                '    fn visit_state(app: read SnapGame, v: inout StateVisitor) -> Unit {\n'
                '        Mist.visit_int(inout v, str_slice("game"), str_slice("snap"), str_slice("custom_val"), app.custom_val)\n'
                '        let n = list_len(read app.log)\n'
                '        Mist.visit_int(inout v, str_slice("game"), str_slice("snap"), str_slice("log_len"), n)\n'
                '        for i in 0 .. n {\n'
                '            match list_get(read app.log, i) {\n'
                '                ok(v0) => {\n'
                '                    Mist.visit_indexed_int(inout v, str_slice("log"), i, str_slice("snap"), str_slice("v"), v0)\n'
                '                }\n'
                '                err(_) => {\n'
                '                }\n'
                '            }\n'
                '        }\n'
                '    }\n'
                '    fn restore_state(app: inout SnapGame, r: inout StateReader) -> Result(Unit, MistError) {\n'
                '        app.custom_val = try Mist.read_int(inout r, str_slice("game"), str_slice("snap"), str_slice("custom_val"))\n'
                '        let n = try Mist.read_int(inout r, str_slice("game"), str_slice("snap"), str_slice("log_len"))\n'
                '        list_clear(inout app.log)\n'
                '        for i in 0 .. n {\n'
                '            let v0 = try Mist.read_indexed_int(inout r, str_slice("log"), i, str_slice("snap"), str_slice("v"))\n'
                '            _ = try map_err(list_push(inout app.log, v0), |_| => MistError.Oom)\n'
                '        }\n'
                '        return ok(())\n'
                '    }\n'
                '    fn build_model(app: read SnapGame, model_id: Int, out: inout SdfBuilder) -> Result(Unit, MistError) {\n'
                '        _ = model_id\n'
                '        return ok(())\n'
                '    }\n'
                '    fn close_app(app: take SnapGame) -> Unit {\n'
                '        let SnapGame { custom_val: _, log: xs } = app\n'
                '        list_free(take xs)\n'
                '    }\n'
                '}\n\n'
                'fn main() -> Int {\n'
                '    handle Env with OsEnv {\n'
                '        handle Stdio with OsStdio {\n'
                '            handle Files with OsFiles {\n'
                '                handle Clock with OsClock {\n'
                '                    handle Net with Evented {\n'
                '                        handle Entropy with OsEntropy {\n'
                '                            match list_new(Int, 8) {\n'
                '                                ok(xs) => {\n'
                '                                    let app = SnapGame { custom_val: 0, log: xs }\n'
                '                                    return Mist.run_app(take app)\n'
                '                                }\n'
                '                                err(_) => {\n'
                '                                    return 1\n'
                '                                }\n'
                '                            }\n'
                '                        }\n'
                '                    }\n'
                '                }\n'
                '            }\n'
                '        }\n'
                '    }\n'
                '}\n',
                encoding="utf-8",
            )
            cont = run_cmd([str(MIST_BIN), "--project", str(proj), "step", "--ticks", "25", "--json"])
            self.assertEqual(cont.returncode, 0, cont.stderr)
            cont_data = json.loads(cont.stdout)

            prev_umask = os.umask(0o022)
            try:
                part1 = run_cmd([
                    str(MIST_BIN), "--project", str(proj), "step",
                    "--ticks", "15", "--save-snap", ".mist/t15.snap.json", "--json",
                ])
            finally:
                os.umask(prev_umask)
            self.assertEqual(part1.returncode, 0, part1.stderr)
            snap_file = proj / ".mist" / "t15.snap.json"
            self.assertTrue(snap_file.is_file())
            self.assertEqual(stat.S_IMODE((proj / ".mist").stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((proj / ".mist" / "project.lock").stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(snap_file.stat().st_mode), 0o600)

            snap_json = json.loads(snap_file.read_text(encoding="utf-8"))
            rec_map = {(r["owner"], r["component"], r["field"]): r["value"] for r in snap_json["records"]}
            self.assertEqual(rec_map[("slot:00000", "meta", "gen")], 1)
            self.assertEqual(rec_map[("slot:00000", "meta", "alive")], False)
            self.assertEqual(rec_map[("free:00000", "slot", "index")], 0)
            self.assertEqual(rec_map[("world", "meta", "next_spawn_serial")], 3)
            self.assertEqual(rec_map[("game", "snap", "custom_val")], 77 + 15 * 3)
            self.assertEqual(rec_map[("log:00000", "snap", "v")], 404)
            self.assertEqual(rec_map[("row:00000", "entity", "pos.y")], 0)

            part2 = run_cmd([
                str(MIST_BIN), "--project", str(proj), "step",
                "--restore-snap", ".mist/t15.snap.json", "--ticks", "10", "--json",
            ])
            self.assertEqual(part2.returncode, 0, part2.stderr)
            p2_data = json.loads(part2.stdout)
            self.assertEqual(p2_data["tick"], 25)
            self.assertEqual(p2_data["tick_digest_64"], cont_data["tick_digest_64"])

    def test_05_replay_divergence_tick120_field_diff_and_tick121_tick_only(self):
        eng_abs = (REPO_ROOT / "engine").resolve()
        with tempfile.TemporaryDirectory(prefix="mist-diff-") as td:
            p120 = pathlib.Path(td) / "courier_120"
            shutil.copytree(COURIER_DIR, p120, ignore=shutil.ignore_patterns(".mist"))
            (p120 / "rain.toml").write_text(
                f'[package]\nname = "courier"\nversion = "0.1.0-dev"\nsrc_dir = "src"\n\n'
                f'[dependencies]\nmist = {{ path = "{eng_abs}" }}\n',
                encoding="utf-8",
            )
            (p120 / "rain.lock").unlink(missing_ok=True)
            g120 = p120 / "src" / "game.rain"
            orig_g = g120.read_text(encoding="utf-8")
            g120.write_text(
                orig_g.replace(
                    "app.score = app.score +% 1\n",
                    "app.score = app.score +% 1\n    if tick == 120 {\n        app.score = app.score +% 500\n    }\n",
                ),
                encoding="utf-8",
            )
            res120 = run_cmd([str(MIST_BIN), "test", str(p120), "--json"])
            self.assertEqual(res120.returncode, 1, res120.stderr)
            self.assertTrue(res120.stdout.strip(), res120.stderr)
            j120 = json.loads(res120.stdout)
            self.assertFalse(j120["ok"])
            r120 = j120["results"][0]
            self.assertEqual(r120["mode"], "field_diff")
            self.assertEqual(r120["first_diverging_tick"], 120)
            self.assertEqual(r120["sample_tick"], 120)
            self.assertEqual(r120["owner"], "game")
            self.assertEqual(r120["component"], "courier")
            self.assertEqual(r120["field"], "score")
            self.assertNotEqual(r120["expected"], r120["actual"])

            p121 = pathlib.Path(td) / "courier_121"
            shutil.copytree(COURIER_DIR, p121, ignore=shutil.ignore_patterns(".mist"))
            (p121 / "rain.toml").write_text(
                f'[package]\nname = "courier"\nversion = "0.1.0-dev"\nsrc_dir = "src"\n\n'
                f'[dependencies]\nmist = {{ path = "{eng_abs}" }}\n',
                encoding="utf-8",
            )
            (p121 / "rain.lock").unlink(missing_ok=True)
            g121 = p121 / "src" / "game.rain"
            g121.write_text(
                orig_g.replace(
                    "app.score = app.score +% 1\n",
                    "app.score = app.score +% 1\n    if tick == 121 {\n        app.score = app.score +% 50\n    }\n    if tick == 122 {\n        app.score = app.score -% 50\n    }\n",
                ),
                encoding="utf-8",
            )
            res121 = run_cmd([str(MIST_BIN), "test", str(p121), "--json"])
            self.assertEqual(res121.returncode, 1, res121.stderr)
            self.assertTrue(res121.stdout.strip(), res121.stderr)
            j121 = json.loads(res121.stdout)
            self.assertFalse(j121["ok"])
            r121 = j121["results"][0]
            self.assertEqual(r121["first_diverging_tick"], 121)
            self.assertEqual(r121["mode"], "tick_only")
            self.assertEqual(r121["sample_tick"], -1)

    def test_06_post_exec_flock_contention_and_release(self):
        with tempfile.TemporaryDirectory(prefix="mist-lock-") as td:
            proj = pathlib.Path(td) / "lock_game"
            shutil.copytree(OWNED_DIR, proj, ignore=shutil.ignore_patterns(".mist"))
            eng_abs = (REPO_ROOT / "engine").resolve()
            (proj / "rain.toml").write_text(
                f'[package]\nname = "lock_game"\nversion = "0.1.0-dev"\nsrc_dir = "src"\n\n'
                f'[dependencies]\nmist = {{ path = "{eng_abs}" }}\n',
                encoding="utf-8",
            )
            (proj / "rain.lock").unlink(missing_ok=True)
            warm = run_cmd([str(MIST_BIN), "--project", str(proj), "step", "--ticks", "1", "--json"])
            self.assertEqual(warm.returncode, 0, warm.stderr)

            mist_dir = proj / ".mist"
            mist_dir.mkdir(mode=0o700, exist_ok=True)
            lock_p = mist_dir / "project.lock"
            hold_fd = os.open(str(lock_p), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(hold_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                contended = run_cmd([
                    str(MIST_BIN), "--project", str(proj), "step",
                    "--ticks", "1", "--save-snap", ".mist/blocked.snap.json", "--json",
                ])
                self.assertEqual(contended.returncode, 3)
                self.assertIn("busy", contended.stderr)
            finally:
                os.close(hold_fd)

            proc = subprocess.Popen(
                [
                    str(MIST_BIN), "--project", str(proj), "step",
                    "--ticks", "36000", "--save-snap", ".mist/long.snap.json", "--json",
                ],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            observed_post_exec_lock = False
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    exe_target = os.readlink(f"/proc/{proc.pid}/exe")
                except OSError:
                    break
                if "python" not in os.path.basename(exe_target):
                    probe_fd = os.open(str(lock_p), os.O_RDWR)
                    try:
                        fcntl.flock(probe_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        fcntl.flock(probe_fd, fcntl.LOCK_UN)
                    except BlockingIOError:
                        observed_post_exec_lock = True
                        os.close(probe_fd)
                        break
                    os.close(probe_fd)
                time.sleep(0.01)
            out_s, err_s = proc.communicate(timeout=30)
            self.assertEqual(proc.returncode, 0, err_s)
            self.assertTrue(observed_post_exec_lock, "expected flock to remain held after os.execv into Rain binary")

            after_fd = os.open(str(lock_p), os.O_RDWR)
            try:
                fcntl.flock(after_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(after_fd, fcntl.LOCK_UN)
            finally:
                os.close(after_fd)


if __name__ == "__main__":
    unittest.main(verbosity=2)
