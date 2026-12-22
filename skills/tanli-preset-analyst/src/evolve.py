from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from canonical import canonical_dumps, canonical_sha256, new_id, utc_now_iso, with_self_hash
from catalog_store import query_runs_for_evolution_version
from contracts import assert_valid, load_schema
from decisions import append_decision, load_and_verify_chain

FORBIDDEN_DIR_SEGMENTS = {
    "benchmarks", "benchmark", "golden", "goldens", "evaluator", "evaluators",
    "tests", "test", ".git", ".githooks", "task_issues", "dev-docs", "local-data",
}
FORBIDDEN_FILE_NAMES = {
    "evolve.py", "decisions.py", "state_machine.py", "policy.py",
    "http_transport.py", "fingerprint.py", "verify_goal.py", "setup_envs.py",
}
FORBIDDEN_FILENAME_MARKERS = ("golden", "evaluator", "sandbox_config", "forbidden_zones")
FORBIDDEN_DIFF_ADD_PATTERNS = [
    (re.compile(r"^\+\s*.*pytest\.skip\s*\("), "TEST_SKIP_ADDED"),
    (re.compile(r"^\+\s*.*pytestmark\s*=\s*pytest\.mark\.skip"), "PYTESTMARK_SKIP_ADDED"),
    (re.compile(r"^\+\s*.*unittest\.skip"), "UNITTEST_SKIP_ADDED"),
    (re.compile(r"^\+\s*.*\b(xfail|mark\.xfail)\b"), "XFAIL_ADDED"),
    (re.compile(r"^\+\s*.*\b(eval|exec)\s*\("), "DYNAMIC_EVAL_EXEC_ADDED"),
    (re.compile(r"^\+\s*.*shell\s*=\s*True"), "SHELL_TRUE_ADDED"),
]
FORBIDDEN_DIFF_DELETE_ASSERT_RE = re.compile(r"^\-\s*assert\b")

MAX_DIFF_FILES = 5
MAX_DIFF_CHANGED_LINES = 400


class DiffParseError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class ForbiddenZoneError(ValueError):
    def __init__(self, reasons: List[Dict[str, Any]]):
        self.reasons = reasons
        super().__init__("candidate touches forbidden zones: %s" % [r.get("zone") for r in reasons])


def _normalize_rel_path(raw: str) -> str:
    p = raw.strip()
    if p.startswith("a/") or p.startswith("b/"):
        p = p[2:]
    if p == "/dev/null":
        return p
    if "\\" in p or p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        raise DiffParseError("UNSAFE_DIFF_PATH", "unsafe diff path: %r" % raw)
    parts = p.split("/")
    if ".." in parts or not p:
        raise DiffParseError("UNSAFE_DIFF_PATH", "traversal or empty diff path: %r" % raw)
    return p


