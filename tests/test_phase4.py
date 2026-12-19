import base64
import hashlib
import http.client
import json
import os
import pathlib
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
MIST_BIN = ROOT / "bin" / "mist"
COURIER_DIR = ROOT / "examples" / "courier"
CHROME_BIN = pathlib.Path("/bin/google-chrome")


def decode_png_rgb(path_or_bytes):
    raw = path_or_bytes if isinstance(path_or_bytes, (bytes, bytearray)) else pathlib.Path(path_or_bytes).read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    w = h = 0
    idat = bytearray()
    while pos < len(raw):
        clen, ctype = struct.unpack(">I4s", raw[pos : pos + 8])
        cdata = raw[pos + 8 : pos + 8 + clen]
        pos += 12 + clen
        if ctype == b"IHDR":
            w, h, bit_depth, color_type = struct.unpack(">IIBB", cdata[:10])
            assert bit_depth == 8 and color_type in (2, 6)
            bpp = 3 if color_type == 2 else 4
        elif ctype == b"IDAT":
            idat.extend(cdata)
        elif ctype == b"IEND":
            break
    decompressed = zlib.decompress(bytes(idat))
    stride = w * bpp
    rows = []
    prev = bytes(stride)
    for y in range(h):
        row_off = y * (stride + 1)
        ftype = decompressed[row_off]
        cur = bytearray(decompressed[row_off + 1 : row_off + 1 + stride])
        if ftype == 1:
            for i in range(bpp, stride):
                cur[i] = (cur[i] + cur[i - bpp]) & 255
        elif ftype == 2:
            for i in range(stride):
                cur[i] = (cur[i] + prev[i]) & 255
        elif ftype == 3:
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + ((a + prev[i]) >> 1)) & 255
        elif ftype == 4:
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                cur[i] = (cur[i] + pr) & 255
        prev = bytes(cur)
        if bpp == 3:
            rows.append(prev)
        else:
            rgb = bytearray(w * 3)
            for x in range(w):
                rgb[x * 3 : x * 3 + 3] = prev[x * 4 : x * 4 + 3]
            rows.append(bytes(rgb))
    return w, h, rows


def raw_http(port, req_bytes, timeout=5.0):
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        s.settimeout(timeout)
        s.sendall(req_bytes)
        chunks = []
        while True:
            try:
                data = s.recv(65536)
                if not data:
                    break
                chunks.append(data)
            except socket.timeout:
                break
        raw = b"".join(chunks)
    sep = raw.find(b"\r\n\r\n")
    assert sep > 0, f"malformed HTTP response: {raw[:200]!r}"
    hdr_raw = raw[:sep].decode("latin1")
    body = raw[sep + 4 :]
    lines = hdr_raw.split("\r\n")
    status = int(lines[0].split(" ")[1])
    headers = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            headers.setdefault(k.strip().lower(), []).append(v.strip())
    return status, headers, body


def ws_connect(port, cookie_val, origin, connection_hdr="keep-alive, Upgrade", rcvbuf=None):
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    expected = base64.b64encode(
        hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
    ).decode("ascii")
    s = socket.create_connection(("127.0.0.1", port), timeout=5.0)
    if rcvbuf is not None:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
    s.settimeout(5.0)
    req = (
        f"GET /ws HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        f"Origin: {origin}\r\n"
        f"Cookie: mist_session={cookie_val}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: {connection_hdr}\r\n"
        f"Sec-WebSocket-Version: 13\r\n"
        f"Sec-WebSocket-Key: {key}\r\n\r\n"
    ).encode("ascii")
    s.sendall(req)
    buf = bytearray()
    while b"\r\n\r\n" not in buf:
        chunk = s.recv(4096)
        if not chunk:
            raise AssertionError(f"closed before 101: {bytes(buf)!r}")
        buf.extend(chunk)
    sep = buf.find(b"\r\n\r\n")
    hdr_txt = bytes(buf[:sep]).decode("latin1")
    assert hdr_txt.startswith("HTTP/1.1 101"), f"expected 101, got {hdr_txt!r}"
    assert expected in hdr_txt, f"missing accept key {expected} in {hdr_txt!r}"
    return s, bytearray(buf[sep + 4 :])


