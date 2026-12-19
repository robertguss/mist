import base64
import hashlib
import importlib.machinery
import importlib.util
import json
import math
import os
import pathlib
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
MIST_BIN = ROOT / "bin" / "mist"
COURIER_DIR = ROOT / "examples" / "courier"
CHROME_BIN = pathlib.Path("/bin/google-chrome")


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def validate_glb_strict(path, expected_groups, expected_verts, expected_tris):
    raw = pathlib.Path(path).read_bytes()
    assert len(raw) >= 28 and len(raw) % 4 == 0, f"invalid GLB size: {len(raw)}"
    magic, version, total_len = struct.unpack_from("<III", raw, 0)
    assert magic == 0x46546C67, f"bad GLB magic: {hex(magic)}"
    assert version == 2, f"bad GLB version: {version}"
    assert total_len == len(raw), f"length header mismatch: {total_len} != {len(raw)}"

    jlen, jtype = struct.unpack_from("<II", raw, 12)
    assert jtype == 0x4E4F534A, f"bad JSON chunk type: {hex(jtype)}"
    assert jlen > 0 and jlen % 4 == 0
    jchunk = raw[20 : 20 + jlen]
    stripped = jchunk.rstrip(b" ")
    pad_bytes = jchunk[len(stripped) :]
    assert all(b == 0x20 for b in pad_bytes), "JSON padding must be 0x20 spaces"
    doc = json.loads(stripped.decode("utf-8"))

    bin_hdr_off = 20 + jlen
    blen, btype = struct.unpack_from("<II", raw, bin_hdr_off)
    assert btype == 0x004E4942, f"bad BIN chunk type: {hex(btype)}"
    assert blen > 0 and blen % 4 == 0
    assert bin_hdr_off + 8 + blen == total_len
    bchunk = raw[bin_hdr_off + 8 : bin_hdr_off + 8 + blen]

    assert doc["asset"]["version"] == "2.0"
    assert len(doc["buffers"]) == 1 and doc["buffers"][0]["byteLength"] == blen
    assert len(doc["nodes"]) == expected_groups
    assert len(doc["meshes"]) == expected_groups
    assert len(doc["scenes"]) == 1 and doc["scenes"][0]["nodes"] == list(range(expected_groups))

    for node in doc["nodes"]:
        assert isinstance(node.get("name"), str) and len(node["name"]) > 0
        rot = node["rotation"]
        assert len(rot) == 4
        qlen = math.sqrt(sum(c * c for c in rot))
        assert abs(qlen - 1.0) < 1e-4, f"non-unit node quaternion: {rot}"
        assert len(node["translation"]) == 3

    for bv in doc["bufferViews"]:
        assert bv["buffer"] == 0
        assert bv["byteOffset"] >= 0 and bv["byteOffset"] % 4 == 0
        assert bv["byteLength"] > 0 and bv["byteOffset"] + bv["byteLength"] <= blen
        assert bv["target"] in (34962, 34963)

    tot_v = 0
    tot_t = 0
    for mesh in doc["meshes"]:
        assert len(mesh["primitives"]) == 1
        prim = mesh["primitives"][0]
        assert prim["mode"] == 4
        attrs = prim["attributes"]

        p_acc = doc["accessors"][attrs["POSITION"]]
        n_acc = doc["accessors"][attrs["NORMAL"]]
        c_acc = doc["accessors"][attrs["COLOR_0"]]
        i_acc = doc["accessors"][prim["indices"]]

        assert p_acc["componentType"] == 5126 and p_acc["type"] == "VEC3"
        assert n_acc["componentType"] == 5126 and n_acc["type"] == "VEC3"
        assert c_acc["componentType"] == 5126 and c_acc["type"] == "VEC3"
        assert i_acc["componentType"] == 5125 and i_acc["type"] == "SCALAR"
        vc = p_acc["count"]
        assert n_acc["count"] == vc and c_acc["count"] == vc
        ic = i_acc["count"]
        assert ic > 0 and ic % 3 == 0
        tot_v += vc
        tot_t += ic // 3

        pbv = doc["bufferViews"][p_acc["bufferView"]]
        nbv = doc["bufferViews"][n_acc["bufferView"]]
        cbv = doc["bufferViews"][c_acc["bufferView"]]
        ibv = doc["bufferViews"][i_acc["bufferView"]]

        assert pbv["byteLength"] == vc * 12 and pbv["target"] == 34962
        assert nbv["byteLength"] == vc * 12 and nbv["target"] == 34962
        assert cbv["byteLength"] == vc * 12 and cbv["target"] == 34962
        assert ibv["byteLength"] == ic * 4 and ibv["target"] == 34963

        mn = [float("inf"), float("inf"), float("inf")]
        mx = [float("-inf"), float("-inf"), float("-inf")]
        for k in range(vc):
            px, py, pz = struct.unpack_from("<fff", bchunk, pbv["byteOffset"] + k * 12)
            assert math.isfinite(px) and math.isfinite(py) and math.isfinite(pz)
            if px < mn[0]:
                mn[0] = px
            if py < mn[1]:
                mn[1] = py
            if pz < mn[2]:
                mn[2] = pz
            if px > mx[0]:
                mx[0] = px
            if py > mx[1]:
                mx[1] = py
            if pz > mx[2]:
                mx[2] = pz

            nx, ny, nz = struct.unpack_from("<fff", bchunk, nbv["byteOffset"] + k * 12)
            nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
            assert abs(nlen - 1.0) <= 2e-3, f"non-unit normal: {(nx, ny, nz)}"

            cr, cg, cb = struct.unpack_from("<fff", bchunk, cbv["byteOffset"] + k * 12)
            assert 0.0 <= cr <= 1.0 and 0.0 <= cg <= 1.0 and 0.0 <= cb <= 1.0

        for c in range(3):
            assert abs(p_acc["min"][c] - mn[c]) <= 1e-6, (p_acc["min"][c], mn[c])
            assert abs(p_acc["max"][c] - mx[c]) <= 1e-6, (p_acc["max"][c], mx[c])

        for t in range(ic // 3):
            ia, ib, ic_v = struct.unpack_from("<III", bchunk, ibv["byteOffset"] + t * 12)
            assert 0 <= ia < vc and 0 <= ib < vc and 0 <= ic_v < vc
            assert ia != ib and ib != ic_v and ia != ic_v

    assert tot_v == expected_verts, (tot_v, expected_verts)
    assert tot_t == expected_tris, (tot_t, expected_tris)
    return hashlib.sha256(raw).hexdigest()


def mcp_send_recv(proc, msg):
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    assert line, "MCP EOF"
    return json.loads(line)


def ws_cdp_connect(ws_url):
    m = re.match(r"^ws://([^:/]+):(\d+)(/.*)$", ws_url)
    assert m is not None
    host, port, path = m.group(1), int(m.group(2)), m.group(3)
    sock = socket.create_connection((host, port), timeout=15)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    req = (
        f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii")
    sock.sendall(req)
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += sock.recv(4096)
    hdr, rest = buf.split(b"\r\n\r\n", 1)
    assert b"101" in hdr.split(b"\r\n", 1)[0]
    return sock, bytearray(rest)


def ws_cdp_send(sock, txt):
    payload = txt.encode("utf-8")
    mask = os.urandom(4)
    n = len(payload)
    out = bytearray([0x81])
    if n < 126:
        out.append(0x80 | n)
    elif n < 65536:
        out.append(0x80 | 126)
        out.extend(struct.pack("!H", n))
    else:
        out.append(0x80 | 127)
        out.extend(struct.pack("!Q", n))
    out.extend(mask)
    out.extend(bytes(b ^ mask[i & 3] for i, b in enumerate(payload)))
    sock.sendall(bytes(out))


def ws_cdp_recv(sock, buf):
    def need(k):
        while len(buf) < k:
            ch = sock.recv(65536)
            if not ch:
                raise RuntimeError("CDP closed")
            buf.extend(ch)

    need(2)
    op = buf[0] & 0x0F
    b1 = buf[1]
    masked = (b1 & 0x80) != 0
    ln = b1 & 0x7F
    pos = 2
    if ln == 126:
        need(4)
        ln = struct.unpack("!H", buf[2:4])[0]
        pos = 4
    elif ln == 127:
        need(10)
        ln = struct.unpack("!Q", buf[2:10])[0]
        pos = 10
    if masked:
        need(pos + 4)
        mk = bytes(buf[pos : pos + 4])
        pos += 4
    else:
        mk = b""
    need(pos + ln)
    data = bytes(buf[pos : pos + ln])
    del buf[: pos + ln]
    if masked:
        data = bytes(b ^ mk[i & 3] for i, b in enumerate(data))
    return op, data


class CdpClient:
    def __init__(self, ws_url):
        self.sock, self.buf = ws_cdp_connect(ws_url)
        self.mid = 0

    def call(self, method, params=None):
        self.mid += 1
        cid = self.mid
        ws_cdp_send(self.sock, json.dumps({"id": cid, "method": method, "params": params or {}}))
        while True:
            op, data = ws_cdp_recv(self.sock, self.buf)
            if op != 1:
                continue
            msg = json.loads(data.decode("utf-8"))
            if msg.get("id") == cid:
                assert "error" not in msg, f"CDP {method} failed: {msg['error']}"
                return msg.get("result", {})

    def eval(self, expr):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("value")

    def close(self):
        self.sock.close()


def test_01_glb_export_conformance_determinism_and_mcp():
    with tempfile.TemporaryDirectory(prefix="mist_p5_glb_") as td:
        td_p = pathlib.Path(td)
        for mid in (1, 2, 5):
            chk = subprocess.run(
                [str(MIST_BIN), "--project", str(COURIER_DIR), "model", "check", str(mid), "--res", "preview", "--workers", "4", "--json"],
                cwd=str(ROOT), capture_output=True, text=True, check=True,
            )
            cj = json.loads(chk.stdout)
            out1 = td_p / f"m{mid}_w1.glb"
            out4 = td_p / f"m{mid}_w4.glb"
            r1 = subprocess.run(
                [str(MIST_BIN), "--project", str(COURIER_DIR), "model", "export", str(mid), "--format", "glb", "--res", "preview", "--workers", "1", "--no-cache", "--out", str(out1), "--json"],
                cwd=str(ROOT), capture_output=True, text=True, check=True,
            )
            r4 = subprocess.run(
                [str(MIST_BIN), "--project", str(COURIER_DIR), "model", "export", str(mid), "--format", "glb", "--res", "preview", "--workers", "4", "--no-cache", "--out", str(out4), "--json"],
                cwd=str(ROOT), capture_output=True, text=True, check=True,
            )
            j1 = json.loads(r1.stdout)
            j4 = json.loads(r4.stdout)
            assert j1["ok"] and j1["format"] == "glb"
            assert j4["ok"] and j4["format"] == "glb"
            h1 = validate_glb_strict(out1, cj["groups"], cj["verts"], cj["tris"])
            h4 = validate_glb_strict(out4, cj["groups"], cj["verts"], cj["tris"])
            assert h1 == h4, f"1w vs 4w GLB mismatch on model {mid}"

        bad = subprocess.run(
            [str(MIST_BIN), "--project", str(COURIER_DIR), "model", "export", "2", "--format", "fbx", "--out", str(td_p / "bad.fbx"), "--json"],
            cwd=str(ROOT), capture_output=True, text=True,
        )
        assert bad.returncode != 0

        mcp_out = td_p / "mcp_m5.glb"
        mcp_proc = subprocess.Popen(
            [str(MIST_BIN), "--project", str(COURIER_DIR), "mcp"],
            cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
        )
        try:
            init_r = mcp_send_recv(mcp_proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
            assert "result" in init_r
            exp_r = mcp_send_recv(mcp_proc, {
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "mist_model_export", "arguments": {"model_id": 5, "format": "glb", "out": str(mcp_out)}},
            })
            assert not exp_r["result"]["isError"], exp_r
            payload = json.loads(exp_r["result"]["content"][0]["text"])
            assert payload["format"] == "glb" and payload["ok"]
            hmcp = validate_glb_strict(mcp_out, payload["groups"], payload["verts"], payload["tris"])
            assert hmcp == hashlib.sha256((td_p / "m5_w4.glb").read_bytes()).hexdigest()

            bad_mcp = mcp_send_recv(mcp_proc, {
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "mist_model_export", "arguments": {"model_id": 5, "format": "fbx", "out": str(td_p / "x.fbx")}},
            })
            assert "error" in bad_mcp
        finally:
            if mcp_proc.stdin:
                mcp_proc.stdin.close()
            mcp_proc.wait(timeout=10)
    print("PASS test_01_glb_export_conformance_determinism_and_mcp")


def test_02_courier_showcase_win_fail_snapshot_release_parity_and_hud():
    t_res = subprocess.run(
        [str(MIST_BIN), "test", str(COURIER_DIR), "--json"],
        cwd=str(ROOT), capture_output=True, text=True, check=True,
    )
    td = json.loads(t_res.stdout)
    assert td["ok"] and td["total"] == 3 and td["passed"] == 3 and td["failed"] == 0
    assert td["results"][0]["tape"] == "replays/regressions/courier_600.json"
    assert td["results"][0]["final_sha256"] == "87a34aba775aead1c80b8a2ab803d32438adae0db6f59feae77a9c4f243df5e0"
    fall_sha = td["results"][1]["final_sha256"]
    win_sha = td["results"][2]["final_sha256"]

    win_ins = json.loads(subprocess.run(
        [str(MIST_BIN), "--project", str(COURIER_DIR), "inspect", "world", "--scene", "scenes/courier_showcase.scene.json", "--replay", "replays/regressions/courier_showcase_win.json", "--at", "600", "--json"],
        cwd=str(ROOT), capture_output=True, text=True, check=True,
    ).stdout)
    wmap = {r["field"]: r["value"] for r in win_ins["records"] if r["owner"] == "game"}
    assert wmap["is_showcase"] is True
    assert wmap["arches_crossed"] == 3
    assert wmap["ridden_platform"] is True
    assert wmap["beacons_lit"] == 3 and wmap["beacons_total"] == 3
    assert wmap["won"] is True and wmap["failed"] is False

    fall_ins = json.loads(subprocess.run(
        [str(MIST_BIN), "--project", str(COURIER_DIR), "inspect", "world", "--scene", "scenes/courier_showcase.scene.json", "--replay", "replays/regressions/courier_showcase_fall.json", "--at", "180", "--json"],
        cwd=str(ROOT), capture_output=True, text=True, check=True,
    ).stdout)
    fmap = {r["field"]: r["value"] for r in fall_ins["records"] if r["owner"] == "game"}
    assert fmap["failed"] is True and fmap["won"] is False
    assert math.isfinite(fmap["body_px"]) and abs(fmap["body_py"] - (-4.0)) < 1e-6

    with tempfile.TemporaryDirectory(prefix="mist_p5_rel_") as td_s:
        td_p = pathlib.Path(td_s)
        snap_p = td_p / "mid300.snap.json"
        win_tape = json.loads((COURIER_DIR / "replays" / "regressions" / "courier_showcase_win.json").read_text(encoding="utf-8"))
        subprocess.run(
            [str(MIST_BIN), "--project", str(COURIER_DIR), "step", "scenes/courier_showcase.scene.json", "--replay", "replays/regressions/courier_showcase_win.json", "--ticks", "300", "--save-snap", str(snap_p), "--json"],
            cwd=str(ROOT), capture_output=True, text=True, check=True,
        )
        restored = json.loads(subprocess.run(
            [str(MIST_BIN), "--project", str(COURIER_DIR), "step", "scenes/courier_showcase.scene.json", "--restore-snap", str(snap_p), "--replay", "replays/regressions/courier_showcase_win.json", "--ticks", "300", "--json"],
            cwd=str(ROOT), capture_output=True, text=True, check=True,
        ).stdout)
        assert restored["tick"] == 600
        assert restored["tick_digest_64"] == win_tape["tick_digests_64"][599]

        bad_proj = td_p / "courier_div"
        shutil.copytree(COURIER_DIR, bad_proj, ignore=shutil.ignore_patterns(".mist"))
        toml_p = bad_proj / "rain.toml"
        toml_p.write_text(toml_p.read_text(encoding="utf-8").replace('path = "../../engine"', f'path = "{ROOT / "engine"}"'), encoding="utf-8")
        mut_p = bad_proj / "replays" / "regressions" / "courier_showcase_win.json"
        mut_d = json.loads(mut_p.read_text(encoding="utf-8"))
        mut_d["tick_digests_64"][119] = "0000000000000000"
        mut_p.write_text(json.dumps(mut_d), encoding="utf-8")
        div_res = subprocess.run([str(MIST_BIN), "test", str(bad_proj), "--json"], cwd=str(ROOT), capture_output=True, text=True)
        assert div_res.returncode != 0
        div_j = json.loads(div_res.stdout)
        assert not div_j["ok"] and div_j["failed"] >= 1
        win_entry = next(r for r in div_j["results"] if "courier_showcase_win" in r["tape"])
        assert win_entry["first_diverging_tick"] == 120

        rel_bin = td_p / "courier_rel"
        subprocess.run(["rain", "build", "--release", "-o", str(rel_bin), "src/main.rain"], cwd=str(COURIER_DIR), check=True, capture_output=True)
        rel_win = json.loads(subprocess.run(
            [str(rel_bin), "step", "scenes/courier_showcase.scene.json", "--replay", "replays/regressions/courier_showcase_win.json", "--json"],
            cwd=str(COURIER_DIR), capture_output=True, text=True, check=True,
        ).stdout)
        rel_fall = json.loads(subprocess.run(
            [str(rel_bin), "step", "scenes/courier_showcase.scene.json", "--replay", "replays/regressions/courier_showcase_fall.json", "--json"],
            cwd=str(COURIER_DIR), capture_output=True, text=True, check=True,
        ).stdout)
        assert rel_win["final_sha256"] == win_sha
        assert rel_fall["final_sha256"] == fall_sha

        assert CHROME_BIN.is_file(), "headless Chrome required"
        play_proj = td_p / "courier_play"
        shutil.copytree(COURIER_DIR, play_proj, ignore=shutil.ignore_patterns(".mist"))
        pt_p = play_proj / "rain.toml"
        pt_p.write_text(pt_p.read_text(encoding="utf-8").replace('path = "../../engine"', f'path = "{ROOT / "engine"}"'), encoding="utf-8")
        play_proc = subprocess.Popen(
            [str(MIST_BIN), "--project", str(play_proj), "play", "scenes/courier_showcase.scene.json", "--port", "0", "--json"],
            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
        )
        chrome_proc = None
        try:
            info = json.loads(play_proc.stdout.readline())
            cdp_port = free_port()
            chrome_proc = subprocess.Popen(
                [
                    str(CHROME_BIN), "--headless=new", "--no-sandbox", "--disable-gpu-sandbox",
                    "--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist",
                    f"--remote-debugging-port={cdp_port}", f"--user-data-dir={td_p / 'prof'}", "about:blank",
                ],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            ws_url = None
            for _ in range(50):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=2) as r:
                        for pg in json.loads(r.read().decode("utf-8")):
                            if pg.get("type") == "page" and pg.get("webSocketDebuggerUrl"):
                                ws_url = pg["webSocketDebuggerUrl"]
                                break
                    if ws_url:
                        break
                except Exception:
                    time.sleep(0.15)
            assert ws_url is not None
            cdp = CdpClient(ws_url)
            cdp.call("Page.enable")
            cdp.call("Runtime.enable")
            cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 720, "deviceScaleFactor": 1, "mobile": False})
            cdp.call("Page.navigate", {"url": info["url"]})
            dbg = None
            for _ in range(80):
                dbg = cdp.eval("window.__MIST_DEBUG__ && window.__MIST_DEBUG__.framesRendered >= 2 && window.__MIST_DEBUG__.meshesLoaded >= 4 && window.__MIST_DEBUG__.hud ? window.__MIST_DEBUG__ : null")
                if dbg:
                    break
                time.sleep(0.15)
            assert dbg is not None, "Chrome showcase did not render with HUD"
            assert dbg["hud"].startswith("Beacons 0/3"), dbg
            assert dbg["pinCount"] >= 5, dbg
            hud_vis = cdp.eval("(() => { const el = document.getElementById('game-hud-pill'); return el && !el.classList.contains('hidden') ? el.textContent : ''; })()")
            assert hud_vis.startswith("Beacons 0/3"), hud_vis
            cdp.close()
        finally:
            if chrome_proc:
                chrome_proc.terminate()
                try:
                    chrome_proc.wait(timeout=5)
                except Exception:
                    chrome_proc.kill()
            play_proc.terminate()
            try:
                play_proc.wait(timeout=5)
            except Exception:
                play_proc.kill()
    print(f"PASS test_02_courier_showcase_win_fail_snapshot_release_parity_and_hud (win_sha={win_sha[:16]})")


