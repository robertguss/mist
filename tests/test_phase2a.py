import io
import json
import math
import os
import pathlib
import stat
import subprocess
import sys
import tempfile
import tokenize

sys.dont_write_bytecode = True

ROOT = pathlib.Path(__file__).resolve().parent.parent
MIST_BIN = str(ROOT / "bin" / "mist")
COURIER = ROOT / "examples" / "courier"


def run_cmd(args, cwd=ROOT, check=True):
    res = subprocess.run(args, cwd=str(cwd), text=True, capture_output=True)
    if check and res.returncode != 0:
        raise AssertionError(
            f"command failed ({res.returncode}): {args}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return res


def parse_obj_independently(path: pathlib.Path):
    verts = []
    normals = []
    faces = []
    objects = []
    groups = set()
    with path.open("r", encoding="utf-8") as fh:
        for line_no, raw in enumerate(fh, 1):
            line = raw.strip()
            if not line:
                continue
            parts = line.split()
            tag = parts[0]
            if tag == "o":
                assert len(parts) == 2, f"line {line_no}: bad o line"
                objects.append(parts[1])
            elif tag == "g":
                assert len(parts) == 2, f"line {line_no}: bad g line"
                groups.add(parts[1])
            elif tag == "v":
                assert len(parts) == 4, f"line {line_no}: bad v line"
                xyz = tuple(float(x) for x in parts[1:])
                for c in xyz:
                    assert math.isfinite(c), f"line {line_no}: non-finite vertex"
                verts.append(xyz)
            elif tag == "vn":
                assert len(parts) == 4, f"line {line_no}: bad vn line"
                nxyz = tuple(float(x) for x in parts[1:])
                for c in nxyz:
                    assert math.isfinite(c), f"line {line_no}: non-finite normal"
                nlen = math.sqrt(nxyz[0] ** 2 + nxyz[1] ** 2 + nxyz[2] ** 2)
                assert abs(nlen - 1.0) < 1.0e-4, f"line {line_no}: unnormalized vn {nlen}"
                normals.append(nxyz)
            elif tag == "f":
                assert len(parts) == 4, f"line {line_no}: non-triangle face"
                idxs = []
                for tok in parts[1:]:
                    v_str, n_str = tok.split("//")
                    vi = int(v_str)
                    ni = int(n_str)
                    assert vi == ni, f"line {line_no}: mismatched v/vn index"
                    idxs.append(vi)
                assert len(set(idxs)) == 3, f"line {line_no}: degenerate face indices"
                faces.append(tuple(idxs))
            else:
                raise AssertionError(f"line {line_no}: unexpected OBJ tag {tag!r}")
    nv = len(verts)
    assert nv == len(normals), f"v ({nv}) != vn ({len(normals)})"
    bmin = [min(v[i] for v in verts) for i in range(3)]
    bmax = [max(v[i] for v in verts) for i in range(3)]
    for ia, ib, ic in faces:
        assert 1 <= ia <= nv and 1 <= ib <= nv and 1 <= ic <= nv
        pa, pb, pc = verts[ia - 1], verts[ib - 1], verts[ic - 1]
        e1 = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
        e2 = (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
        cx = e1[1] * e2[2] - e1[2] * e2[1]
        cy = e1[2] * e2[0] - e1[0] * e2[2]
        cz = e1[0] * e2[1] - e1[1] * e2[0]
        assert cx * cx + cy * cy + cz * cz > 1.0e-24, "zero-area face in OBJ"
    return {
        "verts": nv,
        "tris": len(faces),
        "objects": objects,
        "groups": groups,
        "bounds_min": bmin,
        "bounds_max": bmax,
    }


def assert_bounds_close(a, b, tol=1.0e-7):
    for i in range(3):
        assert abs(a[i] - b[i]) <= tol, f"bounds mismatch at axis {i}: {a} vs {b}"


def test_01_model_check_robot_and_arch():
    r1 = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "check", "1", "--res", "preview", "--workers", "4", "--json"])
    d1 = json.loads(r1.stdout)
    assert d1["ok"] is True
    assert d1["model_id"] == 1
    assert d1["grid_res"] == 64
    assert d1["workers"] == 4
    assert d1["groups"] == 6
    assert d1["parts"] == 15
    assert 2 * d1["topo_verts"] - d1["topo_tris"] == 24
    assert d1["verts"] >= d1["topo_verts"]
    assert d1["tris"] == d1["topo_tris"]

    r2 = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "check", "2", "--res", "preview", "--workers", "4", "--json"])
    d2 = json.loads(r2.stdout)
    assert d2["ok"] is True
    assert d2["model_id"] == 2
    assert d2["groups"] == 1
    assert d2["parts"] == 4
    assert 2 * d2["topo_verts"] - d2["topo_tris"] == 4
    assert d2["verts"] == 3 * d2["tris"]


