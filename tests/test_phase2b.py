import hashlib
import io
import json
import pathlib
import struct
import subprocess
import sys
import tempfile
import tokenize
import zlib

sys.dont_write_bytecode = True

ROOT = pathlib.Path(__file__).resolve().parent.parent
MIST_BIN = str(ROOT / "bin" / "mist")
COURIER = ROOT / "examples" / "courier"
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def run_cmd(args, cwd=ROOT, check=True):
    res = subprocess.run(args, cwd=str(cwd), text=True, capture_output=True)
    if check and res.returncode != 0:
        raise AssertionError(
            f"command failed ({res.returncode}): {args}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return res


def decode_png_independently(path: pathlib.Path):
    raw = path.read_bytes()
    assert raw[:8] == PNG_SIG, "invalid PNG signature"
    pos = 8
    chunks = []
    width = height = 0
    idat_parts = []
    seen_iend = False
    while pos < len(raw):
        assert pos + 8 <= len(raw), "truncated PNG chunk header"
        clen, ctype = struct.unpack(">I4s", raw[pos : pos + 8])
        pos += 8
        assert pos + clen + 4 <= len(raw), f"truncated PNG chunk {ctype!r}"
        cdata = raw[pos : pos + clen]
        pos += clen
        (stored_crc,) = struct.unpack(">I", raw[pos : pos + 4])
        pos += 4
        calc_crc = zlib.crc32(ctype + cdata) & 0xFFFFFFFF
        assert stored_crc == calc_crc, f"CRC mismatch in chunk {ctype!r}: {stored_crc:#x} != {calc_crc:#x}"
        chunks.append(ctype)
        if ctype == b"IHDR":
            assert clen == 13
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", cdata)
            assert bit_depth == 8 and color_type == 2 and comp == 0 and filt == 0 and interlace == 0
        elif ctype == b"IDAT":
            idat_parts.append(cdata)
        elif ctype == b"IEND":
            assert clen == 0
            seen_iend = True
            break
    assert seen_iend and pos == len(raw), "missing IEND or trailing bytes"
    assert chunks[0] == b"IHDR" and chunks[-1] == b"IEND"
    decompressed = zlib.decompress(b"".join(idat_parts))
    row_stride = 1 + width * 3
    assert len(decompressed) == height * row_stride
    for y in range(height):
        assert decompressed[y * row_stride] == 0, f"non-zero filter byte on row {y}"
    return {
        "width": width,
        "height": height,
        "scanlines": decompressed,
        "row_stride": row_stride,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
    }


def count_non_bg_in_rect(img, x0, y0, x1, y1, bg_rgb):
    buf = img["scanlines"]
    stride = img["row_stride"]
    hits = 0
    for y in range(y0, y1):
        row_off = y * stride + 1
        for x in range(x0, x1):
            p = row_off + x * 3
            rgb = (buf[p], buf[p + 1], buf[p + 2])
            if abs(rgb[0] - bg_rgb[0]) + abs(rgb[1] - bg_rgb[1]) + abs(rgb[2] - bg_rgb[2]) > 18:
                hits += 1
    return hits


def test_01_model_sheets_decoded_determinism_and_quadrant_silhouettes():
    with tempfile.TemporaryDirectory(prefix="mist_p2b_sheet_") as tmp:
        td = pathlib.Path(tmp)
        for mid in (1, 2):
            p1 = td / f"m{mid}_a.png"
            p2 = td / f"m{mid}_b.png"
            r1 = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "sheet", str(mid), "--out", str(p1), "--json"])
            r2 = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "sheet", str(mid), "--out", str(p2), "--json"])
            j1 = json.loads(r1.stdout)
            j2 = json.loads(r2.stdout)
            assert j1["ok"] is True and j2["ok"] is True
            assert j1["width"] == 768 and j1["height"] == 768
            assert j1["png_sha256"] == j2["png_sha256"]
            assert p1.read_bytes() == p2.read_bytes()
            img = decode_png_independently(p1)
            assert img["width"] == 768 and img["height"] == 768
            assert img["sha256"] == j1["png_sha256"]
            assert img["bytes"] == j1["bytes_written"]
            bg = (240, 242, 245)
            q_rects = [
                (8, 8, 376, 376),
                (392, 8, 760, 376),
                (8, 392, 376, 760),
                (392, 392, 760, 760),
            ]
            for qi, (x0, y0, x1, y1) in enumerate(q_rects):
                non_bg = count_non_bg_in_rect(img, x0, y0, x1, y1, bg)
                assert non_bg > 2000, f"model {mid} quadrant {qi} silhouette too sparse ({non_bg} px)"


