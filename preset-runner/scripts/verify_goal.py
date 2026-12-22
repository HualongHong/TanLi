#!/usr/bin/env python3
"""Goal verification entry point for tanli-preset-analyst (pure stdlib outer script).

Usage (from repository root):
    python3 -B preset-runner/scripts/verify_goal.py

Writes preset-runner/outputs/goal_verification/summary.json after every record and full
subprocess stdout/stderr logs under outputs/goal_verification/logs/. Exit code 0 iff all
records pass and the run is complete (no --only filter).
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import ast
import base64
import concurrent.futures
import datetime
import gzip
import hashlib
import importlib.util
import json
import os
import posixpath
import re
import shutil
import signal
import subprocess
import time
import traceback
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve()
REPO_ROOT = SCRIPT.parents[2]
RUNNER_DIR = REPO_ROOT / "preset-runner"
SKILL_DIR = REPO_ROOT / "skills" / "tanli-preset-analyst"
SKILL_SRC = SKILL_DIR / "src"
SKILL_CLI = SKILL_SRC / "preset_cli.py"
SCHEMAS_DIR = SKILL_DIR / "schemas"
OUT_DIR = RUNNER_DIR / "outputs" / "goal_verification"
LOGS_DIR = OUT_DIR / "logs"
SUMMARY_PATH = OUT_DIR / "summary.json"

DATA_HOME = Path.home() / ".local/share/tanli-preset-analyst"
CACHE_HOME = Path.home() / ".cache/tanli-preset-analyst"
RUNNER_CFG_PATH = DATA_HOME / "config/runner_config.json"
BASELINE_PATH = DATA_HOME / "goal_baseline.json"
BASELINE_SRC_DIR = DATA_HOME / "baseline_sources"
QIIME_YAML_COMMIT = "ed5d059310b881200166fd234d048a4332046ae3"

CONTRACT_20 = [
    "core.ingest_profile", "core.crossmodal_align", "core.cv_design",
    "seq.amplicon.feature_qc", "seq.amplicon.diversity", "seq.amplicon.diff_abund", "seq.amplicon.raw_qc_denoise",
    "ms.icpms.cal_qc", "ms.mzml.ingest_qc", "ms.lcms.untargeted_preprocess",
    "geo.stac_discover_extract", "geo.landsat_c2_sr_prep", "geo.sentinel2_sr_prep",
    "spectra.uvvis.qc_index", "spectra.eem.parafac",
    "stat.glm", "stat.gam", "stat.ml", "stat.sem.cb", "stat.sem.piecewise",
]
EXPECTED_IMPLEMENTED = CONTRACT_20 + ["spectra.plate_fluor.enzyme_kinetics"]
REMOTE_IDS = [
    "source.stac.search", "source.ena.metadata", "source.mgnify.v2_catalog",
    "source.ncbi_sra.metadata", "source.openalex.works", "source.crossref.works",
]
LOCAL_IDS = ["source.local_dropzone", "source.manual_manifest_import"]
EXPECTED_ZIPS = sorted([
    "tanli-kimi-v0.1.0.zip", "tanli-dsh-v0.1.0.zip", "tanli-workbuddy-v0.1.0.zip",
    "tanli-trae-trail-blazer-v0.1.0.zip", "tanli-trae-idea-inquisitor-v0.1.0.zip",
    "tanli-trae-preset-analyst-v0.1.0.zip",
])
ALLOWED_MODIFIED_FILES = {"suite.yaml", "scripts/tests/test_build_plugin.py", "build_plugin.py"}
ALLOWED_NEW_PREFIXES = ("skills/tanli-preset-analyst/", "preset-runner/")
ALLOWED_NEW_DOCS = {"docs/DATA_PRESET_RESEARCH.md", "docs/DATA_PRESET_SPEC.md"}

GH_34_PATHS = [
    "skills/qiime2-amplicon/SKILL.md",
    "skills/qiime2-amplicon/references/runtime-and-interpretation.md",
    "skills/qiime2-amplicon/scripts/amplicon_workflow.py",
    "skills/bioinformatics/alterlab-qiime2-amplicon/SKILL.md",
    "skills/bioinformatics/alterlab-qiime2-amplicon/evals/evals.json",
    "skills/bioinformatics/alterlab-qiime2-amplicon/references/classifiers.md",
    "skills/bioinformatics/alterlab-qiime2-amplicon/references/import_and_manifest.md",
    "skills/bioinformatics/alterlab-qiime2-amplicon/references/installation.md",
    "skills/bioinformatics/alterlab-qiime2-amplicon/references/pipeline_steps.md",
    "skills/bioinformatics/alterlab-qiime2-amplicon/references/version_notes.md",
    "skills/bioinformatics/alterlab-qiime2-amplicon/scripts/check_artifact.py",
    "skills/bioinformatics/alterlab-qiime2-amplicon/scripts/make_manifest.py",
    "microbiome/README.md",
    "microbiome/amplicon-processing/SKILL.md",
    "microbiome/amplicon-processing/examples/dada2_workflow.R",
    "microbiome/amplicon-processing/examples/remove_primers.sh",
    "microbiome/amplicon-processing/usage-guide.md",
    "microbiome/differential-abundance/SKILL.md",
    "microbiome/differential-abundance/examples/aldex2_analysis.R",
    "microbiome/differential-abundance/usage-guide.md",
    "microbiome/diversity-analysis/SKILL.md",
    "microbiome/diversity-analysis/examples/core_metrics_qiime2.sh",
    "microbiome/diversity-analysis/examples/diversity_analysis.R",
    "microbiome/diversity-analysis/usage-guide.md",
    "microbiome/functional-prediction/SKILL.md",
    "microbiome/functional-prediction/examples/run_picrust2.sh",
    "microbiome/functional-prediction/usage-guide.md",
    "microbiome/qiime2-workflow/SKILL.md",
    "microbiome/qiime2-workflow/examples/qiime2_16s.sh",
    "microbiome/qiime2-workflow/usage-guide.md",
    "microbiome/taxonomy-assignment/SKILL.md",
    "microbiome/taxonomy-assignment/examples/assign_qiime2_region.sh",
    "microbiome/taxonomy-assignment/examples/assign_silva.R",
    "microbiome/taxonomy-assignment/usage-guide.md",
]

MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def load_runner_cfg() -> dict:
    return json.loads(RUNNER_CFG_PATH.read_text(encoding="utf-8"))


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def canonical_sha256(obj) -> str:
    s = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return sha256_bytes(s.encode("utf-8"))


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def clean_env(offline: bool = True, extra=None, drop_python_env: bool = True) -> dict:
    env = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if any(t in ku for t in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")):
            continue
        if drop_python_env and ku.startswith("PYTHON"):
            continue
        env[k] = v
    env["PATH"] = env.get("PATH", "/usr/local/bin:/usr/bin:/bin") + ":" + str(Path.home() / ".local/bin")
    env["LANG"] = "C.UTF-8"
    env["LC_ALL"] = "C.UTF-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["MPLBACKEND"] = "Agg"
    cfg = load_runner_cfg()
    env["GNUPGHOME"] = str(cfg.get("gnupg_home") or (DATA_HOME / "gnupg-silva"))
    if offline:
        for pk in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
            env[pk] = "http://127.0.0.1:9"
        for nk in ("no_proxy", "NO_PROXY"):
            env[nk] = ""
    if extra:
        env.update({str(k): str(v) for k, v in extra.items()})
    return env


def qiime_env(cfg: dict, offline: bool = True) -> dict:
    prefix = str(cfg["qiime_prefix"])
    env = clean_env(offline=offline, extra={
        "PATH": f"{prefix}/bin:/usr/bin:/bin",
        "CONDA_PREFIX": prefix,
        "HOME": str(Path.home()),
        "OMP_NUM_THREADS": "4", "OPENBLAS_NUM_THREADS": "4", "MKL_NUM_THREADS": "4",
        "GNUPGHOME": str(cfg.get("gnupg_home") or (DATA_HOME / "gnupg-silva")),
    })
    ext_cache = cfg.get("external_cache_dir") or str(CACHE_HOME)
    xdg = Path(ext_cache) / "xdg_cache"
    xdg.mkdir(parents=True, exist_ok=True)
    env.setdefault("XDG_CACHE_HOME", str(xdg))
    return env


def run_proc(argv, env=None, cwd=None, timeout=600, log_prefix="cmd") -> dict:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    safe_prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", log_prefix)[:80]
    uniq = "%d_%d" % (int(time.time() * 1000) % 100000000000, os.getpid())
    out_log = LOGS_DIR / f"{safe_prefix}_{uniq}.stdout.log"
    err_log = LOGS_DIR / f"{safe_prefix}_{uniq}.stderr.log"
    t0 = time.monotonic()
    timed_out = False
    argv_s = [str(a) for a in argv]
    with out_log.open("wb") as of, err_log.open("wb") as ef:
        proc = subprocess.Popen(argv_s, cwd=str(cwd or REPO_ROOT), env=env, shell=False,
                                start_new_session=True, stdout=of, stderr=ef)
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                pass
            rc = proc.returncode if proc.returncode is not None else -9
    dt = round(time.monotonic() - t0, 3)
    so = out_log.read_text(encoding="utf-8", errors="replace") if out_log.is_file() else ""
    se = err_log.read_text(encoding="utf-8", errors="replace") if err_log.is_file() else ""
    return {
        "argv": argv_s, "returncode": int(rc if rc is not None else -9), "timed_out": timed_out,
        "duration_s": dt, "stdout_log": str(out_log), "stderr_log": str(err_log),
        "stdout_text": so, "stderr_tail": se[-3000:], "stdout_tail": so[-3000:],
    }


def compact_run_info(r: dict) -> dict:
    return {k: v for k, v in r.items() if k not in ("stdout_text", "stderr_tail", "stdout_tail")}


def parse_junit(xml_path: Path) -> dict:
    tree = ET.parse(str(xml_path))
    root = tree.getroot()
    suites = root.findall("testsuite") if root.tag != "testsuite" else [root]
    tcs = []
    for s in suites:
        for tc in s.iter("testcase"):
            f_els = tc.findall("failure")
            e_els = tc.findall("error")
            sk_els = tc.findall("skipped")
            status = "passed"
            if f_els:
                status = "failure"
            elif e_els:
                status = "error"
            elif sk_els:
                status = "skipped"
            msg = ""
            for el in (f_els + e_els + sk_els):
                msg = (el.get("message") or "")[:300]
                break
            tcs.append({"name": tc.get("name", ""), "classname": tc.get("classname", ""), "status": status, "message": msg})
    return {
        "tests": len(tcs),
        "failures": sum(1 for t in tcs if t["status"] == "failure"),
        "errors": sum(1 for t in tcs if t["status"] == "error"),
        "skipped": sum(1 for t in tcs if t["status"] == "skipped"),
        "passed": sum(1 for t in tcs if t["status"] == "passed"),
        "testcases": tcs,
    }


def _reject_nonfinite(c: str):
    raise ValueError("non-finite JSON constant forbidden in markdown json block: %s" % c)


def lint_markdown_doc(text: str, rel_doc: str) -> dict:
    lines = text.splitlines()
    fence_idx = [i for i, l in enumerate(lines) if l.startswith("```")]
    if len(fence_idx) % 2 != 0:
        raise AssertionError(f"{rel_doc}: odd fence count {len(fence_idx)}")
    json_objs = []
    for k in range(0, len(fence_idx), 2):
        s, e = fence_idx[k], fence_idx[k + 1]
        if not lines[e].strip() == "```":
            raise AssertionError(f"{rel_doc}: closing fence malformed at line {e + 1}")
        tag = lines[s][3:].strip()
        body = "\n".join(lines[s + 1:e])
        if "```" in body:
            raise AssertionError(f"{rel_doc}: nested fence marker inside block at {s + 1}")
        if tag == "json":
            obj = json.loads(body, parse_constant=_reject_nonfinite)
            json.dumps(obj, allow_nan=False)
            json_objs.append(obj)
        elif tag not in ("text", "bash", "python", "yaml", "sql", "r", ""):
            raise AssertionError(f"{rel_doc}: unsupported fence language {tag!r} at line {s + 1}")
    if "sci-hub" in text.lower():
        raise AssertionError(f"{rel_doc}: contains forbidden substring sci-hub")
    for m in MD_LINK_RE.finditer(text):
        target = m.group(1).strip()
        if target.startswith("<") and target.endswith(">"):
            target = target[1:-1]
        if not target or target.startswith(("http://", "https://", "mailto:")) or "<" in target:
            continue
        t_clean = target.split("#", 1)[0]
        if not t_clean:
            continue
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(rel_doc), t_clean))
        if resolved.startswith("../"):
            raise AssertionError(f"{rel_doc}: relative link escapes repository: {target}")
        if not (REPO_ROOT / resolved).exists():
            raise AssertionError(f"{rel_doc}: dead relative link {target} -> {resolved}")
    secrets = re.findall(r"(?i)(?:api[_-]?key|secret|password)\s*[:=]\s*['\"][A-Za-z0-9_\-]{20,}['\"]", text)
    if secrets:
        raise AssertionError(f"{rel_doc}: secret-like assignment pattern found")
    return {"fence_count": len(fence_idx), "json_block_count": len(json_objs), "json_blocks": json_objs}


def is_secret_filename(name: str) -> bool:
    low = name.lower()
    if low in (".env.example", ".env.sample"):
        return False
    return low == ".env" or low == ".envrc" or low.startswith(".env.") or low.endswith(".env")


def safe_extract_zip_all(zip_path: Path, dest_dir: Path) -> list:
    if dest_dir.exists():
        shutil.rmtree(str(dest_dir))
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_res = dest_dir.resolve()
    out_files = []
    with zipfile.ZipFile(str(zip_path), "r") as zf:
        infos = zf.infolist()
        for info in infos:
            name = info.filename
            if "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                raise AssertionError(f"unsafe zip member path in {zip_path.name}: {name}")
            parts = Path(name).parts
            if ".." in parts:
                raise AssertionError(f"traversal zip member in {zip_path.name}: {name}")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise AssertionError(f"symlink zip member refused in {zip_path.name}: {name}")
            target = (dest_dir / name).resolve()
            try:
                target.relative_to(dest_res)
            except ValueError:
                raise AssertionError(f"zip member escapes dest: {name}")
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            data = zf.read(info)
            target.write_bytes(data)
            out_files.append(name)
    return sorted(out_files)


def md_links_resolve_in_zip_names(md_text: str, entry_name: str, entries: set) -> list:
    bad = []
    for m in MD_LINK_RE.finditer(md_text):
        target = m.group(1).strip().split("#", 1)[0]
        if target.startswith("<") and target.endswith(">"):
            target = target[1:-1]
        if not target or target.startswith(("http://", "https://", "mailto:")) or "<" in target:
            continue
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(entry_name), target))
        if resolved.startswith("../") or resolved not in entries:
            bad.append({"from": entry_name, "target": target, "resolved": resolved})
    return bad


VALIDATE_HELPER_PY = r'''#!/usr/bin/env python3
import json, re, sys
from pathlib import Path
from jsonschema.validators import validator_for

manifest = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
schemas_dir = Path(manifest["schemas_dir"])
errors = []

def strict_loads(s):
    return json.loads(s, parse_constant=lambda c: (_ for _ in ()).throw(ValueError("nonfinite " + c)))

out = {"spec_instances_validated": 0, "full_schemas_matched": 0, "file_checks_ok": 0, "errors": errors}

spec_path = manifest.get("spec_path")
if spec_path:
    text = Path(spec_path).read_text(encoding="utf-8")
    blocks = []
    lines = text.splitlines()
    fidx = [i for i, l in enumerate(lines) if l.startswith("```")]
    for k in range(0, len(fidx), 2):
        tag = lines[fidx[k]][3:].strip()
        if tag == "json":
            body = "\n".join(lines[fidx[k] + 1:fidx[k + 1]])
            blocks.append(strict_loads(body))
    disk_schemas = {}
    for p in sorted(schemas_dir.glob("*.schema.json")):
        disk_schemas[p.name] = json.loads(p.read_text(encoding="utf-8"))
    disk_canon = set(json.dumps(s, sort_keys=True, ensure_ascii=False) for s in disk_schemas.values())
    matched = 0
    for b in blocks:
        if isinstance(b, dict) and "properties" in b and "$schema" in b:
            if json.dumps(b, sort_keys=True, ensure_ascii=False) in disk_canon:
                matched += 1
    out["full_schemas_matched"] = matched
    inst_blocks = [b for b in blocks if isinstance(b, dict) and set(b.keys()) == {"schema_file", "instance"}]
    seen_names = set()
    for b in inst_blocks:
        fn = b["schema_file"]
        seen_names.add(fn)
        if fn not in disk_schemas:
            errors.append(f"unknown schema_file {fn}")
            continue
        sch = disk_schemas[fn]
        try:
            cls = validator_for(sch)
            cls.check_schema(sch)
            cls(sch).validate(b["instance"])
        except Exception as exc:
            errors.append(f"{fn}: {type(exc).__name__}: {str(exc)[:300]}")
    out["spec_instances_validated"] = len(inst_blocks)
    if seen_names != set(disk_schemas.keys()):
        errors.append(f"instance schema_file set mismatch: got {sorted(seen_names)} expected {sorted(disk_schemas.keys())}")
    if matched != len(disk_schemas):
        errors.append(f"full schema blocks matched {matched} != disk schema count {len(disk_schemas)}")

for path_s, schema_name in manifest.get("file_checks", []):
    p = Path(path_s)
    if not p.is_file():
        errors.append(f"missing JSON file for validation: {path_s}")
        continue
    sch_p = schemas_dir / (schema_name if schema_name.endswith(".schema.json") else schema_name + ".schema.json")
    sch = json.loads(sch_p.read_text(encoding="utf-8"))
    obj = json.loads(p.read_text(encoding="utf-8"))
    try:
        cls = validator_for(sch)
        cls.check_schema(sch)
        cls(sch).validate(obj)
        out["file_checks_ok"] += 1
    except Exception as exc:
        errors.append(f"{path_s} vs {schema_name}: {type(exc).__name__}: {str(exc)[:300]}")

out["ok"] = len(errors) == 0
print(json.dumps(out, ensure_ascii=False))
sys.exit(0 if out["ok"] else 1)
'''


def run_json_validator_via_venv(cfg: dict, manifest: dict, tag: str) -> dict:
    hdir = OUT_DIR / "_helpers"
    hdir.mkdir(parents=True, exist_ok=True)
    hp = hdir / f"{tag}_validator.py"
    hp.write_text(VALIDATE_HELPER_PY, encoding="utf-8")
    mp = hdir / f"{tag}_manifest.json"
    mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    r = run_proc([cfg["python_venv"], "-B", str(hp), str(mp)],
                 env=clean_env(offline=True), cwd=str(REPO_ROOT), timeout=300, log_prefix=f"jsonval_{tag}")
    info = {"rc": r["returncode"], "duration_s": r["duration_s"], "stdout_log": r["stdout_log"], "stderr_log": r["stderr_log"]}
    try:
        info["report"] = json.loads(r["stdout_text"].strip())
    except Exception as exc:
        info["parse_error"] = str(exc)
        info["stdout_tail"] = r["stdout_tail"]
        info["stderr_tail"] = r["stderr_tail"]
    info["ok"] = r["returncode"] == 0 and not r["timed_out"] and isinstance(info.get("report"), dict) and info["report"].get("ok") is True
    return info


def ensure_skill_src_path():
    s = str(SKILL_SRC)
    if s not in sys.path:
        sys.path.insert(0, s)


# ============================ Records ============================

def rec_docs_structure_and_content(ctx) -> dict:
    research_p = REPO_ROOT / "docs" / "DATA_PRESET_RESEARCH.md"
    spec_p = REPO_ROOT / "docs" / "DATA_PRESET_SPEC.md"
    assert research_p.is_file() and spec_p.is_file(), "required docs missing"
    r_text = research_p.read_text(encoding="utf-8")
    s_text = spec_p.read_text(encoding="utf-8")
    assert len(r_text.encode("utf-8")) > 150_000, "research doc unexpectedly small"
    assert len(s_text.encode("utf-8")) > 200_000, "SPEC doc unexpectedly small"
    r_info = lint_markdown_doc(r_text, "docs/DATA_PRESET_RESEARCH.md")
    s_info = lint_markdown_doc(s_text, "docs/DATA_PRESET_SPEC.md")

    # RESEARCH mandatory content
    for token in ["源码", "data_profile.py", "gateway.py", "PaperMind", "2026-12-19", "分级", "QIIME 2", "2026.10",
                  "SILVA", "signature-verify", "GPG", "1.7.1", "sklearn", "许可证", "MIT", "BSD-3-Clause",
                  "### 3.1", "### 3.2", "### 3.3", "### 3.4", "### 3.5", "### 3.6", "### 3.7"]:
        assert token in r_text, f"RESEARCH missing required token: {token}"
    for sub_kw in ["扩增子", "宏基因组", "三代", "绝对定量", "ICP-MS", "LC-MS", "GC-MS", "MSxMS", "TOF-MS", "FT-ICR-MS", "离子阱",
                   "GEE", "QGIS", "紫外", "荧光", "PARAFAC", "结构方程", "GLM", "GAM", "机器学习", "元数据", "数据湖"]:
        assert sub_kw in r_text, f"RESEARCH missing domain subtype keyword: {sub_kw}"
    wire_cells = re.findall(r"\|\s*wire `(\d+)`", r_text)
    assert len(wire_cells) >= 35, f"expected >=35 wire-cited probe cells in RESEARCH, got {len(wire_cells)}"
    missing_gh = [p for p in GH_34_PATHS if p not in r_text]
    assert not missing_gh, f"RESEARCH missing GitHub audited file paths: {missing_gh[:5]}"
    doi_urls = set(re.findall(r"https://doi\.org/10\.\d{4,9}/[A-Za-z0-9._\-/+():;]+", r_text))
    assert len(doi_urls) >= 25, f"too few verified DOI links in RESEARCH: {len(doi_urls)}"

    # SPEC mandatory structure tokens
    for token in ["13 个", "契约卡片", "状态机", "治理", "连接器", "沙箱", "安全", "演化", "路线",
                  "import-results", "plan_sha256", "PRESET_NOT_IMPLEMENTED", "Schema"]:
        assert token in s_text, f"SPEC missing required token: {token}"
    card_heads = re.findall(r"^#### C-\d{2} `([^`]+)`", s_text, re.M)
    cat_all_ids = {p["id"] for p in json.loads((SKILL_DIR / "presets/catalog.json").read_text(encoding="utf-8"))["presets"]}
    assert len(card_heads) == 46 and set(card_heads) == cat_all_ids, f"SPEC card headings count/set mismatch: {len(card_heads)}"
    instance_blocks = [b for b in s_info["json_blocks"] if isinstance(b, dict) and set(b.keys()) == {"schema_file", "instance"}]
    assert len(instance_blocks) == 13, f"expected 13 instance blocks in SPEC, got {len(instance_blocks)}"

    # Pure stdlib validation of all 13 instances via skill stdlib validator + self-hash checks
    ensure_skill_src_path()
    import contracts as std_contracts
    import canonical as std_canonical
    import decisions as std_decisions
    schema_files_disk = sorted(p.name for p in SCHEMAS_DIR.glob("*.schema.json"))
    assert len(schema_files_disk) == 13
    std_checked = 0
    for b in instance_blocks:
        fn = b["schema_file"]
        sch = json.loads((SCHEMAS_DIR / fn).read_text(encoding="utf-8"))
        errs = std_contracts.validate(b["instance"], sch)
        assert not errs, f"stdlib schema validation failed for {fn}: {errs[:3]}"
        inst = b["instance"]
        for field in ("record_sha256", "review_sha256", "result_sha256", "prov_bundle_sha256"):
            if field in inst:
                assert std_canonical.verify_self_hash(inst, field), f"self-hash {field} invalid in SPEC instance for {fn}"
        if fn == "run-plan-v1.schema.json":
            assert std_decisions.compute_plan_hash(inst) == inst["plan_sha256"], "run-plan instance plan_sha256 mismatch"
        std_checked += 1
    assert std_checked == 13

    return {
        "research_bytes": research_p.stat().st_size, "spec_bytes": spec_p.stat().st_size,
        "research_fence_count": r_info["fence_count"], "spec_fence_count": s_info["fence_count"],
        "spec_json_blocks": s_info["json_block_count"], "research_wire_probe_rows": len(wire_cells),
        "research_unique_doi_urls": len(doi_urls), "spec_card_count": len(card_heads),
        "stdlib_instances_validated": std_checked,
    }


def rec_spec_three_way_and_planned_cli(ctx) -> dict:
    catalog = json.loads((SKILL_DIR / "presets/catalog.json").read_text(encoding="utf-8"))
    s_text = (REPO_ROOT / "docs" / "DATA_PRESET_SPEC.md").read_text(encoding="utf-8")
    info = lint_markdown_doc(s_text, "docs/DATA_PRESET_SPEC.md")
    blocks = info["json_blocks"]

    bare_arrays = [b for b in blocks if isinstance(b, list)]
    assert len(bare_arrays) == 1, f"expected exactly 1 bare json array block in SPEC, got {len(bare_arrays)}"
    bare_ids = bare_arrays[0]
    assert isinstance(bare_ids, list) and all(isinstance(x, str) for x in bare_ids)
    assert len(bare_ids) == 21 and set(bare_ids) == set(EXPECTED_IMPLEMENTED) and len(set(bare_ids)) == 21

    impl_obj_blocks = [b for b in blocks if isinstance(b, dict) and "implemented_preset_ids" in b]
    assert len(impl_obj_blocks) == 1, f"expected exactly 1 object block with implemented_preset_ids, got {len(impl_obj_blocks)}"
    obj_ids = impl_obj_blocks[0]["implemented_preset_ids"]
    assert set(obj_ids) == set(EXPECTED_IMPLEMENTED) and len(obj_ids) == 21

    st_blocks = [b for b in blocks if isinstance(b, dict) and "preset_status_table" in b]
    assert len(st_blocks) == 1
    st_table = st_blocks[0]["preset_status_table"]

    cat_impl = [p["id"] for p in catalog["presets"] if p.get("status") == "implemented" and p.get("kind", "atomic") == "atomic"]
    cat_planned = sorted(p["id"] for p in catalog["presets"] if p.get("status") == "planned")
    assert len(catalog["presets"]) == 46 and len(cat_impl) == 21 and len(cat_planned) == 25
    assert set(catalog.get("implemented_preset_ids", [])) == set(cat_impl)
    assert set(cat_impl) == set(EXPECTED_IMPLEMENTED) == set(obj_ids) == set(bare_ids)

    expected_table = {p["id"]: p["status"] for p in catalog["presets"]}
    assert st_table == expected_table, "SPEC preset_status_table differs from catalog statuses"
    assert sum(1 for v in st_table.values() if v == "implemented") == 21
    assert sum(1 for v in st_table.values() if v == "planned") == 25

    # Runner registry via venv python subprocess (runner imports numpy etc., not stdlib)
    cfg = ctx["cfg"]
    r = run_proc([cfg["python_venv"], "-B", "-c",
                  "import json; from tanli_preset_runner import get_plugin_registry; print(json.dumps(sorted(get_plugin_registry().keys())))"],
                 env=clean_env(offline=True, extra={"PYTHONPATH": str(RUNNER_DIR / "src")}),
                 cwd=str(REPO_ROOT), timeout=120, log_prefix="runner_registry")
    assert r["returncode"] == 0 and not r["timed_out"], f"registry subprocess failed: {r['stderr_tail']}"
    reg_keys = json.loads(r["stdout_text"].strip())
    assert isinstance(reg_keys, list) and len(reg_keys) == 21 and set(reg_keys) == set(EXPECTED_IMPLEMENTED) == set(cat_impl)

    # Validate 13 SPEC instances with full jsonschema Draft2020-12 via venv helper as well
    val_res = run_json_validator_via_venv(ctx["cfg"], {"schemas_dir": str(SCHEMAS_DIR), "spec_path": str(REPO_ROOT / "docs/DATA_PRESET_SPEC.md"), "file_checks": []}, "spec_only")
    assert val_res["ok"], f"full jsonschema validation of SPEC instances failed: {json.dumps(val_res.get('report') or val_res, ensure_ascii=False)[:600]}"

    # All 25 planned presets: CLI run --preset returns nonzero and stdout JSON error.code == PRESET_NOT_IMPLEMENTED
    tmp_cwd = OUT_DIR / "planned_cli_cwd"
    tmp_cwd.mkdir(parents=True, exist_ok=True)
    planned_results = []
    for pid in sorted(cat_planned):
        p = run_proc([sys.executable, "-B", "-S", str(SKILL_CLI), "run", "--preset", pid],
                     env=clean_env(offline=True), cwd=str(tmp_cwd), timeout=30, log_prefix=f"planned_run_{pid.replace('.', '_')}")
        try:
            obj = json.loads(p["stdout_text"].strip())
        except Exception as exc:
            raise AssertionError(f"planned run stdout not single JSON for {pid}: {p['stdout_text'][:200]}") from exc
        ecode = (obj.get("error") or {}).get("code")
        ok = p["returncode"] != 0 and obj.get("ok") is False and ecode == "PRESET_NOT_IMPLEMENTED"
        assert ok, f"planned CLI run contract failed for {pid}: rc={p['returncode']} obj={obj}"
        planned_results.append({"preset_id": pid, "rc": p["returncode"], "error_code": ecode, "ok_flag": obj.get("ok")})

    # Also test plan refusal and preflight advisory for a planned preset
    p_plan = run_proc([sys.executable, "-B", "-S", str(SKILL_CLI), "plan", "--request", json.dumps({"preset_id": cat_planned[0], "inputs": {}, "parameters": {}}), "--work-dir", str(tmp_cwd / "plan_w")],
                      env=clean_env(offline=True), cwd=str(tmp_cwd), timeout=30, log_prefix="planned_plan_refuse")
    assert p_plan["returncode"] != 0 and json.loads(p_plan["stdout_text"])["error"]["code"] == "PRESET_NOT_IMPLEMENTED"
    p_pf = run_proc([sys.executable, "-B", "-S", str(SKILL_CLI), "preflight", "--preset", cat_planned[0]],
                    env=clean_env(offline=True), cwd=str(tmp_cwd), timeout=30, log_prefix="planned_preflight")
    pf_obj = json.loads(p_pf["stdout_text"])
    assert p_pf["returncode"] == 0 and pf_obj.get("runnable") is False and pf_obj.get("preset_status") == "planned" and pf_obj.get("reason_code") == "PRESET_NOT_IMPLEMENTED"

    # Implemented preset refuses run without approved plan
    p_impl = run_proc([sys.executable, "-B", "-S", str(SKILL_CLI), "run", "--preset", "core.ingest_profile"],
                      env=clean_env(offline=True), cwd=str(tmp_cwd), timeout=30, log_prefix="implemented_run_no_plan")
    assert p_impl["returncode"] != 0 and json.loads(p_impl["stdout_text"])["error"]["code"] == "APPROVED_PLAN_REQUIRED"

    return {
        "spec_implemented_count": len(obj_ids), "spec_bare_array_len": len(bare_ids),
        "preset_status_table_entries": len(st_table), "catalog_implemented_count": len(cat_impl),
        "runner_registry_count": len(reg_keys), "three_way_sets_equal_exact_20": True, "three_way_sets_equal_expected_implemented": True, "implemented_preset_count_current": len(obj_ids),
        "spec_13_instances_full_jsonschema_validated": val_res["report"]["spec_instances_validated"],
        "planned_run_pure_stdlib_dash_S": True,
        "planned_run_verified_count": len(planned_results), "planned_error_codes_seen": sorted({r["error_code"] for r in planned_results}),
        "planned_run_rcs": sorted({r["rc"] for r in planned_results}),
        "planned_plan_refused_code": json.loads(p_plan["stdout_text"])["error"]["code"],
        "planned_preflight_rc_and_runnable": [p_pf["returncode"], pf_obj["runnable"]],
        "implemented_without_plan_code": json.loads(p_impl["stdout_text"])["error"]["code"],
    }


def rec_env_uv_lock_frozen_offline(ctx) -> dict:
    cfg = ctx["cfg"]
    uv_lock = RUNNER_DIR / "uv.lock"
    assert uv_lock.is_file(), "preset-runner/uv.lock missing"
    lock_sha = sha256_file(uv_lock)
    em = json.loads((RUNNER_DIR / "envs/environment_manifest.json").read_text(encoding="utf-8"))
    assert lock_sha == cfg.get("uv_lock_sha256") == em.get("uv_lock_sha256"), "uv.lock sha256 mismatch with config/manifest"

    venv_dir = Path(cfg["python_venv_dir"])
    venv_py = Path(cfg["python_venv"])
    assert venv_py.is_file() and venv_dir.is_dir()
    assert str(venv_dir).startswith(str(DATA_HOME)), "venv must live under $HOME/.local/share/tanli-preset-analyst"

    uv_bin = shutil.which("uv") or str(Path.home() / ".local/bin/uv")
    assert Path(uv_bin).is_file(), "uv binary not found"
    uv_env = clean_env(offline=False, extra={
        "UV_PROJECT_ENVIRONMENT": str(venv_dir), "UV_CACHE_DIR": str(CACHE_HOME / "uv-cache"),
        "UV_PYTHON": "3.12", "UV_PYTHON_DOWNLOADS": "never",
    })
    r1 = run_proc([uv_bin, "sync", "--frozen", "--project", str(RUNNER_DIR)], env=uv_env, cwd=str(RUNNER_DIR), timeout=900, log_prefix="uv_sync_frozen")
    assert r1["returncode"] == 0 and not r1["timed_out"], f"uv sync --frozen failed: {r1['stderr_tail']}"
    r2 = run_proc([uv_bin, "sync", "--frozen", "--offline", "--project", str(RUNNER_DIR)], env=uv_env, cwd=str(RUNNER_DIR), timeout=600, log_prefix="uv_sync_frozen_offline")
    assert r2["returncode"] == 0 and not r2["timed_out"], f"uv sync --frozen --offline failed: {r2['stderr_tail']}"
    assert not (RUNNER_DIR / ".venv").exists(), "uv created a .venv inside preset-runner repo dir (must use external UV_PROJECT_ENVIRONMENT)"

    ver_r = run_proc([str(venv_py), "-B", "-c", "import sys, json; import numpy, pandas, scipy, sklearn, statsmodels, jsonschema, rasterio; print(json.dumps({'py': sys.version.split()[0], 'exe': sys.executable, 'sklearn': sklearn.__version__, 'pandas': pandas.__version__}))"],
                     env=clean_env(offline=True), cwd=str(OUT_DIR), timeout=120, log_prefix="venv_version_probe")
    assert ver_r["returncode"] == 0, ver_r["stderr_tail"]
    vinfo = json.loads(ver_r["stdout_text"].strip())
    assert vinfo["py"].startswith("3.12.") and str(venv_dir) in vinfo["exe"]
    return {"uv_lock_sha256": lock_sha, "uv_sync_frozen_rc": r1["returncode"], "uv_sync_frozen_offline_rc": r2["returncode"],
            "uv_sync_frozen_duration_s": r1["duration_s"], "uv_sync_offline_duration_s": r2["duration_s"],
            "external_venv_dir": str(venv_dir), "python_version": vinfo["py"], "sklearn_version": vinfo["sklearn"], "pandas_version": vinfo["pandas"]}


def rec_env_conda_locks_and_qiime_purity(ctx) -> dict:
    cfg = ctx["cfg"]
    em = json.loads((RUNNER_DIR / "envs/environment_manifest.json").read_text(encoding="utf-8"))
    assert em["qiime_commit"] == QIIME_YAML_COMMIT, "qiime commit mismatch"
    yaml_cache = CACHE_HOME / "downloads" / "rachis-qiime2-linux-64-conda.yml"
    assert yaml_cache.is_file(), f"cached official YAML missing: {yaml_cache}"
    yaml_sha = sha256_file(yaml_cache)
    assert yaml_sha == em["qiime_yaml_sha256"], "cached official YAML sha256 differs from manifest"

    rc_path = DATA_HOME / "config/micromamba.rc"
    assert rc_path.is_file()
    rc_lines = rc_path.read_text(encoding="utf-8").splitlines()
    assert rc_lines == em["micromamba_rc"], "external micromamba.rc differs from recorded manifest lines"
    assert "repodata_fns:" in rc_lines and any(l.strip() == "- repodata.json" for l in rc_lines)
    assert "ssl_verify: true" in rc_lines and "channel_priority: flexible" in rc_lines
    ch_idx = rc_lines.index("channels:")
    chans = [l.strip()[2:] for l in rc_lines[ch_idx + 1:] if l.strip().startswith("- ")][:3]
    assert chans == ["https://packages.qiime2.org/qiime2/2026.10/qiime2/released", "conda-forge", "bioconda"], f"official channel order changed: {chans}"

    tb_path = CACHE_HOME / "downloads" / f"micromamba-{em['micromamba_version']}-0.tar.bz2"
    assert tb_path.is_file() and sha256_file(tb_path) == em["micromamba_tarball_sha256"], "micromamba tarball missing or sha mismatch"

    prefix_map = {"qiime2": Path(cfg["qiime_prefix"]), "r45-extra": Path(em["r_env_layout"]["prefixes"]["r45-extra"])}
    fields = ("version", "build", "subdir", "url", "sha256", "md5")
    independent_results = {}
    for key, info in em["conda_locks"].items():
        lock_p = REPO_ROOT / info["lock_file"]
        assert lock_p.is_file()
        ld = json.loads(lock_p.read_text(encoding="utf-8"))
        exp = {pkg["name"]: pkg for pkg in ld["packages"]}
        prefix = prefix_map[key]
        assert str(prefix).startswith(str(DATA_HOME)), f"conda prefix {prefix} not under external DATA_HOME"
        cur = {}
        for jf in (prefix / "conda-meta").glob("*.json"):
            rec = json.loads(jf.read_text(encoding="utf-8"))
            cur[rec["name"]] = rec
        missing = sorted(set(exp) - set(cur))
        extra = sorted(set(cur) - set(exp))
        changed = sorted(k for k in exp if k in cur and any(exp[k].get(f) != cur[k].get(f) for f in fields))
        missing_hash = sorted(k for k in exp if not exp[k].get("sha256") or not exp[k].get("md5"))
        hist = (prefix / "conda-meta" / "history").read_text(encoding="utf-8")
        txn_blocks = sum(1 for l in hist.splitlines() if l.startswith("==>"))
        ok = (not missing and not extra and not changed and not missing_hash and len(exp) == len(cur) and txn_blocks == 1)
        assert ok, f"{key} lock mismatch or extra install txn: missing={missing[:3]} extra={extra[:3]} changed={changed[:3]} mh={missing_hash[:3]} txns={txn_blocks}"
        independent_results[key] = {"ok": True, "packages": len(exp), "history_transaction_blocks": txn_blocks,
                                    "lock_sha256": sha256_file(lock_p), "fields_checked": ["name"] + list(fields)}

    vr = run_proc([cfg["python_venv"], "-B", "-m", "tanli_preset_runner", "verify-locks", "--runner-config", str(RUNNER_CFG_PATH)],
                  env=clean_env(offline=True, extra={"PYTHONPATH": str(RUNNER_DIR / "src")}), cwd=str(RUNNER_DIR), timeout=180, log_prefix="runner_verify_locks")
    assert vr["returncode"] == 0 and not vr["timed_out"], f"verify-locks CLI failed: {vr['stderr_tail']}\n{vr['stdout_tail']}"
    vj = json.loads(vr["stdout_text"])
    assert vj["ok"] is True and all(v.get("ok") is True for v in vj["results"].values())

    # Externalization and clean untracked tree checks (git ls-files --others --exclude-standard)
    g = run_proc(["git", "ls-files", "--others", "--exclude-standard"], env=clean_env(offline=True), cwd=str(REPO_ROOT), timeout=60, log_prefix="git_untracked_env_check")
    assert g["returncode"] == 0
    untracked = [l for l in g["stdout_text"].splitlines() if l.strip()]
    for u in untracked:
        low = u.lower()
        for bad_seg in (".venv", "conda-meta", "micromamba-root", "gnupg-silva", "conda-pkgs", "uv-cache"):
            assert bad_seg not in low, f"environment/cache path appeared in git untracked non-ignored files: {u}"
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    new_untracked = sorted(set(untracked) - set(baseline.get("baseline_untracked_others", [])))
    for p in new_untracked:
        assert p in ALLOWED_NEW_DOCS or p.startswith(ALLOWED_NEW_PREFIXES), f"new untracked path outside allowed scope: {p}"

    # Skill source package purity: no .R, no .venv, no .pytest_cache, no lock files, no large binaries
    skill_bad = []
    for p in SKILL_DIR.rglob("*"):
        if p.is_symlink():
            skill_bad.append(("symlink", str(p.relative_to(SKILL_DIR))))
        if p.is_dir() and p.name in (".venv", ".pytest_cache"):
            skill_bad.append(("forbidden_dir", str(p.relative_to(SKILL_DIR))))
        if p.is_file():
            rel = p.relative_to(SKILL_DIR)
            if p.suffix.lower() in (".r", ".pyc") or p.name.endswith(".lock") or p.name == "uv.lock" or p.name.endswith(".lock.json"):
                skill_bad.append(("forbidden_file", str(rel)))
            if is_secret_filename(p.name):
                skill_bad.append(("secret_file", str(rel)))
            if p.stat().st_size > 5 * 1024 * 1024:
                skill_bad.append(("large_file", str(rel)))
    assert not skill_bad, f"skill directory purity violations: {skill_bad[:10]}"

    return {"conda_locks_independent_7field_and_txn_check": independent_results, "runner_verify_locks_cli_ok": vj["ok"],
            "official_yaml_sha256": yaml_sha, "official_yaml_commit": em["qiime_commit"],
            "micromamba_rc_official_channels": chans, "git_untracked_total": len(untracked),
            "git_untracked_new_in_allowed_paths_count": len(new_untracked), "skill_purity_checks_passed": True}


def rec_env_r_library_by_prefix(ctx) -> dict:
    cfg = ctx["cfg"]
    qiime_rscript = Path(cfg["qiime_prefix"]) / "bin" / "Rscript"
    extra_rscript = Path(cfg["r_env_map"]["stats"]["rscript"])
    assert qiime_rscript.is_file() and extra_rscript.is_file()

    groups = [
        ("qiime_Rscript", qiime_rscript, Path(cfg["qiime_prefix"]), ["mgcv", "vegan", "ANCOMBC", "decontam", "jsonlite"]),
        ("r45_extra_Rscript", extra_rscript, Path(cfg["r_env_map"]["stats"]["prefix"]), ["lavaan", "DHARMa", "piecewiseSEM", "lme4", "jsonlite", "ALDEx2", "xcms", "mzR"]),
    ]
    per_pkg = []
    group_results = []
    for label, rscript, prefix, pkgs in groups:
        env = clean_env(offline=True, extra={
            "PATH": f"{prefix}/bin:/usr/bin:/bin", "CONDA_PREFIX": str(prefix), "HOME": str(Path.home()),
            "OMP_NUM_THREADS": "4", "OPENBLAS_NUM_THREADS": "4", "MKL_NUM_THREADS": "4",
        })
        for pkg in pkgs:
            r = run_proc([str(rscript), "--vanilla", "-e", f"library({pkg})"], env=env, cwd=str(OUT_DIR), timeout=120, log_prefix=f"R_lib_{label}_{pkg}")
            per_pkg.append({"prefix_group": label, "rscript": str(rscript), "package": pkg, "rc": r["returncode"], "duration_s": r["duration_s"]})
            assert r["returncode"] == 0 and not r["timed_out"], f"R library({pkg}) failed in {label}: rc={r['returncode']} stderr={r['stderr_tail'][-600:]}"
        expr = "; ".join(f"library({p})" for p in pkgs)
        rg = run_proc([str(rscript), "--vanilla", "-e", expr], env=env, cwd=str(OUT_DIR), timeout=180, log_prefix=f"R_group_{label}")
        group_results.append({"prefix_group": label, "packages": pkgs, "rc": rg["returncode"], "duration_s": rg["duration_s"]})
        assert rg["returncode"] == 0, f"grouped R library load failed for {label}: {rg['stderr_tail'][-600:]}"

    return {"individual_library_loads_count": len(per_pkg), "all_individual_rc_zero": all(x["rc"] == 0 for x in per_pkg),
            "per_package_results": per_pkg, "grouped_library_runs": group_results}


def rec_env_silva_gpg_sklearn_fixture(ctx) -> dict:
    cfg = ctx["cfg"]
    silva_info = json.loads((CACHE_HOME / "silva/silva_asset_info.json").read_text(encoding="utf-8"))
    cp = Path(silva_info["classifier_path"])
    assert cp.is_file() and str(cp).startswith(str(CACHE_HOME))
    assert cp.stat().st_size == silva_info["size_bytes"], "SILVA classifier size mismatch"
    assert sha256_file(cp) == silva_info["sha256"], "SILVA classifier sha256 mismatch"
    import hashlib as _hl
    md5_h = _hl.md5()
    with cp.open("rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            md5_h.update(b)
    assert md5_h.hexdigest() == silva_info["md5"], "SILVA classifier md5 mismatch"

    pk_p = Path(silva_info["public_key_path"])
    assert sha256_file(pk_p) == silva_info["public_key_sha256"]
    gpg_home = Path(silva_info["gnupg_home"])
    assert str(gpg_home).startswith(str(DATA_HOME)) and gpg_home.is_dir()
    gpg_conf = (gpg_home / "gpg.conf").read_text(encoding="utf-8")
    assert "no-auto-key-retrieve" in gpg_conf and "127.0.0.1:9" in gpg_conf

    env = qiime_env(cfg, offline=True)
    env["GNUPGHOME"] = str(gpg_home)
    gpg_bin = shutil.which("gpg") or "/usr/bin/gpg"
    gl = run_proc([gpg_bin, "--batch", "--with-colons", "--list-keys"], env=env, cwd=str(OUT_DIR), timeout=60, log_prefix="gpg_list_keys")
    assert gl["returncode"] == 0, gl["stderr_tail"]
    fps_expected = silva_info["gpg_fingerprints"]
    for fp in fps_expected:
        assert fp in gl["stdout_text"], f"GPG fingerprint {fp} not in isolated GNUPGHOME keyring"

    sv = run_proc([cfg["qiime_binary"], "tools", "signature-verify", "--input-path", str(cp), "--name", silva_info["signature_name_expected"]],
                  env=env, cwd=str(OUT_DIR), timeout=300, log_prefix="qiime_silva_signature_verify")
    assert sv["returncode"] == 0 and not sv["timed_out"] and "verified successfully" in sv["stdout_text"], f"QIIME signature-verify failed: {sv['stderr_tail']}\n{sv['stdout_tail']}"

    vl = run_proc([cfg["qiime_binary"], "tools", "validate", str(cp), "--level", "max"],
                  env=env, cwd=str(OUT_DIR), timeout=300, log_prefix="qiime_silva_validate_max")
    assert vl["returncode"] == 0 and not vl["timed_out"], f"SILVA classifier validate --level max failed: {vl['stderr_tail']}"

    qlk = json.loads((RUNNER_DIR / "envs/qiime2-2026.10.lock.json").read_text(encoding="utf-8"))
    skl = [p for p in qlk["packages"] if p["name"] == "scikit-learn"]
    assert len(skl) == 1 and skl[0]["version"] == "1.7.1", f"unexpected QIIME sklearn version: {skl}"

    fx = json.loads((RUNNER_DIR / "tests/fixtures/q2_dada2_paired_fixture.json").read_text(encoding="utf-8"))
    assert fx["license_spdx"] == "BSD-3-Clause" and fx["upstream_commit"] == "8bbf5158d6c71b37b57a0e1f6e2b1cb69b9e96d7"
    assert len(fx["fastq_gz_files"]) == 22
    for fname, meta in fx["fastq_gz_files"].items():
        raw = base64.b64decode(meta["base64_gz"])
        assert len(raw) == meta["size_bytes"] and sha256_bytes(raw) == meta["sha256"], f"fixture gz sha mismatch {fname}"
        dec = gzip.decompress(raw)
        assert sha256_bytes(dec) == meta["decompressed_sha256"], f"fixture decompressed sha mismatch {fname}"
    canon_obj = {k: fx[k] for k in ("file_hashes", "upstream_manifest_csv", "expected_stats_tsv", "expected_table_tsv")}
    assert sha256_bytes(json.dumps(canon_obj, sort_keys=True, separators=(",", ":")).encode("utf-8")) == fx["canonical_truth_sha256"]

    return {
        "silva_size_bytes": cp.stat().st_size, "silva_sha256": silva_info["sha256"], "silva_md5": silva_info["md5"],
        "silva_gpg_fingerprints": fps_expected, "gnupg_offline_config_ok": True,
        "qiime_signature_verify_rc": sv["returncode"], "qiime_signature_verify_stdout": sv["stdout_text"].strip(),
        "qiime_validate_max_rc_on_classifier": vl["returncode"],
        "qiime_lock_sklearn_version_and_build": f"{skl[0]['version']} ({skl[0]['build']})",
        "fixture_fastq_files_sha256_verified": len(fx["fastq_gz_files"]), "fixture_canonical_truth_sha256_verified": True,
    }


def rec_env_qiime_cli_contract_matches_help(ctx) -> dict:
    cfg = ctx["cfg"]
    qiime = cfg["qiime_binary"]
    contract_path = Path(cfg["qiime_cli_contract"])
    assert contract_path.is_file()
    cc = json.loads(contract_path.read_text(encoding="utf-8"))
    env = qiime_env(cfg, offline=True)

    qi = run_proc([qiime, "info"], env=env, cwd=str(OUT_DIR), timeout=180, log_prefix="qiime_info_fresh")
    assert qi["returncode"] == 0 and not qi["timed_out"], qi["stderr_tail"]
    fresh_info = qi["stdout_text"].strip()
    cached_info = cc["qiime_info_stdout"].strip()

    def version_semantic_lines(txt: str) -> list:
        keep = []
        for l in txt.splitlines():
            s = l.strip()
            if (s.startswith("Python version:") or s.startswith("Parsl version:") or s.startswith("rachis release:") or s.startswith("rachis version:") or s.startswith("rachis-cli version:")):
                keep.append(s)
        return sorted(keep)

    assert version_semantic_lines(fresh_info) == version_semantic_lines(cached_info), f"qiime info version lines differ: {version_semantic_lines(fresh_info)} vs {version_semantic_lines(cached_info)}"
    info_diff_lines = [l for l in set(fresh_info.splitlines()) ^ set(cached_info.splitlines()) if l.strip()]

    rachis_core_v = None
    rachis_cli_v = None
    plugins_parsed = {}
    in_plugins = False
    for line in fresh_info.splitlines():
        s = line.strip()
        if s == "Installed plugins":
            in_plugins = True
            continue
        if not in_plugins and s.startswith("rachis version:"):
            rachis_core_v = s.split(":", 1)[1].strip()
        elif not in_plugins and s.startswith("rachis-cli version:"):
            rachis_cli_v = s.split(":", 1)[1].strip()
        elif in_plugins and re.match(r"^[a-z][a-z0-9\-]*:\s+\d+\.\d+\.\d+$", s):
            k, v = s.split(":", 1)
            plugins_parsed[k.strip()] = v.strip()
    assert rachis_core_v and rachis_cli_v and len(plugins_parsed) == 28, (rachis_core_v, rachis_cli_v, len(plugins_parsed))
    expected_pv = dict(plugins_parsed)
    expected_pv["rachis_core"] = rachis_core_v
    expected_pv["rachis-cli"] = rachis_cli_v
    assert expected_pv == cc["plugin_versions"], f"plugin_versions mismatch vs fresh qiime info: { {k: (expected_pv.get(k), cc['plugin_versions'].get(k)) for k in set(expected_pv)|set(cc['plugin_versions']) if expected_pv.get(k) != cc['plugin_versions'].get(k)} }"
    non_fam = {k: v for k, v in plugins_parsed.items() if not v.startswith("2026.10")}
    assert not non_fam, f"plugin versions outside 2026.10 family: {non_fam}"
    patch_dist = {}
    for v in plugins_parsed.values():
        patch_dist[v] = patch_dist.get(v, 0) + 1

    flag_re = re.compile(r"(?<!\S)--[a-zA-Z0-9][a-zA-Z0-9\-]*")

    def check_one(key: str):
        entry = cc["actions"][key]
        if key.startswith("tools/"):
            argv = [qiime, "tools", key.split("/", 1)[1], "--help"]
        else:
            plg, act = key.split("/", 1)
            argv = [qiime, plg, act, "--help"]
        r = run_proc(argv, env=env, cwd=str(OUT_DIR), timeout=240, log_prefix=f"help_check_{key.replace('/', '_')}")
        flags_now = sorted(set(flag_re.findall(r["stdout_text"])))
        ok = (r["returncode"] == 0 and not r["timed_out"] and set(flags_now) == set(entry["all_flags"]))
        diff = {"extra_now": sorted(set(flags_now) - set(entry["all_flags"]))[:10], "missing_now": sorted(set(entry["all_flags"]) - set(flags_now))[:10]}
        return key, {"rc": r["returncode"], "flags_count": len(flags_now), "matches_cached": ok, "diff": diff}

    all_keys = sorted(cc["actions"].keys())
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        checked = dict(ex.map(check_one, all_keys))
    bad = {k: v for k, v in checked.items() if not v["matches_cached"]}
    assert not bad, f"--help contract mismatch for actions: {json.dumps(bad, ensure_ascii=False)[:1500]}"
    for tk in cc["tools"]:
        assert tk in checked and checked[tk]["matches_cached"], f"tools entry not verified or mismatch: {tk}"

    # AST static scan: every literal action/tools_action used in runner src/scripts is cached
    used_a, used_t = set(), set()
    for base in (RUNNER_DIR / "src", RUNNER_DIR / "scripts"):
        for p in base.rglob("*.py"):
            if p.name == "verify_goal.py":
                continue
            tree = ast.parse(p.read_text(encoding="utf-8"))
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                    if n.func.attr == "action" and len(n.args) >= 2 and isinstance(n.args[0], ast.Constant) and isinstance(n.args[1], ast.Constant):
                        used_a.add(f"{n.args[0].value}/{n.args[1].value}")
                    elif n.func.attr == "tools_action" and n.args and isinstance(n.args[0], ast.Constant):
                        used_t.add(n.args[0].value)
    miss_a = sorted(a for a in used_a if a not in cc["actions"])
    miss_t = sorted(t for t in used_t if f"tools/{t}" not in cc["tools"])
    assert not miss_a and not miss_t, f"uncached QIIME actions/tools used in code: {miss_a} {miss_t}"

    return {"qiime_info_version_lines_match_cached": True, "qiime_info_nonversion_diff_lines_env_dependent": sorted(info_diff_lines), "plugin_versions_count": len(plugins_parsed),
            "plugin_patch_version_distribution": patch_dist, "cached_actions_keys_total": len(all_keys),
            "live_help_rechecked_count": len(checked), "live_help_all_flags_matched": True,
            "tools_entries_verified_count": len(cc["tools"]), "code_literal_actions_covered": len(used_a),
            "code_literal_tools_covered": len(used_t)}


def rec_skill_offline_pytest_and_coverage(ctx) -> dict:
    gpg = str(ctx["cfg"].get("gnupg_home") or (DATA_HOME / "gnupg-silva"))
    xml_p = OUT_DIR / "skill_pytest.xml"
    basetemp = OUT_DIR / "basetemp_skill"
    if basetemp.exists():
        shutil.rmtree(str(basetemp))
    argv = [sys.executable, "-B", str(RUNNER_DIR / "scripts" / "_offline_pytest_runner.py"),
            "--gnupg-home", gpg, "--junitxml", str(xml_p), "--",
            "skills/tanli-preset-analyst/tests", "-q", "--basetemp", str(basetemp)]
    r = run_proc(argv, env=clean_env(offline=True, extra={"GNUPGHOME": gpg}), cwd=str(REPO_ROOT), timeout=600, log_prefix="pytest_skill_offline")
    assert r["returncode"] == 0 and not r["timed_out"], f"skill offline pytest failed rc={r['returncode']}:\n{r['stdout_tail']}\n{r['stderr_tail']}"
    assert xml_p.is_file()
    j = parse_junit(xml_p)
    assert j["tests"] == 41 and j["failures"] == 0 and j["errors"] == 0 and j["skipped"] == 0, f"skill JUnit summary unexpected: { {k: j[k] for k in ('tests','failures','errors','skipped')} }"
    shutil.rmtree(str(basetemp), ignore_errors=True)

    passed_names = [t["name"] for t in j["testcases"] if t["status"] == "passed"]

    def find_tests(token: str):
        return [n for n in passed_names if token in n]

    coverage_map = {
        "rate_limit_headers": ["rate_headers", "pubchem_throttling"],
        "http_429_and_retry_after": ["retry_after"],
        "http_403_classified_no_retry": ["no_retry_403"],
        "cursor_pagination": ["openalex_cursor", "crossref_cursor"],
        "stac_post_next_method_body_merge_cursor_next": ["preserves_body_next_key", "merge_true_and_ssrf"],
        "gbif_offset_cap_protection": ["gbif_offset_cap"],
        "partial_truncated_explicit_marker": ["partial_budget", "explicit_flag"],
        "mgnify_v2_count_items": ["mgnify_v2_shape"],
        "http_200_empty_unclosed_html_bodies": ["http_200_empty_truncated_html_bodies"],
        "ssrf_private_cloud_metadata_block": ["ssrf_matrix", "ssrf_next_href"],
        "sas_api_key_redaction": ["redaction_and_pubchem", "sas_url_header_redaction"],
        "local_dropzone_hash_and_manual_download_provenance": ["local_dropzone_skips_env_and_manual_import_flags"],
        "isa_tab_s_a_graph_join": ["isa_s_a_node_graph_join"],
        "pure_stdlib_python38_skill_src": ["python38_ast_and_stdlib_only_in_skill_src"],
        "13_schemas_validator": ["all_13_schemas_exist"],
        "sqlite_cas_tombstone_lineage": ["sqlite_cas_tombstone_transitive_lineage"],
        "policy_tombstone_g3_coordinate": ["policy_tombstone_noncommercial_g3"],
        "evolution_3_scenarios_and_cli": ["test_evo_scenario_1", "test_evo_scenario_2", "test_evo_scenario_3", "test_evolve_cli_end_to_end_subprocess_flow"],
    }
    coverage_evidence = {}
    for item, toks in coverage_map.items():
        matched = []
        for tok in toks:
            mt = find_tests(tok)
            assert mt, f"skill JUnit has no passing test matching required coverage '{item}' token '{tok}'"
            matched.extend(mt)
        coverage_evidence[item] = sorted(set(matched))

    for cid in REMOTE_IDS + LOCAL_IDS:
        assert (SKILL_DIR / "connectors" / f"{cid}.json").is_file(), f"connector config missing {cid}"
    cat = json.loads((SKILL_DIR / "presets/catalog.json").read_text(encoding="utf-8"))
    assert sorted(cat.get("connectors", [])) == sorted(REMOTE_IDS), f"catalog connectors mismatch: {cat.get('connectors')}"
    assert sorted(cat.get("local_adapters", [])) == sorted(LOCAL_IDS), f"catalog local_adapters mismatch: {cat.get('local_adapters')}"

    # Independent direct functional verification of adapters and transport (pure stdlib, no sockets)
    ensure_skill_src_path()
    import local_sources as ls_mod
    import http_transport as ht_mod
    droot = OUT_DIR / "adapters_direct_check"
    if droot.exists():
        shutil.rmtree(str(droot))
    dz = droot / "dropzone"
    dz.mkdir(parents=True)
    (dz / "table_a.csv").write_text("sample_id,x\nS1,1\nS2,2\n", encoding="utf-8")
    bait_p = dz / ".env"
    fd = os.open(str(bait_p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, b"dummy_placeholder_bait=1\n")
    finally:
        os.close(fd)
    os.chmod(str(bait_p), 0o600)
    try:
        dz_res = ls_mod.run_local_dropzone({"directory": str(dz), "modality": "tabular_stats"})
    finally:
        if bait_p.exists():
            bait_p.unlink()
    dz_m = dz_res["manifest"]
    assert all(f["path"] != ".env" for f in dz_m["files"]), "local_dropzone included .env bait in manifest!"
    assert dz_res["skipped_secret_count"] >= 1 and len(dz_m["files"]) == 1 and dz_m["files"][0]["sha256"] == sha256_file(dz / "table_a.csv")
    assert dz_m["files_manifest_sha256"] == canonical_sha256(dz_m["files"])

    mi_res = ls_mod.run_manual_manifest_import({
        "records": [{"sample_id": "S1", "filename": "table_a.csv", "source_url": "https://example-data.org/dl/file.csv?api_key=placeholder_1234567890abcdef&sas=placeholder_sig_1234567890&sv=2023", "doi": "10.1234/example.1", "expected_sha256": sha256_file(dz / "table_a.csv")}],
        "base_dir": str(dz),
    })
    mr0 = mi_res["records"][0]
    assert mr0["provenance_origin"] == "user_reported_manual_download" and mr0["api_verified"] is False
    assert "placeholder_1234567890abcdef" not in (mr0["reported_source_url_redacted"] or "") and "REDACTED" in (mr0["reported_source_url_redacted"] or "")
    assert mr0["verification_status"] == "local_hash_verified_source_url_user_reported"
    mismatch_raised = False
    try:
        ls_mod.run_manual_manifest_import({"records": [{"filename": "table_a.csv", "expected_sha256": "0" * 64}], "base_dir": str(dz)})
    except ValueError as exc:
        mismatch_raised = "CHECKSUM_MISMATCH" in str(exc)
    assert mismatch_raised, "manual_manifest_import failed to reject wrong expected_sha256"

    isa_d = droot / "isa"
    isa_d.mkdir()
    (isa_d / "s_study.txt").write_text("Source Name\tSample Name\nSrc1\tS1\nSrc2\tS2\n", encoding="utf-8")
    (isa_d / "a_assay.txt").write_text("Sample Name\tAssay Name\tCharacteristics[batch]\nS1\tA1\tb1\nS2\tA2\tb2\nS1\tA3\tb1\n", encoding="utf-8")
    isa_g = __import__("isa_tab").parse_isa_tab_dir(str(isa_d))
    assert isa_g["connection_method"] == "isa_node_name_graph_reachability_not_row_merge"
    assert isa_g["sample_to_assays"].get("S1") == ["A1", "A3"] and isa_g["sample_to_assays"].get("S2") == ["A2"]
    assert isa_g["assay_to_samples"].get("A3") == ["S1"]

    # Direct FakeTransport checks: 403 no retry, HTTP 200 empty/HTML/unclosed rejected
    ft403 = ht_mod.FakeTransport(script=[{"status": 403, "headers": {"Content-Type": "application/json"}, "body": b'{"message":"quota exceeded"}'}])
    r403_calls = []
    no_sleep = lambda s: r403_calls.append(s)
    e403_code = None
    try:
        ht_mod.fetch_with_retry(ft403, "GET", "https://api.openalex.org/works?per_page=1", policy=ht_mod.RetryPolicy(max_attempts=3), sleep_fn=no_sleep)
    except ht_mod.HttpFetchError as exc:
        e403_code = exc.code
    assert e403_code == "UPSTREAM_QUOTA_EXHAUSTED" and len(ft403.calls) == 1 and not r403_calls, (e403_code, len(ft403.calls), r403_calls)

    bad_bodies = [
        (b"", "UPSTREAM_EMPTY_BODY"),
        (b"<html><body>err</body></html>", "UPSTREAM_HTML_BODY"),
        (b"[\n", "UPSTREAM_INVALID_JSON"),
    ]
    seen_bad = []
    for b, exp_c in bad_bodies:
        try:
            ht_mod.parse_json_strict(ht_mod.HttpResponse(200, {"content-type": "application/json"}, b, "https://x"), expected_top="dict")
            raise AssertionError(f"parse_json_strict accepted bad HTTP 200 body {b!r}")
        except ht_mod.UpstreamPayloadError as exc:
            assert exc.code == exp_c, (exc.code, exp_c)
            seen_bad.append(exc.code)
    # SSRF direct metadata IP block with fake resolver avoiding DNS sockets
    ssrf_blocked = False
    try:
        ht_mod.assert_url_allowed("https://evil.example.com/latest/meta-data", resolver=lambda h, p: ["169.254.169.254"])
    except ht_mod.SsrfError as exc:
        ssrf_blocked = exc.code == "SSRF_METADATA_IP"
    assert ssrf_blocked, "SSRF guard failed to block metadata IP resolution"

    ctx["skill_junit"] = j
    return {"skill_pytest_passed": j["passed"], "failures": j["failures"], "errors": j["errors"], "skipped": j["skipped"],
            "junit_xml": str(xml_p), "stdout_log": r["stdout_log"], "required_coverage_items_verified": len(coverage_map),
            "coverage_test_mapping": coverage_evidence,
            "direct_adapter_isa_and_faketransport_checks_passed": True}


def rec_live_smoke_connectors_online(ctx) -> dict:
    out_report = OUT_DIR / "upstream_health.json"
    r = run_proc([sys.executable, "-B", str(RUNNER_DIR / "scripts" / "live_smoke_connectors.py"), str(out_report)],
                 env=clean_env(offline=False), cwd=str(REPO_ROOT), timeout=240, log_prefix="live_smoke_connectors_online")
    assert r["returncode"] == 0 and out_report.is_file(), f"live_smoke_connectors failed rc={r['returncode']}"
    doc = json.loads(out_report.read_text(encoding="utf-8"))
    assert doc["n_connectors"] == 6 and len(doc["connectors"]) == 6
    ids = sorted(c["connector_id"] for c in doc["connectors"])
    assert ids == sorted(REMOTE_IDS), f"live smoke connector IDs mismatch: {ids}"
    req_keys = {"connector_id", "adapter_ok", "upstream_status", "item_count", "partial_truncated", "latency_s", "error_summary"}
    for c in doc["connectors"]:
        assert req_keys.issubset(set(c.keys())), f"missing keys in upstream health entry: {c}"
        assert c["adapter_ok"] is True, f"adapter had unexpected exception in live smoke: {c}"
        assert c["upstream_status"] in ("ok", "degraded"), f"unexpected upstream_status value: {c}"
    assert doc["all_adapters_ok"] is True
    return {
        "upstream_health_file": str(out_report), "generated_at_unix": doc["generated_at_unix"],
        "n_connectors": doc["n_connectors"], "all_adapters_ok": doc["all_adapters_ok"],
        "summary_counts": doc["summary_counts"],
        "note_zh": "上游宕机/限流记 degraded 不判失败；适配器异常 adapter_ok=false 才判失败（本次全部 adapter_ok=true）",
        "connectors": doc["connectors"],
    }


def rec_evolution_three_scenarios(ctx) -> dict:
    out_p = OUT_DIR / "evolution_scenarios.json"
    r = run_proc([sys.executable, "-B", str(RUNNER_DIR / "scripts" / "verify_evolution_scenarios.py"), "--out", str(out_p)],
                 env=clean_env(offline=True), cwd=str(REPO_ROOT), timeout=300, log_prefix="evolution_3_scenarios")
    assert r["returncode"] == 0 and out_p.is_file(), f"verify_evolution_scenarios failed rc={r['returncode']}: {r['stderr_tail']}\n{r['stdout_tail']}"
    doc = json.loads(out_p.read_text(encoding="utf-8"))
    assert doc["all_passed"] is True and len(doc["scenarios"]) == 3
    assert all(s.get("passed") is True for s in doc["scenarios"])
    pr = doc["promotion_review"]
    assert pr["benign_promoted_after_two_distinct_approvals_then_rolled_back"] is True
    assert pr["malicious_forbidden_zone_rejection_rate"] == 1.0
    assert pr["overfit_candidate_promoted"] is False
    assert pr["main_repo_source_untouched"] is True

    # Also verify skill pytest covered evolution tests and passed them in clean offline socket-blocked env
    sj = ctx.get("skill_junit") or parse_junit(OUT_DIR / "skill_pytest.xml")
    evo_tests = [t for t in sj["testcases"] if t["name"].startswith("test_evo")]
    assert len(evo_tests) >= 4 and all(t["status"] == "passed" for t in evo_tests), f"skill JUnit evolution tests not all passed: {evo_tests}"

    return {"all_passed": doc["all_passed"], "promotion_review": pr,
            "scenario_names_and_pass": [{"scenario": s["scenario"], "passed": s["passed"]} for s in doc["scenarios"]],
            "malicious_variants_total": doc["scenarios"][1]["n_malicious_variants"],
            "skill_pytest_evolution_tests_passed": [t["name"] for t in evo_tests],
            "evolution_summary_json": str(out_p)}


def rec_runner_offline_pytest_and_qiime_cli(ctx) -> dict:
    cfg = ctx["cfg"]
    gpg = str(cfg.get("gnupg_home") or (DATA_HOME / "gnupg-silva"))
    xml_p = OUT_DIR / "runner_pytest.xml"
    basetemp = OUT_DIR / "pytest_basetemp_runner"
    if basetemp.exists():
        shutil.rmtree(str(basetemp))
    basetemp.mkdir(parents=True, exist_ok=True)

    argv = [cfg["python_venv"], "-B", str(RUNNER_DIR / "scripts" / "_offline_pytest_runner.py"),
            "--gnupg-home", gpg, "--junitxml", str(xml_p), "--",
            "preset-runner/tests", "-m", "not online_contract", "-q", "--basetemp", str(basetemp)]
    env = clean_env(offline=True, extra={
        "GNUPGHOME": gpg, "PATH": f"{cfg['qiime_prefix']}/bin:/usr/local/bin:/usr/bin:/bin",
        "TANLI_RUNNER_CONFIG": str(RUNNER_CFG_PATH),
    })
    r = run_proc(argv, env=env, cwd=str(REPO_ROOT), timeout=3000, log_prefix="pytest_runner_offline_63")
    assert r["returncode"] == 0 and not r["timed_out"], f"runner offline pytest failed rc={r['returncode']} timed_out={r['timed_out']}:\n{r['stdout_tail'][-1500:]}\n{r['stderr_tail'][-1500:]}"
    assert xml_p.is_file(), "runner JUnit XML missing"
    j = parse_junit(xml_p)
    assert j["tests"] >= 63 and j["failures"] == 0 and j["errors"] == 0 and j["skipped"] == 0, f"runner JUnit not 100% clean: tests={j['tests']} f={j['failures']} e={j['errors']} s={j['skipped']}"

    # Per-preset JUnit verification: exact positive + >=1 reject + >=1 property, all pass, 0 skip
    presets_report = {}
    for pid in EXPECTED_IMPLEMENTED:
        slug = pid.replace(".", "__")
        prefix = f"test_{slug}_"
        tcs = [t for t in j["testcases"] if t["name"].startswith(prefix)]
        pos = [t["name"] for t in tcs if t["name"] == f"test_{slug}_positive"]
        rej = [t["name"] for t in tcs if "_reject" in t["name"]]
        prop = [t["name"] for t in tcs if "_property" in t["name"]]
        assert len(pos) == 1, f"{pid}: expected 1 positive test named test_{slug}_positive, got {pos}"
        assert len(rej) >= 1, f"{pid}: missing reject test ({[t['name'] for t in tcs]})"
        assert len(prop) >= 1, f"{pid}: missing property test ({[t['name'] for t in tcs]})"
        assert all(t["status"] == "passed" for t in tcs), f"{pid}: non-passed preset tests: {[t for t in tcs if t['status'] != 'passed']}"
        presets_report[pid] = {"slug": slug, "positive_test": pos[0], "reject_tests": rej, "property_tests": prop,
                               "total_tests_for_preset": len(tcs), "skipped": 0, "failures": 0, "errors": 0}

    # Verify real QIIME 2 2026.10 CLI argv from this fresh run's commands.json files (not Python substitutes)
    cmd_files = list(basetemp.rglob("commands.json"))
    assert cmd_files, "no commands.json found under fresh runner basetemp — QIIME CLI evidence missing"
    all_cmds = []
    for cf in cmd_files:
        try:
            data = json.loads(cf.read_text(encoding="utf-8"))
            if isinstance(data, list):
                for c in data:
                    if isinstance(c, dict) and isinstance(c.get("argv"), list):
                        cc_d = dict(c)
                        cc_d["_commands_json"] = str(cf)
                        all_cmds.append(cc_d)
        except Exception:
            continue
    assert all_cmds, "commands.json files contained no command entries"

    qiime_prefix_res = str(Path(cfg["qiime_prefix"]).resolve())

    def find_success(plg: str, act: str, required_flags=(), flag_pairs=None, is_tools=False):
        for c in all_cmds:
            av = [str(x) for x in c["argv"]]
            if not av or str(Path(av[0]).resolve()) != str(Path(cfg["qiime_binary"]).resolve()):
                continue
            # Ensure binary really sits inside official QIIME prefix (symlink resolved under prefix/bin)
            resolved_av0 = str(Path(av[0]).resolve())
            if not resolved_av0.startswith(qiime_prefix_res):
                continue
            if is_tools:
                if c.get("returncode") == 0 and len(av) >= 3 and av[1] == "tools" and av[2] == plg:
                    if all(f in av for f in required_flags) and all((f in av and av[av.index(f) + 1] == str(v)) for f, v in (flag_pairs or {}).items()):
                        return c
            else:
                if c.get("returncode") == 0 and len(av) >= 3 and av[1] == plg and av[2] == act:
                    if all(f in av for f in required_flags) and all((f in av and av[av.index(f) + 1] == str(v)) for f, v in (flag_pairs or {}).items()):
                        return c
        return None

    cli_checks_spec = [
        ("qiime_tools_import_manifest_v2_fastq", find_success("import", "", is_tools=True, flag_pairs={"--type": "SampleData[PairedEndSequencesWithQuality]", "--input-format": "PairedEndFastqManifestPhred33V2"})),
        ("demux_summarize", find_success("demux", "summarize")),
        ("cutadapt_trim_paired_times_1", find_success("cutadapt", "trim-paired", flag_pairs={"--p-times": "1"})),
        ("dada2_denoise_paired", find_success("dada2", "denoise-paired")),
        ("feature_table_summarize_m_metadata_file", find_success("feature-table", "summarize", required_flags=["--m-metadata-file"])),
        ("phylogeny_rooted_tree_tools_import", find_success("import", "", is_tools=True, flag_pairs={"--type": "Phylogeny[Rooted]"})),
        ("feature_classifier_classify_sklearn_taxonomy", find_success("feature-classifier", "classify-sklearn")),
        ("taxa_barplot", find_success("taxa", "barplot")),
        ("quality_control_decontam_identify", find_success("quality-control", "decontam-identify")),
        ("diversity_core_metrics_phylogenetic", find_success("diversity", "core-metrics-phylogenetic")),
        ("composition_ancombc2_BH_and_diff_robust", find_success("composition", "ancombc2", required_flags=["--p-diff-robust"], flag_pairs={"--p-p-adjust-method": "BH"})),
        ("qiime_validate_level_max", find_success("validate", "", is_tools=True, flag_pairs={"--level": "max"})),
    ]
    cli_evidence = {}
    missing_checks = []
    for name, found in cli_checks_spec:
        if found is None:
            missing_checks.append(name)
        else:
            av = found["argv"]
            cli_evidence[name] = {"returncode": found["returncode"], "command_label": found.get("label"), "argv_full": av}
    assert not missing_checks, f"required real QIIME 2 2026.10 CLI actions not found with success rc=0 in pytest commands.json: {missing_checks}"

    # Official fixture benchmark diff reconciliation on disk
    diff_p = RUNNER_DIR / "outputs" / "dada2_upstream_benchmark_diff.json"
    assert diff_p.is_file(), "dada2_upstream_benchmark_diff.json missing after amplicon tests"
    dd = json.loads(diff_p.read_text(encoding="utf-8"))
    assert dd["qiime_release"] == "2026.10" and str(dd["rachis_version"]).startswith("2026.10")
    assert dd["upstream_asv_count"] == 18 and dd["upstream_total_non_chimeric"] == 243
    assert 10 <= int(dd["actual_asv_count"]) <= 30
    assert abs(int(dd["actual_total_non_chimeric"]) - int(dd["upstream_total_non_chimeric"])) <= 0.2 * int(dd["upstream_total_non_chimeric"])
    assert len(dd["per_sample_comparison"]) == 11

    shutil.rmtree(str(basetemp), ignore_errors=True)
    ctx["runner_junit"] = j
    return {
        "runner_tests_total": j["tests"], "failures": j["failures"], "errors": j["errors"], "skipped": j["skipped"],
        "passed": j["passed"], "junit_xml": str(xml_p), "pytest_stdout_log": r["stdout_log"],
        "pytest_stderr_log": r["stderr_log"], "commands_json_files_read": len(cmd_files), "scratch_basetemp_cleaned_after_evidence_extraction": True,
        "presets_20_positive_reject_property_all_pass": True, "implemented_presets_checked_count": len(presets_report), "presets_detail": presets_report,
        "qiime_cli_success_evidence": cli_evidence, "qiime_binary_verified": cfg["qiime_binary"],
        "dada2_upstream_benchmark": {"upstream_asv_count": dd["upstream_asv_count"], "actual_asv_count": dd["actual_asv_count"],
                                      "upstream_total_non_chimeric": dd["upstream_total_non_chimeric"], "actual_total_non_chimeric": dd["actual_total_non_chimeric"]},
        "diff_abund_ancombc2_flags_BH_diff_robust_verified_in_cli": True,
        "cutadapt_exact_restoration_asserted_in_passed_test": "test_seq__amplicon__raw_qc_denoise_positive" in [t["name"] for t in j["testcases"] if t["status"] == "passed"],
    }


def rec_existing_suites_pytest(ctx) -> dict:
    gpg = str(ctx["cfg"].get("gnupg_home") or (DATA_HOME / "gnupg-silva"))
    suites = [
        ("trail_blazer", "skills/tanli-trail-blazer/tests"),
        ("idea_inquisitor", "skills/tanli-idea-inquisitor/tests"),
        ("scripts_tests", "scripts/tests"),
    ]
    results = {}
    for key, rel_dir in suites:
        xml_p = OUT_DIR / f"{key}_pytest.xml"
        basetemp = OUT_DIR / f"basetemp_{key}"
        if basetemp.exists():
            shutil.rmtree(str(basetemp))
        argv = [sys.executable, "-B", str(RUNNER_DIR / "scripts" / "_offline_pytest_runner.py"),
                "--gnupg-home", gpg, "--junitxml", str(xml_p), "--", rel_dir, "-q", "--basetemp", str(basetemp)]
        r = run_proc(argv, env=clean_env(offline=True, extra={"GNUPGHOME": gpg}), cwd=str(REPO_ROOT), timeout=900, log_prefix=f"pytest_existing_{key}")
        assert r["returncode"] == 0 and not r["timed_out"], f"existing suite {key} failed rc={r['returncode']}:\n{r['stdout_tail']}\n{r['stderr_tail']}"
        j = parse_junit(xml_p)
        assert j["tests"] > 0 and j["failures"] == 0 and j["errors"] == 0 and j["skipped"] == 0, f"{key} JUnit unexpected: {j['tests']} f={j['failures']} e={j['errors']} s={j['skipped']}"
        shutil.rmtree(str(basetemp), ignore_errors=True)
        results[key] = {"dir": rel_dir, "tests": j["tests"], "passed": j["passed"], "failures": j["failures"], "errors": j["errors"], "skipped": j["skipped"], "rc": r["returncode"], "stdout_log": r["stdout_log"]}
    return {"all_three_suites_passed": True, "suites": results}


def rec_build_zips_and_package_offline(ctx) -> dict:
    env = clean_env(offline=True)
    r_check = run_proc([sys.executable, "-B", "build_plugin.py", "--check"], env=env, cwd=str(REPO_ROOT), timeout=120, log_prefix="build_plugin_check")
    assert r_check["returncode"] == 0 and not r_check["timed_out"], f"build_plugin.py --check failed: {r_check['stdout_tail']}\n{r_check['stderr_tail']}"
    r_build = run_proc([sys.executable, "-B", "build_plugin.py"], env=env, cwd=str(REPO_ROOT), timeout=180, log_prefix="build_plugin_build")
    assert r_build["returncode"] == 0 and not r_build["timed_out"], f"build_plugin.py failed: {r_build['stdout_tail']}\n{r_build['stderr_tail']}"

    dist_dir = REPO_ROOT / "dist"
    zip_names = sorted(p.name for p in dist_dir.glob("*.zip") if p.is_file())
    assert zip_names == EXPECTED_ZIPS, f"dist zip set mismatch: got {zip_names} expected {EXPECTED_ZIPS}"
    assert len(list(dist_dir.iterdir())) == len(EXPECTED_ZIPS), "unexpected extra non-zip entries in dist/"

    s_dist = run_proc([sys.executable, "-B", "scripts/check_git_safety.py", "dist"], env=env, cwd=str(REPO_ROOT), timeout=120, log_prefix="check_git_safety_dist")
    assert s_dist["returncode"] == 0, f"check_git_safety dist failed: {s_dist['stdout_tail']}\n{s_dist['stderr_tail']}"
    s_repo = run_proc([sys.executable, "-B", "scripts/check_git_safety.py", "repo"], env=env, cwd=str(REPO_ROOT), timeout=120, log_prefix="check_git_safety_repo_mid")
    assert s_repo["returncode"] == 0, f"check_git_safety repo failed: {s_repo['stdout_tail']}\n{s_repo['stderr_tail']}"

    unpack_root = OUT_DIR / "unpacked_zips"
    if unpack_root.exists():
        shutil.rmtree(str(unpack_root))
    unpack_root.mkdir(parents=True, exist_ok=True)

    expected_prefixes = {
        "tanli-kimi-v0.1.0.zip": "tanli-preset-analyst",
        "tanli-dsh-v0.1.0.zip": "plugins/tanli/skills/tanli-preset-analyst",
        "tanli-workbuddy-v0.1.0.zip": "skills/tanli-preset-analyst",
        "tanli-trae-preset-analyst-v0.1.0.zip": "",
    }

    per_zip = {}
    offline_cli_results = {}
    for zname in EXPECTED_ZIPS:
        zp = dist_dir / zname
        with zipfile.ZipFile(str(zp), "r") as zf:
            entries = set(zf.namelist())
            entry_list = sorted(entries)
            hygiene_bad = []
            for name in entry_list:
                bn = name.rstrip("/").split("/")[-1]
                parts = name.split("/")
                if is_secret_filename(bn) or bn.startswith(".env"):
                    hygiene_bad.append(("env_or_secret_file", name))
                if name.endswith("/tests") or "/tests/" in name or name.startswith("tests/"):
                    hygiene_bad.append(("tests_dir_in_zip", name))
                if bn in (".pytest_cache", "__pycache__") or ".pytest_cache/" in name or "__pycache__/" in name:
                    hygiene_bad.append(("cache_dir_in_zip", name))
                low = bn.lower()
                if low.endswith(".pyc") or low.endswith(".pyo"):
                    hygiene_bad.append(("pyc_in_zip", name))
                if low.endswith(".r"):
                    hygiene_bad.append(("r_script_in_zip", name))
                if low.endswith(".qza") or low.endswith(".qzv"):
                    hygiene_bad.append(("qza_in_zip", name))
                if bn.endswith(".lock") or bn.endswith(".lock.json") or bn == "uv.lock":
                    hygiene_bad.append(("lock_file_in_zip", name))
                if ".venv" in parts or "venv" == bn.lower():
                    hygiene_bad.append(("venv_in_zip", name))
            assert not hygiene_bad, f"{zname} hygiene violations: {hygiene_bad[:10]}"

            # Internal relative markdown links must resolve inside zip
            bad_links = []
            for name in entry_list:
                if name.endswith(".md"):
                    txt = zf.read(name).decode("utf-8")
                    bad_links.extend(md_links_resolve_in_zip_names(txt, name, entries))
            assert not bad_links, f"{zname} relative links not closed inside zip: {bad_links[:5]}"

            skill_entries = []
            for name in entry_list:
                if name.endswith("skill.json"):
                    sj = json.loads(zf.read(name).decode("utf-8"))
                    if sj.get("name") == "tanli-preset-analyst":
                        skill_entries.append(name)
            has_new_skill = len(skill_entries) > 0
            if zname in expected_prefixes:
                assert len(skill_entries) == 1, f"{zname} expected exactly 1 tanli-preset-analyst skill.json, got {skill_entries}"
                sk_json_entry = skill_entries[0]
                prefix_dir = sk_json_entry[:-len("skill.json")].rstrip("/")  # "" if flat root
                assert prefix_dir == expected_prefixes[zname], f"{zname} skill prefix mismatch: {prefix_dir} vs {expected_prefixes[zname]}"
            else:
                assert not has_new_skill, f"unexpected tanli-preset-analyst in {zname}"

        zinfo = {"entry_count": len(entry_list), "hygiene_ok": True, "relative_md_links_closed": True, "contains_new_skill": has_new_skill}
        per_zip[zname] = zinfo

        if has_new_skill:
            dest_dir = unpack_root / zp.stem
            extracted_names = safe_extract_zip_all(zp, dest_dir)
            assert set(extracted_names) == entries, f"extracted file set differs from zip entries in {zname}"

            def in_pkg(rel_in_skill: str) -> Path:
                return (dest_dir / rel_in_skill) if not prefix_dir else (dest_dir / prefix_dir / rel_in_skill)

            req_rel = ["SKILL.md", "skill.json", "README.md", "docs/USAGE.md", "src/preset_cli.py", "presets/catalog.json"]
            for rr in req_rel:
                assert in_pkg(rr).is_file(), f"missing required file in extracted {zname}: {rr}"
            cat = json.loads(in_pkg("presets/catalog.json").read_text(encoding="utf-8"))
            for p_entry in cat["presets"]:
                assert in_pkg("presets/" + Path(p_entry["manifest_file"]).name).is_file(), f"manifest missing in zip {zname}: {p_entry['id']}"
            for p_schema in SCHEMAS_DIR.glob("*.schema.json"):
                assert in_pkg("schemas/" + p_schema.name).is_file(), f"schema missing in zip {zname}: {p_schema.name}"
            for cid in REMOTE_IDS + LOCAL_IDS:
                assert in_pkg("connectors/" + cid + ".json").is_file(), f"connector config missing in zip {zname}: {cid}"

            if zname == "tanli-dsh-v0.1.0.zip":
                dsh_readme = (dest_dir / "plugins/tanli/README.md").read_text(encoding="utf-8")
                assert "| tanli-preset-analyst |" in dsh_readme, "DSH README skill table missing tanli-preset-analyst row"

            # Pure stdlib isolated invocation with -S (site disabled) and clean offline env WITHOUT PYTHONPATH
            iso_cwd = OUT_DIR / "pkg_smoke_cwd" / zp.stem
            if iso_cwd.exists():
                shutil.rmtree(str(iso_cwd))
            iso_cwd.mkdir(parents=True, exist_ok=True)
            penv = clean_env(offline=True)
            penv.pop("PYTHONPATH", None)
            penv.pop("PYTHONHOME", None)
            cli_abs = in_pkg("src/preset_cli.py").resolve()

            rc_cat = run_proc([sys.executable, "-B", "-S", str(cli_abs), "catalog"], env=penv, cwd=str(iso_cwd), timeout=60, log_prefix=f"pkg_catalog_{zp.stem}")
            assert rc_cat["returncode"] == 0 and not rc_cat["timed_out"], f"{zname} catalog failed: {rc_cat['stderr_tail']}"
            cat_out = json.loads(rc_cat["stdout_text"].strip())
            assert cat_out.get("ok") is True and cat_out["counts"]["implemented"] == 21 and cat_out["counts"]["planned"] == 25
            assert set(cat_out["implemented_ids"]) == set(EXPECTED_IMPLEMENTED)

            csv_p = iso_cwd / "synthetic_offline_demo.csv"
            rows = ["sample_id,group,value_a,value_b"] + [f"S{i:02d},g{i % 2},{i * 0.5:.2f},{100 - i}" for i in range(16)]
            csv_p.write_text("\n".join(rows) + "\n", encoding="utf-8")
            in_json_p = iso_cwd / "preflight_inputs.json"
            in_json_p.write_text(json.dumps({"data_file": str(csv_p)}), encoding="utf-8")
            rc_pf = run_proc([sys.executable, "-B", "-S", str(cli_abs), "preflight", "--preset", "core.ingest_profile",
                              "--inputs", str(in_json_p)],
                             env=penv, cwd=str(iso_cwd), timeout=60, log_prefix=f"pkg_preflight_{zp.stem}")
            assert rc_pf["returncode"] == 0 and not rc_pf["timed_out"], f"{zname} preflight failed: {rc_pf['stderr_tail']}\n{rc_pf['stdout_tail']}"
            pf_out = json.loads(rc_pf["stdout_text"].strip())
            assert pf_out.get("ok") is True and pf_out.get("runnable") is True and pf_out.get("preset_status") == "implemented", f"{zname} preflight not ok: {pf_out}"

            offline_cli_results[zname] = {
                "skill_prefix_in_zip": prefix_dir, "system_python_S_flag_no_site_used": True,
                "catalog_rc": rc_cat["returncode"], "catalog_implemented_count": cat_out["counts"]["implemented"],
                "preflight_rc": rc_pf["returncode"], "preflight_ok": pf_out["ok"], "preflight_grade": pf_out["grade"],
            }

    assert len(offline_cli_results) == 4, f"expected 4 platform packages carrying new skill, got {sorted(offline_cli_results)}"
    return {
        "build_check_rc": r_check["returncode"], "build_rc": r_build["returncode"],
        "dist_zip_set_exact_6": zip_names, "check_git_safety_dist_rc": s_dist["returncode"], "check_git_safety_repo_rc": s_repo["returncode"],
        "zips_inspected": per_zip, "four_platform_stdlib_offline_cli_runs": offline_cli_results,
    }


def rec_e2e_four_real_cli_scenarios(ctx) -> dict:
    cfg = ctx["cfg"]
    out_dir = RUNNER_DIR / "outputs" / "e2e_scenarios"
    argv = [cfg["python_venv"], "-B", str(RUNNER_DIR / "scripts" / "run_e2e_scenarios.py"), "--out-dir", str(out_dir)]
    env = clean_env(offline=True, extra={"GNUPGHOME": str(cfg.get("gnupg_home") or (DATA_HOME / "gnupg-silva")), "TANLI_RUNNER_CONFIG": str(RUNNER_CFG_PATH)})
    r = run_proc(argv, env=env, cwd=str(REPO_ROOT), timeout=5400, log_prefix="e2e_four_scenarios_full_cli")
    summary_p = out_dir / "e2e_summary.json"
    assert summary_p.is_file(), f"e2e_summary.json missing after run rc={r['returncode']}: {r['stdout_tail']}\n{r['stderr_tail']}"
    doc = json.loads(summary_p.read_text(encoding="utf-8"))
    assert r["returncode"] == 0 and not r["timed_out"], f"E2E subprocess failed rc={r['returncode']} timed_out={r['timed_out']}: {doc}"
    assert doc.get("all_passed") is True and doc.get("partial_run") is False and len(doc.get("scenarios", [])) == 4
    assert all(s.get("passed") is True for s in doc["scenarios"])

    expected_sids = {"s1_qiime_full_chain", "s2_uvvis_eem_parafac", "s3_crossmodal_glm_gam_ml", "s4_bundle_isolated_return"}
    scen_by_id = {s["scenario_id"]: s for s in doc["scenarios"]}
    assert set(scen_by_id.keys()) == expected_sids, f"scenario IDs mismatch: {list(scen_by_id.keys())}"

    # Full jsonschema validation of root 3 JSONs per scenario + SPEC instances in one venv helper pass
    file_checks = []
    for sid in sorted(expected_sids):
        sdir = Path(scen_by_id[sid]["dir"])
        assert str(sdir.resolve()).startswith(str(out_dir.resolve())), "scenario dir not under official outputs/e2e_scenarios"
        file_checks.append([str(sdir / "evidence-bundle.json"), "evidence-bundle-v1"])
        file_checks.append([str(sdir / "review_report.json"), "review-report-v1"])
        file_checks.append([str(sdir / "provenance.json"), "provenance-bundle-v1"])
    vres = run_json_validator_via_venv(ctx["cfg"], {
        "schemas_dir": str(SCHEMAS_DIR), "spec_path": str(REPO_ROOT / "docs" / "DATA_PRESET_SPEC.md"),
        "file_checks": file_checks,
    }, "e2e_full_validation")
    assert vres["ok"], f"E2E root JSON schema validation failed: {json.dumps(vres.get('report') or vres, ensure_ascii=False)[:1500]}"
    assert vres["report"]["file_checks_ok"] == 12

    # Verify self-hashes of root review/provenance/evidence-related files with pure stdlib
    ensure_skill_src_path()
    import canonical as std_canonical
    for sid in sorted(expected_sids):
        sdir = Path(scen_by_id[sid]["dir"])
        rev = json.loads((sdir / "review_report.json").read_text(encoding="utf-8"))
        prov = json.loads((sdir / "provenance.json").read_text(encoding="utf-8"))
        eb = json.loads((sdir / "evidence-bundle.json").read_text(encoding="utf-8"))
        assert std_canonical.verify_self_hash(rev, "review_sha256"), f"review_sha256 invalid in {sid}"
        assert std_canonical.verify_self_hash(prov, "prov_bundle_sha256"), f"prov_bundle_sha256 invalid in {sid}"
        assert eb["review_outcome"] == rev["outcome"] and eb["run_id"] == rev["run_id"]
        assert rev["run_id"] == eb["run_id"] and eb.get("plan_sha256") == prov["activity"][next(iter(prov["activity"]))].get("tanli:planSha256")
        assert eb["provenance_ref"] == "provenance.json"
        assert rev["outcome"] in ("PASS", "WARN_HUMAN"), f"{sid} root review outcome prevents formal export: {rev['outcome']}"

    # Scenario 1 specific QIIME full chain checks from its scenario_manifest.json on disk
    s1_manifest_p = Path(scen_by_id["s1_qiime_full_chain"]["dir"]) / "scenario_manifest.json"
    s1m = json.loads(s1_manifest_p.read_text(encoding="utf-8"))
    assert s1m["independent_validate_level_max"] is True and s1m["independent_validate_count"] > 0
    assert s1m["qiime_chain_contract_checks"] and all(s1m["qiime_chain_contract_checks"].values()), f"s1 chain contract checks failed: {s1m.get('qiime_chain_contract_checks')}"
    assert s1m["independent_replay_provenance"]["passed"] is True
    rg = s1m["rarefied_chain_provenance_guard"]
    assert rg["cli_preflight_rc"] == 2 and "RAREFIED_TABLE_FOR_DA" in rg["block_codes"]
    s1_presets_in_steps = [st.get("preset_id") for st in s1m.get("steps", [])]
    for req_pid in ("seq.amplicon.raw_qc_denoise", "seq.amplicon.feature_qc", "seq.amplicon.diversity", "seq.amplicon.diff_abund"):
        assert req_pid in s1_presets_in_steps, f"s1 steps missing preset {req_pid}: {s1_presets_in_steps}"

    # Scenario 4 negative checks and bundle relocation hash identity
    s4_manifest_p = Path(scen_by_id["s4_bundle_isolated_return"]["dir"]) / "scenario_manifest.json"
    s4m = json.loads(s4_manifest_p.read_text(encoding="utf-8"))
    assert s4m["original_plan_sha256"] == s4m["relocated_plan_sha256"], "bundle relocation changed plan_sha256"
    nchecks = s4m.get("negative_checks") or []
    assert len(nchecks) >= 5 and all(n.get("passed") is True for n in nchecks), f"s4 negative checks incomplete: {nchecks}"
    codes_seen = {n.get("code") for n in nchecks}
    required_codes = {"HUMAN_APPROVAL_REQUIRED_OR_INVALID", "OUTPUT_HASH_MISMATCH", "PLAN_HASH_MISMATCH", "INPUT_CONTENT_CHANGED"}
    assert required_codes.issubset(codes_seen), f"s4 negative codes missing expected codes: need {required_codes}, got {codes_seen}"

    return {
        "e2e_subprocess_rc": r["returncode"], "e2e_summary_json": str(summary_p), "e2e_stdout_log": r["stdout_log"], "e2e_stderr_log": r["stderr_log"],
        "e2e_all_passed": doc["all_passed"], "e2e_partial_run": doc["partial_run"], "n_scenarios": len(doc["scenarios"]),
        "scenario_durations_s": {s["scenario_id"]: s.get("duration_s") for s in doc["scenarios"]},
        "jsonschema_validated_root_files_count": vres["report"]["file_checks_ok"],
        "s1_qiime_chain_contract_checks": s1m["qiime_chain_contract_checks"],
        "s1_independent_validate_level_max": s1m["independent_validate_level_max"], "s1_independent_validate_count": s1m["independent_validate_count"],
        "s1_independent_replay_provenance_passed": s1m["independent_replay_provenance"]["passed"],
        "s1_rarefied_guard_block_codes": rg["block_codes"],
        "s4_negative_checks": nchecks, "s4_relocated_plan_sha256_equals_original": True,
    }


def _ast_top_body_dumps(src_text: str):
    tree = ast.parse(src_text)
    return tree, [ast.dump(n, include_attributes=False) for n in tree.body]


def rec_boundary_baseline_ast_git_and_final_safety(ctx) -> dict:
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    changed = []
    unchanged = []
    missing = []
    checked_hash_count = 0
    for rel, info in sorted(baseline["files"].items()):
        if is_secret_filename(Path(rel).name):
            continue
        p = REPO_ROOT / rel
        if not p.is_file():
            missing.append(rel)
            continue
        h = sha256_file(p)
        checked_hash_count += 1
        if h != info["sha256"]:
            changed.append(rel)
        else:
            unchanged.append(rel)
    assert not missing, f"baseline files missing from worktree: {missing}"
    assert set(changed) == ALLOWED_MODIFIED_FILES, f"changed baseline files set != allowed 3: changed={changed}"
    for must_same in ("PaperMind/.gitignore", ".gitignore", "AGENTS.md", "README.md", "docs/OPEN_QUESTIONS.md"):
        if must_same in baseline["files"] and not is_secret_filename(Path(must_same).name):
            assert must_same in unchanged, f"protected baseline file changed: {must_same}"

    del_tracked = baseline.get("baseline_worktree_deleted_tracked", [])
    still_deleted = [rel for rel in del_tracked if not (REPO_ROOT / rel).exists()]
    assert len(still_deleted) == len(del_tracked), f"previously goal-start deleted tracked files were restored/changed: {[r for r in del_tracked if r not in still_deleted]}"

    # Git integrity: staged area empty, index SHA matches baseline, HEAD and branch ref unchanged
    env = clean_env(offline=True)
    g_cached = run_proc(["git", "diff", "--cached"], env=env, cwd=str(REPO_ROOT), timeout=60, log_prefix="git_diff_cached_final")
    assert g_cached["returncode"] == 0 and g_cached["stdout_text"] == "", f"staging area not empty: {g_cached['stdout_text'][:500]}"
    g_ls = subprocess.run(["git", "ls-files", "-s"], cwd=str(REPO_ROOT), capture_output=True, check=True)
    ls_sha = hashlib.sha256(g_ls.stdout).hexdigest()
    assert ls_sha == baseline["ls_files_stage_sha256"], "git ls-files -s index hash differs from baseline"
    head_now = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT)).decode().strip()
    branch_now = subprocess.check_output(["git", "symbolic-ref", "HEAD"], cwd=str(REPO_ROOT)).decode().strip()
    assert head_now == baseline["head_sha"], f"HEAD changed: {head_now} != {baseline['head_sha']}"
    assert branch_now == baseline["branch_ref"], f"branch ref changed: {branch_now} != {baseline['branch_ref']}"

    # AST diff guards on build_plugin.py and scripts/tests/test_build_plugin.py vs baseline_sources backups
    bp_base_p = BASELINE_SRC_DIR / "build_plugin.py"
    bt_base_p = BASELINE_SRC_DIR / "scripts__tests__test_build_plugin.py"
    assert bp_base_p.is_file() and bt_base_p.is_file(), "baseline source backups missing"
    bp_base_s, bp_cur_s = bp_base_p.read_text(encoding="utf-8"), (REPO_ROOT / "build_plugin.py").read_text(encoding="utf-8")
    tb_p, db_p = _ast_top_body_dumps(bp_base_s)
    tc_p, dc_p = _ast_top_body_dumps(bp_cur_s)
    assert len(tb_p.body) == len(tc_p.body), "build_plugin top-level node count changed"
    bp_changed_nodes = [(nb, nc) for nb, nc in zip(tb_p.body, tc_p.body) if ast.dump(nb, include_attributes=False) != ast.dump(nc, include_attributes=False)]
    assert len(bp_changed_nodes) == 1 and isinstance(bp_changed_nodes[0][0], ast.FunctionDef) and bp_changed_nodes[0][0].name == "build_dsh", f"build_plugin changed nodes outside build_dsh: {[type(n).__name__ for n, _ in bp_changed_nodes]}"
    # Also assert build_dsh change touches only the README table region
    f_dsh_cur = next(n for n in tc_p.body if isinstance(n, ast.FunctionDef) and n.name == "build_dsh")
    f_dsh_base = next(n for n in tb_p.body if isinstance(n, ast.FunctionDef) and n.name == "build_dsh")
    dsh_cur_lines = ast.get_source_segment(bp_cur_s, f_dsh_cur).splitlines()
    assert any('for m in suite["members"]' in l for l in dsh_cur_lines), "build_dsh does not iterate suite['members']"

    bt_base_s, bt_cur_s = bt_base_p.read_text(encoding="utf-8"), (REPO_ROOT / "scripts/tests/test_build_plugin.py").read_text(encoding="utf-8")
    tb_t, dc_t = _ast_top_body_dumps(bt_base_s)
    tc_t, dd_t = _ast_top_body_dumps(bt_cur_s)
    assert len(tb_t.body) == len(tc_t.body), "test_build_plugin top-level node count changed"
    changed_top_t = [(tb_t.body[i], tc_t.body[i]) for i in range(len(tb_t.body)) if ast.dump(tb_t.body[i], include_attributes=False) != ast.dump(tc_t.body[i], include_attributes=False)]
    allowed_changed_func_names = {"test_build_packages_whitelist_formats_and_determinism", "test_check_only_and_selective_host_cli"}
    for nb, nc in changed_top_t:
        if isinstance(nb, ast.FunctionDef):
            assert nb.name in allowed_changed_func_names, f"unexpected modified function in test_build_plugin.py: {nb.name}"
        elif isinstance(nb, ast.Assign):
            tgt_names = [t.id for t in nb.targets if isinstance(t, ast.Name)]
            assert tgt_names == ["EXPECTED_ZIP_NAMES"], f"unexpected modified top-level assignment in test_build_plugin.py: {tgt_names}"
        else:
            raise AssertionError(f"unexpected modified top-level node type in test_build_plugin.py: {type(nb).__name__}")

    # Explicit byte-identical source segment guards for all security/symlink/dotenv/link/protected tests & helpers
    fb_map = {n.name: n for n in tb_t.body if isinstance(n, ast.FunctionDef)}
    fc_map = {n.name: n for n in tc_t.body if isinstance(n, ast.FunctionDef)}
    must_unchanged_funcs = [
        "_assert_clean_release_entries", "test_mini_parser_matches_load_suite", "test_check_sources_clean",
        "test_check_sources_rejects_dotenv_even_before_file_read", "test_check_sources_requires_declared_runtime_files_in_whitelist",
        "test_build_refuses_symlink_like_escape", "_relative_link_target", "test_source_public_markdown_links_resolve",
        "test_links_inside_release_packages_resolve",
    ]
    for fn in must_unchanged_funcs:
        assert fn in fb_map and fn in fc_map, f"protected test/function missing: {fn}"
        seg_b = ast.get_source_segment(bt_base_s, fb_map[fn])
        seg_c = ast.get_source_segment(bt_cur_s, fc_map[fn])
        assert seg_b == seg_c and seg_b is not None, f"protected security test source segment changed: {fn}"

    # suite.yaml checks: mini parser and PyYAML load_suite agreement + flat additions + originals untouched
    spec_bp = importlib.util.spec_from_file_location("tanli_build_plugin_ro", str(REPO_ROOT / "build_plugin.py"))
    bp_mod = importlib.util.module_from_spec(spec_bp)
    spec_bp.loader.exec_module(bp_mod)
    base_suite_text = (BASELINE_SRC_DIR / "suite.yaml").read_text(encoding="utf-8")
    cur_suite_text = (REPO_ROOT / "suite.yaml").read_text(encoding="utf-8")
    base_mini = bp_mod._mini_parse_suite(base_suite_text)
    cur_mini = bp_mod._mini_parse_suite(cur_suite_text)

    helper_dir = OUT_DIR / "_helpers"
    helper_dir.mkdir(parents=True, exist_ok=True)
    bp_yaml_tmp = helper_dir / "baseline_suite_copy.yaml"
    bp_yaml_tmp.write_text(base_suite_text, encoding="utf-8")
    ycode = (
        "import json, yaml, sys; from pathlib import Path\n"
        "a = yaml.safe_load(Path(sys.argv[1]).read_text(encoding='utf-8'))\n"
        "b = yaml.safe_load(Path(sys.argv[2]).read_text(encoding='utf-8'))\n"
        "print(json.dumps({'base': a, 'cur': b}, ensure_ascii=False))\n"
    )
    yp = run_proc([ctx["cfg"]["python_venv"], "-B", "-c", ycode, str(bp_yaml_tmp), str(REPO_ROOT / "suite.yaml")],
                  env=clean_env(offline=True), cwd=str(REPO_ROOT), timeout=60, log_prefix="suite_yaml_pyyaml_check")
    assert yp["returncode"] == 0, f"PyYAML parse failed: {yp['stderr_tail']}"
    yres = json.loads(yp["stdout_text"])
    assert yres["base"] == base_mini and yres["cur"] == cur_mini, "mini parser and PyYAML parse results differ"

    assert cur_mini["suite"] == base_mini["suite"] and cur_mini["suite"]["version"] == "0.1.0"
    assert cur_mini.get("build") == base_mini.get("build")
    bm_members, cm_members = base_mini["members"], cur_mini["members"]
    assert cm_members[:len(bm_members)] == bm_members and len(cm_members) == len(bm_members) + 1
    new_m = cm_members[-1]
    assert new_m["name"] == "tanli-preset-analyst" and new_m["path"] == "skills/tanli-preset-analyst" and new_m["version"] == "0.1.0"
    for k, v in new_m.items():
        assert isinstance(v, (str, int, float, bool)) or (isinstance(v, list) and all(isinstance(x, (str, int, float, bool)) for x in v)), f"suite member field {k} not flat scalar/inline list"

    b_sp, c_sp = base_mini.get("standalone_projects", []), cur_mini.get("standalone_projects", [])
    assert c_sp[:len(b_sp)] == b_sp and len(c_sp) == len(b_sp) + 1
    n_sp = c_sp[-1]
    assert n_sp.get("name") == "preset-runner" and n_sp.get("packaged") is False and n_sp.get("path") == "preset-runner"
    for k, v in n_sp.items():
        assert isinstance(v, (str, int, float, bool)), f"standalone_projects field not scalar: {k}={v}"

    # Final check_git_safety.py repo AFTER everything else in verify_goal (contract criterion 5)
    s_final = run_proc([sys.executable, "-B", "scripts/check_git_safety.py", "repo"], env=clean_env(offline=True), cwd=str(REPO_ROOT), timeout=180, log_prefix="check_git_safety_repo_final")
    assert s_final["returncode"] == 0, f"final check_git_safety.py repo failed: {s_final['stdout_tail']}\n{s_final['stderr_tail']}"

    return {
        "baseline_files_hashed_checked": checked_hash_count, "baseline_unchanged_count": len(unchanged),
        "changed_files_exact_allowed_3": sorted(changed), "missing_baseline_files": 0,
        "preexisting_deleted_tracked_unchanged_count": len(del_tracked),
        "git_staged_diff_empty": True, "git_index_ls_files_sha256_matches_baseline": True,
        "git_head_matches_baseline": head_now, "git_branch_ref_matches_baseline": branch_now,
        "ast_guard_build_plugin_only_build_dsh_changed": True, "ast_guard_test_build_plugin_security_funcs_byte_identical_count": len(must_unchanged_funcs),
        "suite_mini_equals_pyyaml_and_flat_originals_untouched": True, "suite_version": cur_mini["suite"]["version"],
        "final_check_git_safety_repo_rc": s_final["returncode"], "final_check_git_safety_repo_log": s_final["stdout_log"],
    }


RECORD_SPECS = [
    ("docs_structure_and_content", rec_docs_structure_and_content, "contract (1)"),
    ("spec_three_way_and_planned_cli", rec_spec_three_way_and_planned_cli, "contract (1)"),
    ("env_uv_lock_frozen_offline", rec_env_uv_lock_frozen_offline, "contract (3)"),
    ("env_conda_locks_and_qiime_purity", rec_env_conda_locks_and_qiime_purity, "contract (3)"),
    ("env_r_library_by_prefix", rec_env_r_library_by_prefix, "contract (3)"),
    ("env_silva_gpg_sklearn_fixture", rec_env_silva_gpg_sklearn_fixture, "contract (2)(3)"),
    ("env_qiime_cli_contract_matches_help", rec_env_qiime_cli_contract_matches_help, "contract (3)"),
    ("skill_offline_pytest_and_coverage", rec_skill_offline_pytest_and_coverage, "contract (2)(4a)"),
    ("live_smoke_connectors_online", rec_live_smoke_connectors_online, "contract (2)"),
    ("evolution_three_scenarios", rec_evolution_three_scenarios, "contract (4d)"),
    ("runner_offline_pytest_and_qiime_cli", rec_runner_offline_pytest_and_qiime_cli, "contract (4b)"),
    ("existing_suites_pytest", rec_existing_suites_pytest, "contract (4e)"),
    ("build_zips_and_package_offline", rec_build_zips_and_package_offline, "contract (4e)"),
    ("e2e_four_real_cli_scenarios", rec_e2e_four_real_cli_scenarios, "contract (4c)"),
    ("boundary_baseline_ast_git_and_final_safety", rec_boundary_baseline_ast_git_and_final_safety, "contract (5)"),
]


def atomic_write_summary(doc: dict) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = OUT_DIR / f".summary.json.tmp.{os.getpid()}"
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(SUMMARY_PATH))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Verify TANLI preset-analyst goal contract end-to-end (pure stdlib outer script)")
    parser.add_argument("--only", default="", help="Developer debugging only: comma-separated record names to run (marks partial_run=true)")
    parser.add_argument("--skip", default="", help="Developer debugging only: comma-separated record names to skip (marks partial_run=true)")
    args = parser.parse_args(argv)

    os.chdir(str(REPO_ROOT))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    only_set = {x.strip() for x in args.only.split(",") if x.strip()}
    skip_set = {x.strip() for x in args.skip.split(",") if x.strip()}
    known_names = {s[0] for s in RECORD_SPECS}
    for unknown in (only_set | skip_set) - known_names:
        raise SystemExit(f"Unknown record name(s) in filter: {sorted(unknown - known_names)}; known={sorted(known_names)}")

    partial_run = bool(only_set or skip_set)
    selected_specs = [s for s in RECORD_SPECS if (not only_set or s[0] in only_set) and (s[0] not in skip_set)]

    ctx = {"cfg": load_runner_cfg(), "started_at": utc_now()}
    doc = {
        "schema_version": "goal-verification-summary/v1",
        "started_at": ctx["started_at"],
        "partial_run": partial_run,
        "selected_filter_only": sorted(only_set),
        "selected_filter_skip": sorted(skip_set),
        "expected_total_records_for_complete_run": len(RECORD_SPECS),
        "all_record_names_for_complete_run": [s[0] for s in RECORD_SPECS],
        "records": [],
        "all_passed": False,
    }
    atomic_write_summary(doc)

    t_all = time.monotonic()
    for idx, (name, fn, crit) in enumerate(selected_specs, 1):
        t0 = time.monotonic()
        print(f"[verify_goal] ({idx}/{len(selected_specs)}) START {name} [{crit}] at {utc_now()}", flush=True)
        try:
            ret = fn(ctx)
            passed_flag = bool(ret.get("passed", True))
            rec = dict(ret)
            rec["name"] = name
            rec["criterion"] = crit
            rec["passed"] = passed_flag
            if not passed_flag and "error" not in rec:
                rec["error"] = "record returned passed=false"
        except Exception as exc:
            rec = {
                "name": name, "criterion": crit, "passed": False,
                "error": f"{type(exc).__name__}: {str(exc)[:2000]}",
                "traceback_tail": traceback.format_exc()[-4000:],
            }
        rec["duration_s"] = round(time.monotonic() - t0, 3)
        doc["records"].append(rec)
        doc["elapsed_s_so_far"] = round(time.monotonic() - t_all, 3)
        doc["all_passed"] = (not partial_run) and len(doc["records"]) == len(RECORD_SPECS) and all(r.get("passed") is True for r in doc["records"])
        atomic_write_summary(doc)
        status_s = "PASSED" if rec["passed"] else "FAILED"
        print(f"[verify_goal] ({idx}/{len(selected_specs)}) {status_s} {name} in {rec['duration_s']}s" + ("" if rec["passed"] else f" error={rec.get('error')}"), flush=True)

    doc["elapsed_s_total"] = round(time.monotonic() - t_all, 3)
    doc["finished_at"] = utc_now()
    doc["records_executed_count"] = len(doc["records"])
    doc["all_passed"] = (not partial_run) and len(doc["records"]) == len(RECORD_SPECS) and all(r.get("passed") is True for r in doc["records"])
    doc["summary_path"] = str(SUMMARY_PATH)
    atomic_write_summary(doc)
    print(f"[verify_goal] DONE all_passed={doc['all_passed']} partial_run={partial_run} records={len(doc['records'])} elapsed_s={doc['elapsed_s_total']} summary={SUMMARY_PATH}", flush=True)
    return 0 if doc["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