def ws_recv_frame(s, buf, timeout=5.0):
    s.settimeout(timeout)
    while len(buf) < 2:
        c = s.recv(65536)
        if not c:
            return None, b""
        buf.extend(c)
    b0, b1 = buf[0], buf[1]
    opcode = b0 & 0x0F
    masked = (b1 & 0x80) != 0
    plen = b1 & 0x7F
    off = 2
    if plen == 126:
        while len(buf) < 4:
            c = s.recv(65536)
            if not c:
                return None, b""
            buf.extend(c)
        plen = struct.unpack(">H", buf[2:4])[0]
        off = 4
    elif plen == 127:
        while len(buf) < 10:
            c = s.recv(65536)
            if not c:
                return None, b""
            buf.extend(c)
        plen = struct.unpack(">Q", buf[2:10])[0]
        off = 10
    mask_len = 4 if masked else 0
    total = off + mask_len + plen
    while len(buf) < total:
        c = s.recv(65536)
        if not c:
            return None, b""
        buf.extend(c)
    if masked:
        mkey = bytes(buf[off : off + 4])
        raw_p = bytes(buf[off + 4 : total])
        payload = bytes(raw_p[i] ^ mkey[i & 3] for i in range(len(raw_p)))
    else:
        payload = bytes(buf[off:total])
    del buf[:total]
    return opcode, payload


def ws_send_masked(s, opcode, payload):
    mkey = b"\x37\x13\x5b\xa5"
    plen = len(payload)
    hdr = bytearray([0x80 | (opcode & 0x0F)])
    if plen < 126:
        hdr.append(0x80 | plen)
    elif plen <= 65535:
        hdr.append(0x80 | 126)
        hdr.extend(struct.pack(">H", plen))
    else:
        hdr.append(0x80 | 127)
        hdr.extend(struct.pack(">Q", plen))
    hdr.extend(mkey)
    masked = bytes(payload[i] ^ mkey[i & 3] for i in range(plen))
    s.sendall(bytes(hdr) + masked)


def copy_courier_to_tmp(td_path):
    dst = pathlib.Path(td_path) / "courier_copy"
    shutil.copytree(COURIER_DIR, dst, ignore=shutil.ignore_patterns(".mist", "pins"))
    toml_p = dst / "rain.toml"
    txt = toml_p.read_text(encoding="utf-8")
    txt = txt.replace('path = "../../engine"', f'path = "{ROOT / "engine"}"')
    toml_p.write_text(txt, encoding="utf-8")
    return dst


def start_play_server(proj_dir, extra_args=None, umask_val=0o022):
    cmd = [
        str(MIST_BIN),
        "--project",
        str(proj_dir),
        "play",
        "scenes/arches_playtest.scene.json",
        "--port",
        "0",
        "--json",
    ]
    if extra_args:
        cmd.extend(extra_args)

    def _preexec():
        os.umask(umask_val)

    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        preexec_fn=_preexec,
    )
    assert proc.stdout is not None
    line = proc.stdout.readline()
    if not line:
        err = proc.stderr.read() if proc.stderr else ""
        raise AssertionError(f"mist play exited early (rc={proc.poll()}): {err}")
    info = json.loads(line)
    assert info.get("ok") is True, f"bad play startup JSON: {info}"
    return proc, info


