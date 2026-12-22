from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
import threading
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .common import sha256_file, write_json
from .plugin_base import PluginError

IUPAC_COMP = {
    "A": "T", "T": "A", "U": "A", "C": "G", "G": "C",
    "R": "Y", "Y": "R", "S": "S", "W": "W", "K": "M", "M": "K",
    "B": "V", "V": "B", "D": "H", "H": "D", "N": "N",
}


def revcomp(seq: str) -> str:
    s = seq.upper()
    for ch in s:
        if ch not in IUPAC_COMP:
            raise ValueError(f"non-IUPAC base in primer: {ch!r}")
    return "".join(IUPAC_COMP[ch] for ch in reversed(s))


def _parse_qza_action_yaml(text: str) -> Dict[str, str]:
    """Parse QIIME provenance action/action.yaml supporting nested QIIME blocks and flat top-level action/plugin keys."""
    import re as _re
    lines = text.splitlines()
    top_kv: Dict[str, str] = {}
    for line in lines:
        s = line.strip()
        if s and not s.startswith("#") and ":" in s and not line.startswith(" "):
            k, v = s.split(":", 1)
            top_kv.setdefault(k.strip(), v.strip().strip("'\""))

    block: List[str] = []
    in_block = False
    base_indent = 0
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if not in_block:
            if indent == 0 and line.split(":", 1)[0].strip() == "action" and not line.split(":", 1)[1].strip():
                in_block = True
                base_indent = indent
            continue
        if indent <= base_indent and ":" in line:
            break
        block.append(line)
    kv: Dict[str, str] = {}
    if block:
        child_indents = [len(l) - len(l.lstrip(" ")) for l in block if l.strip()]
        child_indent = min(child_indents) if child_indents else base_indent + 4
        for l in block:
            if len(l) - len(l.lstrip(" ")) == child_indent and ":" in l:
                k, v = l.strip().split(":", 1)
                kv.setdefault(k.strip(), v.strip())

    act_type = kv.get("type", "").strip("'\"")
    act_name = (kv.get("action", "") or top_kv.get("action", "")).strip().strip("'\"")
    plug_raw = (kv.get("plugin", "") or top_kv.get("plugin", "")).strip()
    m_ref = _re.search(r"environment:plugins:([A-Za-z0-9_\-]+)", plug_raw)
    plugin_name = m_ref.group(1) if m_ref else plug_raw.strip("'\"")
    if not act_name and act_type and act_type not in ("method", "pipeline", "visualizer"):
        act_name = act_type
    return {"plugin": plugin_name, "action": act_name, "type": act_type}


def inspect_qza_zip(path: str) -> Dict[str, Any]:
    p = Path(path)
    with zipfile.ZipFile(str(p), "r") as zf:
        infos = zf.infolist()
        tops = set()
        for i in infos:
            n = i.filename.rstrip("/")
            if not n:
                continue
            parts = n.split("/")
            if parts[0] in ("..",) or n.startswith("/") or "\\" in n:
                raise PluginError("UNSAFE_QZA_ENTRY", f"unsafe entry name in qza: {n}")
            if len(parts) > 1:
                tops.add(parts[0])
        if len(tops) != 1:
            raise PluginError("INVALID_QZA_LAYOUT", f"expected single top dir, got {tops}")
        root = next(iter(tops))
        meta = {}
        mt = zf.read(f"{root}/metadata.yaml").decode("utf-8", errors="replace")
        for line in mt.splitlines():
            if ":" in line and not line.startswith(" "):
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip().strip("'\"")
        actions = []
        action_infos = [i for i in infos if "/provenance/" in i.filename and i.filename.endswith("/action/action.yaml")]
        action_infos.sort(key=lambda i: (1 if "/provenance/artifacts/" in i.filename else 0, i.filename))
        for i in action_infos:
            at = zf.read(i).decode("utf-8", errors="replace")
            ad = _parse_qza_action_yaml(at)
            actions.append({"plugin": ad.get("plugin", ""), "action": ad.get("action", "")})
        return {
            "uuid": meta.get("uuid", root),
            "type": meta.get("type", ""),
            "format": meta.get("format", ""),
            "is_qzv": p.suffix.lower() == ".qzv",
            "actions": actions,
        }