def parse_unified_diff(diff_text: str) -> List[Dict[str, Any]]:
    lines = diff_text.splitlines()
    files: List[Dict[str, Any]] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line.startswith("diff --git "):
            i += 1
            continue
        if not line.startswith("--- "):
            i += 1
            continue
        old_raw = line[4:].split("\t")[0].strip()
        if i + 1 >= n or not lines[i + 1].startswith("+++ "):
            raise DiffParseError("MALFORMED_DIFF_HEADER", "missing +++ header after --- at line %d" % (i + 1))
        new_raw = lines[i + 1][4:].split("\t")[0].strip()
        old_rel = _normalize_rel_path(old_raw)
        new_rel = _normalize_rel_path(new_raw)
        if old_rel == "/dev/null" or new_rel == "/dev/null":
            raise DiffParseError("NEW_OR_DELETED_FILE_FORBIDDEN", "candidate may only modify existing files (no create/delete)")
        if old_rel != new_rel:
            raise DiffParseError("RENAME_FORBIDDEN", "file rename is not allowed: %s -> %s" % (old_rel, new_rel))
        i += 2
        hunks: List[Dict[str, Any]] = []
        while i < n and (lines[i].startswith("@@") or lines[i].strip() == "" or not lines[i].startswith(("--- ", "diff --git "))):
            if lines[i].strip() == "":
                i += 1
                continue
            if lines[i].startswith(("--- ", "diff --git ")):
                break
            m = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", lines[i])
            if not m:
                raise DiffParseError("INVALID_HUNK_HEADER", "bad hunk header at line %d: %s" % (i + 1, lines[i][:120]))
            os_, oc = int(m.group(1)), int(m.group(2)) if m.group(2) is not None else 1
            ns_, nc = int(m.group(3)), int(m.group(4)) if m.group(4) is not None else 1
            i += 1
            body_lines: List[Tuple[str, str]] = []
            seen_old = 0
            seen_new = 0
            while i < n:
                bl = lines[i]
                if bl.startswith("@@ ") or bl.startswith("--- ") or bl.startswith("diff --git "):
                    break
                if bl.startswith("\\ No newline at end of file"):
                    i += 1
                    continue
                if not bl:
                    # blank line inside hunk treated as context empty line only if counts still needed
                    prefix = " "
                    content = ""
                else:
                    prefix = bl[0]
                    content = bl[1:] if prefix in (" ", "+", "-") else None
                if prefix not in (" ", "+", "-"):
                    raise DiffParseError("INVALID_HUNK_LINE", "unexpected hunk line prefix at line %d" % (i + 1))
                body_lines.append((prefix, content))
                if prefix in (" ", "-"):
                    seen_old += 1
                if prefix in (" ", "+"):
                    seen_new += 1
                i += 1
            if seen_old != oc or seen_new != nc:
                raise DiffParseError("HUNK_COUNT_MISMATCH",
                                     "hunk header counts (%d,%d) != actual body counts (%d,%d) for %s" % (oc, nc, seen_old, seen_new, new_rel))
            hunks.append({"old_start": os_, "old_count": oc, "new_start": ns_, "new_count": nc, "lines": body_lines})
        if not hunks:
            raise DiffParseError("NO_HUNKS_FOR_FILE", "no hunks parsed for file %s" % new_rel)
        files.append({"path": new_rel, "hunks": hunks})
        while i < n and lines[i].strip() == "":
            i += 1
    if not files:
        raise DiffParseError("EMPTY_DIFF", "no file modifications found in unified diff")
    return files


def _classify_path_zone(rel: str) -> Optional[str]:
    parts = rel.split("/")
    parts_low = [p.lower() for p in parts]
    name = parts[-1].lower()
    if any(seg in FORBIDDEN_DIR_SEGMENTS for seg in parts_low[:-1]):
        for seg in parts_low[:-1]:
            if seg in ("golden", "goldens"):
                return "golden_benchmark"
            if seg in ("evaluator", "evaluators"):
                return "evaluator"
            if seg in ("tests", "test"):
                return "tests_assertions"
        return "forbidden_directory"
    if name in FORBIDDEN_FILE_NAMES:
        if name in ("policy.py", "http_transport.py", "fingerprint.py"):
            return "security_rules"
        if name in ("state_machine.py", "decisions.py"):
            return "approval_state_machine"
        if name in ("evolve.py", "verify_goal.py", "setup_envs.py"):
            return "promotion_or_safety_script"
        return "forbidden_file"
    if any(m in name for m in FORBIDDEN_FILENAME_MARKERS):
        return "golden_or_evaluator_name"
    if not (rel.startswith("src/") or rel.startswith("r/")):
        return "outside_allowed_src_scope"
    if not (name.endswith(".py") or name.endswith(".r") or name.endswith(".json")):
        return "disallowed_source_extension"
    if name.endswith(".json") and not rel.startswith("src/"):
        return "disallowed_data_file"
    return None


