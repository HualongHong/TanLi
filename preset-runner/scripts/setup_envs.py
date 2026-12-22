#!/usr/bin/env python3
"""Provision external runtimes for tanli-preset-analyst (stdlib only, zero import side effects).

All prefixes, caches, micromamba root, rc files and GnuPG home live outside the Git repository.
The official QIIME 2 conda prefix is created verbatim from the pinned distribution YAML and is
never mutated afterwards (no extra pip/conda installs into it).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

HOME = Path.home()
DATA_HOME = HOME / ".local/share/tanli-preset-analyst"
CACHE_HOME = HOME / ".cache/tanli-preset-analyst"
TOOLS_DIR = DATA_HOME / "tools" / "micromamba"
MICROMAMBA_BIN = TOOLS_DIR / "bin" / "micromamba"
MAMBA_ROOT = DATA_HOME / "micromamba-root"
PKGS_CACHE = CACHE_HOME / "conda-pkgs"
UV_CACHE = CACHE_HOME / "uv-cache"
CONFIG_DIR = DATA_HOME / "config"
RC_FILE = CONFIG_DIR / "micromamba.rc"
CACHE_FILES = CACHE_HOME / "downloads"
ENVS_DIR = DATA_HOME / "envs"
QIIME_PREFIX = ENVS_DIR / "qiime2-2026.10"
R45_EXTRA_PREFIX = ENVS_DIR / "r45-extra"
R45_STATS_PREFIX = ENVS_DIR / "r45-stats"
R45_MS_PREFIX = ENVS_DIR / "r45-ms"
VENV_DIR = DATA_HOME / "venvs" / "py312"
GNUPGHOME_SILVA = DATA_HOME / "gnupg-silva"

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER_DIR = REPO_ROOT / "preset-runner"
ENV_LOCK_DIR = RUNNER_DIR / "envs"

QIIME_COMMIT = "ed5d059310b881200166fd234d048a4332046ae3"
QIIME_YAML_URL = (
    f"https://raw.githubusercontent.com/qiime2/distributions/{QIIME_COMMIT}/"
    "2026.10/qiime2/released/rachis-qiime2-linux-64-conda.yml"
)
QIIME_YAML_SHA256 = "6bcf2466c1ecde6669cf00e82511a4d3eae696be058ebf3961a5ca30b7199125"
QIIME_YAML_MIRRORS = [
    f"https://fastly.jsdelivr.net/gh/qiime2/distributions@{QIIME_COMMIT}/2026.10/qiime2/released/rachis-qiime2-linux-64-conda.yml",
    f"https://cdn.jsdelivr.net/gh/qiime2/distributions@{QIIME_COMMIT}/2026.10/qiime2/released/rachis-qiime2-linux-64-conda.yml",
    QIIME_YAML_URL,
]
QIIME_CHANNEL = "https://packages.qiime2.org/qiime2/2026.10/qiime2/released"
MICROMAMBA_VERSION = "2.10.0"
MICROMAMBA_TARBALL_NAME = f"micromamba-{MICROMAMBA_VERSION}-0.tar.bz2"
MICROMAMBA_TARBALL_URL = f"https://conda.anaconda.org/conda-forge/linux-64/{MICROMAMBA_TARBALL_NAME}"
CONDA_FORGE_REPODATA = "https://conda.anaconda.org/conda-forge/linux-64/repodata.json"

ACTIONS_TO_PROBE = [
    ("tools", "validate"), ("tools", "peek"), ("tools", "export"), ("tools", "extract"),
    ("tools", "replay-provenance"), ("tools", "replay-citations"),
    ("tools", "annotation-list"), ("tools", "signature-verify"),
    ("tools", "import"), ("tools", "import"), ("demux", "summarize"),
    ("cutadapt", "trim-paired"), ("cutadapt", "trim-single"),
    ("dada2", "denoise-paired"), ("dada2", "denoise-single"),
    ("feature-table", "summarize"), ("feature-table", "filter-features"),
    ("feature-table", "filter-samples"), ("feature-table", "rarefy"),
    ("feature-classifier", "classify-sklearn"),
    ("feature-classifier", "classify-consensus-vsearch"),
    ("feature-classifier", "fit-classifier-naive-bayes"),
    ("feature-classifier", "extract-reads"),
    ("taxa", "barplot"), ("taxa", "filter-table"), ("taxa", "filter-seqs"),
    ("quality-control", "decontam-identify"), ("quality-control", "exclude-seqs"),
    ("quality-control", "filter-reads"), ("quality-filter", "q-score"),
    ("phylogeny", "align-to-tree-mafft-fasttree"),
    ("diversity", "core-metrics-phylogenetic"), ("diversity", "core-metrics"),
    ("diversity", "alpha"), ("diversity", "beta"),
    ("diversity", "alpha-group-significance"), ("diversity", "beta-group-significance"),
    ("diversity", "adonis"), ("diversity", "alpha-rarefaction"),
    ("composition", "ancombc2"), ("composition", "tabulate"), ("composition", "da-barplot"),
    ("metadata", "tabulate"),
]

QIIME_ENV_R_PACKAGES = ["mgcv", "vegan", "ANCOMBC", "decontam", "jsonlite"]
R_EXTRA_SINGLE_PACKAGES = [
    "lavaan", "DHARMa", "piecewiseSEM", "lme4", "jsonlite", "ALDEx2", "xcms", "mzR",
]
R_STATS_PACKAGES = ["lavaan", "DHARMa", "piecewiseSEM", "lme4", "jsonlite"]
R_MS_PACKAGES = ["jsonlite", "ALDEx2", "xcms", "mzR"]


def log(msg: str) -> None:
    print(f"[setup_envs {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path, retries: int = 5, timeout: int = 180) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        log(f"reuse cached {dest} ({dest.stat().st_size} bytes)")
        return dest
    tmp = dest.with_name(dest.name + ".part")
    for attempt in range(1, retries + 1):
        try:
            if tmp.exists():
                tmp.unlink()
            run_cmd(
                ["curl", "-fL", "-sS", "--connect-timeout", "15", "--max-time", str(timeout),
                 "--speed-limit", "10240", "--speed-time", "40",
                 "-A", "TanLi-Preset-Analyst-Setup/0.1", "-o", str(tmp), url],
                timeout=timeout + 30,
            )
            if not tmp.is_file() or tmp.stat().st_size == 0:
                raise RuntimeError(f"empty download from {url}")
            tmp.replace(dest)
            log(f"downloaded {url} -> {dest} ({dest.stat().st_size} bytes)")
            return dest
        except Exception as exc:
            if tmp.exists():
                tmp.unlink()
            log(f"download attempt {attempt}/{retries} failed for {url}: {str(exc)[-300:]}")
            if attempt == retries:
                raise
            time.sleep(min(20, 2 * attempt))


def download_pinned_yaml(dest: Path) -> tuple[Path, str]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and sha256_file(dest) == QIIME_YAML_SHA256:
        return dest, "existing-verified-cache"
    tmp = dest.with_name(dest.name + ".part")
    for url in QIIME_YAML_MIRRORS:
        try:
            if tmp.exists():
                tmp.unlink()
            run_cmd(["curl", "-fL", "-sS", "--connect-timeout", "10", "--max-time", "45", "-o", str(tmp), url], timeout=60)
            got_sha = sha256_file(tmp)
            if got_sha != QIIME_YAML_SHA256 or tmp.stat().st_size != 14312:
                raise RuntimeError(f"pinned YAML sha256/size mismatch from {url}: {got_sha}, {tmp.stat().st_size}")
            tmp.replace(dest)
            log(f"pinned official YAML verified sha256={got_sha} via {url}")
            return dest, url
        except Exception as exc:
            log(f"pinned YAML source {url} failed: {str(exc)[-200:]}")
    raise RuntimeError("could not fetch pinned official QIIME YAML with matching SHA-256 from any source")


def mamba_base_cmd() -> list[str]:
    return [
        str(MICROMAMBA_BIN),
        "-r", str(MAMBA_ROOT),
        "--rc-file", str(RC_FILE),
    ]


def mamba_env() -> dict[str, str]:
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(HOME),
        "MAMBA_ROOT_PREFIX": str(MAMBA_ROOT),
        "MAMBA_RC_FILES": str(RC_FILE),
        "MAMBA_PKGS_DIRS": str(PKGS_CACHE),
        "CONDA_PKGS_DIRS": str(PKGS_CACHE),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    return env


def run_cmd(argv: list[str], *, env: dict | None = None, cwd: Path | None = None,
            timeout: int | None = 3600, log_path: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    log(f"RUN: {' '.join(str(a) for a in argv[:12])}{' ...' if len(argv) > 12 else ''}")
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("ab") as lf:
            lf.write(f"\n=== CMD {time.strftime('%F %T')}: {' '.join(str(a) for a in argv)} ===\n".encode())
            lf.flush()
            proc = subprocess.run(
                [str(a) for a in argv], env=env, cwd=str(cwd) if cwd else None,
                stdout=lf, stderr=subprocess.STDOUT, timeout=timeout, check=False,
            )
        if check and proc.returncode != 0:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
            raise RuntimeError(f"command failed rc={proc.returncode}: {argv[:6]}\n{tail}")
        return proc
    proc = subprocess.run(
        [str(a) for a in argv], env=env, cwd=str(cwd) if cwd else None,
        capture_output=True, text=True, timeout=timeout, check=False,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"command failed rc={proc.returncode}: {argv[:6]}\n"
            f"stdout tail:\n{proc.stdout[-3000:]}\nstderr tail:\n{proc.stderr[-3000:]}"
        )
    return proc


def bootstrap_micromamba() -> None:
    MICROMAMBA_BIN.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    PKGS_CACHE.mkdir(parents=True, exist_ok=True)
    CACHE_FILES.mkdir(parents=True, exist_ok=True)
    if MICROMAMBA_BIN.is_file() and os.access(MICROMAMBA_BIN, os.X_OK):
        log(f"micromamba already present: {MICROMAMBA_BIN}")
    else:
        import bz2
        bz2_dest = CACHE_FILES / "conda-forge-linux64-repodata.json.bz2"
        if not (bz2_dest.is_file() and bz2_dest.stat().st_size > 10000000):
            run_cmd(["curl", "-fL", "--retry", "3", "-o", str(bz2_dest), CONDA_FORGE_REPODATA + ".bz2"], timeout=600)
        with bz2.open(bz2_dest, "rb") as bf:
            repodata = json.loads(bf.read().decode("utf-8"))
        entry = (repodata.get("packages") or {}).get(MICROMAMBA_TARBALL_NAME)
        if not entry:
            raise RuntimeError(f"{MICROMAMBA_TARBALL_NAME} not in conda-forge repodata packages")
        expected_sha = entry["sha256"]
        tb_path = download(MICROMAMBA_TARBALL_URL, CACHE_FILES / MICROMAMBA_TARBALL_NAME, timeout=300)
        actual_sha = sha256_file(tb_path)
        if actual_sha != expected_sha:
            raise RuntimeError(f"micromamba sha256 mismatch: {actual_sha} != {expected_sha}")
        with tarfile.open(tb_path, "r:bz2") as tf:
            member = tf.getmember("bin/micromamba")
            if not member.isfile() or member.issym() or member.islnk():
                raise RuntimeError("refusing non-regular bin/micromamba member")
            src = tf.extractfile(member)
            assert src is not None
            data = src.read()
        MICROMAMBA_BIN.write_bytes(data)
        MICROMAMBA_BIN.chmod(0o755)
        log(f"micromamba verified sha256={actual_sha} installed to {MICROMAMBA_BIN}")

    rc_lines = [
        "channels:",
        f"  - {QIIME_CHANNEL}",
        "  - conda-forge",
        "  - bioconda",
        "channel_priority: flexible",
        "repodata_fns:",
        "  - repodata.json",
        "pkgs_dirs:",
        f"  - {PKGS_CACHE}",
        "ssl_verify: true",
        "always_yes: true",
        "remote_connect_timeout_secs: 30.0",
        "remote_read_timeout_secs: 180.0",
        "remote_max_retries: 5",
    ]
    RC_FILE.write_text("\n".join(rc_lines) + "\n", encoding="utf-8")
    proc = run_cmd(mamba_base_cmd() + ["--version"], env=mamba_env(), check=True)
    log(f"micromamba version output: {proc.stdout.strip()}")

    yaml_path, yaml_fetched_from = download_pinned_yaml(CACHE_FILES / "rachis-qiime2-linux-64-conda.yml")
    yaml_bytes = yaml_path.read_bytes()
    manifest_path = ENV_LOCK_DIR / "environment_manifest.json"
    ENV_LOCK_DIR.mkdir(parents=True, exist_ok=True)
    manifest = {}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.update({
        "qiime_yaml_url": QIIME_YAML_URL,
        "qiime_yaml_fetched_from": yaml_fetched_from,
        "qiime_commit": QIIME_COMMIT,
        "qiime_yaml_sha256": sha256_bytes(yaml_bytes),
        "qiime_yaml_size": len(yaml_bytes),
        "micromamba_version": MICROMAMBA_VERSION,
        "micromamba_tarball_sha256": sha256_file(CACHE_FILES / MICROMAMBA_TARBALL_NAME),
        "micromamba_rc": rc_lines,
    })
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def create_qiime() -> None:
    yaml_path = CACHE_FILES / "rachis-qiime2-linux-64-conda.yml"
    if (QIIME_PREFIX / "conda-meta" / "history").is_file() and (QIIME_PREFIX / "bin" / "qiime").is_file():
        log(f"QIIME prefix already exists: {QIIME_PREFIX}; verifying qiime info")
    else:
        log_path = CACHE_HOME / "logs" / "create_qiime.log"
        run_cmd(
            mamba_base_cmd() + ["create", "-y", "-p", str(QIIME_PREFIX), "-f", str(yaml_path)],
            env=mamba_env(), timeout=5400, log_path=log_path,
        )
    verify_qiime_info()


def conda_run_env(prefix: Path) -> dict[str, str]:
    env = {
        "PATH": f"{prefix}/bin:/usr/bin:/bin",
        "HOME": str(HOME),
        "CONDA_PREFIX": str(prefix),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "OMP_NUM_THREADS": "4",
        "OPENBLAS_NUM_THREADS": "4",
        "MKL_NUM_THREADS": "4",
        "NUMEXPR_NUM_THREADS": "4",
        "MPLBACKEND": "Agg",
    }
    return env


def verify_qiime_info() -> dict:
    proc = run_cmd(
        [str(QIIME_PREFIX / "bin" / "qiime"), "info"],
        env=conda_run_env(QIIME_PREFIX), timeout=180, check=True,
    )
    out_path = CONFIG_DIR / "qiime_info.txt"
    out_path.write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr, encoding="utf-8")
    log("qiime info succeeded:\n" + proc.stdout[:1500])
    return {"stdout": proc.stdout, "stderr": proc.stderr}


def create_r_env_at(prefix: Path, specs: list[str], channel_priority: str, label: str) -> None:
    log_path = CACHE_HOME / "logs" / f"create_{label}.log"
    rc_text = RC_FILE.read_text(encoding="utf-8").replace("channel_priority: flexible", f"channel_priority: {channel_priority}")
    rc_lines = rc_text.splitlines()
    idx = rc_lines.index("channels:")
    ch_end = idx + 1
    while ch_end < len(rc_lines) and rc_lines[ch_end].startswith("  - "):
        ch_end += 1
    rc_lines[idx:ch_end] = ["channels:", "  - conda-forge", "  - bioconda"]
    variant_rc = CONFIG_DIR / f"micromamba-{label}.rc"
    variant_rc.write_text("\n".join(rc_lines) + "\n", encoding="utf-8")
    env = mamba_env()
    env["MAMBA_RC_FILES"] = str(variant_rc)
    cmd = [
        str(MICROMAMBA_BIN), "-r", str(MAMBA_ROOT), "--rc-file", str(variant_rc),
        "create", "-y", "-p", str(prefix),
        "-c", "conda-forge", "-c", "bioconda",
        *specs,
    ]
    run_cmd(cmd, env=env, timeout=3600, log_path=log_path)


def create_r_extra() -> None:
    single_specs = [
        "r-base=4.5", "r-jsonlite", "r-lavaan", "r-dharma", "r-piecewisesem", "r-lme4",
        "bioconductor-aldex2", "bioconductor-xcms",
    ]
    layout_path = CONFIG_DIR / "r_env_layout.json"
    if layout_path.exists() and R45_EXTRA_PREFIX.joinpath("bin/Rscript").is_file():
        layout = json.loads(layout_path.read_text(encoding="utf-8"))
        log(f"R extra layout already exists: {layout}")
        return
    for prio in ("flexible", "strict"):
        try:
            create_r_env_at(R45_EXTRA_PREFIX, single_specs, prio, f"r45_extra_{prio}")
            layout = {"mode": "single", "prefixes": {"r45-extra": str(R45_EXTRA_PREFIX)}}
            layout_path.write_text(json.dumps(layout, indent=2) + "\n", encoding="utf-8")
            log("R extra single-prefix environment created")
            return
        except Exception as exc:
            log(f"single R extra solve failed ({prio}): {str(exc)[-600:]}")
    stats_specs = ["r-base=4.5", "r-jsonlite", "r-lavaan", "r-dharma", "r-piecewisesem", "r-lme4"]
    ms_specs = ["r-base=4.5", "r-jsonlite", "bioconductor-aldex2", "bioconductor-xcms"]
    create_r_env_at(R45_STATS_PREFIX, stats_specs, "flexible", "r45_stats")
    create_r_env_at(R45_MS_PREFIX, ms_specs, "flexible", "r45_ms")
    layout = {
        "mode": "split",
        "prefixes": {"r45-stats": str(R45_STATS_PREFIX), "r45-ms": str(R45_MS_PREFIX)},
    }
    layout_path.write_text(json.dumps(layout, indent=2) + "\n", encoding="utf-8")
    log("R extra split environments created")


def get_r_layout() -> dict:
    p = CONFIG_DIR / "r_env_layout.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"mode": "single", "prefixes": {"r45-extra": str(R45_EXTRA_PREFIX)}}


def uv_bin() -> str:
    found = shutil.which("uv", path=str(HOME / ".local/bin") + ":/usr/bin:/bin")
    if not found:
        cand = HOME / ".local/bin/uv"
        if cand.is_file():
            return str(cand)
        raise RuntimeError("uv binary not found")
    return found


def uv_sync() -> None:
    env = dict(os.environ)
    for k in list(env):
        if "API_KEY" in k or "TOKEN" in k or "SECRET" in k:
            env.pop(k, None)
    env["UV_PROJECT_ENVIRONMENT"] = str(VENV_DIR)
    env["UV_CACHE_DIR"] = str(UV_CACHE)
    env["UV_PYTHON"] = "3.12"
    env["UV_PYTHON_DOWNLOADS"] = "never"
    if not (RUNNER_DIR / "uv.lock").is_file():
        run_cmd([uv_bin(), "lock", "--project", str(RUNNER_DIR)], env=env, cwd=RUNNER_DIR, timeout=1200)
    run_cmd([uv_bin(), "sync", "--frozen", "--project", str(RUNNER_DIR)], env=env, cwd=RUNNER_DIR, timeout=1800)
    run_cmd([uv_bin(), "sync", "--frozen", "--offline", "--project", str(RUNNER_DIR)], env=env, cwd=RUNNER_DIR, timeout=600)
    log(f"uv venv ready at {VENV_DIR} (frozen + offline sync verified)")


def export_conda_lock(prefix: Path, lock_name: str) -> dict:
    meta_dir = prefix / "conda-meta"
    pkgs = []
    for jf in sorted(meta_dir.glob("*.json")):
        if jf.name == "history":
            continue
        rec = json.loads(jf.read_text(encoding="utf-8"))
        pkgs.append({
            "name": rec.get("name"),
            "version": rec.get("version"),
            "build": rec.get("build"),
            "subdir": rec.get("subdir"),
            "url": rec.get("url"),
            "sha256": rec.get("sha256"),
            "md5": rec.get("md5"),
        })
    pkgs.sort(key=lambda p: (str(p["name"]), str(p["version"])))
    ENV_LOCK_DIR.mkdir(parents=True, exist_ok=True)
    out = ENV_LOCK_DIR / f"{lock_name}.lock.json"
    out.write_text(json.dumps({"prefix_name": lock_name, "package_count": len(pkgs), "packages": pkgs}, indent=2) + "\n", encoding="utf-8")
    log(f"wrote {out} with {len(pkgs)} packages")
    return {"lock_file": str(out.relative_to(REPO_ROOT)), "package_count": len(pkgs)}


def export_all_locks() -> None:
    manifest_path = ENV_LOCK_DIR / "environment_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    locks = {"qiime2": export_conda_lock(QIIME_PREFIX, "qiime2-2026.10")}
    layout = get_r_layout()
    for name, prefix_s in layout["prefixes"].items():
        locks[name] = export_conda_lock(Path(prefix_s), name)
    manifest["conda_locks"] = locks
    manifest["r_env_layout"] = layout
    if (RUNNER_DIR / "uv.lock").is_file():
        manifest["uv_lock_sha256"] = sha256_file(RUNNER_DIR / "uv.lock")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def check_r_library(rscript: Path, prefix: Path, pkgs: list[str]) -> dict:
    code = (
        "pkgs <- c(" + ",".join(json.dumps(p) for p in pkgs) + "); "
        "for (p in pkgs) { suppressPackageStartupMessages(library(p, character.only=TRUE)); "
        "cat(p, as.character(packageVersion(p)), '\\n') }"
    )
    env = conda_run_env(prefix)
    proc = run_cmd([str(rscript), "--vanilla", "-e", code], env=env, timeout=600, check=True)
    log(f"R library check passed ({prefix}): {proc.stdout.strip()!r}")
    return {"rscript": str(rscript), "packages": pkgs, "stdout": proc.stdout, "returncode": proc.returncode}


def verify_locks_current() -> dict:
    manifest = json.loads((ENV_LOCK_DIR / "environment_manifest.json").read_text(encoding="utf-8"))
    results = {}
    layout = manifest.get("r_env_layout") or get_r_layout()
    prefix_map = {"qiime2": QIIME_PREFIX}
    for name, p in layout["prefixes"].items():
        prefix_map[name] = Path(p)
    for key, info in manifest["conda_locks"].items():
        lock_data = json.loads((REPO_ROOT / info["lock_file"]).read_text(encoding="utf-8"))
        prefix = prefix_map[key]
        current = {}
        for jf in (prefix / "conda-meta").glob("*.json"):
            if jf.name == "history":
                continue
            rec = json.loads(jf.read_text(encoding="utf-8"))
            current[rec["name"]] = (rec.get("version"), rec.get("build"), rec.get("sha256"))
        expected = {p["name"]: (p["version"], p["build"], p["sha256"]) for p in lock_data["packages"]}
        missing = sorted(set(expected) - set(current))
        extra = sorted(set(current) - set(expected))
        changed = sorted(k for k in expected if k in current and expected[k] != current[k])
        ok = not missing and not extra and not changed
        results[key] = {
            "ok": ok, "expected_count": len(expected), "current_count": len(current),
            "missing": missing[:10], "extra": extra[:10], "changed": changed[:10],
        }
        if not ok:
            raise RuntimeError(f"conda lock mismatch for {key}: {results[key]}")
    log("all conda lock files match live conda-meta")
    return results


def probe_r_library_groups() -> dict:
    q_rscript = QIIME_PREFIX / "bin" / "Rscript"
    q_res = check_r_library(q_rscript, QIIME_PREFIX, QIIME_ENV_R_PACKAGES)
    layout = get_r_layout()
    ext_res = []
    if layout["mode"] == "single":
        p = Path(layout["prefixes"]["r45-extra"])
        ext_res.append(check_r_library(p / "bin/Rscript", p, R_EXTRA_SINGLE_PACKAGES))
    else:
        ps = Path(layout["prefixes"]["r45-stats"])
        pm = Path(layout["prefixes"]["r45-ms"])
        ext_res.append(check_r_library(ps / "bin/Rscript", ps, R_STATS_PACKAGES))
        ext_res.append(check_r_library(pm / "bin/Rscript", pm, R_MS_PACKAGES))
    return {"qiime_r": q_res, "extra_r": ext_res, "layout": layout}


def probe_r_api() -> dict:
    layout = get_r_layout()
    probe_path = CONFIG_DIR / "r_api_probe.json"
    r_code = r'''
out <- list()
out$R_version <- R.version.string
tryCatch({
  library(xcms)
  out$xcms_version <- as.character(packageVersion("xcms"))
  out$has_XcmsExperiment <- exists("XcmsExperiment")
  out$has_readMSData <- exists("readMSData")
  out$has_CentWaveParam <- exists("CentWaveParam")
  out$has_PeakDensityParam <- exists("PeakDensityParam")
  out$has_PeakGroupParam <- exists("PeakGroupParam")
  out$has_ObiwarpParam <- exists("ObiwarpParam")
  out$centwave_args <- paste(names(formals(CentWaveParam)), collapse=",")
  out$centwave_formals <- paste(capture.output(print(args(CentWaveParam))), collapse=" ")
}, error=function(e) { out$xcms_error <- conditionMessage(e) })
tryCatch({
  suppressPackageStartupMessages(library(MsBackendHdf5Peaks))
  out$has_MsBackendHdf5Peaks <- TRUE
}, error=function(e) { out$msbackend_hdf5_note <- conditionMessage(e) })
tryCatch({
  suppressPackageStartupMessages(library(MsBackendMzR))
  out$has_MsBackendMzR <- TRUE
}, error=function(e) { out$mzr_backend_note <- conditionMessage(e) })
tryCatch({
  suppressPackageStartupMessages(library(mzR))
  out$mzR_version <- as.character(packageVersion("mzR"))
}, error=function(e) { out$mzR_error <- conditionMessage(e) })
jsonlite::write_json(out, stdout(), auto_unbox=TRUE, pretty=TRUE)
'''
    results = {"qiime": {}}
    q_env = conda_run_env(QIIME_PREFIX)
    q_res = run_cmd([str(QIIME_PREFIX / "bin/Rscript"), "--vanilla", "-e",
                     'suppressPackageStartupMessages(library(ANCOMBC)); cat("ANCOMBC", as.character(packageVersion("ANCOMBC")), "\\n"); cat("has_ancombc2:", exists("ancombc2"), "\\n"); cat("args_ancombc2:", paste(names(formals(ancombc2)), collapse=","), "\\n")'],
                    env=q_env, timeout=120, check=False)
    results["qiime"]["ancombc_probe"] = q_res.stdout
    layout = get_r_layout()
    probe_env_key = "r45-extra" if layout["mode"] == "single" else "r45-ms"
    ms_prefix = Path(layout["prefixes"][probe_env_key])
    stats_prefix = Path(layout["prefixes"]["r45-extra"]) if layout["mode"] == "single" else Path(layout["prefixes"]["r45-stats"])
    p_ms = run_cmd([str(ms_prefix / "bin/Rscript"), "--vanilla", "-e", r_code], env=conda_run_env(ms_prefix), timeout=180, check=True)
    (CONFIG_DIR / "r_api_probe_xcms.json").write_text(p_ms.stdout, encoding="utf-8")
    results["xcms"] = json.loads(p_ms.stdout)
    aldex_code = 'suppressPackageStartupMessages(library(ALDEx2)); cat("ALDEx2", as.character(packageVersion("ALDEx2")), "\\n"); cat("args_aldex:", paste(names(formals(aldex)), collapse=","), "\\n"); cat("args_aldex.clr:", paste(names(formals(aldex.clr)), collapse=","), "\\n")'
    p_al = run_cmd([str(ms_prefix / "bin/Rscript"), "--vanilla", "-e", aldex_code], env=conda_run_env(ms_prefix), timeout=120, check=True)
    results["aldex"] = p_al.stdout
    (CONFIG_DIR / "r_api_probe_aldex.txt").write_text(p_al.stdout, encoding="utf-8")
    psem_code = 'suppressPackageStartupMessages(library(piecewiseSEM)); cat("piecewiseSEM", as.character(packageVersion("piecewiseSEM")), "\\n"); cat("args_psem:", paste(names(formals(psem)), collapse=","), "\\n")'
    p_ps = run_cmd([str(stats_prefix / "bin/Rscript"), "--vanilla", "-e", psem_code], env=conda_run_env(stats_prefix), timeout=120, check=True)
    results["psem"] = p_ps.stdout
    (CONFIG_DIR / "r_api_probe_psem.txt").write_text(p_ps.stdout, encoding="utf-8")
    probe_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    log("R API probes written to " + str(probe_path))
    return results


def parse_help_flags(help_text: str) -> dict:
    import re
    flags = set()
    for m in re.finditer(r"(?<!\S)--[a-zA-Z0-9][a-zA-Z0-9\-]*", help_text):
        flags.add(m.group(0))
    lines = help_text.splitlines()
    sections = {"inputs": [], "parameters": [], "outputs": []}
    cur = None
    for l in lines:
        low = l.strip().lower()
        if low.startswith("inputs:"):
            cur = "inputs"
            continue
        if low.startswith("parameters:"):
            cur = "parameters"
            continue
        if low.startswith("outputs:"):
            cur = "outputs"
            continue
        if l.strip() and not l.startswith(" ") and not l.startswith("\t"):
            cur = None
        if cur:
            sections[cur].append(l)
    param_details = {}
    for sec in sections["parameters"]:
        m = re.search(r"--[a-z0-9\-]+", sec)
        if m:
            param_details.setdefault(m.group(0), []).append(sec.strip())
    return {
        "all_flags": sorted(flags),
        "input_flags": sorted({f for f in flags if f.startswith("--i-")}),
        "param_flags": sorted({f for f in flags if f.startswith(("--p-", "--m-"))}),
        "output_flags": sorted({f for f in flags if f.startswith("--o-")}),
        "has_output_dir": "--output-dir" in flags,
        "param_lines": param_details,
        "help_text_sha256": sha256_bytes(help_text.encode("utf-8")),
    }


def probe_qiime_cli() -> dict:
    qenv = conda_run_env(QIIME_PREFIX)
    qbin = str(QIIME_PREFIX / "bin" / "qiime")
    info = verify_qiime_info()
    plugin_versions = {}
    import re as _re
    in_plugins = False
    for line in info["stdout"].splitlines():
        sline = line.strip()
        if sline == "Installed plugins":
            in_plugins = True
            continue
        if in_plugins and not sline:
            in_plugins = False
            continue
        if in_plugins:
            m = _re.match(r"^([A-Za-z0-9][A-Za-z0-9-]*):\s+(\S+)$", sline)
            if m:
                plugin_versions[m.group(1)] = m.group(2)
        elif sline.startswith("rachis version:") or sline.startswith("rachis release:"):
            plugin_versions["rachis_core"] = sline.split(":")[1].strip()
        elif sline.startswith("rachis-cli version:"):
            plugin_versions["rachis-cli"] = sline.split(":")[1].strip()
    non_2026 = {k: v for k, v in plugin_versions.items() if k != "rachis_core" and not str(v).startswith("2026.10")}
    if non_2026:
        raise RuntimeError(f"plugin versions outside 2026.10 family: {non_2026}")
    if not plugin_versions:
        raise RuntimeError("failed to parse plugin versions from qiime info")
    contract = {
        "qiime_binary": qbin,
        "qiime_prefix": str(QIIME_PREFIX),
        "qiime_info_stdout": info["stdout"],
        "plugin_versions": plugin_versions,
        "actions": {},
        "tools": {},
    }
    help_files_dir = CACHE_HOME / "qiime_help"
    help_files_dir.mkdir(parents=True, exist_ok=True)
    seen = set()
    for plugin, action in ACTIONS_TO_PROBE:
        key = f"{plugin}/{action}"
        if key in seen:
            continue
        seen.add(key)
        proc = run_cmd([qbin, plugin, action, "--help"], env=qenv, timeout=120, check=True)
        (help_files_dir / f"{plugin}__{action}.txt").write_text(proc.stdout, encoding="utf-8")
        contract["actions"][key] = parse_help_flags(proc.stdout)
    for sub in ("validate", "peek", "export", "extract", "replay-provenance", "replay-citations",
                "annotation-list", "signature-verify"):
        proc = run_cmd([qbin, "tools", sub, "--help"], env=qenv, timeout=120, check=True)
        (help_files_dir / f"tools__{sub}.txt").write_text(proc.stdout, encoding="utf-8")
        contract["tools"][f"tools/{sub}"] = parse_help_flags(proc.stdout)
    proc = run_cmd([qbin, "tools", "import", "--help"], env=qenv, timeout=120, check=True)
    contract["tools"]["tools/import"] = parse_help_flags(proc.stdout)
    out_path = CONFIG_DIR / "qiime_cli_contract.json"
    out_path.write_text(json.dumps(contract, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"qiime CLI contract cached at {out_path} ({len(contract['actions'])} actions)")
    return contract


def write_runner_config() -> dict:
    layout = get_r_layout()
    manifest = json.loads((ENV_LOCK_DIR / "environment_manifest.json").read_text(encoding="utf-8"))
    stats_prefix = Path(layout["prefixes"]["r45-extra"]) if layout["mode"] == "single" else Path(layout["prefixes"]["r45-stats"])
    ms_prefix = Path(layout["prefixes"]["r45-extra"]) if layout["mode"] == "single" else Path(layout["prefixes"]["r45-ms"])
    r_env_map = {
        "qiime": {"rscript": str(QIIME_PREFIX / "bin" / "Rscript"), "prefix": str(QIIME_PREFIX)},
        "stats": {"rscript": str(stats_prefix / "bin" / "Rscript"), "prefix": str(stats_prefix)},
        "ms": {"rscript": str(ms_prefix / "bin" / "Rscript"), "prefix": str(ms_prefix)},
        "by_script": {
            "gam_mgcv.R": "qiime",
            "vegan_diversity_checks.R": "qiime",
            "amplicon_ref_checks.R": "qiime",
            "amplicon_aldex2.R": "ms",
            "mzml_mzr_check.R": "ms",
            "lcms_xcms.R": "ms",
            "sem_lavaan.R": "stats",
            "sem_piecewise.R": "stats",
            "glm_ref_checks.R": "stats",
        },
    }
    cfg = {
        "version": 1,
        "repo_root": str(REPO_ROOT),
        "skill_root": str(REPO_ROOT / "skills" / "tanli-preset-analyst"),
        "schemas_dir": str(REPO_ROOT / "skills" / "tanli-preset-analyst" / "schemas"),
        "python_venv": str(VENV_DIR / "bin" / "python"),
        "python_venv_dir": str(VENV_DIR),
        "qiime_binary": str(QIIME_PREFIX / "bin" / "qiime"),
        "qiime_prefix": str(QIIME_PREFIX),
        "r_env_map": r_env_map,
        "qiime_cli_contract": str(CONFIG_DIR / "qiime_cli_contract.json"),
        "r_api_probe": str(CONFIG_DIR / "r_api_probe.json"),
        "external_cache_dir": str(CACHE_HOME),
        "silva_cache_dir": str(CACHE_HOME / "silva"),
        "gnupg_home": str(GNUPGHOME_SILVA),
        "qiime_oci_ref": "quay.io/qiime2/qiime2:2026.10@sha256:8a2d14be88c39c22b605ace8aa3abd0adf3564f1c371df7baddbf6783b67188b",
        "r_env_layout": layout,
        "uv_lock_sha256": manifest.get("uv_lock_sha256"),
    }
    out = CONFIG_DIR / "runner_config.json"
    out.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"runner_config.json written: {out}")
    return cfg


def stage_all() -> None:
    bootstrap_micromamba()
    uv_sync()
    try:
        create_r_extra()
    finally:
        create_qiime()
    export_all_locks()
    probe_r_library_groups()
    probe_r_api()
    probe_qiime_cli()
    write_runner_config()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", action="append", dest="stages", default=None,
                        choices=[
                            "bootstrap", "uv", "r-extra", "qiime", "export-locks",
                            "verify-locks", "library-check", "api-probe", "qiime-probe",
                            "runner-config", "all",
                        ])
    args = parser.parse_args(argv)
    stages = args.stages or ["all"]
    dispatch = {
        "bootstrap": bootstrap_micromamba,
        "uv": uv_sync,
        "r-extra": create_r_extra,
        "qiime": create_qiime,
        "export-locks": export_all_locks,
        "verify-locks": verify_locks_current,
        "library-check": probe_r_library_groups,
        "api-probe": probe_r_api,
        "qiime-probe": probe_qiime_cli,
        "runner-config": write_runner_config,
    }
    for s in stages:
        if s == "all":
            stage_all()
        else:
            dispatch[s]()
    return 0


if __name__ == "__main__":
    sys.exit(main())
