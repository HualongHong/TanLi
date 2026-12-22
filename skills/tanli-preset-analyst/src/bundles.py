from __future__ import annotations

import json
import os
import shutil
import stat
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from canonical import canonical_dumps, canonical_sha256, utc_now_iso
from contracts import SKILL_ROOT
from decisions import compute_plan_hash
from fingerprint import is_secret_filename, sha256_file


def _repo_root() -> Path:
    return SKILL_ROOT.parents[1]


def _copy_tree_filtered(src: Path, dst: Path) -> None:
    for p in src.rglob("*"):
        rel = p.relative_to(src)
        if any(part in ("__pycache__", ".pytest_cache") or part.endswith(".egg-info") for part in rel.parts):
            continue
        if p.is_symlink():
            raise ValueError("refusing to bundle symlink: %s" % p)
        target = dst / rel
        if p.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif p.is_file():
            if is_secret_filename(p.name) or p.suffix.lower() in (".pyc", ".pyo", ".qza"):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(p), str(target))


def _safe_name(s: str) -> str:
    return "".join(ch if (ch.isalnum() or ch in ("_", "-", ".")) else "_" for ch in s)


def create_portable_bundle(plan: Dict[str, Any], plan_path: str, bundle_dir: str, make_zip: bool = True) -> Dict[str, Any]:
    if compute_plan_hash(plan) != plan.get("plan_sha256"):
        raise ValueError("PLAN_SELF_HASH_INVALID: cannot bundle tampered plan")

    bdir = Path(bundle_dir)
    if bdir.exists() and any(bdir.iterdir()):
        raise ValueError("bundle directory must be empty/non-existing to avoid mixing runs: %s" % bundle_dir)
    bdir.mkdir(parents=True, exist_ok=True)

    # Preserve verbatim plan bytes for audit, plus executable rebound copy written separately
    orig_plan_bytes = Path(plan_path).read_bytes()
    loaded_plan = json.loads(orig_plan_bytes.decode("utf-8"))
    assert loaded_plan["plan_sha256"] == plan["plan_sha256"]
    (bdir / "run-plan.json").write_bytes(orig_plan_bytes)

    files_manifest: List[Dict[str, Any]] = []
    rebound_inputs: Dict[str, str] = {}

    for port, src_path_s in sorted(plan["inputs"].items()):
        src = Path(src_path_s)
        if not src.exists():
            raise FileNotFoundError("plan input port %s path missing: %s" % (port, src_path_s))
        port_dir = bdir / "payload_inputs" / _safe_name(port)
        if src.is_file():
            if is_secret_filename(src.name):
                raise ValueError("refusing to bundle secret file %s" % src)
            dst = port_dir / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(src), str(dst))
            rebound_inputs[port] = "payload_inputs/%s/%s" % (_safe_name(port), src.name)
            files_manifest.append({"rel_path": rebound_inputs[port], "sha256": sha256_file(str(dst)), "size_bytes": dst.stat().st_size})
        elif src.is_dir():
            dst_root = port_dir / "dir"
            for p in src.rglob("*"):
                if is_secret_filename(p.name):
                    raise ValueError("refusing to bundle directory containing .env secret file: %s" % p)
                if p.is_symlink():
                    raise ValueError("refusing symlink inside directory input: %s" % p)
                rel = p.relative_to(src)
                if p.is_dir():
                    (dst_root / rel).mkdir(parents=True, exist_ok=True)
                elif p.is_file():
                    target = dst_root / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(str(p), str(target))
                    rel_b = ("payload_inputs/%s/dir/%s" % (_safe_name(port), rel.as_posix()))
                    files_manifest.append({"rel_path": rel_b, "sha256": sha256_file(str(target)), "size_bytes": target.stat().st_size})
            rebound_inputs[port] = "payload_inputs/%s/dir" % _safe_name(port)

    # Extra metadata files recorded in input_hashes with metadata_extra: prefix
    for key in sorted(plan.get("input_hashes", {})):
        if key.startswith("metadata_extra:"):
            fname = key.split("metadata_extra:", 1)[1]
            candidates = [mf for mf in [inputs_v for inputs_v in plan["inputs"].values()] if isinstance(inputs_v, str) and Path(inputs_v).name == fname]
            src_file = Path(candidates[0]) if candidates else None
            if src_file is None or not src_file.is_file():
                continue
            rel_b = "payload_inputs/extra/%s" % _safe_name(fname)
            dst = bdir / rel_b
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(src_file), str(dst))
            files_manifest.append({"rel_path": rel_b, "sha256": sha256_file(str(dst)), "size_bytes": dst.stat().st_size})

    # Embed runner source code + R scripts + rulepacks + env locks + uv.lock for isolated foreign execution
    rt_src = bdir / "runtime_bundle"
    runner_dir = _repo_root() / "preset-runner"
    if (runner_dir / "src" / "tanli_preset_runner").is_dir():
        _copy_tree_filtered(runner_dir / "src" / "tanli_preset_runner", rt_src / "src" / "tanli_preset_runner")
    for sub in ("r", "rulepacks", "qiime_helpers"):
        if (runner_dir / sub).is_dir():
            _copy_tree_filtered(runner_dir / sub, rt_src / sub)
    skill_schemas = SKILL_ROOT / "schemas"
    if skill_schemas.is_dir():
        shutil.copytree(str(skill_schemas), str(rt_src / "schemas"),
                        ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (rt_src / "envs").mkdir(parents=True, exist_ok=True)
    for lf in sorted((runner_dir / "envs").glob("*.lock.json")):
        shutil.copyfile(str(lf), str(rt_src / "envs" / lf.name))
    if (runner_dir / "envs" / "environment_manifest.json").is_file():
        shutil.copyfile(str(runner_dir / "envs" / "environment_manifest.json"), str(rt_src / "envs" / "environment_manifest.json"))
    if (runner_dir / "uv.lock").is_file():
        shutil.copyfile(str(runner_dir / "uv.lock"), str(rt_src / "uv.lock"))

    # Executable plan copy with paths rebound to relative bundle paths; plan_sha256 unchanged because hash is path-independent
    exec_plan = dict(loaded_plan)
    exec_plan["inputs"] = rebound_inputs
    assert compute_plan_hash(exec_plan) == exec_plan["plan_sha256"]
    (bdir / "executable-plan.json").write_text(json.dumps(exec_plan, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    bmanifest = {
        "schema_version": "bundle-manifest/v1",
        "created_at": utc_now_iso(),
        "plan_id": plan["plan_id"],
        "run_id": plan["run_id"],
        "plan_sha256": plan["plan_sha256"],
        "input_hashes": plan["input_hashes"],
        "rebound_input_ports": sorted(rebound_inputs.keys()),
        "files": sorted(files_manifest, key=lambda f: f["rel_path"]),
        "environment_locks_expected_sha256": plan["environment_locks"],
        "runtime_contract": {
            "python_venv_expected_lock": "uv.lock sha256 verified at run-bundle",
            "pythonpath_must_point_to": "runtime_bundle/src (embedded runner code copy)",
            "requires_qiime2_2026_10_family": bool(plan.get("provenance_policy", {}).get("qiime_native_provenance")),
        },
    }
    (bdir / "bundle_manifest.json").write_text(json.dumps(bmanifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    zip_path = None
    if make_zip:
        zip_path = str(bdir.parent / (bdir.name + ".zip"))
        entries = sorted(p for p in bdir.rglob("*") if p.is_file())
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for p in entries:
                arc = (bdir.name + "/" + p.relative_to(bdir).as_posix())
                info = zipfile.ZipInfo(arc, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                zf.writestr(info, p.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)

    return {"bundle_dir": str(bdir), "bundle_zip": zip_path, "plan_sha256": plan["plan_sha256"], "file_count": len(files_manifest)}