def test_03_dogfooding_pins_and_release_hygiene():
    pins_path = COURIER_DIR / "pins" / "pins.json"
    assert pins_path.is_file()
    pdoc = json.loads(pins_path.read_text(encoding="utf-8"))
    assert pdoc["schema_version"] == 1
    pins = pdoc["pins"]
    assert len(pins) >= 5
    entities = set()
    for p in pins:
        assert p["status"] == "resolved", p["id"]
        assert p["resolution"] is not None
        assert len(p["resolution"]["reply"]) >= 12
        assert p["resolution"]["after_screenshot"].endswith("_after.png")
        entities.add(p["target"]["entity"])
    assert len(entities) >= 4, entities

    tracked = subprocess.run(["git", "ls-files"], cwd=str(ROOT), capture_output=True, text=True, check=True).stdout.splitlines()
    for f in tracked:
        assert not f.startswith(".mist/") and "/.mist/" not in f, f"tracked .mist file: {f}"
        assert not f.endswith(".png") and not f.endswith(".glb"), f"tracked binary artifact: {f}"

    loader = importlib.machinery.SourceFileLoader("mist_bin_p5", str(MIST_BIN))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("mist_bin_p5", loader))
    loader.exec_module(mod)
    errs = []
    errs.extend(mod.scan_python_file(MIST_BIN, allow_shebang=True))
    for p in sorted((ROOT / "tests").glob("test_phase*.py")):
        errs.extend(mod.scan_python_file(p, allow_shebang=False))
    errs.extend(mod.scan_html_comments(ROOT / "engine" / "web" / "index.html"))
    errs.extend(mod.scan_css_comments(ROOT / "engine" / "web" / "style.css"))
    errs.extend(mod.scan_js_comments(ROOT / "engine" / "web" / "renderer.js"))
    errs.extend(mod.scan_js_comments(ROOT / "engine" / "web" / "app.js"))
    assert not errs, errs

    audit_r = subprocess.run(
        ["rain", "audit", "--json", "--forbid-comments", "src/main.rain"],
        cwd=str(COURIER_DIR), capture_output=True, text=True, check=True,
    )
    aud = json.loads(audit_r.stdout)
    assert aud["ok"] is True
    assert aud["panic_sites"]["functions_with_panic"] == []
    assert aud["panic_sites"]["uncaught_in_main"] is False
    assert aud["ffi"]["extern_symbols"] == []
    main_handlers = sorted((h["effect"], h["handler"]) for h in aud["os_handlers"] if h["module"] == "Main" and h["owner"] == "main")
    assert main_handlers == [
        ("Clock", "OsClock"),
        ("Entropy", "OsEntropy"),
        ("Env", "OsEnv"),
        ("Files", "OsFiles"),
        ("Net", "Evented"),
        ("Stdio", "OsStdio"),
    ], main_handlers
    print("PASS test_03_dogfooding_pins_and_release_hygiene")


if __name__ == "__main__":
    test_01_glb_export_conformance_determinism_and_mcp()
    test_02_courier_showcase_win_fail_snapshot_release_parity_and_hud()
    test_03_dogfooding_pins_and_release_hygiene()
    print("ALL PHASE 5 TESTS PASSED")