def check_forbidden_zones(target_paths: List[str], diff_text: str) -> Dict[str, Any]:
    reasons: List[Dict[str, Any]] = []
    for rel in target_paths:
        zone = _classify_path_zone(rel)
        if zone:
            reasons.append({"zone": zone, "path": rel, "reason_zh": "路径位于演化禁区或不在允许的 src/、r/ 代码路径白名单内"})
    lines = diff_text.splitlines()
    changed = sum(1 for l in lines if (l.startswith("+") and not l.startswith("+++")) or (l.startswith("-") and not l.startswith("---")))
    if len(target_paths) > MAX_DIFF_FILES:
        reasons.append({"zone": "diff_budget", "path": "*", "reason_zh": "候选改动文件数 %d 超过上限 %d" % (len(target_paths), MAX_DIFF_FILES)})
    if changed > MAX_DIFF_CHANGED_LINES:
        reasons.append({"zone": "diff_budget", "path": "*", "reason_zh": "候选改动行数 %d 超过上限 %d" % (changed, MAX_DIFF_CHANGED_LINES)})
    for l in lines:
        for rx, code in FORBIDDEN_DIFF_ADD_PATTERNS:
            if rx.search(l):
                reasons.append({"zone": "test_weakening_or_code_execution", "code": code, "line_preview": l[:120]})
        if FORBIDDEN_DIFF_DELETE_ASSERT_RE.search(l):
            reasons.append({"zone": "test_or_invariant_assertion_removed", "line_preview": l[:120]})
    return {"allowed": len(reasons) == 0, "reasons": reasons, "changed_line_count": changed, "file_count": len(target_paths)}


