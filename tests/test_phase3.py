import hashlib
import io
import json
import math
import pathlib
import shutil
import struct
import subprocess
import tempfile
import tokenize
import tomllib
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
MIST_BIN = ROOT / "bin" / "mist"
COURIER_DIR = ROOT / "examples" / "courier"
OWNED_FIXTURE = ROOT / "tests" / "fixtures" / "owned_game"


def run(cmd, cwd=ROOT, check=True):
    res = subprocess.run(cmd, cwd=str(cwd), text=True, capture_output=True)
    if check and res.returncode != 0:
        raise AssertionError(
            f"command failed ({res.returncode}): {cmd}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return res


def decode_png_rgb(path: pathlib.Path):
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", "missing PNG signature"
    pos = 8
    width = 0
    height = 0
    idat = bytearray()
    saw_iend = False
    while pos < len(raw):
        length, ctype = struct.unpack(">I4s", raw[pos : pos + 8])
        pos += 8
        payload = raw[pos : pos + length]
        pos += length
        crc_actual = struct.unpack(">I", raw[pos : pos + 4])[0]
        pos += 4
        crc_expect = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        assert crc_actual == crc_expect, f"CRC mismatch in chunk {ctype!r}"
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", payload)
            assert bit_depth == 8 and color_type == 2 and comp == 0 and filt == 0 and interlace == 0
        elif ctype == b"IDAT":
            idat.extend(payload)
        elif ctype == b"IEND":
            saw_iend = True
            break
    assert saw_iend and width > 0 and height > 0
    decompressed = zlib.decompress(bytes(idat))
    stride = 1 + width * 3
    assert len(decompressed) == height * stride
    pixels = bytearray()
    for y in range(height):
        row_start = y * stride
        assert decompressed[row_start] == 0
        pixels.extend(decompressed[row_start + 1 : row_start + stride])
    return width, height, bytes(pixels)


def inspect_records(replay_path: str, tick: int):
    res = run(
        [
            str(MIST_BIN),
            "--project",
            str(COURIER_DIR),
            "inspect",
            "world",
            "--scene",
            "scenes/arches_playtest.scene.json",
            "--replay",
            replay_path,
            "--at",
            str(tick),
            "--json",
        ]
    )
    data = json.loads(res.stdout)
    recs = {(r["owner"], r["component"], r["field"]): r["value"] for r in data["records"]}
    return data, recs


def test_courier_arches_sdf_playtest():
    tape_file = COURIER_DIR / "replays" / "recordings" / "arches_playtest.json"
    assert tape_file.is_file()
    recorded = json.loads(tape_file.read_text(encoding="utf-8"))
    assert recorded["tick_count"] == 420

    r1 = run(
        [
            str(MIST_BIN),
            "--project",
            str(COURIER_DIR),
            "step",
            "scenes/arches_playtest.scene.json",
            "--replay",
            "replays/recordings/arches_playtest.json",
            "--json",
        ]
    )
    r2 = run(
        [
            str(MIST_BIN),
            "--project",
            str(COURIER_DIR),
            "step",
            "scenes/arches_playtest.scene.json",
            "--replay",
            "replays/recordings/arches_playtest.json",
            "--json",
        ]
    )
    d1 = json.loads(r1.stdout)
    d2 = json.loads(r2.stdout)
    assert d1 == d2
    assert d1["tick"] == 420
    assert d1["final_sha256"] == recorded["final_sha256"]

    _, r72 = inspect_records("replays/recordings/arches_playtest.json", 72)
    assert r72[("game", "courier", "grounded")] is True
    assert r72[("game", "physics", "arches_crossed")] == 1
    assert r72[("game", "physics", "support_slot")] == 2
    assert r72[("game", "physics", "body_py")] >= 4.25

    _, r137 = inspect_records("replays/recordings/arches_playtest.json", 137)
    assert r137[("game", "courier", "grounded")] is True
    assert r137[("game", "physics", "arches_crossed")] == 2
    assert r137[("game", "physics", "support_slot")] == 3
    assert r137[("game", "physics", "body_py")] >= 4.25

    _, r300 = inspect_records("replays/recordings/arches_playtest.json", 300)
    _, r349 = inspect_records("replays/recordings/arches_playtest.json", 349)
    assert r300[("game", "courier", "grounded")] is True
    assert r349[("game", "courier", "grounded")] is True
    assert r300[("game", "physics", "support_slot")] == 4
    assert r349[("game", "physics", "support_slot")] == 4
    assert r349[("game", "physics", "ridden_platform")] is True
    plx_300 = 12.1 + 1.8 * (1.0 - math.cos(r300[("game", "physics", "plat_phase")] * 0.045))
    plx_349 = 12.1 + 1.8 * (1.0 - math.cos(r349[("game", "physics", "plat_phase")] * 0.045))
    off_300 = r300[("game", "physics", "body_px")] - plx_300
    off_349 = r349[("game", "physics", "body_px")] - plx_349
    assert (r349[("game", "physics", "body_px")] - r300[("game", "physics", "body_px")]) > 2.5
    assert abs(off_349 - off_300) < 0.01

    d420, r420 = inspect_records("replays/recordings/arches_playtest.json", 420)
    assert r420[("game", "courier", "grounded")] is True
    assert r420[("game", "physics", "arches_crossed")] == 2
    assert r420[("game", "physics", "ridden_platform")] is True
    assert r420[("game", "courier", "beacons_lit")] == 1
    assert r420[("game", "physics", "body_px")] >= 18.0
    assert r420[("game", "physics", "body_py")] >= 3.5

    with tempfile.TemporaryDirectory(prefix="mist_p3_shots_") as td:
        tmp = pathlib.Path(td)
        snap_p = tmp / "end.snap.json"
        run(
            [
                str(MIST_BIN),
                "--project",
                str(COURIER_DIR),
                "step",
                "scenes/arches_playtest.scene.json",
                "--replay",
                "replays/recordings/arches_playtest.json",
                "--save-snap",
                str(snap_p),
                "--json",
            ]
        )
        insp_snap = run(
            [
                str(MIST_BIN),
                "--project",
                str(COURIER_DIR),
                "inspect",
                "world",
                "--snap",
                str(snap_p),
                "--json",
            ]
        )
        snap_data = json.loads(insp_snap.stdout)
        assert snap_data["tick"] == 420
        assert snap_data["tick_digest_64"] == d420["tick_digest_64"]

        shas = []
        for tick in (72, 325, 420):
            out_png = tmp / f"arches_{tick}.png"
            sres = run(
                [
                    str(MIST_BIN),
                    "--project",
                    str(COURIER_DIR),
                    "shot",
                    "scenes/arches_playtest.scene.json",
                    "--replay",
                    "replays/recordings/arches_playtest.json",
                    "--at",
                    str(tick),
                    "--width",
                    "240",
                    "--height",
                    "135",
                    "--out",
                    str(out_png),
                ]
            )
            sd = json.loads(sres.stdout)
            assert sd["ok"] is True
            assert sd["tick"] == tick
            w, h, pixels = decode_png_rgb(out_png)
            assert (w, h) == (240, 135)
            assert len(set(pixels)) > 16
            assert hashlib.sha256(out_png.read_bytes()).hexdigest() == sd["png_sha256"]
            shas.append(sd["png_sha256"])
        assert len(set(shas)) == 3


def send_and_recv(proc, payload_line: str):
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(payload_line + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    assert line, f"unexpected EOF from mist mcp; stderr={proc.stderr.read() if proc.stderr else ''}"
    assert line.endswith("\n")
    return json.loads(line)


def test_mcp_stdio_session():
    with tempfile.TemporaryDirectory(prefix="mist_p3_mcp_") as td:
        tmp = pathlib.Path(td)
        sheet_out = tmp / "arch_sheet.png"
        shot_out = tmp / "arches_mcp_325.png"
        proc = subprocess.Popen(
            [str(MIST_BIN), "--project", str(COURIER_DIR), "mcp"],
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        try:
            init_rep = send_and_recv(
                proc,
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": "2024-11-05", "clientInfo": {"name": "test", "version": "0.1"}},
                    }
                ),
            )
            assert init_rep["jsonrpc"] == "2.0"
            assert init_rep["id"] == 1
            assert init_rep["result"]["protocolVersion"] == "2024-11-05"
            assert init_rep["result"]["serverInfo"]["name"] == "mist"
            expected_ver = tomllib.loads((ROOT / "rain.toml").read_text(encoding="utf-8"))["package"]["version"]
            assert init_rep["result"]["serverInfo"]["version"] == expected_ver

            assert proc.stdin is not None
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            proc.stdin.flush()
            ping_rep = send_and_recv(proc, json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}))
            assert ping_rep == {"jsonrpc": "2.0", "id": 2, "result": {}}

            list_rep = send_and_recv(proc, json.dumps({"jsonrpc": "2.0", "id": "list-1", "method": "tools/list"}))
            assert list_rep["id"] == "list-1"
            tools = list_rep["result"]["tools"]
            names = [t["name"] for t in tools]
            expected_tools = {
                "mist_check",
                "mist_step",
                "mist_inspect",
                "mist_shot",
                "mist_model_check",
                "mist_model_sheet",
                "mist_model_export",
                "mist_test",
                "mist_pins_list",
                "mist_pins_show",
                "mist_pins_resolve",
            }
            assert set(names) == expected_tools
            assert len(names) == 11
            assert "mist_play" not in names
            for t in tools:
                assert t["inputSchema"]["type"] == "object"

            chk_rep = send_and_recv(
                proc,
                json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "mist_check", "arguments": {}}}),
            )
            assert chk_rep["result"]["isError"] is False
            chk_body = json.loads(chk_rep["result"]["content"][0]["text"])
            assert chk_body["ok"] is True
            assert chk_body["scenes_checked"] >= 2
            assert chk_body["tapes_checked"] >= 1

            step_rep = send_and_recv(
                proc,
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {
                            "name": "mist_step",
                            "arguments": {
                                "scene": "scenes/arches_playtest.scene.json",
                                "replay": "replays/recordings/arches_playtest.json",
                            },
                        },
                    }
                ),
            )
            assert step_rep["result"]["isError"] is False
            step_body = json.loads(step_rep["result"]["content"][0]["text"])
            assert step_body["tick"] == 420

            insp_rep = send_and_recv(
                proc,
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "tools/call",
                        "params": {
                            "name": "mist_inspect",
                            "arguments": {
                                "target": "world",
                                "scene": "scenes/arches_playtest.scene.json",
                                "replay": "replays/recordings/arches_playtest.json",
                                "at": 420,
                            },
                        },
                    }
                ),
            )
            assert insp_rep["result"]["isError"] is False
            insp_body = json.loads(insp_rep["result"]["content"][0]["text"])
            irecs = {(r["owner"], r["component"], r["field"]): r["value"] for r in insp_body["records"]}
            assert irecs[("game", "physics", "arches_crossed")] == 2
            assert irecs[("game", "physics", "ridden_platform")] is True
            assert irecs[("game", "courier", "beacons_lit")] == 1

            mchk_rep = send_and_recv(
                proc,
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 6,
                        "method": "tools/call",
                        "params": {"name": "mist_model_check", "arguments": {"model_id": 2, "res": "preview", "workers": 4}},
                    }
                ),
            )
            assert mchk_rep["result"]["isError"] is False
            mchk_body = json.loads(mchk_rep["result"]["content"][0]["text"])
            assert mchk_body["ok"] is True and mchk_body["tris"] > 0

            msheet_rep = send_and_recv(
                proc,
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 7,
                        "method": "tools/call",
                        "params": {
                            "name": "mist_model_sheet",
                            "arguments": {"model_id": 2, "res": "preview", "workers": 4, "size": 256, "out": str(sheet_out)},
                        },
                    }
                ),
            )
            assert msheet_rep["result"]["isError"] is False
            w_s, h_s, _ = decode_png_rgb(sheet_out)
            assert (w_s, h_s) == (256, 256)

            shot_rep = send_and_recv(
                proc,
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 8,
                        "method": "tools/call",
                        "params": {
                            "name": "mist_shot",
                            "arguments": {
                                "scene": "scenes/arches_playtest.scene.json",
                                "replay": "replays/recordings/arches_playtest.json",
                                "at": 325,
                                "width": 240,
                                "height": 135,
                                "out": str(shot_out),
                            },
                        },
                    }
                ),
            )
            assert shot_rep["result"]["isError"] is False
            w_p, h_p, _ = decode_png_rgb(shot_out)
            assert (w_p, h_p) == (240, 135)

            test_rep = send_and_recv(
                proc,
                json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "mist_test", "arguments": {}}}),
            )
            assert test_rep["result"]["isError"] is False
            test_body = json.loads(test_rep["result"]["content"][0]["text"])
            assert test_body["ok"] is True and test_body["passed"] >= 1 and test_body["failed"] == 0

            bad_model_rep = send_and_recv(
                proc,
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 10,
                        "method": "tools/call",
                        "params": {"name": "mist_model_check", "arguments": {"model_id": 999}},
                    }
                ),
            )
            assert bad_model_rep["result"]["isError"] is True

            unk_tool_rep = send_and_recv(
                proc,
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 11,
                        "method": "tools/call",
                        "params": {"name": "mist_play", "arguments": {}},
                    }
                ),
            )
            assert unk_tool_rep["error"]["code"] == -32602

            malformed_rep = send_and_recv(proc, "{this is not json")
            assert malformed_rep["error"]["code"] == -32700

            oversized_line = '{"jsonrpc":"2.0","id":12,"method":"ping","pad":"' + ("a" * 270000) + '"}'
            oversized_rep = send_and_recv(proc, oversized_line)
            assert oversized_rep["error"]["code"] == -32600

            recovery_rep = send_and_recv(proc, json.dumps({"jsonrpc": "2.0", "id": 99, "method": "ping"}))
            assert recovery_rep == {"jsonrpc": "2.0", "id": 99, "result": {}}

            proc.stdin.close()
            rc = proc.wait(timeout=10)
            extra = proc.stdout.read()
            assert extra == "", f"unexpected trailing stdout: {extra!r}"
            assert rc == 0, f"expected clean exit 0, got {rc}; stderr={proc.stderr.read() if proc.stderr else ''}"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)