def test_02_parallel_vs_serial_obj_byte_identical_and_independent_parser():
    with tempfile.TemporaryDirectory(prefix="mist_p2a_") as tmp:
        td = pathlib.Path(tmp)
        specs = [
            (
                1,
                ["torso", "head", "arm_L", "arm_R", "leg_L", "leg_R"],
                {"robot/torso/chest", "robot/head/visor", "robot/arm_L/hand", "robot/leg_R/boot"},
            ),
            (
                2,
                ["stone_arch"],
                {"arch/body", "arch/keystone", "arch/pillar_L", "arch/pillar_R"},
            ),
        ]
        for mid, exp_objs, exp_parts in specs:
            p1 = td / f"model_{mid}_w1.obj"
            p4 = td / f"model_{mid}_w4.obj"
            r1 = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "export", str(mid), "--format", "obj", "--out", str(p1), "--res", "preview", "--workers", "1", "--no-cache", "--json"])
            r4 = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "export", str(mid), "--format", "obj", "--out", str(p4), "--res", "preview", "--workers", "4", "--no-cache", "--json"])
            j1 = json.loads(r1.stdout)
            j4 = json.loads(r4.stdout)
            assert j1["ok"] is True and j4["ok"] is True
            assert j1["cache_hit"] is False and j4["cache_hit"] is False
            assert j1["mesh_sha256"] == j4["mesh_sha256"]
            b1 = p1.read_bytes()
            b4 = p4.read_bytes()
            assert b1 == b4, f"1-worker vs 4-worker OBJ mismatch on model {mid}"
            assert len(b4) == j4["bytes_written"]
            parsed = parse_obj_independently(p4)
            assert parsed["verts"] == j4["verts"]
            assert parsed["tris"] == j4["tris"]
            assert parsed["objects"] == exp_objs
            assert exp_parts.issubset(parsed["groups"]), f"missing parts: {exp_parts - parsed['groups']}"
            assert_bounds_close(parsed["bounds_min"], j4["bounds"]["min"])
            assert_bounds_close(parsed["bounds_max"], j4["bounds"]["max"])


def test_03_content_addressed_cache_hit_and_lock_hygiene():
    cache_dir = COURIER / ".mist" / "cache"
    if cache_dir.is_dir():
        for entry in cache_dir.glob("*.mistmesh"):
            entry.unlink()
    with tempfile.TemporaryDirectory(prefix="mist_p2a_cache_") as tmp:
        td = pathlib.Path(tmp)
        p_miss = td / "arch_miss.obj"
        p_hit = td / "arch_hit.obj"
        r1 = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "export", "2", "--format", "obj", "--out", str(p_miss), "--res", "sim", "--workers", "4", "--json"])
        j1 = json.loads(r1.stdout)
        assert j1["ok"] is True and j1["cache_hit"] is False
        cache_file = cache_dir / f"{j1['cache_key']}.mistmesh"
        assert cache_file.is_file()
        mist_dir_mode = stat.S_IMODE((COURIER / ".mist").stat().st_mode)
        lock_mode = stat.S_IMODE((COURIER / ".mist" / "project.lock").stat().st_mode)
        assert mist_dir_mode == 0o700, f".mist mode expected 0700, got {oct(mist_dir_mode)}"
        assert lock_mode == 0o600, f"project.lock mode expected 0600, got {oct(lock_mode)}"
        r2 = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "export", "2", "--format", "obj", "--out", str(p_hit), "--res", "sim", "--workers", "1", "--json"])
        j2 = json.loads(r2.stdout)
        assert j2["ok"] is True and j2["cache_hit"] is True
        assert j1["mesh_sha256"] == j2["mesh_sha256"]
        assert p_miss.read_bytes() == p_hit.read_bytes()


def test_04_negative_cli_rejections():
    r_unk = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "check", "99", "--json"], check=False)
    assert r_unk.returncode == 1
    with tempfile.TemporaryDirectory(prefix="mist_p2a_neg_") as tmp:
        out_p = pathlib.Path(tmp) / "bad.fbx"
        r_fmt = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "export", "1", "--format", "fbx", "--out", str(out_p)], check=False)
        assert r_fmt.returncode == 2
        assert not out_p.exists()
    r_no_out = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "export", "1", "--format", "obj"], check=False)
    assert r_no_out.returncode == 2
    r_bad_w = run_cmd([MIST_BIN, "--project", str(COURIER), "model", "check", "1", "--workers", "3"], check=False)
    assert r_bad_w.returncode == 2


def test_05_phase1_regression_and_zero_python_comments():
    res = run_cmd([MIST_BIN, "test", str(COURIER), "--json"])
    data = json.loads(res.stdout)
    assert data["ok"] is True and data["passed"] >= 1 and data["failed"] == 0
    assert data["results"][0]["final_sha256"] == "87a34aba775aead1c80b8a2ab803d32438adae0db6f59feae77a9c4f243df5e0"
    for p in sorted((ROOT / "tests").glob("*.py")):
        toks = list(tokenize.generate_tokens(io.StringIO(p.read_text(encoding="utf-8")).readline))
        for tok in toks:
            assert tok.type != tokenize.COMMENT, f"forbidden comment in {p}:{tok.start[0]}"


def main():
    tests = [
        test_01_model_check_robot_and_arch,
        test_02_parallel_vs_serial_obj_byte_identical_and_independent_parser,
        test_03_content_addressed_cache_hit_and_lock_hygiene,
        test_04_negative_cli_rejections,
        test_05_phase1_regression_and_zero_python_comments,
    ]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"ALL {len(tests)} PHASE 2A INTEGRATION TESTS PASSED")


if __name__ == "__main__":
    main()