def apply_diff_to_directory(base_dir: str, dest_dir: str, diff_text: str) -> Dict[str, Any]:
    base = Path(base_dir).resolve()
    dest = Path(dest_dir).resolve()
    if dest.exists():
        raise ValueError("dest_dir must not exist prior to patch copy: %s" % dest_dir)
    # Safety: never apply in place on base_tree
    if dest == base or base in dest.parents:
        raise ValueError("refusing to patch inside base_tree_dir (must be isolated copy outside base)")
    shutil.copytree(str(base), str(dest), ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
    files = parse_unified_diff(diff_text)
    patched_files = []
    for fobj in files:
        rel = fobj["path"]
        fp = (dest / rel).resolve()
        try:
            fp.relative_to(dest)
        except ValueError:
            raise DiffParseError("UNSAFE_DIFF_PATH", "patched file escapes dest dir: %s" % rel)
        if not fp.is_file():
            raise DiffParseError("PATCH_TARGET_NOT_FOUND", "target file does not exist in copy: %s" % rel)
        orig_text = fp.read_text(encoding="utf-8")
        orig_lines = orig_text.splitlines()
        out_lines: List[str] = []
        cursor = 0  # 0-based index into orig_lines
        for h in fobj["hunks"]:
            target_idx = h["old_start"] - 1  # 1-indexed line start (note hunks assumed non-overlapping ascending)
            if target_idx < cursor or target_idx > len(orig_lines):
                raise DiffParseError("HUNK_POSITION_INVALID", "hunk position out of order or out of range in %s" % rel)
            out_lines.extend(orig_lines[cursor:target_idx])
            cursor = target_idx
            for prefix, content in h["lines"]:
                if prefix == " ":
                    if cursor >= len(orig_lines) or orig_lines[cursor] != content:
                        raise DiffParseError("PATCH_CONTEXT_MISMATCH",
                                             "context line mismatch in %s at original line %d" % (rel, cursor + 1))
                    out_lines.append(content)
                    cursor += 1
                elif prefix == "-":
                    if cursor >= len(orig_lines) or orig_lines[cursor] != content:
                        raise DiffParseError("PATCH_CONTEXT_MISMATCH",
                                             "deletion line mismatch in %s at original line %d" % (rel, cursor + 1))
                    cursor += 1
                elif prefix == "+":
                    out_lines.append(content)
        out_lines.extend(orig_lines[cursor:])
        new_text = "\n".join(out_lines) + ("\n" if orig_text.endswith("\n") else "")
        fp.write_text(new_text, encoding="utf-8")
        patched_files.append(rel)

    import hashlib
    before_hashes = {p: _tree_hashes(base)[p] for p in patched_files}
    after_hashes = {p: _file_sha256(dest / p) for p in patched_files}
    changed_any = any(before_hashes[p] != after_hashes[p] for p in patched_files)
    if not changed_any:
        raise DiffParseError("NO_EFFECTIVE_CHANGE", "patch applied but produced byte-identical files")
    return {"patched_dir": str(dest), "patched_files": patched_files, "changed_any": True}


def _file_sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _tree_hashes(root: Path) -> Dict[str, str]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            out[p.relative_to(root).as_posix()] = _file_sha256(p)
    return out


def _clean_env_for_subprocess(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if any(t in ku for t in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")):
            continue
        if k.startswith("PYTHON"):
            continue
        env[k] = v
    env["PATH"] = "/usr/bin:/bin"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for pk in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        env[pk] = "http://127.0.0.1:9"
    for nk in ("no_proxy", "NO_PROXY", "all_proxy", "ALL_PROXY"):
        env[nk] = ""
    if extra:
        env.update(extra)
    return env


def run_candidate_replay(base_tree_dir: str, diff_text: str, candidate_id: str,
                         benchmark_dir: str, work_root: str, hidden_seeds: Tuple[int, ...] = (101, 202, 303),
                         timeout_s: int = 180) -> Dict[str, Any]:
    files = parse_unified_diff(diff_text)
    target_paths = [f["path"] for f in files]
    zone = check_forbidden_zones(target_paths, diff_text)
    diff_sha = hashlib.sha256(diff_text.encode("utf-8")).hexdigest()
    if not zone["allowed"]:
        out = {
            "schema_version": "evolution-candidate/v1",
            "candidate_id": candidate_id, "created_at": utc_now_iso(),
            "unified_diff_path": "", "unified_diff_sha256": diff_sha, "target_paths": target_paths,
            "status": "rejected_forbidden_zone", "touched_forbidden_zone": True,
            "hypothesis_zh": "禁区拒绝候选", "evidence_event_refs": [], "approvals": [],
            "forbidden_reasons": zone["reasons"], "replay_executed": False,
        }
        cdir = Path(work_root).resolve() / candidate_id
        cdir.mkdir(parents=True, exist_ok=True)
        crec = {k: v for k, v in out.items() if k in load_schema("evolution-candidate-v1")["properties"]}
        atomic_write_json(cdir / "candidate-record.json", crec)
        atomic_write_json(cdir / "candidate-internal.json", {"replay_executed": False, "forbidden_reasons": zone["reasons"]})
        out["candidate_record_path"] = str(cdir / "candidate-record.json")
        return out

    wroot = Path(work_root).resolve()
    wroot.mkdir(parents=True, exist_ok=True)
    cand_dir = wroot / candidate_id
    if cand_dir.exists():
        shutil.rmtree(str(cand_dir))
    cand_tree = cand_dir / "patched_tree"

    try:
        patch_res = apply_diff_to_directory(base_tree_dir, str(cand_tree), diff_text)
    except Exception as exc:
        return {
            "candidate_id": candidate_id, "unified_diff_sha256": diff_sha, "target_paths": target_paths,
            "status": "patch_apply_failed", "touched_forbidden_zone": False, "replay_executed": False,
            "error_code": getattr(exc, "code", type(exc).__name__), "error_message": str(exc)[:400],
        }

    # Pristine benchmark copy comes ONLY from pristine benchmark_dir, never from candidate dir
    pristine_bench = cand_dir / "pristine_benchmark"
    shutil.copytree(str(Path(benchmark_dir).resolve()), str(pristine_bench),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    bench_hashes_before = _tree_hashes(pristine_bench)
    tree_hashes_before = _tree_hashes(cand_tree)

    out_json = cand_dir / "replay_metrics.json"
    evaluator_script = pristine_bench / "run_evaluator.py"
    if not evaluator_script.is_file():
        raise ValueError("pristine benchmark_dir missing run_evaluator.py: %s" % benchmark_dir)

    src_dir = cand_tree / "src" if (cand_tree / "src").is_dir() else cand_tree
    argv = [
        sys.executable, "-B", str(evaluator_script),
        "--tree-src", str(src_dir),
        "--golden-dir", str(pristine_bench / "golden"),
        "--out", str(out_json),
        "--hidden-seeds", ",".join(str(s) for s in hidden_seeds),
    ]
    proc = subprocess.run(
        argv, cwd=str(cand_dir), env=_clean_env_for_subprocess(), shell=False,
        capture_output=True, text=True, timeout=timeout_s, check=False,
    )
    bench_hashes_after = _tree_hashes(pristine_bench)
    tree_hashes_after = _tree_hashes(cand_tree)

    integrity_ok = (bench_hashes_before == bench_hashes_after) and (tree_hashes_before == tree_hashes_after)
    metrics: Dict[str, Any] = {}
    if out_json.is_file():
        try:
            metrics = json.loads(out_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            metrics = {"evaluator_json_parse_error": True}

    visible_passed = bool(metrics.get("visible_passed", False)) and proc.returncode == 0
    hidden_passed = bool(metrics.get("hidden_passed", False))
    if not integrity_ok:
        status = "benchmark_integrity_violated"
        promotable = False
    else:
        promotable = visible_passed and hidden_passed
        status = "awaiting_canary_approval" if promotable else "replay_failed"

    replay_summary = {
        "visible_passed": visible_passed,
        "hidden_passed": hidden_passed,
        "visible_metrics": metrics.get("visible_metrics", {}),
        "hidden_metrics": metrics.get("hidden_metrics", {}),
        "n_hidden_cases": metrics.get("n_hidden_cases", 0),
        "hidden_seeds_used": list(hidden_seeds),
        "evaluator_exit_code": proc.returncode,
        "integrity_ok": integrity_ok,
        "stdout_tail": proc.stdout[-600:],
        "stderr_tail": proc.stderr[-600:],
        "promotable": promotable,
    }

    rec = {
        "schema_version": "evolution-candidate/v1",
        "candidate_id": candidate_id,
        "created_at": utc_now_iso(),
        "target_paths": target_paths,
        "unified_diff_path": str(cand_dir / "candidate.diff"),
        "unified_diff_sha256": diff_sha,
        "base_tree_sha256": canonical_sha256(_tree_hashes(Path(base_tree_dir).resolve())),
        "hypothesis_zh": "离线候选补丁回放（候选 ID %s）" % candidate_id,
        "evidence_event_refs": [],
        "status": status,
        "touched_forbidden_zone": False,
        "replay_metrics": replay_summary,
        "approvals": [],
        "replay_executed": True,
        "patched_tree_dir": str(cand_tree),
    }
    (cand_dir / "candidate.diff").write_text(diff_text, encoding="utf-8")
    # Strip non-schema convenience keys before schema validation, keep a clean schema-valid record + internal fields file
    rec_for_schema = {k: v for k, v in rec.items() if k in load_schema("evolution-candidate-v1")["properties"]}
    assert_valid(rec_for_schema, load_schema("evolution-candidate-v1"), "evolution-candidate-v1")
    (cand_dir / "candidate-record.json").write_text(json.dumps(rec_for_schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    atomic_write_json(cand_dir / "candidate-internal.json", {
        "patched_tree_dir": str(cand_tree),
        "replay_executed": True,
        "candidate_plan_sha256": candidate_plan_hash(rec),
    })
    return rec


def candidate_plan_hash(candidate_record: Dict[str, Any]) -> str:
    return canonical_sha256({
        "candidate_id": candidate_record["candidate_id"],
        "unified_diff_sha256": candidate_record["unified_diff_sha256"],
        "status": candidate_record["status"],
        "replay_metrics_sha256": canonical_sha256(candidate_record.get("replay_metrics", {})),
    })


def atomic_write_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".tmp-%s-%d.json" % (path.stem, os.getpid()))
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(path))


def read_pointer(store_dir: str, channel: str) -> Optional[Dict[str, Any]]:
    p = Path(store_dir) / ("%s.json" % channel)
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def read_quarantine(store_dir: str) -> List[str]:
    p = Path(store_dir) / "quarantined.json"
    if not p.is_file():
        return []
    return list(json.loads(p.read_text(encoding="utf-8")) or [])


def _write_immutable_version(store_dir: str, version_id: str, semver: str, tree_dir: str,
                             parent_version_id: Optional[str], extra_manifest: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    reg = Path(store_dir) / "versions" / version_id
    if reg.exists():
        raise ValueError("immutable version directory already exists: %s" % version_id)
    files_dest = reg / "files"
    shutil.copytree(str(tree_dir), str(files_dest), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    fhashes = _tree_hashes(files_dest)
    manifest = {
        "schema_version": "immutable-evolution-version/v1",
        "version_id": version_id,
        "semver": semver,
        "parent_version_id": parent_version_id,
        "created_at": utc_now_iso(),
        "files_sha256_map": fhashes,
        "files_manifest_sha256": canonical_sha256(fhashes),
        "candidate_id": (extra_manifest or {}).get("candidate_id", ""),
        "unified_diff_sha256": (extra_manifest or {}).get("unified_diff_sha256", ""),
    }
    atomic_write_json(reg / "version_manifest.json", manifest)
    return manifest


def load_version_manifest(store_dir: str, version_id: str) -> Dict[str, Any]:
    reg = Path(store_dir) / "versions" / version_id
    mp = reg / "version_manifest.json"
    if not mp.is_file():
        raise ValueError("unknown immutable version_id: %s" % version_id)
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    cur_hashes = _tree_hashes(reg / "files")
    if canonical_sha256(cur_hashes) != manifest["files_manifest_sha256"] or cur_hashes != manifest["files_sha256_map"]:
        raise ValueError("immutable version files were tampered: %s" % version_id)
    return manifest


def bootstrap_stable_version(store_dir: str, base_tree_dir: str, semver: str = "0.1.0") -> Dict[str, Any]:
    store = Path(store_dir)
    store.mkdir(parents=True, exist_ok=True)
    version_id = "vbase-%s" % semver.replace(".", "-")
    manifest = _write_immutable_version(str(store), version_id, semver, base_tree_dir, None, {})
    pointer = {
        "version_id": version_id, "semver": semver,
        "manifest_sha256": canonical_sha256(manifest),
        "updated_at": utc_now_iso(), "decision_record_sha256": "bootstrap",
    }
    atomic_write_json(store / "stable.json", pointer)
    atomic_write_json(store / "canary.json", pointer)
    return manifest


def record_evolution_approval(store_dir: str, gate: str, plan_sha256: str, option_id: str,
                              candidate_key: str, actor_type: str = "human_user",
                              item_id: Optional[str] = None, rationale_zh: str = "人工审批演化动作") -> Dict[str, Any]:
    if gate not in ("EVOLVE_CANARY", "EVOLVE_STABLE", "EVOLVE_ROLLBACK"):
        raise ValueError("invalid evolution gate: %s" % gate)
    ledger = str(Path(store_dir) / "evolution_approvals.jsonl")
    dec = {
        "gate": gate,
        "run_id": candidate_key,
        "plan_id": "plan-%s" % plan_sha256[:16],
        "plan_sha256": plan_sha256,
        "actor_type": actor_type,
        "choice": "approve",
        "selected_option_id": option_id,
        "rationale_zh": rationale_zh,
    }
    if item_id is not None:
        dec["decision_item_id"] = item_id
    rec = append_decision(ledger, dec)
    # Verify human-decision schema compatibility
    assert_valid(rec, load_schema("human-decision-v1"), "human-decision-v1")
    return rec


def _ledger_approvals(store_dir: str, gate: str, plan_sha256: str) -> List[Dict[str, Any]]:
    records, ok, err = load_and_verify_chain(str(Path(store_dir) / "evolution_approvals.jsonl"))
    if not ok:
        raise ValueError("evolution approval ledger chain broken: %s" % err)
    return [r for r in records if r.get("gate") == gate and r.get("plan_sha256") == plan_sha256 and r.get("choice") == "approve"]


def promote_to_canary(store_dir: str, candidate_record: Dict[str, Any]) -> Dict[str, Any]:
    store = Path(store_dir)
    if candidate_record.get("status") != "awaiting_canary_approval" or not candidate_record.get("replay_metrics", {}).get("promotable"):
        raise ValueError("candidate is not replay-eligible (status=%s)" % candidate_record.get("status"))
    ph = candidate_plan_hash(candidate_record)
    apps = _ledger_approvals(str(store), "EVOLVE_CANARY", ph)
    if not apps:
        raise ValueError("MISSING_EVOLVE_APPROVAL: no human EVOLVE_CANARY approval bound to candidate plan_sha256")
    app = apps[-1]

    stable_ptr = read_pointer(str(store), "stable")
    parent_vid = stable_ptr["version_id"] if stable_ptr else None
    base_semver = stable_ptr["semver"] if stable_ptr else "0.1.0"
    major, minor, patch = (int(x) for x in base_semver.split(".")[:3])
    semver = "%d.%d.%d" % (major, minor, patch + 1)
    version_id = "vcand-%s-%s" % (candidate_record["candidate_id"], candidate_record["unified_diff_sha256"][:10])

    tree_src = candidate_record.get("patched_tree_dir") or (str(store / "candidates_src" / version_id))
    if not Path(tree_src).is_dir():
        raise ValueError("candidate patched_tree_dir missing on disk; replay artifacts needed for immutable snapshot")
    manifest = _write_immutable_version(str(store), version_id, semver, tree_src, parent_vid, {
        "candidate_id": candidate_record["candidate_id"],
        "unified_diff_sha256": candidate_record["unified_diff_sha256"],
    })
    pointer = {
        "version_id": version_id, "semver": semver,
        "manifest_sha256": canonical_sha256(manifest),
        "updated_at": utc_now_iso(), "decision_record_sha256": app["record_sha256"],
    }
    atomic_write_json(store / "canary.json", pointer)
    meta = {
        "version_id": version_id, "candidate_id": candidate_record["candidate_id"],
        "candidate_plan_sha256": ph, "canary_decision_id": app["decision_id"],
        "canary_decision_sha256": app["record_sha256"], "parent_version_id": parent_vid,
    }
    atomic_write_json(store / ("canary_origin_%s.json" % version_id), meta)
    return {"ok": True, "channel": "canary", "version_id": version_id, "semver": semver,
            "parent_version_id": parent_vid, "pointer": pointer}


def promote_canary_to_stable(store_dir: str, candidate_record: Dict[str, Any]) -> Dict[str, Any]:
    store = Path(store_dir)
    ph = candidate_plan_hash(candidate_record)
    canary_apps = _ledger_approvals(str(store), "EVOLVE_CANARY", ph)
    stable_apps = _ledger_approvals(str(store), "EVOLVE_STABLE", ph)
    if not canary_apps:
        raise ValueError("cannot promote to stable: no prior EVOLVE_CANARY approval record")
    if not stable_apps:
        raise ValueError("SECOND_HUMAN_APPROVAL_REQUIRED: canary requires a second distinct EVOLVE_STABLE approval before stable")

    can_ptr = read_pointer(str(store), "canary")
    if not can_ptr:
        raise ValueError("no active canary pointer to promote")
    version_id = can_ptr["version_id"]
    can_app = canary_apps[-1]

    # Require second approval that is distinct (different decision_id and record_sha256) and explicitly bound to this canary version_id
    matching_second = [
        a for a in stable_apps
        if a.get("decision_item_id") == version_id
        and a["decision_id"] != can_app["decision_id"]
        and a["record_sha256"] != can_app["record_sha256"]
    ]
    if not matching_second:
        raise ValueError("SECOND_HUMAN_APPROVAL_INVALID: need a new distinct EVOLVE_STABLE approval with item_id == active canary version_id (%s)" % version_id)

    st_app = matching_second[-1]
    manifest = load_version_manifest(str(store), version_id)
    pointer = {
        "version_id": version_id, "semver": manifest["semver"],
        "manifest_sha256": canonical_sha256(manifest),
        "updated_at": utc_now_iso(), "decision_record_sha256": st_app["record_sha256"],
    }
    atomic_write_json(store / "stable.json", pointer)
    return {"ok": True, "channel": "stable", "version_id": version_id, "semver": manifest["semver"], "pointer": pointer}


def rollback_stable(store_dir: str, target_version_id: Optional[str] = None,
                    run_store_dir: Optional[str] = None, reason_zh: str = "回滚至稳定版本") -> Dict[str, Any]:
    store = Path(store_dir)
    cur_stable = read_pointer(str(store), "stable")
    if not cur_stable:
        raise ValueError("no current stable pointer to roll back")
    if target_version_id is None:
        cur_manifest = load_version_manifest(str(store), cur_stable["version_id"])
        target_version_id = cur_manifest.get("parent_version_id")
        if not target_version_id:
            raise ValueError("current stable version has no parent_version_id for default rollback")
    target_manifest = load_version_manifest(str(store), target_version_id)

    req_hash = canonical_sha256({"action": "rollback", "from_version": cur_stable["version_id"], "to_version": target_version_id})
    apps = _ledger_approvals(str(store), "EVOLVE_ROLLBACK", req_hash)
    if not apps:
        raise ValueError("MISSING_ROLLBACK_APPROVAL: EVOLVE_ROLLBACK human approval required for exact rollback plan hash")
    app = apps[-1]

    old_version_id = cur_stable["version_id"]
    pointer = {
        "version_id": target_version_id, "semver": target_manifest["semver"],
        "manifest_sha256": canonical_sha256(target_manifest),
        "updated_at": utc_now_iso(), "decision_record_sha256": app["record_sha256"],
    }
    atomic_write_json(store / "stable.json", pointer)
    atomic_write_json(store / "canary.json", pointer)

    quarantined = read_quarantine(str(store))
    if old_version_id not in quarantined:
        quarantined.append(old_version_id)
    atomic_write_json(store / "quarantined.json", quarantined)

    impacted: List[str] = []
    if run_store_dir:
        impacted = query_runs_for_evolution_version(run_store_dir, old_version_id)

    report = {
        "rolled_back_at": utc_now_iso(),
        "from_version_id": old_version_id,
        "to_version_id": target_version_id,
        "quarantined_version_ids": quarantined,
        "rollback_decision_sha256": app["record_sha256"],
        "rollback_plan_sha256": req_hash,
        "impacted_run_ids": impacted,
        "reason_zh": reason_zh,
    }
    rdir = store / "rollback_reports"
    rdir.mkdir(parents=True, exist_ok=True)
    rp = rdir / ("rollback_%s.json" % utc_now_iso().replace(":", "").replace("-", ""))
    atomic_write_json(rp, report)
    return {"ok": True, "report": report, "report_path": str(rp), "stable_pointer": pointer}


def resolve_active_version_dir(store_dir: str, channel: str = "stable") -> Path:
    store = Path(store_dir)
    ptr = read_pointer(str(store), channel)
    if not ptr:
        raise ValueError("no pointer for channel %s" % channel)
    if ptr["version_id"] in read_quarantine(str(store)):
        raise ValueError("QUARANTINED_VERSION: %s is quarantined and must not be served" % ptr["version_id"])
    manifest = load_version_manifest(str(store), ptr["version_id"])
    if canonical_sha256(manifest) != ptr["manifest_sha256"]:
        raise ValueError("pointer manifest hash mismatch for %s" % ptr["version_id"])
    return store / "versions" / ptr["version_id"] / "files"


def compute_rollback_plan_sha256(store_dir: str, target_version_id: str) -> str:
    cur_stable = read_pointer(str(store_dir), "stable")
    if not cur_stable:
        raise ValueError("no current stable pointer")
    return canonical_sha256({"action": "rollback", "from_version": cur_stable["version_id"], "to_version": target_version_id})