def test_02_scene_shots_tick0_vs_tick60_and_repeat_determinism():
    with tempfile.TemporaryDirectory(prefix="mist_p2b_shot_") as tmp:
        td = pathlib.Path(tmp)
        s0a = td / "shot_0a.png"
        s0b = td / "shot_0b.png"
        s60 = td / "shot_60.png"
        r0a = run_cmd([MIST_BIN, "--project", str(COURIER), "shot", "scenes/island.scene.json", "--at", "0", "--out", str(s0a), "--json"])
        r0b = run_cmd([MIST_BIN, "--project", str(COURIER), "shot", "scenes/island.scene.json", "--at", "0", "--out", str(s0b), "--json"])
        r60 = run_cmd([
            MIST_BIN,
            "--project",
            str(COURIER),
            "shot",
            "scenes/island.scene.json",
            "--replay",
            "replays/regressions/courier_600.json",
            "--at",
            "60",
            "--out",
            str(s60),
            "--json",
        ])
        j0a = json.loads(r0a.stdout)
        j0b = json.loads(r0b.stdout)
        j60 = json.loads(r60.stdout)
        assert j0a["ok"] is True and j0b["ok"] is True and j60["ok"] is True
        assert j0a["width"] == 640 and j0a["height"] == 360
        assert j0a["entities"] == 4 and j0a["instances"] == 9
        assert j0a["png_sha256"] == j0b["png_sha256"]
        assert s0a.read_bytes() == s0b.read_bytes()
        assert j60["tick"] == 60
        assert j60["png_sha256"] != j0a["png_sha256"]
        img0 = decode_png_independently(s0a)
        img60 = decode_png_independently(s60)
        assert img0["width"] == 640 and img0["height"] == 360
        assert img60["width"] == 640 and img60["height"] == 360
        assert img0["sha256"] == j0a["png_sha256"]
        assert img60["sha256"] == j60["png_sha256"]
        assert count_non_bg_in_rect(img0, 0, 0, 640, 360, (216, 226, 240)) > 5000


def test_03_negative_cli_rejections_and_zero_comments():
    with tempfile.TemporaryDirectory(prefix="mist_p2b_neg_") as tmp:
        td = pathlib.Path(tmp)
        r_no_out = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "sheet", "1"], check=False)
        assert r_no_out.returncode == 2
        r_big_sz = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "sheet", "1", "--size", "2048", "--out", str(td / "big.png")], check=False)
        assert r_big_sz.returncode == 2
        r_odd_sz = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "sheet", "1", "--size", "127", "--out", str(td / "odd.png")], check=False)
        assert r_odd_sz.returncode == 2
        r_big_w = run_cmd([MIST_BIN, "--project", str(COURIER), "shot", "scenes/island.scene.json", "--width", "2000", "--out", str(td / "w.png")], check=False)
        assert r_big_w.returncode == 2
        r_unk = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "sheet", "99", "--out", str(td / "u.png")], check=False)
        assert r_unk.returncode == 1
    for p in sorted((ROOT / "tests").glob("*.py")):
        toks = list(tokenize.generate_tokens(io.StringIO(p.read_text(encoding="utf-8")).readline))
        for tok in toks:
            assert tok.type != tokenize.COMMENT, f"forbidden comment in {p}:{tok.start[0]}"


def main():
    tests = [
        test_01_model_sheets_decoded_determinism_and_quadrant_silhouettes,
        test_02_scene_shots_tick0_vs_tick60_and_repeat_determinism,
        test_03_negative_cli_rejections_and_zero_comments,
    ]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"ALL {len(tests)} PHASE 2B INTEGRATION TESTS PASSED")


if __name__ == "__main__":
    main()