def _kebab(name: str) -> str:
    return name.replace("_", "-")


def _is_finite_float_str(s: str) -> bool:
    try:
        v = float(s)
        return v == v and v not in (float("inf"), float("-inf"))
    except (TypeError, ValueError):
        return False


def parse_qiime_info(text: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"plugins": {}}
    in_plugins = False
    for line in text.splitlines():
        s = line.strip()
        if s == "Installed plugins":
            in_plugins = True
            continue
        if in_plugins and not s:
            in_plugins = False
            continue
        if in_plugins:
            m = re.match(r"^([A-Za-z0-9][A-Za-z0-9-]*):\s+(\S+)$", s)
            if m:
                out["plugins"][m.group(1)] = m.group(2)
            continue
        if s.startswith("rachis version:"):
            out["rachis_version"] = s.split(":", 1)[1].strip()
        elif s.startswith("rachis release:"):
            out["rachis_release"] = s.split(":", 1)[1].strip()
        elif s.startswith("rachis-cli version:"):
            out["rachis_cli_version"] = s.split(":", 1)[1].strip()
        elif s.startswith("Python version:"):
            out["python_version"] = s.split(":", 1)[1].strip()
    return out


class QBridge:
    def __init__(self, runner_config: Dict[str, Any], work_dir: str | Path):
        self.cfg = runner_config
        self.qiime = runner_config["qiime_binary"]
        self.prefix = Path(runner_config["qiime_prefix"])
        self.python = str(self.prefix / "bin" / "python")
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        (self.work_dir / "qiime_logs").mkdir(parents=True, exist_ok=True)
        self.commands_file = self.work_dir / "commands.json"
        self.commands: List[Dict[str, Any]] = []
        self._cmd_lock = threading.Lock()
        if self.commands_file.is_file():
            try:
                self.commands = json.loads(self.commands_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self.commands = []

        self.env = {k: v for k, v in os.environ.items() if not any(t in k.upper() for t in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")) and not k.startswith("PYTHON")}
        self.env.update({
            "PATH": f"{self.prefix}/bin:/usr/bin:/bin",
            "CONDA_PREFIX": str(self.prefix),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "OMP_NUM_THREADS": self.env.get("OMP_NUM_THREADS", "4"),
            "OPENBLAS_NUM_THREADS": self.env.get("OPENBLAS_NUM_THREADS", "4"),
            "MKL_NUM_THREADS": self.env.get("MKL_NUM_THREADS", "4"),
            "MPLBACKEND": "Agg",
            "HOME": str(Path.home()),
        })
        if runner_config.get("gnupg_home"):
            self.env["GNUPGHOME"] = runner_config["gnupg_home"]
        if runner_config.get("external_cache_dir"):
            xdg = Path(runner_config["external_cache_dir"]) / "xdg_cache"
            xdg.mkdir(parents=True, exist_ok=True)
            self.env.setdefault("XDG_CACHE_HOME", str(xdg))

        self.contract: Dict[str, Any] = {}
        cp = runner_config.get("qiime_cli_contract")
        if cp and Path(cp).is_file():
            self.contract = json.loads(Path(cp).read_text(encoding="utf-8"))
        self._help_cache: Dict[str, Dict[str, Any]] = {}
        self._help_lock = threading.Lock()
        self._qiime_info_cache: Optional[Dict[str, Any]] = None

    def qiime_info(self) -> Dict[str, Any]:
        if self._qiime_info_cache is None:
            res = self._run_argv([self.qiime, "info"], timeout=120, label="qiime_info")
            info = parse_qiime_info(res["stdout"])
            self._qiime_info_cache = info
        return self._qiime_info_cache

    def assert_version_family(self, expected_prefix: str = "2026.10") -> Dict[str, Any]:
        info = self.qiime_info()
        bad = {k: v for k, v in info.get("plugins", {}).items() if not str(v).startswith(expected_prefix)}
        rv = info.get("rachis_version") or info.get("rachis_release") or ""
        if bad or not str(rv).startswith(expected_prefix):
            raise PluginError("QIIME_VERSION_FAMILY_MISMATCH",
                              f"QIIME plugins/rachis versions outside {expected_prefix} family",
                              {"bad_plugins": bad, "rachis_version": rv})
        return info

    def _run_argv(self, argv: List[str], timeout: int, label: str, cwd: Optional[str] = None) -> Dict[str, Any]:
        log_dir = self.work_dir / "qiime_logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        safe_label = re.sub(r"[^A-Za-z0-9_.-]+", "_", label)[:90]
        uniq = uuid.uuid4().hex[:8]
        out_log = log_dir / f"{safe_label}_{uniq}.stdout.txt"
        err_log = log_dir / f"{safe_label}_{uniq}.stderr.txt"
        t0 = time.monotonic()
        with out_log.open("wb") as of, err_log.open("wb") as ef:
            proc = subprocess.Popen(
                [str(a) for a in argv], env=self.env, cwd=str(cwd or self.work_dir),
                shell=False, start_new_session=True, stdout=of, stderr=ef,
            )
            timed_out = False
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
        dt = time.monotonic() - t0
        so = out_log.read_text(encoding="utf-8", errors="replace")
        se = err_log.read_text(encoding="utf-8", errors="replace")
        rec = {
            "label": label,
            "argv": [str(a) for a in argv],
            "returncode": int(rc if rc is not None else -1),
            "timed_out": timed_out,
            "duration_s": round(dt, 3),
            "stdout_log": str(out_log),
            "stderr_log": str(err_log),
            "stdout_tail": so[-1200:],
            "stderr_tail": se[-1200:],
        }
        with self._cmd_lock:
            self.commands.append(rec)
            write_json(self.commands, self.commands_file)
        rec["stdout"] = so
        rec["stderr"] = se
        return rec

    def _allowed_flags(self, plugin: str, action: Optional[str]) -> set:
        if action is None:
            key = f"tools/{plugin}"
            cached = self.contract.get("tools", {}).get(key)
            args = [self.qiime, "tools", plugin, "--help"]
        else:
            key = f"{plugin}/{action}"
            cached = self.contract.get("actions", {}).get(key)
            args = [self.qiime, plugin, action, "--help"]
        with self._help_lock:
            if key in self._help_cache:
                return set(self._help_cache[key]["all_flags"])
            if cached and cached.get("all_flags"):
                self._help_cache[key] = cached
                return set(cached["all_flags"])
            res = self._run_argv(args, timeout=120, label=f"help_{key}")
            flags = sorted(set(re.findall(r"(?<!\S)--[a-zA-Z0-9][a-zA-Z0-9\-]*", res["stdout"])))
            obj = {"all_flags": flags}
            self._help_cache[key] = obj
            return set(flags)

    def _assert_flag(self, flag: str, flags: set, ctx_str: str) -> None:
        if flag not in flags:
            raise PluginError("PLUGIN_CONTRACT_MISMATCH",
                              f"flag {flag} not in local --help flags for {ctx_str}",
                              {"missing_flag": flag, "action": ctx_str})

    def action(self, plugin: str, action: str,
               inputs: Optional[Dict[str, Any]] = None,
               outputs: Optional[Dict[str, Any]] = None,
               params: Optional[Dict[str, Any]] = None,
               extra_argv: Optional[List[str]] = None,
               label: Optional[str] = None, timeout: int = 1800,
               remove_existing_outputs: bool = True) -> Dict[str, Path]:
        flags = self._allowed_flags(plugin, action)
        argv: List[str] = [self.qiime, plugin, action]
        for pname, val in (inputs or {}).items():
            if val is None:
                continue
            f = f"--i-{_kebab(pname)}"
            self._assert_flag(f, flags, f"{plugin} {action}")
            argv += [f, str(Path(val).resolve())]
        for pname, val in (outputs or {}).items():
            if val is None:
                continue
            f = f"--o-{_kebab(pname)}"
            self._assert_flag(f, flags, f"{plugin} {action}")
            vp = Path(val)
            vp.parent.mkdir(parents=True, exist_ok=True)
            if remove_existing_outputs:
                # 悬挂符号链接 exists() 为 False，也必须清理，否则 rmtree 会在链接上崩溃
                if vp.is_symlink() or vp.is_file():
                    vp.unlink()
                elif vp.exists():
                    shutil.rmtree(str(vp))
            argv += [f, str(vp.resolve())]
        for pname, val in (params or {}).items():
            if val is None:
                continue
            f = f"--p-{_kebab(pname)}"
            f_no = f"--p-no-{_kebab(pname)}"
            if isinstance(val, bool):
                if f in flags and f_no in flags:
                    argv.append(f if val else f_no)
                elif f in flags and val:
                    argv.append(f)
                elif f in flags and not val:
                    # positive-only boolean flag: omit when False (resolved default False)
                    pass
                else:
                    raise PluginError("PLUGIN_CONTRACT_MISMATCH", f"boolean flag {f} missing for {plugin} {action}", {"action": f"{plugin}/{action}"})
            elif isinstance(val, list):
                self._assert_flag(f, flags, f"{plugin} {action}")
                for item in val:
                    argv += [f, str(item)]
            else:
                self._assert_flag(f, flags, f"{plugin} {action}")
                argv += [f, str(val)]
        if extra_argv:
            for tok in extra_argv:
                if tok.startswith("--"):
                    self._assert_flag(tok, flags, f"{plugin} {action}")
            argv += [str(x) for x in extra_argv]

        lbl = label or f"{plugin}_{action}"
        res = self._run_argv(argv, timeout=timeout, label=lbl)
        if res["timed_out"] or res["returncode"] != 0:
            raise PluginError("QIIME_TIMEOUT" if res["timed_out"] else "QIIME_ACTION_FAILED",
                              f"{plugin} {action} failed (rc={res['returncode']}, timeout={res['timed_out']})",
                              {"label": lbl, "stderr_tail": res["stderr_tail"], "stdout_tail": res["stdout_tail"], "argv": argv})
        return {k: Path(v).resolve() for k, v in (outputs or {}).items() if v is not None}

    def tools_action(self, tool: str, extra_argv: List[str], label: Optional[str] = None, timeout: int = 1200) -> Dict[str, Any]:
        flags = self._allowed_flags(tool, None)
        for tok in extra_argv:
            if tok.startswith("--"):
                self._assert_flag(tok, flags, f"tools {tool}")
        res = self._run_argv([self.qiime, "tools", tool] + [str(x) for x in extra_argv], timeout=timeout, label=label or f"tools_{tool}")
        if res["timed_out"] or res["returncode"] != 0:
            raise PluginError("QIIME_TOOL_FAILED", f"qiime tools {tool} failed rc={res['returncode']}",
                              {"stderr_tail": res["stderr_tail"], "stdout_tail": res["stdout_tail"]})
        return {"returncode": res["returncode"], "stdout": res["stdout"], "stderr": res["stderr"]}

    def import_artifact(self, semantic_type: str, input_path: str | Path, output_qza: str | Path,
                        input_format: Optional[str] = None, label: Optional[str] = None) -> Path:
        out = Path(output_qza)
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.is_symlink() or out.is_file():
            out.unlink()
        elif out.exists():
            shutil.rmtree(str(out))
        args = ["--type", semantic_type, "--input-path", str(Path(input_path).resolve()), "--output-path", str(out.resolve())]
        if input_format:
            args += ["--input-format", input_format]
        self.tools_action("import", args, label=label or f"import_{out.stem}", timeout=1800)
        return out

    def validate_qza(self, qza_path: str | Path) -> Dict[str, Any]:
        qp = str(Path(qza_path).resolve())
        try:
            self.tools_action("validate", [qp, "--level", "max"], label=f"validate_{Path(qp).stem}", timeout=600)
            return {"path": qp, "passed": True, "level": "max", "returncode": 0}
        except PluginError as exc:
            return {"path": qp, "passed": False, "level": "max", "error": str(exc)[:500]}

    def export_boundary(self, qza_path: str | Path, export_dir: str | Path) -> Dict[str, Any]:
        ed = Path(export_dir)
        if ed.is_symlink() or ed.is_file():
            ed.unlink()
        elif ed.exists() and any(ed.iterdir()):
            shutil.rmtree(str(ed))
        ed.mkdir(parents=True, exist_ok=True)
        info = inspect_qza_zip(str(qza_path))
        self.tools_action("export", ["--input-path", str(Path(qza_path).resolve()), "--output-path", str(ed.resolve())],
                          label=f"export_{Path(qza_path).stem}", timeout=900)
        files = sorted(p.name for p in ed.rglob("*") if p.is_file())
        return {
            "export_dir": str(ed.resolve()),
            "files": files,
            "parent_qza_uuid": info["uuid"],
            "parent_qza_sha256": sha256_file(qza_path),
            "provenance_dropped_export": True,
            "note_zh": "原生文件在边界经 qiime tools export 导出，原生导出文件不含 QIIME provenance DAG；父 .qza 完整保留。",
        }

    def replay_provenance(self, qza_paths: List[str], out_dir: str | Path) -> Dict[str, Any]:
        od = Path(out_dir)
        od.mkdir(parents=True, exist_ok=True)
        items = []
        all_ok = True
        for idx, qp in enumerate(qza_paths):
            sp = od / f"replay_{idx}_{Path(qp).stem}.sh"
            # Note: --metadata-out-dir is mutually exclusive with --no-parse-metadata in rachis replay_provenance.
            args = [
                "--in-fp", str(Path(qp).resolve()),
                "--out-fp", str(sp.resolve()),
                "--usage-driver", "cli",
                "--no-dump-recorded-metadata",
                "--no-parse-metadata",
                "--validate-checksums",
            ]
            try:
                self.tools_action("replay-provenance", args, label=f"replay_prov_{idx}", timeout=600)
                bp = subprocess.run(["/bin/bash", "-n", str(sp)], capture_output=True, text=True, timeout=30)
                ok = (sp.is_file() and sp.stat().st_size > 0 and bp.returncode == 0)
            except Exception as exc:
                ok = False
                items.append({"qza": qp, "ok": False, "error": str(exc)[:300]})
                all_ok = False
                continue
            if not ok:
                all_ok = False
            items.append({
                "qza": qp, "ok": ok,
                "replay_script": str(sp),
                "replay_script_sha256": sha256_file(sp) if sp.is_file() else None,
                "bash_n_syntax_ok": bp.returncode == 0,
                "script_size": sp.stat().st_size if sp.is_file() else 0,
            })
        return {
            "method": "qiime tools replay-provenance --usage-driver cli (生成可执行重放脚本 + bash -n 语法校验 + checksums 验证)",
            "passed": all_ok and bool(items),
            "items": items,
            "executed_replay_script": False,
            "note_zh": "已用 QIIME 原生 replay-provenance 解析 provenance DAG 并生成可执行重放脚本且通过 bash -n 语法检查；未二次重放整条链以避免重复重型计算。",
        }

    def run_qiime_python_helper(self, mode: str, extra_args: List[str], out_json: str | Path, timeout: int = 900) -> Any:
        helper = Path(__file__).resolve().parents[2] / "qiime_helpers" / "read_artifacts.py"
        if not helper.is_file():
            # Bundle layout: helper lives directly inside runtime_bundle/qiime_helpers (parents[2] already runtime_bundle)
            alt = Path(__file__).resolve().parents[2] / "qiime_helpers" / "read_artifacts.py"
            helper = alt
        out_p = Path(out_json)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        cmd = [self.python, "-B", str(helper), "--mode", mode, "--out-json", str(out_p.resolve())] + [str(a) for a in extra_args]
        res = self._run_argv(cmd, timeout=timeout, label=f"qhelper_{mode}")
        if res["returncode"] != 0:
            raise PluginError("QIIME_HELPER_FAILED", f"QIIME artifact helper {mode} failed rc={res['returncode']}",
                              {"stderr_tail": res["stderr_tail"], "mode": mode})
        return json.loads(out_p.read_text(encoding="utf-8"))

    def write_qiime_metadata_tsv(self, metadata_csv_or_tsv: str | Path, out_tsv: str | Path,
                                 categorical_columns: Optional[Iterable[str]] = None,
                                 numeric_columns: Optional[Iterable[str]] = None) -> Path:
        src = Path(metadata_csv_or_tsv)
        delim = "\t" if src.suffix.lower() == ".tsv" else ","
        rows: List[Dict[str, str]] = []
        with src.open("r", encoding="utf-8-sig", newline="") as f:
            rdr = csv.reader(f, delimiter=delim)
            all_rows = list(rdr)
        if not all_rows:
            raise PluginError("EMPTY_METADATA", "metadata file is empty")
        header = [h.strip() for h in all_rows[0]]
        data_rows = all_rows[1:]
        # Drop QIIME #q2:types row if present in input
        if data_rows and data_rows[0] and data_rows[0][0].strip().startswith("#q2:types"):
            data_rows = data_rows[1:]
        cat_set = set(categorical_columns or [])
        num_set = set(numeric_columns or [])
        # ID candidate columns forced categorical
        for i, h in enumerate(header):
            hl = h.lower()
            if hl in ("sample_id", "sample-id", "subject", "subject_id", "batch", "study_id", "patient", "site") or hl.endswith("_id"):
                cat_set.add(h)
        id_candidates = [c for c in ("sample-id", "sample_id", "sampleid") if c in header]
        first_name = id_candidates[0] if id_candidates else header[0]
        first_idx = header.index(first_name)
        reordered_cols = [first_idx]
        for i in range(len(header)):
            if i != reordered_cols[0]:
                reordered_cols.append(i)
        final_header = ["sample-id"] + [header[i] for i in reordered_cols[1:]]

        # Determine qiime types
        qtypes = []
        for pos in reordered_cols:
            h = header[pos]
            if h == first_name:
                continue
            vals = [r[pos].strip() for r in data_rows if pos < len(r) and r[pos] is not None and r[pos].strip() != "" and not r[pos].strip().startswith("#")]
            if h in cat_set:
                qtypes.append("categorical")
                continue
            if h in num_set:
                qtypes.append("numeric")
                continue
            if vals and all(re.fullmatch(r"[+-]?\d+", v) for v in vals):
                # Integer-like columns default to categorical unless explicitly numeric (avoids integer IDs becoming covariates)
                qtypes.append("categorical")
            elif vals and all(_is_finite_float_str(v) for v in vals):
                qtypes.append("numeric")
            else:
                # Non-numeric strings must be categorical (never label 'ctrl'/'treat' as numeric)
                qtypes.append("categorical")
        types_row = ["#q2:types"] + qtypes
        assert len(types_row) == len(final_header), (len(types_row), len(final_header))

        outp = Path(out_tsv)
        outp.parent.mkdir(parents=True, exist_ok=True)
        with outp.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, delimiter="\t", lineterminator="\n")
            w.writerow(final_header)
            w.writerow(types_row)
            for r in data_rows:
                if not r or all(not str(c).strip() for c in r):
                    continue
                row_vals = [r[i].strip() if i < len(r) and r[i] is not None else "" for i in reordered_cols]
                w.writerow(row_vals)
        return outp

    def write_qiime_metadata_for_columns(self, data_csv: str | Path, out_tsv: str | Path,
                                         sample_id_col: str, categorical_columns: Iterable[str],
                                         keep_columns: Optional[Iterable[str]] = None) -> Path:
        """Build QIIME metadata TSV from a combined data table selecting specific metadata columns."""
        import pandas as pd
        df = pd.read_csv(data_csv, sep="\t" if str(data_csv).endswith(".tsv") else ",")
        if sample_id_col not in df.columns:
            raise PluginError("SAMPLE_ID_COLUMN_MISSING", f"{sample_id_col} not in metadata table")
        cols = list(keep_columns) if keep_columns else [sample_id_col] + list(categorical_columns)
        seen = []
        for c in [sample_id_col] + cols:
            if c not in seen and c in df.columns:
                seen.append(c)
        sub = df[seen].copy()
        sub = sub.rename(columns={sample_id_col: "sample-id"})
        tmp_csv = Path(out_tsv).with_suffix(".source.csv")
        sub.to_csv(tmp_csv, index=False)
        cat_list = [c for c in categorical_columns if c != sample_id_col and c in sub.columns]
        return self.write_qiime_metadata_tsv(tmp_csv, out_tsv, categorical_columns=cat_list,
                                             numeric_columns=[c for c in sub.columns if c not in cat_list and c != "sample-id"])


def validate_qzas_parallel(qb: "QBridge", qza_paths: list, max_workers: int = 6) -> list:
    import concurrent.futures
    uniq = []
    seen = set()
    for q in qza_paths:
        s = str(q)
        if s not in seen:
            seen.add(s)
            uniq.append(s)
    if not uniq:
        return []
    workers = min(max_workers, len(uniq))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(qb.validate_qza, uniq))
    return results