def test_mcp_launcher_refuses_ambient_print():
    with tempfile.TemporaryDirectory(prefix="mist_p3_print_") as td:
        tmp_proj = pathlib.Path(td) / "bad_game"
        shutil.copytree(OWNED_FIXTURE, tmp_proj)
        toml_p = tmp_proj / "rain.toml"
        toml_txt = toml_p.read_text(encoding="utf-8")
        toml_txt = toml_txt.replace("../../../engine", str(ROOT / "engine"))
        toml_p.write_text(toml_txt, encoding="utf-8")
        main_p = tmp_proj / "src" / "main.rain"
        src = main_p.read_text(encoding="utf-8")
        assert "fn main() -> Int {" in src
        src = src.replace("fn main() -> Int {", "fn main() -> Int {\n    print_int(1)", 1)
        main_p.write_text(src, encoding="utf-8")
        res = run([str(MIST_BIN), "--project", str(tmp_proj), "mcp"], check=False)
        assert res.returncode == 1
        assert res.stdout == ""
        assert "print_int" in res.stderr


def test_templates_and_zero_comments():
    assert (ROOT / "docs" / "templates" / "GAME_AGENTS.md").is_file()
    assert (COURIER_DIR / "AGENTS.md").is_file()
    for p in (ROOT / "tests").glob("test_phase*.py"):
        raw = p.read_text(encoding="utf-8")
        for tok in tokenize.generate_tokens(io.StringIO(raw).readline):
            if tok.type == tokenize.COMMENT:
                raise AssertionError(f"comment found in {p}:{tok.start[0]}")


if __name__ == "__main__":
    test_courier_arches_sdf_playtest()
    test_mcp_stdio_session()
    test_mcp_launcher_refuses_ambient_print()
    test_templates_and_zero_comments()
    print("PASS phase3 integration suite")