def shutdown_play_server(proc, proj_dir):
    ctrl_p = pathlib.Path(proj_dir) / ".mist" / "play.control.json"
    if ctrl_p.is_file():
        try:
            ctrl = json.loads(ctrl_p.read_text(encoding="utf-8"))
            req = (
                f"POST /api/control/shutdown HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{ctrl['port']}\r\n"
                f"X-Mist-Control-Token: {ctrl['token']}\r\n"
                f"Content-Length: 2\r\n\r\n{{}}"
            ).encode("ascii")
            raw_http(ctrl["port"], req, timeout=3.0)
        except OSError:
            pass
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def exchange_session_cookie(port, token):
    origin = f"http://127.0.0.1:{port}"
    body = json.dumps({"token": token}).encode("utf-8")
    req = (
        f"POST /api/session HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        f"Origin: {origin}\r\n"
        f"Sec-Fetch-Site: same-origin\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode("ascii") + body
    st, hdrs, resp_body = raw_http(port, req)
    assert st == 200, f"session exchange failed: {st} {resp_body!r}"
    sc_list = hdrs.get("set-cookie", [])
    assert len(sc_list) == 1
    sc = sc_list[0]
    assert f"mist_session={token}; Path=/; HttpOnly; SameSite=Strict" in sc
    return token


def api_post(port, cookie, path, payload_dict):
    origin = f"http://127.0.0.1:{port}"
    body = json.dumps(payload_dict).encode("utf-8")
    req = (
        f"POST {path} HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        f"Origin: {origin}\r\n"
        f"Sec-Fetch-Site: same-origin\r\n"
        f"Cookie: mist_session={cookie}\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode("ascii") + body
    st, hdrs, resp_body = raw_http(port, req, timeout=15.0)
    return st, json.loads(resp_body.decode("utf-8"))


def test_play_auth_security_and_static_serving():
    with tempfile.TemporaryDirectory(prefix="mist_p4_sec_") as td:
        proj = copy_courier_to_tmp(td)
        proc, info = start_play_server(proj, umask_val=0o022)
        try:
            port = info["port"]
            tok = info["token"]
            assert info["read_only"] is False
            assert info["url"] == f"http://127.0.0.1:{port}/#token={tok}"

            ctrl_p = proj / ".mist" / "play.control.json"
            assert ctrl_p.is_file()
            mode = os.stat(ctrl_p).st_mode & 0o777
            assert mode == 0o600, f"expected 0600 control file, got {oct(mode)}"

            st, _, _ = raw_http(port, f"GET /api/state HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            assert st == 401

            bad_body = b'{"token":"wrong"}'
            st, _, _ = raw_http(
                port,
                f"POST /api/session HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\nContent-Length: {len(bad_body)}\r\n\r\n".encode()
                + bad_body,
            )
            assert st == 401

            good_body = json.dumps({"token": tok}).encode()
            st, _, _ = raw_http(
                port,
                f"POST /api/session HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://evil.example\r\nContent-Length: {len(good_body)}\r\n\r\n".encode()
                + good_body,
            )
            assert st == 403

            st, _, _ = raw_http(
                port,
                f"POST /api/session HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\nSec-Fetch-Site: cross-site\r\nContent-Length: {len(good_body)}\r\n\r\n".encode()
                + good_body,
            )
            assert st == 403

            st, _, _ = raw_http(port, b"GET / HTTP/1.1\r\nHost: evil.example:7420\r\n\r\n")
            assert st == 403

            st, _, _ = raw_http(port, f"GET /../rain.toml HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            assert st == 404

            st, hdrs, html_b = raw_http(port, f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            assert st == 200 and b"Mist Studio Player" in html_b
            assert "text/html" in hdrs["content-type"][0]

            cookie = exchange_session_cookie(port, tok)

            st, _, st_body = raw_http(
                port,
                (
                    f"GET /api/state HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{port}\r\n"
                    f"Cookie: unrelated=1\r\n"
                    f"Cookie: a=2; mist_session={cookie}\r\n"
                    f"Sec-Fetch-Site: same-origin\r\n\r\n"
                ).encode("ascii"),
            )
            assert st == 200
            st_json = json.loads(st_body.decode("utf-8"))
            assert st_json["ok"] is True
            assert len(st_json["meshes"]) >= 4

            first_sha = st_json["meshes"][0]["mesh_sha256"]
            st, mhdrs, mblob = raw_http(
                port,
                (
                    f"GET /api/meshes/{first_sha} HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{port}\r\n"
                    f"Cookie: x=1\r\n"
                    f"Cookie: mist_session={cookie}\r\n\r\n"
                ).encode("ascii"),
            )
            assert st == 200
            assert "immutable" in mhdrs["cache-control"][0]
            magic, ver, mid, gcnt, vcnt, tcnt = struct.unpack("<6I", mblob[:24])
            assert magic == 1297371981 and ver == 1 and gcnt >= 1 and vcnt > 0 and tcnt > 0

            st, _, _ = raw_http(
                port,
                (
                    f"GET /api/pins/artifacts/../play.control.json HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{port}\r\n"
                    f"Cookie: mist_session={cookie}\r\n\r\n"
                ).encode("ascii"),
            )
            assert st in (400, 404)
        finally:
            shutdown_play_server(proc, proj)
        assert not (proj / ".mist" / "play.control.json").exists()
    print("PASS test_play_auth_security_and_static_serving")


def test_ws_stream_input_reconnect_slow_drop_and_timeout():
    with tempfile.TemporaryDirectory(prefix="mist_p4_ws_") as td:
        proj = copy_courier_to_tmp(td)
        proc, info = start_play_server(proj, extra_args=["--ws-send-timeout-ms", "120"])
        try:
            port = info["port"]
            cookie = exchange_session_cookie(port, info["token"])
            origin = f"http://127.0.0.1:{port}"

            s1, buf1 = ws_connect(port, cookie, origin, connection_hdr="keep-alive, Upgrade")
            seqs = []
            ticks = []
            player_xs = []
            input_sent = False
            while len(seqs) < 62:
                op, payload = ws_recv_frame(s1, buf1, timeout=5.0)
                assert op == 2 and len(payload) >= 68
                magic, major, minor, blen, cflags, tick, seq, srev, icnt, lcnt, pcnt, coff, ioff, loff, poff = struct.unpack(
                    "<IHHIIqqqIIIIIII", payload[:68]
                )
                assert magic == 1380995917 and major == 1 and minor == 0
                assert cflags == 7 and icnt >= 5
                if seqs:
                    assert seq > seqs[-1]
                seqs.append(seq)
                ticks.append(tick)
                for ii in range(icnt):
                    off = ioff + ii * 96
                    _, _, mid = struct.unpack("<III", payload[off : off + 12])
                    if mid == 1:
                        m30 = struct.unpack("<f", payload[off + 32 + 12 * 4 : off + 32 + 13 * 4])[0]
                        player_xs.append(m30)
                        break
                if len(seqs) == 10 and not input_sent:
                    inp = struct.pack("<IIhhHH", 1230262349, 1, 1000, 0, 1, 0)
                    ws_send_masked(s1, 2, inp)
                    input_sent = True

            assert ticks[-1] > ticks[0] + 30
            assert max(player_xs) > min(player_xs) + 0.5, f"player did not move on InputWire: {min(player_xs)}..{max(player_xs)}"

            ws_send_masked(s1, 9, b"hi")
            got_pong = False
            for _ in range(25):
                op, pl = ws_recv_frame(s1, buf1, timeout=3.0)
                if op == 10 and pl == b"hi":
                    got_pong = True
                    break
            assert got_pong

            ws_send_masked(s1, 8, b"")
            s1.close()

            s_slow, buf_slow = ws_connect(port, cookie, origin, rcvbuf=4096)
            op0, p0 = ws_recv_frame(s_slow, buf_slow, timeout=5.0)
            assert op0 == 2
            seq0 = struct.unpack("<q", p0[24:32])[0]
            time.sleep(0.35)
            s_fast, buf_fast = ws_connect(port, cookie, origin)
            op_f, p_f = ws_recv_frame(s_fast, buf_fast, timeout=5.0)
            assert op_f == 2
            seq_f = struct.unpack("<q", p_f[24:32])[0]
            assert seq_f > seq0 + 5
            s_fast.close()
            s_slow.close()
        finally:
            shutdown_play_server(proc, proj)
    print("PASS test_ws_stream_input_reconnect_slow_drop_and_timeout")


def mcp_send_recv(proc, obj):
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps(obj) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    assert line, f"MCP closed unexpectedly; stderr={proc.stderr.read() if proc.stderr else ''}"
    return json.loads(line)


def test_review_pins_e2e_delegation_fresh_process_and_negatives():
    with tempfile.TemporaryDirectory(prefix="mist_p4_pins_") as td:
        proj = copy_courier_to_tmp(td)
        proc, info = start_play_server(proj)
        try:
            port = info["port"]
            cookie = exchange_session_cookie(port, info["token"])

            busy_res = subprocess.run(
                [str(MIST_BIN), "--project", str(proj), "play", "scenes/arches_playtest.scene.json", "--port", "0"],
                cwd=str(ROOT),
                text=True,
                capture_output=True,
            )
            assert busy_res.returncode == 3, f"expected flock busy exit 3, got {busy_res.returncode}: {busy_res.stderr}"

            st, ctrl_r = api_post(port, cookie, "/api/play/control", {"action": "reset"})
            assert st == 200 and ctrl_r["tick"] == 0 and ctrl_r["paused"] is True

            st, ctrl_r = api_post(port, cookie, "/api/play/control", {"action": "step", "steps": 120})
            assert st == 200 and ctrl_r["tick"] == 120 and ctrl_r["paused"] is True

            hit_uv = None
            hit_pick = None
            for ux in (0.30, 0.34, 0.38, 0.42, 0.46, 0.50, 0.54):
                for uy in (0.45, 0.52, 0.58, 0.64):
                    st_p, pk = api_post(
                        port, cookie, "/api/pick", {"uv_x": ux, "uv_y": uy, "viewport_w": 640, "viewport_h": 360}
                    )
                    assert st_p == 200
                    if pk["hit"] and pk["entity"].startswith("stone_arch"):
                        hit_uv = (ux, uy)
                        hit_pick = pk
                        break
                if hit_uv:
                    break
            assert hit_uv is not None and hit_pick is not None, "could not pick stone_arch in arches_playtest"
            assert hit_pick["part"].startswith("arch/")

            st, p1_env = api_post(
                port,
                cookie,
                "/api/pins",
                {
                    "uv_x": hit_uv[0],
                    "uv_y": hit_uv[1],
                    "viewport_w": 640,
                    "viewport_h": 360,
                    "note": "Widen arch pillar <script>alert(1)</script>",
                    "expected_rev": 0,
                    "idempotency_key": "idem_pin_1",
                },
            )
            assert st == 200 and p1_env["ok"] is True and p1_env["manifest_rev"] == 1
            p1 = p1_env["pin"]
            assert p1["id"] == "pin_001"
            assert p1["playback"]["tick"] == 120
            assert p1["target"]["entity"].startswith("stone_arch")
            assert (proj / ".mist" / "pins" / "pin_001.snap.json").is_file()
            assert (proj / ".mist" / "pins" / "pin_001_before.png").is_file()
            w1, h1, _ = decode_png_rgb(proj / ".mist" / "pins" / "pin_001_before.png")
            assert (w1, h1) == (640, 360)

            st_dup, dup_env = api_post(
                port,
                cookie,
                "/api/pins",
                {
                    "uv_x": hit_uv[0],
                    "uv_y": hit_uv[1],
                    "viewport_w": 640,
                    "viewport_h": 360,
                    "note": "retry",
                    "expected_rev": 0,
                    "idempotency_key": "idem_pin_1",
                },
            )
            assert st_dup == 200 and dup_env["pin"]["id"] == "pin_001" and dup_env["manifest_rev"] == 1

            st_stale, stale_env = api_post(
                port,
                cookie,
                "/api/pins",
                {
                    "uv_x": hit_uv[0],
                    "uv_y": hit_uv[1],
                    "viewport_w": 640,
                    "viewport_h": 360,
                    "note": "stale",
                    "expected_rev": 0,
                    "idempotency_key": "idem_stale",
                },
            )
            assert st_stale == 409 and stale_env["error"] == "stale_revision"

            st, ctrl_r2 = api_post(port, cookie, "/api/play/control", {"action": "step", "steps": 180})
            assert st == 200 and ctrl_r2["tick"] == 300

            st, p2_env = api_post(
                port,
                cookie,
                "/api/pins",
                {
                    "uv_x": hit_uv[0],
                    "uv_y": hit_uv[1],
                    "viewport_w": 640,
                    "viewport_h": 360,
                    "note": "Check tick 300 arch silhouette",
                    "expected_rev": 1,
                    "idempotency_key": "idem_pin_2",
                },
            )
            assert st == 200 and p2_env["manifest_rev"] == 2
            assert p2_env["pin"]["id"] == "pin_002"
            assert p2_env["pin"]["playback"]["tick"] == 300
            before2_bytes = (proj / ".mist" / "pins" / "pin_002_before.png").read_bytes()

            list_cli = subprocess.run(
                [str(MIST_BIN), "--project", str(proj), "pins", "list", "--json"],
                cwd=str(ROOT),
                text=True,
                capture_output=True,
                check=True,
            )
            list_obj = json.loads(list_cli.stdout)
            assert list_obj["ok"] is True and list_obj["manifest_rev"] == 2
            assert "untrusted human feedback" in list_obj["untrusted_note_notice"]
            assert [x["id"] for x in list_obj["pins"]] == ["pin_001", "pin_002"]

            stale_cli = subprocess.run(
                [
                    str(MIST_BIN),
                    "--project",
                    str(proj),
                    "pins",
                    "resolve",
                    "pin_001",
                    "--reply",
                    "stale",
                    "--expected-rev",
                    "0",
                    "--json",
                ],
                cwd=str(ROOT),
                text=True,
                capture_output=True,
            )
            assert stale_cli.returncode != 0
            assert json.loads(stale_cli.stdout)["error"] == "stale_revision"

            mcp_proc = subprocess.Popen(
                [str(MIST_BIN), "--project", str(proj), "mcp"],
                cwd=str(ROOT),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
            try:
                mcp_send_recv(
                    mcp_proc,
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": "2024-11-05"},
                    },
                )
                l_rep = mcp_send_recv(
                    mcp_proc,
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "mist_pins_list", "arguments": {"status": "open"}}},
                )
                assert l_rep["result"]["isError"] is False
                l_body = json.loads(l_rep["result"]["content"][0]["text"])
                assert len(l_body["pins"]) == 2

                s_rep = mcp_send_recv(
                    mcp_proc,
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "mist_pins_show", "arguments": {"id": "pin_001"}}},
                )
                assert s_rep["result"]["isError"] is False
                s_body = json.loads(s_rep["result"]["content"][0]["text"])
                assert s_body["pin"]["id"] == "pin_001"

                r_rep = mcp_send_recv(
                    mcp_proc,
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {
                            "name": "mist_pins_resolve",
                            "arguments": {"id": "pin_001", "reply": "Resolved live via control API", "expected_rev": 2},
                        },
                    },
                )
                assert r_rep["result"]["isError"] is False
                r_body = json.loads(r_rep["result"]["content"][0]["text"])
                assert r_body["manifest_rev"] == 3
                assert r_body["pin"]["status"] == "resolved"
                assert r_body["pin"]["resolution"]["replay_status"] == "matched"
                assert (proj / ".mist" / "pins" / "pin_001_after.png").is_file()
            finally:
                if mcp_proc.stdin:
                    mcp_proc.stdin.close()
                mcp_proc.wait(timeout=10)
        finally:
            shutdown_play_server(proc, proj)

        arch_src = proj / "src" / "models" / "stone_arch.rain"
        orig_arch = arch_src.read_text(encoding="utf-8")
        edited_arch = orig_arch.replace("0.42", "0.62", 1)
        assert edited_arch != orig_arch
        arch_src.write_text(edited_arch, encoding="utf-8")

        game_src = proj / "src" / "game.rain"
        orig_game = game_src.read_text(encoding="utf-8")
        edited_game = orig_game.replace("app.plat_phase = app.plat_phase +% 1", "app.plat_phase = app.plat_phase +% 2", 1)
        assert edited_game != orig_game
        game_src.write_text(edited_game, encoding="utf-8")

        res2 = subprocess.run(
            [
                str(MIST_BIN),
                "--project",
                str(proj),
                "pins",
                "resolve",
                "pin_002",
                "--reply",
                "Widened arch pillar in fresh process",
                "--json",
            ],
            cwd=str(ROOT),
            text=True,
            capture_output=True,
        )
        assert res2.returncode == 0, f"fresh-process resolve failed: {res2.stdout} {res2.stderr}"
        res2_obj = json.loads(res2.stdout)
        assert res2_obj["ok"] is True
        assert res2_obj["pin"]["status"] == "resolved"
        assert res2_obj["pin"]["resolution"]["replay_status"] == "diverged_from_tape"
        assert res2_obj["pin"]["resolution"]["first_divergence"] >= 1
        after2_p = proj / ".mist" / "pins" / "pin_002_after.png"
        assert after2_p.is_file()
        w2, h2, _ = decode_png_rgb(after2_p)
        assert (w2, h2) == (640, 360)
        assert after2_p.read_bytes() != before2_bytes

        insp_pin = subprocess.run(
            [str(MIST_BIN), "--project", str(proj), "inspect", "world", "--pin", "pin_002", "--json"],
            cwd=str(ROOT),
            text=True,
            capture_output=True,
            check=True,
        )
        insp_obj = json.loads(insp_pin.stdout)
        assert insp_obj["tick"] == 300

        shot_pin_out = pathlib.Path(td) / "pin_shot.png"
        shot_pin = subprocess.run(
            [str(MIST_BIN), "--project", str(proj), "shot", "--pin", "pin_002", "--out", str(shot_pin_out), "--json"],
            cwd=str(ROOT),
            text=True,
            capture_output=True,
            check=True,
        )
        assert json.loads(shot_pin.stdout)["ok"] is True
        assert shot_pin_out.is_file()

        snap2_p = proj / ".mist" / "pins" / "pin_002.snap.json"
        snap2_backup = snap2_p.read_text(encoding="utf-8")
        snap2_p.unlink()
        miss_res = subprocess.run(
            [str(MIST_BIN), "--project", str(proj), "pins", "resolve", "pin_002", "--reply", "no snap", "--json"],
            cwd=str(ROOT),
            text=True,
            capture_output=True,
        )
        assert miss_res.returncode != 0
        assert json.loads(miss_res.stdout)["replay_status"] == "missing_snapshot"

        bad_snap = json.loads(snap2_backup)
        bad_snap["state_schema_version"] = 99
        snap2_p.write_text(json.dumps(bad_snap), encoding="utf-8")
        incompat_res = subprocess.run(
            [str(MIST_BIN), "--project", str(proj), "pins", "resolve", "pin_002", "--reply", "bad schema", "--json"],
            cwd=str(ROOT),
            text=True,
            capture_output=True,
        )
        assert incompat_res.returncode != 0
        assert json.loads(incompat_res.stdout)["replay_status"] == "incompatible_schema"

        build_res = subprocess.run(
            ["rain", "build", "--forbid-comments", str(proj / "src" / "main.rain")],
            cwd=str(proj),
            text=True,
            capture_output=True,
            check=True,
        )
        bin_path = None
        for ln in reversed(build_res.stdout.splitlines()):
            if ln.startswith("BUILT "):
                bin_path = ln[len("BUILT ") :].strip()
                break
        assert bin_path is not None

        ro_env = dict(os.environ)
        ro_env.pop("MIST_LOCK_HELD", None)
        ro_env.pop("MIST_CONTROL_DELEGATE", None)
        ro_env["MIST_WEB_DIR"] = str(ROOT / "engine" / "web")
        ro_proc = subprocess.Popen(
            [bin_path, "play", "scenes/arches_playtest.scene.json", "--port", "0", "--json"],
            cwd=str(proj),
            env=ro_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        try:
            ro_info = json.loads(ro_proc.stdout.readline())
            assert ro_info["read_only"] is True
            assert not (proj / ".mist" / "play.control.json").exists()
            ro_cookie = exchange_session_cookie(ro_info["port"], ro_info["token"])
            st_ro, ro_body = api_post(
                ro_info["port"],
                ro_cookie,
                "/api/pins",
                {"uv_x": 0.5, "uv_y": 0.5, "viewport_w": 640, "viewport_h": 360, "note": "should fail"},
            )
            assert st_ro == 403 and ro_body["error"] == "read_only"
        finally:
            ro_proc.kill()
            ro_proc.wait(timeout=5)

        crash_proc, _ = start_play_server(proj)
        crash_proc.kill()
        crash_proc.wait(timeout=5)
        recov_proc, recov_info = start_play_server(proj)
        try:
            assert recov_info["ok"] is True
        finally:
            shutdown_play_server(recov_proc, proj)
    print("PASS test_review_pins_e2e_delegation_fresh_process_and_negatives")


def cdp_ws_connect(ws_url):
    u = urllib.parse.urlparse(ws_url)
    host = u.hostname or "127.0.0.1"
    port = u.port or 80
    path = u.path + (("?" + u.query) if u.query else "")
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    s = socket.create_connection((host, port), timeout=10.0)
    s.settimeout(10.0)
    req = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Version: 13\r\n"
        f"Sec-WebSocket-Key: {key}\r\n\r\n"
    ).encode("ascii")
    s.sendall(req)
    buf = bytearray()
    while b"\r\n\r\n" not in buf:
        buf.extend(s.recv(4096))
    sep = buf.find(b"\r\n\r\n")
    assert bytes(buf[:sep]).startswith(b"HTTP/1.1 101")
    return s, bytearray(buf[sep + 4 :])


def cdp_call(s, buf, msg_id, method, params=None):
    ws_send_masked(s, 1, json.dumps({"id": msg_id, "method": method, "params": params or {}}).encode("utf-8"))
    while True:
        op, pl = ws_recv_frame(s, buf, timeout=15.0)
        assert op is not None, "CDP socket closed"
        if op == 1:
            msg = json.loads(pl.decode("utf-8"))
            if msg.get("id") == msg_id:
                return msg


def is_sky_pixel(r, g, b, y, h):
    t = y / max(1.0, float(h))
    er = (0.89 * (1.0 - t) + 0.80 * t) * 255.0
    eg = (0.92 * (1.0 - t) + 0.85 * t) * 255.0
    eb = (0.97 * (1.0 - t) + 0.91 * t) * 255.0
    return abs(r - er) < 12.0 and abs(g - eg) < 12.0 and abs(b - eb) < 12.0


def test_webgl2_headless_chrome_parity_and_pick():
    if not CHROME_BIN.is_file():
        raise AssertionError("expected /bin/google-chrome for WebGL2 parity test")
    with tempfile.TemporaryDirectory(prefix="mist_p4_chrome_") as td:
        proj = copy_courier_to_tmp(td)
        cpu_png = pathlib.Path(td) / "cpu_ref.png"
        subprocess.run(
            [
                str(MIST_BIN),
                "--project",
                str(proj),
                "shot",
                "scenes/arches_playtest.scene.json",
                "--at",
                "0",
                "--width",
                "640",
                "--height",
                "360",
                "--out",
                str(cpu_png),
                "--json",
            ],
            cwd=str(ROOT),
            check=True,
            capture_output=True,
        )

        proc, info = start_play_server(proj)
        chrome_proc = None
        try:
            port = info["port"]
            cookie = exchange_session_cookie(port, info["token"])
            st, ctrl = api_post(port, cookie, "/api/play/control", {"action": "reset"})
            assert st == 200 and ctrl["tick"] == 0 and ctrl["paused"] is True

            cdp_port_sock = socket.socket()
            cdp_port_sock.bind(("127.0.0.1", 0))
            cdp_port = cdp_port_sock.getsockname()[1]
            cdp_port_sock.close()

            user_data = pathlib.Path(td) / "chrome_profile"
            chrome_proc = subprocess.Popen(
                [
                    str(CHROME_BIN),
                    "--headless=new",
                    "--no-sandbox",
                    "--disable-gpu-sandbox",
                    "--use-gl=angle",
                    "--use-angle=swiftshader",
                    "--enable-webgl",
                    "--ignore-gpu-blocklist",
                    "--window-size=640,360",
                    f"--remote-debugging-port={cdp_port}",
                    f"--user-data-dir={user_data}",
                    info["url"],
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            targets = None
            for _ in range(50):
                try:
                    conn = http.client.HTTPConnection("127.0.0.1", cdp_port, timeout=1.0)
                    conn.request("GET", "/json")
                    resp = conn.getresponse()
                    if resp.status == 200:
                        arr = json.loads(resp.read().decode("utf-8"))
                        pages = [t for t in arr if t.get("type") == "page" and "webSocketDebuggerUrl" in t]
                        if pages:
                            targets = pages[0]
                            break
                except OSError:
                    pass
                time.sleep(0.15)
            assert targets is not None, "Chrome CDP endpoint did not come up"

            cs, cbuf = cdp_ws_connect(targets["webSocketDebuggerUrl"])
            try:
                cdp_call(cs, cbuf, 1, "Runtime.enable")
                cdp_call(
                    cs,
                    cbuf,
                    2,
                    "Emulation.setDeviceMetricsOverride",
                    {"width": 640, "height": 360, "deviceScaleFactor": 1, "mobile": False},
                )
                dbg = None
                for step_i in range(60):
                    ev = cdp_call(
                        cs,
                        cbuf,
                        10 + step_i,
                        "Runtime.evaluate",
                        {"expression": "JSON.stringify(window.__MIST_DEBUG__ || {})", "returnByValue": True},
                    )
                    dbg = json.loads(ev["result"]["result"]["value"])
                    if dbg.get("webglOk") and dbg.get("framesRendered", 0) > 0 and dbg.get("meshesLoaded", 0) >= 4:
                        break
                    time.sleep(0.15)
                assert dbg is not None and dbg.get("webglOk") is True, f"WebGL2 failed: {dbg}"
                assert dbg.get("lastError") == "", f"UI error: {dbg}"
                assert dbg.get("meshesLoaded", 0) >= 4 and dbg.get("instancesDrawn", 0) >= 6, f"bad draw state: {dbg}"

                ev_url = cdp_call(
                    cs,
                    cbuf,
                    200,
                    "Runtime.evaluate",
                    {"expression": "document.getElementById('viewport').toDataURL('image/png')", "returnByValue": True},
                )
                data_url = ev_url["result"]["result"]["value"]
                assert data_url.startswith("data:image/png;base64,")
                gl_bytes = base64.b64decode(data_url.split(",", 1)[1])

                ev_hash = cdp_call(
                    cs,
                    cbuf,
                    201,
                    "Runtime.evaluate",
                    {"expression": "window.location.hash", "returnByValue": True},
                )
                assert ev_hash["result"]["result"]["value"] == "", "launch #token fragment was not stripped"
            finally:
                cs.close()

            cw, ch, cpu_rows = decode_png_rgb(cpu_png)
            gw, gh, gl_rows = decode_png_rgb(gl_bytes)
            assert (cw, ch) == (640, 360) and (gw, gh) == (640, 360)

            inter = 0
            union = 0
            for y in range(ch):
                cr = cpu_rows[y]
                gr = gl_rows[y]
                for x in range(cw):
                    i = x * 3
                    c_fg = not is_sky_pixel(cr[i], cr[i + 1], cr[i + 2], y, ch)
                    g_fg = not is_sky_pixel(gr[i], gr[i + 1], gr[i + 2], y, gh)
                    if c_fg and g_fg:
                        inter += 1
                    if c_fg or g_fg:
                        union += 1
            assert union > 5000, f"too few foreground pixels: {union}"
            iou = inter / union
            assert iou >= 0.88, f"CPU vs WebGL2 silhouette IoU too low: {iou:.4f} (inter={inter}, union={union})"

            found_entities = set()
            for ux in (0.15, 0.22, 0.30, 0.38, 0.48, 0.58, 0.72, 0.82):
                for uy in (0.45, 0.55, 0.65):
                    st_p, pk = api_post(
                        port, cookie, "/api/pick", {"uv_x": ux, "uv_y": uy, "viewport_w": 640, "viewport_h": 360}
                    )
                    if st_p == 200 and pk["hit"] and pk["part"]:
                        found_entities.add(pk["entity"])
            assert any(e.startswith("stone_arch") for e in found_entities), f"missing arch picks: {found_entities}"
            print(f"PASS test_webgl2_headless_chrome_parity_and_pick (IoU={iou:.4f}, picks={sorted(found_entities)})")
        finally:
            if chrome_proc is not None and chrome_proc.poll() is None:
                chrome_proc.kill()
                chrome_proc.wait(timeout=5)
            shutdown_play_server(proc, proj)


def main():
    test_play_auth_security_and_static_serving()
    test_ws_stream_input_reconnect_slow_drop_and_timeout()
    test_review_pins_e2e_delegation_fresh_process_and_negatives()
    test_webgl2_headless_chrome_parity_and_pick()
    print("ALL PHASE 4 TESTS PASSED")


if __name__ == "__main__":
    main()
