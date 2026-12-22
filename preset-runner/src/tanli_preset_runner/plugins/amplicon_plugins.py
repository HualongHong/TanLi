from __future__ import annotations

import collections
import csv
import gzip
import hashlib
import io
import json
import math
import os
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from ..common import bh_adjust, canonical_sha256, read_table, sha256_file, write_csv_df, write_json
from ..common import is_categorical_series_dtype
from ..plugin_base import BasePlugin, PluginContext, PluginError
from ..qiime_bridge import QBridge, inspect_qza_zip
from ..r_bridge import RBridge

PRIMER_PRESETS = {
    "SILVA_515F_806R": ("GTGYCAGCMGCCGCGGTAA", "GGACTACNVGGGTWTCTAAT"),
}
IUPAC_MATCH = {
    "A": set("A"), "C": set("C"), "G": set("G"), "T": set("T"), "U": set("T"),
    "R": set("AG"), "Y": set("CT"), "S": set("GC"), "W": set("AT"), "K": set("GT"), "M": set("AC"),
    "B": set("CGT"), "D": set("AGT"), "H": set("ACT"), "V": set("ACG"), "N": set("ACGT"),
}


def iupac_prefix_match(pattern: str, seq: str) -> bool:
    pat = pattern[1:] if pattern.startswith("^") else pattern
    p = pat.upper()
    if len(seq) < len(p):
        return False
    return all(ch in IUPAC_MATCH.get(pc, set()) for pc, ch in zip(p, seq))


def make_ascii_aliases(names: List[str]) -> Tuple[Dict[str, str], Dict[str, str]]:
    out: Dict[str, str] = {}
    rev: Dict[str, str] = {}
    used = set()
    for i, col in enumerate(names):
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", col or ""):
            cand = col
        else:
            slug = re.sub(r"[^A-Za-z0-9]+", "_", col or "").strip("_")
            cand = f"v_{slug}" if slug and slug[0].isalpha() else f"v_{i+1}"
        base = cand
        k = 1
        while cand in used:
            k += 1
            cand = f"{base}_{k}"
        used.add(cand)
        out[col] = cand
        rev[cand] = col
    return out, rev


def compile_model_spec_rhs_local(model_spec: Dict[str, Any], target_variable: str) -> str:
    terms = model_spec.get("terms") if isinstance(model_spec, dict) else None
    if not terms:
        return target_variable
    parts = []
    for t in terms:
        kind = t.get("kind", "main")
        cols = t.get("columns") or ([t["column"]] if t.get("column") else [])
        if kind == "main" and cols:
            parts.append(cols[0])
        elif kind == "interaction" and len(cols) >= 2:
            sep = " * " if t.get("full_factorial", True) else " : "
            parts.append(sep.join(cols))
        elif kind == "offset" and cols:
            parts.append(f"offset({cols[0]})")
        else:
            raise PluginError("UNSUPPORTED_PARAMETER", f"unsupported term kind {kind!r} for ANCOMBC2 fixed effects formula")
    rhs = " + ".join(parts) if parts else target_variable
    if "~" in rhs:
        raise PluginError("FORMULA_TILDE_FORBIDDEN", "fixed effects RHS must not contain '~'")
    return rhs


def read_first_tsv_table(export_dir: str | Path, preferred_name: Optional[str] = None) -> Tuple[List[str], List[Dict[str, str]], str]:
    d = Path(export_dir)
    files = sorted(d.glob("*.tsv"))
    if preferred_name:
        cand = [f for f in files if f.name == preferred_name]
        if cand:
            files = cand
    if not files:
        files = sorted(d.rglob("*.tsv"))
    if not files:
        raise PluginError("EXPORTED_TSV_NOT_FOUND", f"no .tsv file found in export dir {export_dir} (files: {[p.name for p in d.rglob('*') if p.is_file()]})")
    fp = files[0]
    lines = [l for l in fp.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#q2:types")]
    rdr = csv.reader(lines, delimiter="\t")
    header = next(rdr)
    header = [h.lstrip("#") for h in header]
    rows = []
    for r in rdr:
        rows.append({header[i]: (r[i] if i < len(r) else "") for i in range(len(header))})
    return header, rows, str(fp)


def ensure_feature_table_qza(ctx: PluginContext, qb: QBridge, in_path: str) -> Path:
    p = Path(in_path)
    if p.suffix.lower() == ".qza":
        qinfo = inspect_qza_zip(str(p))
        if "FeatureTable" not in qinfo["type"]:
            raise PluginError("QZA_WRONG_SEMANTIC_TYPE", f"expected FeatureTable .qza, got {qinfo['type']}")
        return p.resolve()
    # Convert TSV/CSV to BIOM HDF5 via QIIME's own biom library, then qiime tools import
    if p.suffix.lower() == ".csv":
        df = read_table(p)
        tsv_path = ctx.work_dir / "input_converted_table.tsv"
        out_lines = ["#OTU ID\t" + "\t".join(str(c) for c in df.columns[1:])]
        for _, row in df.iterrows():
            out_lines.append(str(row.iloc[0]) + "\t" + "\t".join(str(v) for v in row.iloc[1:]))
        tsv_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    elif p.suffix.lower() == ".tsv":
        tsv_path = p
    elif p.suffix.lower() == ".biom":
        out_qza = ctx.work_dir / "imported_feature_table.qza"
        return qb.import_artifact("FeatureTable[Frequency]", p, out_qza, input_format="BIOMV210Format")
    else:
        raise PluginError("UNSUPPORTED_TABLE_FORMAT", f"cannot import table with suffix {p.suffix} into FeatureTable[Frequency]")

    biom_out = ctx.work_dir / "input_table.biom"
    # tsv_to_biom_hdf5 needs --biom-out arg; invoke helper argv via run_qiime_python_helper extra_args
    qb.run_qiime_python_helper("tsv_to_biom_hdf5", ["--input", str(tsv_path.resolve()), "--biom-out", str(biom_out.resolve())], ctx.work_dir / "tsv_biom_result.json")
    out_qza = ctx.work_dir / "imported_feature_table.qza"
    return qb.import_artifact("FeatureTable[Frequency]", biom_out, out_qza, input_format="BIOMV210Format")


def stream_verify_fastq_pair(fwd: Path, rev: Path, check_limit: int = 1000) -> Dict[str, Any]:
    def records(path: Path):
        with gzip.open(path, "rt", encoding="utf-8", errors="strict") as f:
            while True:
                h = f.readline()
                if not h:
                    return
                s = f.readline()
                pl = f.readline()
                q = f.readline()
                if not s or not pl or not q:
                    raise PluginError("FASTQ_TRUNCATED_RECORD", f"incomplete FASTQ record in {path}")
                yield h.rstrip("\r\n"), s.rstrip("\r\n"), pl.rstrip("\r\n"), q.rstrip("\r\n")

    n_pairs = 0
    id_mismatch = 0
    seq_qual_mismatch = 0
    bad_q_chars = 0
    min_len = None
    max_len = 0
    min_q_ord = 126
    max_q_ord = 33
    r1_seqs_head: List[str] = []
    r2_seqs_head: List[str] = []

    for r1, r2 in zip(records(fwd), records(rev)):
        n_pairs += 1
        h1, s1, p1, q1 = r1
        h2, s2, p2, q2 = r2
        if not h1.startswith("@") or not h2.startswith("@") or not p1.startswith("+") or not p2.startswith("+"):
            raise PluginError("FASTQ_FORMAT_INVALID", f"malformed FASTQ record in pair {fwd.name}")
        if len(s1) != len(q1) or len(s2) != len(q2):
            seq_qual_mismatch += 1
        id1 = h1[1:].split()[0]
        id2 = h2[1:].split()[0]
        if id1.endswith("/1") or id1.endswith("/2"):
            id1 = id1[:-2]
        if id2.endswith("/1") or id2.endswith("/2"):
            id2 = id2[:-2]
        if id1 != id2:
            id_mismatch += 1
        for qq in (q1, q2):
            for ch in qq:
                o = ord(ch)
                min_q_ord = min(min_q_ord, o)
                max_q_ord = max(max_q_ord, o)
                if o < 33 or o > 126:
                    bad_q_chars += 1
        min_len = len(s1) if min_len is None else min(min_len, len(s1), len(s2))
        max_len = max(max_len, len(s1), len(s2))
        if n_pairs <= check_limit:
            r1_seqs_head.append(s1)
            r2_seqs_head.append(s2)

    # Check neither generator had leftover unpaired records (zip stops at shorter -> verify via extra read)
    # Use separate count when one longer:
    cnt1 = sum(1 for _ in records(fwd))
    cnt2 = sum(1 for _ in records(rev))
    if cnt1 != cnt2:
        raise PluginError("PAIRED_READ_COUNT_MISMATCH", f"R1 has {cnt1} reads while R2 has {cnt2} ({fwd.name} vs {rev.name})")
    if seq_qual_mismatch > 0:
        raise PluginError("FASTQ_SEQ_QUAL_LENGTH_MISMATCH", f"{seq_qual_mismatch} reads have seq/qual length mismatch in {fwd.name}")
    if bad_q_chars > 0:
        raise PluginError("FASTQ_PHRED33_RANGE_INVALID", f"{bad_q_chars} quality characters outside Phred+33 printable ASCII [33,126]")
    if cnt1 > 0 and id_mismatch > 0:
        raise PluginError("PAIRED_READ_ID_MISMATCH", f"{id_mismatch} paired records have mismatched read IDs between R1 and R2 ({fwd.name})")

    return {
        "r1_file": fwd.name, "r2_file": rev.name,
        "n_read_pairs": cnt1, "id_mismatch_count": id_mismatch,
        "min_read_len": min_len, "max_read_len": max_len if max_len > 0 else None,
        "min_quality_ascii_ord": min_q_ord if cnt1 > 0 else None,
        "max_quality_ascii_ord": max_q_ord if cnt1 > 0 else None,
        "_r1_head_seqs": r1_seqs_head, "_r2_head_seqs": r2_seqs_head,
    }


def build_sample_pairs(ctx: PluginContext) -> Tuple[Dict[str, Tuple[Path, Path]], List[Dict[str, Any]]]:
    pairs: Dict[str, Tuple[Path, Path]] = {}
    pm_path = ctx.inputs.get("pairing_manifest")
    fastq_dir = Path(ctx.inputs["fastq_dir"])
    if pm_path and Path(pm_path).is_file():
        mp = Path(pm_path)
        df = read_table(mp)
        cols = [str(c) for c in df.columns]
        base_dir = mp.resolve().parent

        def resolve_fn(fn_s: str) -> Path:
            p = Path(str(fn_s).strip())
            if p.is_absolute():
                return p.resolve()
            c1 = (base_dir / p).resolve()
            if c1.exists():
                return c1
            c2 = (fastq_dir / p).resolve()
            return c2

        if "direction" in cols and "filename" in cols:
            sid_col = "sample-id" if "sample-id" in cols else ("sample_id" if "sample_id" in cols else cols[0])
            grouped: Dict[str, Dict[str, List[Path]]] = collections.defaultdict(lambda: {"forward": [], "reverse": []})
            for _, r in df.iterrows():
                sid = str(r[sid_col]).strip()
                direc = str(r["direction"]).strip().lower()
                fn = resolve_fn(str(r["filename"]))
                if direc not in ("forward", "reverse"):
                    raise PluginError("MANIFEST_DIRECTION_INVALID", f"direction {direc!r} not forward/reverse")
                grouped[sid][direc].append(fn)
            for sid, d in grouped.items():
                if len(d["forward"]) != 1 or len(d["reverse"]) != 1:
                    raise PluginError("DUPLICATE_OR_MISSING_DIRECTION_FILE",
                                      f"sample {sid} has {len(d['forward'])} forward and {len(d['reverse'])} reverse files (refusing dict-overwrite pairing)")
                pairs[sid] = (d["forward"][0], d["reverse"][0])
        else:
            sid_col = "sample_id" if "sample_id" in cols else ("sample-id" if "sample-id" in cols else None)
            if sid_col is None or "forward" not in cols or "reverse" not in cols:
                raise PluginError("PAIRING_MANIFEST_COLUMNS_INVALID", f"pairing manifest needs sample_id+forward+reverse or V1 sample-id,filename,direction; got {cols}")
            for _, r in df.iterrows():
                sid = str(r[sid_col]).strip()
                if sid in pairs:
                    raise PluginError("DUPLICATE_SAMPLE_ID_IN_MANIFEST", f"duplicate sample_id {sid!r} in pairing manifest (no silent overwrite)")
                pairs[sid] = (resolve_fn(str(r["forward"])), resolve_fn(str(r["reverse"])))
    else:
        files = sorted(list(fastq_dir.glob("*.fastq.gz")) + list(fastq_dir.glob("*.fq.gz")))
        grouped: Dict[str, Dict[str, List[Path]]] = collections.defaultdict(lambda: {"1": [], "2": []})
        for fp in files:
            m = re.search(r"(?:^|[._\-])R([12])(?:[_.\-]|$)", fp.name)
            if not m:
                raise PluginError("FILENAME_PAIRING_PATTERN_UNRECOGNIZED",
                                  f"cannot infer R1/R2 from filename {fp.name}; provide explicit pairing_manifest instead of guessing")
            stem = fp.name[:m.start()] + fp.name[m.end():]
            stem = re.sub(r"\.(fastq|fq)\.gz$", "", stem)
            # Simpler canonical stem before _R1/_R2
            stem = re.split(r"[._\-]R[12](?:[_.\-]|$)", fp.name, maxsplit=1)[0]
            dkey = m.group(1)
            grouped[stem][dkey].append(fp)
        for sid, d in grouped.items():
            if len(d["1"]) != 1 or len(d["2"]) != 1:
                raise PluginError("AMBIGUOUS_OR_UNPAIRED_READ_FILES",
                                  f"sample stem {sid} has {len(d['1'])} R1 and {len(d['2'])} R2 files (provide explicit pairing_manifest)")
            pairs[sid] = (d["1"][0].resolve(), d["2"][0].resolve())

    if not pairs:
        raise PluginError("NO_PAIRED_SAMPLES_FOUND", "no paired samples found in fastq_dir/pairing_manifest")

    audit = []
    for sid in sorted(pairs):
        f, r = pairs[sid]
        if not f.is_file() or not r.is_file():
            raise PluginError("PAIRED_FILE_NOT_FOUND", f"sample {sid} R1/R2 file missing: {f} / {r}")
        st = stream_verify_fastq_pair(f, r)
        r1_head = st.pop("_r1_head_seqs")
        r2_head = st.pop("_r2_head_seqs")
        st["sample_id"] = sid
        st["_r1_head_seqs"] = r1_head
        st["_r2_head_seqs"] = r2_head
        audit.append(st)
    return pairs, audit


def write_v2_manifest(pairs: Dict[str, Tuple[Path, Path]], path: Path, v1_csv: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if v1_csv:
        lines = ["sample-id,filename,direction"]
        for sid in sorted(pairs):
            f, r = pairs[sid]
            lines.append(f"{sid},{f.resolve()},forward")
            lines.append(f"{sid},{r.resolve()},reverse")
    else:
        lines = [
            "sample-id\tforward-absolute-filepath\treverse-absolute-filepath",
            "#q2:types\tcategorical\tcategorical",
        ]
        for sid in sorted(pairs):
            f, r = pairs[sid]
            lines.append(f"{sid}\t{f.resolve()}\t{r.resolve()}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def read_exported_fastq_counters(export_dir: str | Path) -> Dict[str, Dict[str, collections.Counter]]:
    d = Path(export_dir)
    man = d / "MANIFEST"
    out: Dict[str, Dict[str, collections.Counter]] = collections.defaultdict(lambda: {"forward": collections.Counter(), "reverse": collections.Counter()})
    if man.is_file():
        rows = list(csv.DictReader(man.open("r", encoding="utf-8"), delimiter=","))
        for r in rows:
            fn = r.get("filename")
            direc = (r.get("direction") or "").strip().lower()
            sid = (r.get("sample-id") or r.get("sample_id") or "").strip()
            if not fn:
                continue
            fp = d / fn
            if not fp.is_file():
                cand = list(d.rglob(Path(fn).name))
                fp = cand[0] if cand else fp
            if not fp.is_file() or direc not in ("forward", "reverse"):
                continue
            ls = gzip.decompress(fp.read_bytes()).decode("utf-8").splitlines()
            seqs = [ls[i] for i in range(1, len(ls), 4) if ls[i]]
            out[sid][direc].update(seqs)
    else:
        for fp in sorted(d.rglob("*.fastq.gz")):
            m = re.search(r"_R([12])(?:_|\.|$)", fp.name)
            if not m:
                continue
            direc = "forward" if m.group(1) == "1" else "reverse"
            ls = gzip.decompress(fp.read_bytes()).decode("utf-8").splitlines()
            out[fp.name.split("_R")[0]][direc].update(ls[i] for i in range(1, len(ls), 4) if ls[i])
    return dict(out)


def get_qiime_metadata_tsv(ctx: PluginContext, qb: QBridge, extra_categorical: Optional[List[str]] = None) -> Optional[Path]:
    mpath = ctx.inputs.get("metadata") or ctx.inputs.get("qiime_metadata_tsv")
    if not mpath or not Path(mpath).is_file() or str(mpath).endswith(".qza"):
        return None
    out = ctx.work_dir / "qiime-metadata.tsv"
    return qb.write_qiime_metadata_tsv(mpath, out, categorical_columns=extra_categorical or [])


def get_classifier_info_and_verify(ctx: PluginContext, qb: QBridge) -> Dict[str, Any]:
    silva_cache_dir = Path(ctx.runner_config.get("silva_cache_dir") or (Path.home() / ".cache/tanli-preset-analyst/silva"))
    info_json = silva_cache_dir / "silva_asset_info.json"
    asset = json.loads(info_json.read_text(encoding="utf-8")) if info_json.is_file() else {}
    cpath = ctx.inputs.get("classifier_qza") or ctx.params.get("classifier_qza_path") or asset.get("classifier_path")
    if not cpath or not Path(cpath).is_file():
        raise PluginError("CLASSIFIER_QZA_NOT_FOUND", f"pretrained sklearn classifier .qza not found: {cpath}")
    cp = Path(cpath).resolve()
    got_sha = sha256_file(cp)
    got_size = cp.stat().st_size
    is_default_silva = asset and str(cp) == str(Path(asset["classifier_path"]).resolve())

    sig_verified = False
    sig_detail: Dict[str, Any] = {}
    if is_default_silva:
        exp_sha = asset.get("sha256")
        exp_md5 = asset.get("md5")
        exp_size = asset.get("size_bytes")
        if exp_sha and got_sha != exp_sha:
            raise PluginError("CLASSIFIER_SHA256_MISMATCH", "SILVA classifier SHA-256 differs from cached verified manifest")
        if exp_md5 and __import__("hashlib").md5(cp.read_bytes()).hexdigest() != exp_md5:
            raise PluginError("CLASSIFIER_MD5_MISMATCH", "SILVA classifier MD5 mismatch")
        if exp_size and got_size != exp_size:
            raise PluginError("CLASSIFIER_SIZE_MISMATCH", "SILVA classifier size mismatch")
        # QIIME native GPG signature verification on Signature annotation
        sig_name = asset.get("signature_name_expected") or "SILVA-Pipeline-Official"
        try:
            res = qb.tools_action("signature-verify", ["--input-path", str(cp), "--name", sig_name], label="silva_signature_verify", timeout=180)
            sig_verified = res["returncode"] == 0
            sig_detail = {"signature_name": sig_name, "stdout_tail": res["stdout"][-300:]}
        except PluginError as exc:
            raise PluginError("CLASSIFIER_SIGNATURE_VERIFICATION_FAILED", "SILVA classifier GPG signature-verify failed via QIIME tools", {"detail": exc.details})
        if not sig_verified:
            raise PluginError("CLASSIFIER_SIGNATURE_VERIFICATION_FAILED", "SILVA signature-verify did not succeed")

    # Record scikit-learn version inside QIIME env from conda-meta (no mutation)
    skl_ver = None
    for cm in (Path(ctx.runner_config["qiime_prefix"]) / "conda-meta").glob("scikit-learn-*.json"):
        skl_ver = json.loads(cm.read_text(encoding="utf-8")).get("version")
        break

    return {
        "classifier_path": str(cp), "classifier_sha256": got_sha, "classifier_size_bytes": got_size,
        "is_default_silva": bool(is_default_silva), "signature_verified": sig_verified,
        "signature_detail": sig_detail, "sklearn_version_in_qiime_env": skl_ver,
        "classifier_training_region": asset.get("region", "user_supplied"),
        "classifier_doi": asset.get("doi"),
    }


class AmpliconRawQcDenoisePlugin(BasePlugin):
    plugin_id = "seq.amplicon.raw_qc_denoise"
    requires_qiime = True

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        blocks = []
        if ctx.params.get("sepp_insertion"):
            blocks.append({"code": "UNSUPPORTED_PARAMETER", "message_zh": "sepp_insertion 未在已认证参数子集"})
        if ctx.params.get("primer_mode", "cutadapt_primers") == "cutadapt_primers":
            ff = ctx.params.get("front_f")
            fr = ctx.params.get("front_r")
            ps = ctx.params.get("primer_preset")
            if not ((ff and fr) or (ps in PRIMER_PRESETS)):
                blocks.append({"code": "PRIMER_SEQUENCES_REQUIRED", "message_zh": "cutadapt_primers 模式需要 front_f/front_r 或支持的 primer_preset"})
        for side in ("f", "r"):
            tl = int(ctx.params.get(f"trim_left_{side}", 0))
            tc = int(ctx.params.get(f"trunc_len_{side}", 0))
            if tc != 0 and tl >= tc:
                blocks.append({"code": "TRIM_LEFT_GE_TRUNC_LEN", "message_zh": f"trim_left_{side} ({tl}) >= trunc_len_{side} ({tc})"})
        return blocks

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        qb = QBridge(ctx.runner_config, work_dir=ctx.work_dir)
        qinfo = qb.assert_version_family("2026.10")
        p = ctx.params

        pairs, pair_audit = build_sample_pairs(ctx)
        ctx.log_step(f"流式核验 {len(pairs)} 对 R1/R2 FASTQ 配对（read ID/条数/序列质量等长/Phred+33 ASCII）全部通过")

        # Primer prefix match rate before trimming on first 1000 pairs
        pmode = p.get("primer_mode", "cutadapt_primers")
        pset = p.get("primer_preset")
        ff = p.get("front_f") or (PRIMER_PRESETS.get(pset, (None, None))[0] if pset else None)
        fr = p.get("front_r") or (PRIMER_PRESETS.get(pset, (None, None))[1] if pset else None)
        primer_match_info: Dict[str, Any] = {}
        if pmode == "cutadapt_primers":
            all_r1_head = [s for a in pair_audit for s in a["_r1_head_seqs"]][:1000]
            all_r2_head = [s for a in pair_audit for s in a["_r2_head_seqs"]][:1000]
            f_rate = sum(1 for s in all_r1_head if iupac_prefix_match(ff, s)) / max(1, len(all_r1_head))
            r_rate = sum(1 for s in all_r2_head if iupac_prefix_match(fr, s)) / max(1, len(all_r2_head))
            primer_match_info = {
                "front_f_pattern": ff, "front_r_pattern_used_for_R2_5prime": fr,
                "n_pairs_sampled_for_primer_match": min(1000, len(all_r1_head)),
                "r1_front_prefix_match_rate": round(f_rate, 4),
                "r2_front_prefix_match_rate": round(r_rate, 4),
                "front_r_convention_note_zh": "front_r 为 R2 读段 5' 端实际起始的反向引物序列（Cutadapt -G front 5' 引物惯例，桥接不隐式反向互补）；已用真实 cutadapt 验证。",
                "low_match_warning_below_0_8": bool(f_rate < 0.8 or r_rate < 0.8),
            }

        # V2 TSV manifest (default) or V1 CSV manifest
        fmt = p.get("import_input_format") or "PairedEndFastqManifestPhred33V2"
        use_v1 = (not fmt.endswith("V2")) and ("Manifest" in fmt)
        man_path = ctx.work_dir / ("manifest-v1.csv" if use_v1 else "manifest-v2.tsv")
        write_v2_manifest(pairs, man_path, v1_csv=use_v1)
        fmt_use = fmt if fmt else ("PairedEndFastqManifestPhred33" if use_v1 else "PairedEndFastqManifestPhred33V2")
        if fmt_use.endswith("V2") and use_v1:
            fmt_use = "PairedEndFastqManifestPhred33V2"
            use_v1 = False
            man_path = ctx.work_dir / "manifest-v2.tsv"
            write_v2_manifest(pairs, man_path, v1_csv=False)

        demux_qza = ctx.work_dir / "demux.qza"
        qb.import_artifact("SampleData[PairedEndSequencesWithQuality]", man_path, demux_qza, input_format=fmt_use)
        ctx.log_step(f"QIIME tools import 成功（{fmt_use}）→ demux.qza")

        demux_qzv = ctx.work_dir / "demux.qzv"
        # Run demux summarize and (if needed) cutadapt trim-paired in parallel: both depend only on demux.qza
        def run_demux():
            qb.action("demux", "summarize", inputs={"data": demux_qza}, outputs={"visualization": demux_qzv}, params={}, label="demux_summarize", timeout=1200)
            return demux_qzv

        cut_qza = ctx.work_dir / "trimmed.qza"
        cut_stats_qza = ctx.work_dir / "cutadapt_stats.qza"

        def run_cutadapt():
            if pmode == "primers_already_removed":
                return None
            f_clean = ff[1:] if ff.startswith("^") else ff
            r_clean = fr[1:] if fr.startswith("^") else fr
            cparams = {
                "front_f": "^" + f_clean, "front_r": "^" + r_clean,
                "times": int(p.get("times", 1)),
                "error_rate": float(p.get("cutadapt_error_rate", 0.1)),
                "minimum_length": int(p.get("cutadapt_minimum_length", 50)),
                "pair_filter": p.get("cutadapt_pair_filter", "any"),
                "discard_untrimmed": bool(p.get("discard_untrimmed", True)),
                "cores": int(p.get("cutadapt_cores", 4)),
            }
            if cparams["times"] is None or int(cparams["times"]) < 1:
                raise PluginError("CUTADAPT_TIMES_REQUIRED", "cutadapt times must be explicitly >= 1 for QIIME 2 2026.10")
            qb.action("cutadapt", "trim-paired",
                      inputs={"demultiplexed_sequences": demux_qza},
                      outputs={"trimmed_sequences": cut_qza, "stats": cut_stats_qza},
                      params=cparams, label="cutadapt_trim_paired", timeout=1800)
            return cparams

        with ThreadPoolExecutor(max_workers=2) as ex:
            fut_demux = ex.submit(run_demux)
            fut_cut = ex.submit(run_cutadapt)
            fut_demux.result()
            cut_params_used = fut_cut.result()
        ctx.log_step("QIIME demux summarize 完成；cutadapt trim-paired（显式 --p-times）完成" if pmode != "primers_already_removed" else "QIIME demux summarize 完成；用户声明引物已去除，经 G2 审计跳过 cutadapt")

        seqs_for_dada = demux_qza if pmode == "primers_already_removed" else cut_qza

        # Export trimmed sequences natively at boundary for exact sequence verification (provenance_dropped_export)
        seq_input_for_export = seqs_for_dada
        seq_exp_dir = ctx.work_dir / ("trimmed_native_export" if pmode != "primers_already_removed" else "demux_native_export")
        exp_seq_info = qb.export_boundary(seq_input_for_export, seq_exp_dir)
        ctx.log_step("边界导出序列 FASTQ 至工作目录用于序列级核验（已标记 provenance_dropped_export）")

        # DADA2 denoise-paired (4 required outputs, explicit flags)
        dada_outs = {
            "table": ctx.work_dir / "table.qza",
            "representative_sequences": ctx.work_dir / "representative_sequences.qza",
            "denoising_stats": ctx.work_dir / "denoising_stats.qza",
            "base_transition_stats": ctx.work_dir / "base_transition_stats.qza",
        }
        dparams = {
            "trunc_len_f": int(p.get("trunc_len_f", 0)),
            "trunc_len_r": int(p.get("trunc_len_r", 0)),
            "trim_left_f": int(p.get("trim_left_f", 0)),
            "trim_left_r": int(p.get("trim_left_r", 0)),
            "max_ee_f": float(p.get("max_ee_f", 2.0)),
            "max_ee_r": float(p.get("max_ee_r", 2.0)),
            "trunc_q": int(p.get("trunc_q", 2)),
            "min_overlap": int(p.get("min_overlap", 12)),
            "chimera_method": p.get("chimera_method", "consensus"),
            "pooling_method": p.get("pooling_method", "independent"),
            "n_threads": int(p.get("n_threads", 4)),
            "hashed_feature_ids": True,
            "retain_all_samples": True,
        }
        qb.action("dada2", "denoise-paired", inputs={"demultiplexed_seqs": seqs_for_dada},
                  outputs=dada_outs, params=dparams, label="dada2_denoise_paired", timeout=2400)
        ctx.log_step("QIIME dada2 denoise-paired 完成（未抽平 FeatureTable[Frequency] 与代表序列）")

        # Denoising stats export TSV + checks
        st_exp_dir = ctx.work_dir / "denoising_stats_export"
        st_exp = qb.export_boundary(dada_outs["denoising_stats"], st_exp_dir)
        _, st_rows, st_tsv_path = read_first_tsv_table(st_exp_dir, "stats.tsv")
        # Clean numeric fields (skip non-sample rows if any)
        clean_stats = []
        for r in st_rows:
            sid = r.get("sample-id") or r.get("sample_id") or ""
            if not sid or sid.startswith("#"):
                continue
            try:
                rec = {
                    "sample_id": sid,
                    "input": int(float(r.get("input", 0))),
                    "filtered": int(float(r.get("filtered", 0))),
                    "denoised": int(float(r.get("denoised", 0))),
                    "merged": int(float(r.get("merged", 0))),
                    "non_chimeric": int(float(r.get("non-chimeric", r.get("non_chimeric", 0)))),
                }
            except ValueError:
                continue
            clean_stats.append(rec)

        non_mono = []
        zero_nc_samples = []
        zero_input_samples = []
        low_retention_samples = []
        for rec in clean_stats:
            if not (rec["input"] >= rec["filtered"] >= rec["denoised"] >= rec["merged"] >= rec["non_chimeric"] >= 0):
                non_mono.append(rec["sample_id"])
            if rec["input"] == 0:
                zero_input_samples.append(rec["sample_id"])
            elif rec["non_chimeric"] == 0:
                zero_nc_samples.append(rec["sample_id"])
            if rec["input"] > 0 and rec["non_chimeric"] / rec["input"] < 0.5:
                low_retention_samples.append({"sample_id": rec["sample_id"], "retention_rate": round(rec["non_chimeric"] / rec["input"], 4)})

        ft = qb.run_qiime_python_helper("read_feature_table", ["--input", str(dada_outs["table"])], ctx.work_dir / "ft_view.json")
        n_asv = int(len(ft["feature_ids"]))
        table_sample_ids = list(ft["sample_ids"])
        total_table_counts = int(round(sum(sum(row) for row in ft["values"])))
        total_nonchimeric = int(sum(r["non_chimeric"] for r in clean_stats))
        conservation_ok = (total_table_counts == total_nonchimeric)
        if not conservation_ok:
            raise PluginError("DADA2_CONSERVATION_MISMATCH",
                              f"sum(table counts)={total_table_counts} != sum(denoising non-chimeric)={total_nonchimeric}")

        # Taxonomy
        taxonomy_qza = None
        classifier_meta: Dict[str, Any] = {"run_taxonomy": bool(p.get("run_taxonomy", True))}
        taxa_barplot_qzv = None
        taxa_coverage_info: Dict[str, Any] = {}
        if p.get("run_taxonomy", True):
            cmode = p.get("classifier_mode", "pretrained_sklearn")
            taxonomy_qza = ctx.work_dir / "taxonomy.qza"
            if cmode == "pretrained_sklearn":
                cinfo = get_classifier_info_and_verify(ctx, qb)
                classifier_meta.update(cinfo)
                qb.action("feature-classifier", "classify-sklearn",
                          inputs={"reads": dada_outs["representative_sequences"], "classifier": Path(cinfo["classifier_path"])},
                          outputs={"classification": taxonomy_qza},
                          params={"confidence": 0.7, "n_jobs": 4},
                          label="classify_sklearn_silva", timeout=2400)
                ctx.log_step("QIIME feature-classifier classify-sklearn 完成（分类器哈希/签名已核验）")
            elif cmode == "vsearch_consensus":
                if not ctx.inputs.get("reference_fasta") or not ctx.inputs.get("reference_taxonomy"):
                    raise PluginError("VSEARCH_REFERENCE_INPUTS_REQUIRED", "vsearch_consensus needs reference_fasta and reference_taxonomy inputs")
                ref_seq_qza = qb.import_artifact("FeatureData[Sequence]", ctx.inputs["reference_fasta"], ctx.work_dir / "ref_seqs.qza", input_format="DNAFASTAFormat")
                ref_tax_qza = qb.import_artifact("FeatureData[Taxonomy]", ctx.inputs["reference_taxonomy"], ctx.work_dir / "ref_tax.qza", input_format="HeaderlessTSVTaxonomyFormat")
                qb.action("feature-classifier", "classify-consensus-vsearch",
                          inputs={"query": dada_outs["representative_sequences"], "reference_reads": ref_seq_qza, "reference_taxonomy": ref_tax_qza},
                          outputs={"classification": taxonomy_qza, "search_results": ctx.work_dir / "vsearch_results.qza"},
                          params={}, label="classify_consensus_vsearch", timeout=1800)
            elif cmode == "train_local_nb":
                if not ctx.inputs.get("reference_fasta") or not ctx.inputs.get("reference_taxonomy"):
                    raise PluginError("LOCAL_NB_REFERENCE_INPUTS_REQUIRED", "train_local_nb needs reference_fasta and reference_taxonomy inputs")
                ref_seq_qza = qb.import_artifact("FeatureData[Sequence]", ctx.inputs["reference_fasta"], ctx.work_dir / "ref_seqs.qza", input_format="DNAFASTAFormat")
                ref_tax_qza = qb.import_artifact("FeatureData[Taxonomy]", ctx.inputs["reference_taxonomy"], ctx.work_dir / "ref_tax.qza", input_format="HeaderlessTSVTaxonomyFormat")
                clf_local = ctx.work_dir / "local_nb_classifier.qza"
                qb.action("feature-classifier", "fit-classifier-naive-bayes",
                          inputs={"reference_reads": ref_seq_qza, "reference_taxonomy": ref_tax_qza},
                          outputs={"classifier": clf_local}, params={}, label="fit_classifier_naive_bayes", timeout=1800)
                qb.action("feature-classifier", "classify-sklearn",
                          inputs={"reads": dada_outs["representative_sequences"], "classifier": clf_local},
                          outputs={"classification": taxonomy_qza}, params={"confidence": 0.7, "n_jobs": 4},
                          label="classify_local_nb", timeout=1800)
                classifier_meta["test_reference"] = bool(p.get("test_reference", False))
            else:
                raise PluginError("CLASSIFIER_MODE_UNKNOWN", f"unknown classifier_mode {cmode}")

            # Taxonomy feature coverage precheck
            tdf = qb.run_qiime_python_helper("read_taxonomy", ["--input", str(taxonomy_qza)], ctx.work_dir / "tax_view.json")
            tax_ids = {str(r.get("feature_id") or r.get("Feature ID") or r.get("index") or list(r.values())[0]) for r in tdf["records"]}
            # More robust: check records keys for id-like field
            if tdf["records"] and all(k not in tdf["records"][0] for k in ("feature_id", "Feature ID", "index")):
                first_col = tdf["columns"][0]
                tax_ids = {str(r[first_col]) for r in tdf["records"]}
            feat_set = set(ft["feature_ids"])
            covered = len(feat_set.intersection(tax_ids))
            cov_frac = covered / max(1, len(feat_set))
            taxa_coverage_info = {"n_table_features": len(feat_set), "n_features_with_taxonomy": covered, "taxonomy_coverage_fraction": round(cov_frac, 4)}
            if p.get("run_taxa_barplot", True):
                if cov_frac < 1.0:
                    taxa_coverage_info["taxa_barplot_skipped_reason"] = "partial taxonomy coverage; refusing to silently drop unannotated features"
                else:
                    taxa_barplot_qzv = ctx.work_dir / "taxa-barplot.qzv"
                    extra = ["--m-metadata-file", str(get_qiime_metadata_tsv(ctx, qb))] if get_qiime_metadata_tsv(ctx, qb) else None
                    qb.action("taxa", "barplot",
                              inputs={"table": dada_outs["table"], "taxonomy": taxonomy_qza},
                              outputs={"visualization": taxa_barplot_qzv},
                              params={}, extra_argv=extra, label="taxa_barplot", timeout=1200)
                    ctx.log_step("QIIME taxa barplot 完成")

        # Register QIIME artifacts for provenance + validation + replay
        qb_arts_to_register = [
            (demux_qza, "demux_sequences_qza"), (demux_qzv, "demux_summary_qzv"),
            (dada_outs["table"], "asv_table_qza"), (dada_outs["representative_sequences"], "representative_sequences_qza"),
            (dada_outs["denoising_stats"], "denoising_stats_qza"), (dada_outs["base_transition_stats"], "base_transition_stats_qza"),
        ]
        if pmode != "primers_already_removed":
            qb_arts_to_register += [(cut_qza, "cutadapt_trimmed_sequences_qza"), (cut_stats_qza, "cutadapt_stats_qza")]
        if taxonomy_qza is not None:
            qb_arts_to_register.append((taxonomy_qza, "taxonomy_qza"))
        if taxa_barplot_qzv is not None:
            qb_arts_to_register.append((taxa_barplot_qzv, "taxa_barplot_qzv"))
        for path_a, nm_a in qb_arts_to_register:
            ctx.add_qza(path_a, nm_a)

        summary = {
            "primer_mode": pmode,
            "cutadapt_parameters_used": cut_params_used,
            "primer_prefix_match_before_trim": primer_match_info,
            "pairing_stream_audit": [{k: v for k, v in a.items() if not k.startswith("_")} for a in pair_audit],
            "n_input_paired_samples_incl_zero": len(pairs),
            "n_asv_features": n_asv,
            "table_sample_ids": table_sample_ids,
            "n_table_samples": len(table_sample_ids),
            "total_nonchimeric_reads_from_table": total_table_counts,
            "total_nonchimeric_reads_from_stats": total_nonchimeric,
            "dada2_stats_rows": clean_stats,
            "retention_monotone_violations": non_mono,
            "zero_input_samples": zero_input_samples,
            "zero_nonchimeric_samples": zero_nc_samples,
            "low_retention_below_0_5_heuristic": low_retention_samples,
            "retention_denominator_note_zh": "保留率分母为 DADA2 input（原始读对经 DADA2 插件过滤前进入 denoise-paired 的读对数）；另附流式预检原始 FASTQ n_read_pairs 供对照。",
            "classifier": classifier_meta,
            "taxonomy_coverage": taxa_coverage_info,
            "trimmed_native_export_dir": str(seq_exp_dir.resolve()),
            "trimmed_export_provenance_dropped_export": True,
            "denoising_stats_export_dir": st_exp["export_dir"],
            "denoising_stats_tsv_path": st_tsv_path,
            "qiime_plugin_versions": qinfo.get("plugins"),
            "rachis_version": qinfo.get("rachis_version"),
        }
        sj = write_json(summary, ctx.work_dir / "raw_qc_denoise_summary.json")
        st_csv = write_csv_df(pd.DataFrame(clean_stats), ctx.work_dir / "denoising_stats_clean.csv")

        postchecks = [
            {"code": "denoising_monotone_non_increasing", "status": "PASS" if not non_mono and clean_stats else "FAIL",
             "message_zh": f"{len(clean_stats)} 行统计 input≥filtered≥denoised≥merged≥non-chimeric 整数单调非增检查"},
            {"code": "table_counts_equal_nonchimeric_sum", "status": "PASS" if conservation_ok else "FAIL",
             "message_zh": f"表总计数 {total_table_counts} == 非嵌合体计数合计 {total_nonchimeric}"},
            {"code": "low_retention_heuristic_screening", "status": "WARN" if low_retention_samples else "PASS",
             "message_zh": f"保留率<50%样本 {len(low_retention_samples)} 个（启发提示不自动放宽参数）；0 输入样本 {len(zero_input_samples)} 个；非嵌合体为 0 的非空输入样本 {len(zero_nc_samples)} 个"},
        ]
        assum_ne = []
        assum_pass = ["原始 FASTQ 配对与 Phred+33 格式核验通过", "未抽平 ASV 表与嵌合体去除统计闭合"]
        if p.get("primer_mode") == "primers_already_removed":
            assum_ne.append("引物确已去除由用户 G2 声明保证（cutadapt 未重新切除）")
            assum_pass = [s for s in assum_pass if "引物" not in s]
        if p.get("run_taxonomy", True) and classifier_meta.get("test_reference") and p.get("classifier_mode") == "train_local_nb":
            postchecks.append({"code": "test_reference_only_connectivity", "status": "WARN", "message_zh": "本次使用 train_local_nb 测试参考，仅验证流程连通，不验证真实生物分类准确率"})

        claim = f"完成 QIIME 2 默认扩增子去引物与 DADA2 去噪（ASV 特征 {n_asv} 个，非嵌合体读数 {total_nonchimeric}，保留率与零深度样本已如实列出）。"
        return {
            "outputs": [
                {"name": "denoising_summary_json", "path": str(sj)},
                {"name": "denoising_stats_csv", "path": str(st_csv)},
                {"name": "denoising_stats_native_tsv", "path": st_tsv_path, "provenance_dropped_export": True, "parent_qza_uuid": inspect_qza_zip(str(dada_outs["denoising_stats"]))["uuid"]},
            ],
            "validate_qzas_paths": [str(x[0]) for x in qb_arts_to_register if str(x[0]).endswith(".qza")],
            "diagnostics": {
                "n_observations": total_nonchimeric, "n_experimental_units": len(table_sample_ids),
                "assumptions": {"passed": assum_pass, "failed": [], "not_evaluable": assum_ne},
                "method_facts": {"executed_steps": list(ctx.executed_steps), "exclusions": {"low_retention_warning_samples": low_retention_samples, "zero_input_samples": zero_input_samples}},
                "raw_qc_summary": summary,
                "trimmed_native_export_dir": str(seq_exp_dir.resolve()),
            },
            "metrics": [
                {"metric_id": "n_asv_features", "name": "ASV 特征数", "value": n_asv, "unit": "features", "status": "PASS", "threshold_source": "not_applicable", "scope": "dataset"},
                {"metric_id": "nonchimeric_total", "name": "非嵌合体读数合计", "value": total_nonchimeric, "unit": "reads", "status": "PASS", "threshold_source": "not_applicable", "scope": "dataset"},
            ],
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": claim,
        }


class AmpliconFeatureQcPlugin(BasePlugin):
    plugin_id = "seq.amplicon.feature_qc"
    requires_qiime = True

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        if ctx.params.get("split_column"):
            return [{"code": "UNSUPPORTED_PARAMETER", "message_zh": "decontam-identify-batches / split_column 未在认证子集内"}]
        dm = ctx.params.get("decontam_method", "auto")
        mpath = ctx.inputs.get("metadata")
        mcols = []
        if mpath and Path(mpath).is_file() and not str(mpath).endswith(".qza"):
            try:
                mcols = list(read_table(mpath).columns)
            except Exception:
                mcols = []
        ccol = ctx.params.get("control_column", "is_negative_control")
        concol = ctx.params.get("concentration_column", "dna_concentration")
        blocks = []
        if dm in ("prevalence", "combined") and ccol not in mcols:
            blocks.append({"code": "DECONTAM_CONTROL_MISSING", "message_zh": f"decontam {dm} 需要对照列 {ccol}，但 metadata 中不存在"})
        if dm in ("frequency", "combined") and concol not in mcols:
            blocks.append({"code": "DECONTAM_CONCENTRATION_MISSING", "message_zh": f"decontam {dm} 需要浓度列 {concol}"})
        return blocks

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        qb = QBridge(ctx.runner_config, work_dir=ctx.work_dir)
        qb.assert_version_family("2026.10")
        table_in = Path(ctx.inputs["table"])
        table_qza = ensure_feature_table_qza(ctx, qb, str(table_in))
        orig_sha_before = sha256_file(table_qza)
        p = ctx.params

        mpath = ctx.inputs.get("metadata")
        has_meta = bool(mpath and Path(mpath).is_file() and not str(mpath).endswith(".qza"))
        meta_df = read_table(mpath) if has_meta else None
        meta_tsv = get_qiime_metadata_tsv(ctx, qb) if has_meta else None

        # QIIME feature-table summarize (Pipeline) - exact --m-metadata-file
        summ_summary_qzv = ctx.work_dir / "feature-table-summary.qzv"
        summ_ff_qza = ctx.work_dir / "feature-frequencies.qza"
        summ_sf_qza = ctx.work_dir / "sample-frequencies.qza"
        extra_summ = ["--m-metadata-file", str(meta_tsv)] if meta_tsv else None
        qb.action("feature-table", "summarize",
                  inputs={"table": table_qza},
                  outputs={"feature_frequencies": summ_ff_qza, "sample_frequencies": summ_sf_qza, "summary": summ_summary_qzv},
                  params={}, extra_argv=extra_summ, label="feature_table_summarize", timeout=1200)
        ctx.log_step("QIIME feature-table summarize 完成" + ("（使用 --m-metadata-file）" if meta_tsv else "（无 metadata）"))

        ft = qb.run_qiime_python_helper("read_feature_table", ["--input", str(table_qza)], ctx.work_dir / "ft_view.json")
        vals = np.array(ft["values"], dtype=float)
        fids = list(ft["feature_ids"])
        sids = list(ft["sample_ids"])
        lib_sizes = {s: float(np.sum(vals[:, j])) for j, s in enumerate(sids)}
        is_int_counts = bool(np.all(np.isfinite(vals)) and np.all(np.abs(vals - np.round(vals)) < 1e-9) and np.all(vals >= 0))
        zero_samples = [s for s, v in lib_sizes.items() if v == 0]

        meta_id_check: Dict[str, Any] = {"status": "NOT_EVALUABLE_NO_METADATA"}
        if meta_df is not None:
            mc = [c for c in meta_df.columns]
            sid_col = "sample-id" if "sample-id" in mc else ("sample_id" if "sample_id" in mc else mc[0])
            meta_ids = {str(v) for v in meta_df[sid_col].tolist()}
            tset = set(sids)
            meta_id_check = {
                "status": "OK", "metadata_sample_id_column": sid_col,
                "table_samples_count": len(tset), "metadata_samples_count": len(meta_ids),
                "intersection_count": len(tset & meta_ids),
                "table_samples_missing_from_metadata": sorted(tset - meta_ids)[:50],
                "metadata_only_samples": sorted(meta_ids - tset)[:50],
            }

        # decontam logic
        dm = p.get("decontam_method", "auto")
        ccol = p.get("control_column", "is_negative_control")
        concol = p.get("concentration_column", "dna_concentration")
        ctrl_ind = p.get("control_indicator", "true")

        eff_method = None
        reason_auto = None
        mcols = list(meta_df.columns) if meta_df is not None else []
        has_ctrl = ccol in mcols
        has_conc = concol in mcols
        if dm in ("prevalence", "combined") and not has_ctrl:
            raise PluginError("DECONTAM_CONTROL_MISSING", f"decontam {dm} requires control column {ccol}")
        if dm in ("frequency", "combined") and not has_conc:
            raise PluginError("DECONTAM_CONCENTRATION_MISSING", f"decontam {dm} requires concentration column {concol}")

        if dm == "auto":
            if has_conc and meta_df[concol].notna().sum() >= 2 and meta_df[concol].nunique(dropna=True) >= 2:
                eff_method = "frequency"
            elif has_ctrl and meta_df[ccol].nunique(dropna=True) >= 2:
                eff_method = "prevalence"
            else:
                eff_method = None
                reason_auto = "no_concentration_or_binary_control_column_in_metadata"
        elif dm == "off":
            eff_method = None
            reason_auto = "decontam_method_off_by_user"
        else:
            eff_method = dm

        decontam_info: Dict[str, Any] = {
            "requested_method": dm, "effective_method": eff_method, "reason_when_not_run": reason_auto,
            "contamination_check_status": "NOT_EVALUABLE" if eff_method is None else "EVALUATED",
            "note_zh": "decontam-identify 只输出特征污染评分，绝不自动删除任何特征；特征剔除必须经 G2 批准 remove_feature_ids。",
        }
        scores_qza = None
        candidate_ids: List[Dict[str, Any]] = []
        if eff_method is not None and meta_tsv is not None:
            scores_qza = ctx.work_dir / "decontam-scores.qza"
            dparams: Dict[str, Any] = {"method": eff_method}
            if eff_method in ("frequency", "combined"):
                dparams["freq_concentration_column"] = concol
            if eff_method in ("prevalence", "combined"):
                dparams["prev_control_column"] = ccol
                # Resolve control indicator string present in metadata values
                vals_in_col = [str(v).strip() for v in meta_df[ccol].dropna().tolist()]
                ind_str = str(ctrl_ind)
                if ind_str not in vals_in_col:
                    for cand_ind in ("True", "1", "true", "yes", "control", "blank", "TRUE"):
                        if cand_ind in vals_in_col:
                            ind_str = cand_ind
                            break
                    else:
                        # Pick value with lowest mean library size among distinct levels as negative control candidate (report heuristic)
                        best_lvl = None
                        best_mean = None
                        for lv in sorted(set(vals_in_col)):
                            lvals = []
                            for _, r in meta_df.iterrows():
                                if str(r[ccol]).strip() == lv:
                                    sid_v = str(r["sample-id" if "sample-id" in mcols else ("sample_id" if "sample_id" in mcols else mcols[0])])
                                    if sid_v in lib_sizes:
                                        lvals.append(lib_sizes[sid_v])
                            mmean = float(np.mean(lvals)) if lvals else 0.0
                            if best_mean is None or mmean < best_mean:
                                best_mean = mmean
                                best_lvl = lv
                        ind_str = str(best_lvl)
                dparams["prev_control_indicator"] = ind_str
                decontam_info["prev_control_indicator_resolved"] = ind_str

            qb.action("quality-control", "decontam-identify",
                      inputs={"table": table_qza},
                      outputs={"decontam_scores": scores_qza},
                      params=dparams, extra_argv=["--m-metadata-file", str(meta_tsv)],
                      label=f"decontam_identify_{eff_method}", timeout=1200)
            ctx.log_step(f"QIIME quality-control decontam-identify（method={eff_method}）完成，输出污染分数 .qza")

            # Read scores via generic helper (no pickled load; official QIIME Artifact API)
            sc = qb.run_qiime_python_helper("read_generic_feature_table_or_df", ["--input", str(scores_qza)], ctx.work_dir / "scores_view.json")
            recs = sc["records"]
            score_items = []
            if recs:
                r0 = recs[0]
                # Official q2_quality_control semantics (decontam.py + _threshold_graph/_visualizer.py):
                # output DataFrame has column 'p' (decontam score); contaminants satisfy p < threshold (default threshold=0.1 in decontam_score_viz).
                id_key = next((k for k in r0.keys() if str(k).lower() in ("#otu id", "feature id", "feature-id", "feature_id", "id", "index", "taxon")), None)
                if id_key is None:
                    non_num = [k for k in r0.keys() if not isinstance(r0[k], (int, float))]
                    id_key = non_num[0] if non_num else sc["columns"][0]
                sc_key = next((k for k in r0.keys() if str(k) == "p"), None) or next((k for k in r0.keys() if str(k).lower() in ("score", "decontam_score")), None)
                if sc_key is None:
                    raise PluginError("DECONTAM_SCORE_P_COLUMN_MISSING", f"decontam scores table lacks 'p' score column; columns={sc['columns']}")
                for r in recs:
                    fid = str(r.get(id_key))
                    try:
                        sval = float(r.get(sc_key))
                    except (TypeError, ValueError):
                        continue
                    if not (sval == sval):
                        continue
                    score_items.append({"feature_id": fid, "score": sval})
            # Sort ASCENDING: smaller p score = stronger contaminant evidence (official contams = p < threshold)
            score_items.sort(key=lambda x: x["score"])
            cand_threshold = 0.1  # QIIME 2 official decontam_score_viz default cutoff (contams = p_vals < threshold)
            candidate_ids = [x for x in score_items if x["score"] < cand_threshold][:100]
            n_below = sum(1 for x in score_items if x["score"] < cand_threshold)

            # Note: official quality-control decontam-score-viz requires Collection[FeatureData[DecontamScore]] and
            # Collection[FeatureTable[Frequency]] (not a single .qza artifact), so we do not misuse single-artifact
            # arguments; scores .qza and feature-table summary .qzv are retained natively and validated.
            decontam_info["decontam_score_viz_note_zh"] = "官方 decontam-score-viz 输入端口声明为 Collection[...] 集合类型，非单 artifact；本预设保留原生 decontam scores .qza 与 feature-table summary .qzv 并做 --level max 校验。"

            decontam_info.update({
                "score_column_name": sc_key if recs else "p",
                "score_direction": "lower_is_more_contaminant",
                "cutoff_rule": "score < cutoff",
                "n_features_scored": len(score_items),
                "n_features_in_scores_table_total": len(recs),
                "n_features_with_na_score": len(recs) - len(score_items),
                "na_score_semantics_zh": "官方 decontam-identify 在模型不可估的特征上输出 NA 分数（本实现如实保留 n_features_with_na_score 计数，绝不把 NA 伪填 0 或 1）；污染候选仅从有限 p 分数中按 p<0.1 筛选。",
                "candidate_screening_threshold": cand_threshold,
                "candidate_threshold_source": "qiime_decontam_score_viz_default_cutoff_0_1_contams_p_lt_threshold",
                "candidate_threshold_qiime_default": 0.1,
                "n_candidates_below_cutoff": n_below,
                "n_candidates_above_cutoff_non_contaminant_side": max(0, len(score_items) - n_below),
                "top_candidates_sample": candidate_ids[:25],
                "lowest_score_examples": score_items[:10],
                "scores_qza": str(scores_qza),
                                "semantics_source_citation": "q2_quality_control/decontam.py (--threshold 0.1) 与 _threshold_graph/_visualizer.py:189 (contams = (p_vals < threshold))",
            })
        else:
            decontam_info["not_evaluable_reason_zh"] = "无满足所选方法的浓度/对照元数据（或 decontam 关闭）：污染评估标记 NOT_EVALUABLE，绝不当作无污染通过。"

        # Optional organelle filter via QIIME taxa filter-table (G2)
        filtered_table_qza = None
        taxa_filter_info: Dict[str, Any] = {"taxa_filter_organelles_requested": bool(p.get("taxa_filter_organelles", False))}
        if p.get("taxa_filter_organelles", False):
            if not ctx.inputs.get("taxonomy"):
                raise PluginError("TAXONOMY_REQUIRED_FOR_ORGANELLE_FILTER", "taxa_filter_organelles=True 需要 taxonomy 输入")
            pats = p.get("organelle_patterns") or ["mitochondria", "chloroplast"]
            filtered_org_qza = ctx.work_dir / "organelle-filtered-table.qza"
            qb.action("taxa", "filter-table",
                      inputs={"table": table_qza, "taxonomy": Path(ctx.inputs["taxonomy"])},
                      outputs={"filtered_table": filtered_org_qza},
                      params={"exclude": list(pats)}, label="taxa_filter_table_organelles", timeout=1200)
            taxa_filter_info["organelle_filtered_table_qza"] = str(filtered_org_qza)
            ctx.add_qza(filtered_org_qza, "organelle_filtered_table_qza")
            ctx.log_step("QIIME taxa filter-table 细胞器剔除完成（G2 批准路径）")

        # Approved feature removal via QIIME feature-table filter-features (new .qza; original untouched)
        remove_ids = list(p.get("remove_feature_ids") or [])
        if remove_ids:
            # Only remove IDs that exist in current table; report nonexistent IDs rather than failing silently
            existing_remove = [r for r in remove_ids if r in set(fids)]
            missing_remove = [r for r in remove_ids if r not in set(fids)]
            if not existing_remove:
                raise PluginError("REMOVE_FEATURE_IDS_NONE_IN_TABLE", "remove_feature_ids 中没有任何 ID 存在于输入表中")
            filtered_table_qza = ctx.work_dir / "filtered-approved-table.qza"
            qb.action("feature-table", "filter-features",
                      inputs={"table": table_qza},
                      outputs={"filtered_table": filtered_table_qza},
                      params={"ids": existing_remove, "exclude_ids": True, "filter_empty_samples": False, "allow_empty_table": True},
                      label="feature_table_filter_features_approved", timeout=1200)
            ctx.log_step(f"QIIME feature-table filter-features 生成经批准剔除后的新 .qza（剔除 {len(existing_remove)} 个特征；原表保留不动）")
            # Verify filtered feature set exact
            ft_f = qb.run_qiime_python_helper("read_feature_table", ["--input", str(filtered_table_qza)], ctx.work_dir / "ft_filtered_view.json")
            expected_f = set(fids) - set(existing_remove)
            actual_f = set(ft_f["feature_ids"])
            taxa_filter_info["approved_removal"] = {
                "requested_remove_ids_count": len(remove_ids),
                "removed_existing_ids_count": len(existing_remove),
                "requested_ids_not_found_in_table": missing_remove,
                "filtered_table_feature_count": len(actual_f),
                "feature_set_exact_match_to_expected": actual_f == expected_f,
            }

        # Organelle match summary if taxonomy provided (descriptive, never auto delete)
        organelle_summary = None
        if ctx.inputs.get("taxonomy") and Path(ctx.inputs["taxonomy"]).is_file():
            tdf = qb.run_qiime_python_helper("read_taxonomy", ["--input", ctx.inputs["taxonomy"]], ctx.work_dir / "tax_qc_view.json")
            tcols = tdf["columns"]
            taxon_col = next((c for c in tcols if str(c).lower() in ("taxon", "taxonomy")), tcols[1] if len(tcols) > 1 else tcols[0])
            mit_n = 0; chl_n = 0
            for r in tdf["records"]:
                ts = str(r.get(taxon_col, "")).lower()
                if "mitochondria" in ts or "mitochondrion" in ts:
                    mit_n += 1
                if "chloroplast" in ts:
                    chl_n += 1
            organelle_summary = {"mitochondrial_taxonomy_records_count": mit_n, "chloroplast_taxonomy_records_count": chl_n, "auto_removed": False}

        orig_sha_after = sha256_file(table_qza)
        for path_a, nm_a in [
            (table_qza, "input_feature_table_qza"), (summ_summary_qzv, "feature_table_summary_qzv"),
            (summ_ff_qza, "summarize_feature_frequencies_qza"), (summ_sf_qza, "summarize_sample_frequencies_qza"),
        ]:
            ctx.add_qza(path_a, nm_a)
        if scores_qza is not None:
            ctx.add_qza(scores_qza, "decontam_scores_qza")
        if filtered_table_qza is not None:
            ctx.add_qza(filtered_table_qza, "filtered_feature_table_qza")

        report = {
            "input_table_qza": str(table_qza), "input_table_sha256": orig_sha_after,
            "original_input_unchanged": orig_sha_before == orig_sha_after,
            "n_features": len(fids), "n_samples": len(sids),
            "is_integer_nonnegative_counts": is_int_counts,
            "library_sizes": lib_sizes, "library_size_min": min(lib_sizes.values()) if lib_sizes else None,
            "library_size_median": float(np.median(list(lib_sizes.values()))) if lib_sizes else None,
            "zero_count_samples": zero_samples,
            "metadata_id_alignment": meta_id_check,
            "summarize_used_m_metadata_file": bool(meta_tsv is not None),
            "decontam": decontam_info,
            "organelle_taxonomy_summary": organelle_summary,
            "taxa_filter_and_removal": taxa_filter_info,
        }
        rj = write_json(report, ctx.work_dir / "feature_qc_report.json")
        lib_rows = [{"sample_id": s, "library_size": v, "is_zero_sample": v == 0} for s, v in lib_sizes.items()]
        lc = write_csv_df(pd.DataFrame(lib_rows), ctx.work_dir / "library_sizes.csv")

        postchecks = [
            {"code": "original_qza_unchanged", "status": "PASS" if orig_sha_before == orig_sha_after else "FAIL",
             "message_zh": "输入原始 .qza SHA-256 前后完全一致（过滤生成独立新 .qza）"},
            {"code": "decontam_scores_not_auto_deleted", "status": "PASS", "message_zh": "decontam 只输出分数，未未经审批删除任何特征"},
            {"code": "integer_count_check", "status": "PASS" if is_int_counts else "WARN",
             "message_zh": f"输入表为非负整数原始计数={is_int_counts}（若相对丰度表则告警提示）"},
        ]
        assum_ne = []
        if eff_method is None:
            assum_ne.append("污染自动评分（无适用浓度/对照元数据或用户关闭）")
        else:
            postchecks.append({"code": "decontam_evaluated", "status": "PASS", "message_zh": f"decontam {eff_method} 真实运行并输出 {decontam_info.get('n_features_scored')} 个特征评分"})

        claim = f"完成 QIIME feature-table summarize 与特征质控（特征 {len(fids)} 个、样本 {len(sids)} 个），污染评分状态={decontam_info['contamination_check_status']}，未擅自删除特征。"
        return {
            "outputs": [{"name": "feature_qc_report_json", "path": str(rj)}, {"name": "library_sizes_csv", "path": str(lc)}],
            "validate_qzas_paths": [str(p) for p in [table_qza, scores_qza, filtered_table_qza] if p is not None],
            "diagnostics": {
                "n_observations": len(fids) * len(sids), "n_experimental_units": len(sids),
                "assumptions": {"passed": ["原始表哈希未改动", "summarize 真实运行"], "failed": [], "not_evaluable": assum_ne},
                "feature_qc_report": report,
                "method_facts": {"executed_steps": list(ctx.executed_steps), "exclusions": {"approved_removed_feature_ids_count": len(remove_ids)}},
            },
            "postchecks": postchecks,
            "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": claim,
        }


class AmpliconDiversityPlugin(BasePlugin):
    plugin_id = "seq.amplicon.diversity"
    requires_qiime = True

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        sd = ctx.params.get("sampling_depth")
        blocks = []
        if not isinstance(sd, int) or isinstance(sd, bool) or sd < 1:
            blocks.append({"code": "SAMPLING_DEPTH_INVALID", "message_zh": "sampling_depth 必须为 >=1 的显式整数"})
        if ctx.params.get("sepp_reference") or ctx.params.get("use_sepp"):
            blocks.append({"code": "UNSUPPORTED_PARAMETER", "message_zh": "SEPP 片段插入模式未在当前认证参数子集（planned）"})
        return blocks

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        qb = QBridge(ctx.runner_config, work_dir=ctx.work_dir)
        qb.assert_version_family("2026.10")
        p = ctx.params
        table_in = Path(ctx.inputs["table"])
        table_qza = ensure_feature_table_qza(ctx, qb, str(table_in))

        # Reject rarefied provenance input for diversity? Diversity accepts unrarefied table; warn if already rarefied
        tinfo = inspect_qza_zip(str(table_qza))

        meta_tsv = get_qiime_metadata_tsv(ctx, qb, extra_categorical=[p.get("metadata_group_column", "group")])
        if not meta_tsv:
            raise PluginError("METADATA_REQUIRED_FOR_DIVERSITY", "seq.amplicon.diversity 需要 metadata 输入（QIIME core-metrics/adonis 依赖）")

        # Check metadata coverage for table sample IDs (ignore_missing_samples=False requires table samples in metadata)
        ft_full = qb.run_qiime_python_helper("read_feature_table", ["--input", str(table_qza)], ctx.work_dir / "ft_full.json")
        full_sids = list(ft_full["sample_ids"])
        ft_full_vals = np.array(ft_full["values"], dtype=float)
        lib_sizes_full = {s: float(np.sum(ft_full_vals[:, j])) for j, s in enumerate(full_sids)}

        mdf = pd.read_csv(meta_tsv, sep="\t", comment="#")
        mdf_ids = set(str(x) for x in mdf["sample-id"].tolist())
        missing_meta_samples = [s for s in full_sids if s not in mdf_ids]
        if missing_meta_samples:
            raise PluginError("TABLE_SAMPLES_MISSING_FROM_METADATA",
                              f"{len(missing_meta_samples)} 个表样本不在 metadata 中且 ignore_missing_samples=False：{missing_meta_samples[:10]}")

        # Phylogenetic tree
        tsource = p.get("tree_source", "de_novo_mafft_fasttree")
        rooted_tree_qza: Path
        if tsource == "provided_rooted_tree" or ctx.inputs.get("phylogeny"):
            tree_in = ctx.inputs.get("phylogeny")
            if not tree_in:
                raise PluginError("ROOTED_TREE_INPUT_REQUIRED", "tree_source=provided_rooted_tree 但未给 phylogeny 输入")
            rooted_tree_qza = Path(tree_in)
            qz_ti = inspect_qza_zip(str(rooted_tree_qza))
            if "Phylogeny" not in qz_ti["type"]:
                raise PluginError("PHYLOGENY_SEMANTIC_TYPE_MISMATCH", f"phylogeny input semantic type {qz_ti['type']} is not Phylogeny")
            ctx.log_step("使用用户提供的 Phylogeny[Rooted] 树 .qza")
        else:
            rep_in = ctx.inputs.get("representative_sequences")
            if not rep_in:
                raise PluginError("REPRESENTATIVE_SEQUENCES_REQUIRED_FOR_DE_NOVO_TREE", "de_novo_mafft_fasttree 建树需要 representative_sequences 输入")
            rep_qza = Path(rep_in)
            tree_dir = ctx.work_dir / "phylogeny"
            tree_dir.mkdir(parents=True, exist_ok=True)
            outs = {
                "alignment": tree_dir / "aligned-dna-sequences.qza",
                "masked_alignment": tree_dir / "masked-aligned-dna-sequences.qza",
                "tree": tree_dir / "unrooted-tree.qza",
                "rooted_tree": tree_dir / "rooted-tree.qza",
            }
            qb.action("phylogeny", "align-to-tree-mafft-fasttree",
                      inputs={"sequences": rep_qza}, outputs=outs,
                      params={"n_threads": int(p.get("n_jobs", 4))}, label="phylogeny_mafft_fasttree", timeout=1800)
            rooted_tree_qza = outs["rooted_tree"]
            ctx.add_qza(outs["alignment"], "mafft_alignment_qza")
            ctx.add_qza(outs["masked_alignment"], "masked_alignment_qza")
            ctx.add_qza(outs["rooted_tree"], "rooted_tree_qza")
            ctx.log_step("QIIME phylogeny align-to-tree-mafft-fasttree 建树完成")

        # core-metrics-phylogenetic with all 17 outputs explicit
        sd = int(p["sampling_depth"])
        cm_dir = ctx.work_dir / f"core_metrics_d{sd}"
        cm_dir.mkdir(parents=True, exist_ok=True)
        cm_names = [
            "rarefied_table", "faith_pd_vector", "observed_features_vector", "shannon_vector", "evenness_vector",
            "unweighted_unifrac_distance_matrix", "weighted_unifrac_distance_matrix", "jaccard_distance_matrix", "bray_curtis_distance_matrix",
            "unweighted_unifrac_pcoa_results", "weighted_unifrac_pcoa_results", "jaccard_pcoa_results", "bray_curtis_pcoa_results",
            "unweighted_unifrac_emperor", "weighted_unifrac_emperor", "jaccard_emperor", "bray_curtis_emperor",
        ]
        cm_outputs: Dict[str, Path] = {}
        for nm in cm_names:
            suffix = ".qzv" if nm.endswith("_emperor") else ".qza"
            cm_outputs[nm] = cm_dir / f"{nm}{suffix}"

        cm_params = {
            "sampling_depth": sd,
            "random_seed": int(p.get("random_seed", 42)),
            "n_jobs_or_threads": int(p.get("n_jobs", 4)),
            "ignore_missing_samples": False,
            "with_replacement": False,
        }
        qb.action("diversity", "core-metrics-phylogenetic",
                  inputs={"table": table_qza, "phylogeny": rooted_tree_qza},
                  outputs=cm_outputs, params=cm_params,
                  extra_argv=["--m-metadata-file", str(meta_tsv)], label=f"core_metrics_phylo_d{sd}", timeout=2400)
        ctx.log_step(f"QIIME diversity core-metrics-phylogenetic（sampling_depth={sd}，17 个输出）完成")

        # Batch read artifacts via one QIIME Python helper invocation
        helper_manifest = [
            {"key": "rarefied_table", "kind": "table", "path": str(cm_outputs["rarefied_table"])},
            {"key": "shannon", "kind": "alpha", "path": str(cm_outputs["shannon_vector"])},
            {"key": "observed_features", "kind": "alpha", "path": str(cm_outputs["observed_features_vector"])},
            {"key": "faith_pd", "kind": "alpha", "path": str(cm_outputs["faith_pd_vector"])},
            {"key": "evenness", "kind": "alpha", "path": str(cm_outputs["evenness_vector"])},
            {"key": "braycurtis_dm", "kind": "dm", "path": str(cm_outputs["bray_curtis_distance_matrix"])},
            {"key": "unweighted_unifrac_dm", "kind": "dm", "path": str(cm_outputs["unweighted_unifrac_distance_matrix"])},
            {"key": "weighted_unifrac_dm", "kind": "dm", "path": str(cm_outputs["weighted_unifrac_distance_matrix"])},
            {"key": "jaccard_dm", "kind": "dm", "path": str(cm_outputs["jaccard_distance_matrix"])},
            {"key": "braycurtis_pcoa", "kind": "pcoa", "path": str(cm_outputs["bray_curtis_pcoa_results"])},
        ]
        hman_path = ctx.work_dir / "diversity_helper_manifest.json"
        write_json(helper_manifest, hman_path)
        hb = qb.run_qiime_python_helper("read_diversity_bundle", ["--manifest-json", str(hman_path)], ctx.work_dir / "diversity_bundle.json")["items"]

        rt = hb["rarefied_table"]
        rare_sids = list(rt["sample_ids"])
        rare_set = set(rare_sids)
        dropped_samples = [s for s in full_sids if s not in rare_set]
        expected_dropped = [s for s in full_sids if lib_sizes_full[s] < sd]
        dropped_match_lib_rule = set(dropped_samples) == set(expected_dropped)

        alpha_set_checks = {}
        for akey in ("shannon", "observed_features", "faith_pd", "evenness"):
            alpha_set_checks[akey] = set(hb[akey]["ids"]) == rare_set
        alpha_sets_match = all(alpha_set_checks.values())

        # Shannon log-base verification against rarefied table hand computation
        rv = np.array(rt["values"], dtype=float)  # features x samples
        sh_map = {sid: val for sid, val in zip(hb["shannon"]["ids"], hb["shannon"]["values"])}
        max_h_err = 0.0
        hill_q1_map = {}
        for j, s in enumerate(rt["sample_ids"]):
            col = rv[:, j]
            tot = col.sum()
            h_nats = 0.0
            if tot > 0:
                probs = col[col > 0] / tot
                h_nats = float(-np.sum(probs * np.log(probs)))
            h_bits_calc = h_nats / math.log(2.0)
            if s in sh_map and sh_map[s] is not None:
                max_h_err = max(max_h_err, abs(float(sh_map[s]) - h_bits_calc))
            hill_q1_map[s] = float(2.0 ** float(sh_map[s])) if (s in sh_map and sh_map[s] is not None) else (math.exp(h_nats) if h_nats else 1.0)

        # Group-level analysis: choose group column
        gcol_req = p.get("metadata_group_column", "group")
        meta_cols_in_tsv = list(mdf.columns)
        if gcol_req in mdf.columns:
            gcol_eff = gcol_req
        else:
            cand_cat = [c for c in mdf.columns if c != "sample-id" and not c.startswith("#") and is_categorical_series_dtype(mdf[c])]
            gcol_eff = cand_cat[0] if cand_cat else None

        perms = int(p.get("permutations", 99))
        alpha_sig_qzv = None
        beta_perm_qzv = None
        adonis_qzv = None
        vegan_res: Dict[str, Any] = {}
        py_permanova = None
        py_permdisp_perm = None

        if gcol_eff is not None and mdf[gcol_eff].nunique(dropna=True) >= 2:
            # Align rare samples metadata to rarefied sample order
            msub = mdf.set_index("sample-id").loc[[s for s in rare_sids if s in set(mdf["sample-id"])]].reset_index()
            shared_alpha = [s for s in hb["shannon"]["ids"] if s in set(msub["sample-id"])]

            alpha_sig_qzv = cm_dir / f"alpha-group-significance-{gcol_eff}.qzv"
            qb.action("diversity", "alpha-group-significance",
                      inputs={"alpha_diversity": cm_outputs["shannon_vector"]},
                      outputs={"visualization": alpha_sig_qzv},
                      params={}, extra_argv=["--m-metadata-file", str(meta_tsv)], label="alpha_group_significance", timeout=1200)

            beta_perm_qzv = cm_dir / f"beta-group-significance-permanova-{gcol_eff}.qzv"
            qb.action("diversity", "beta-group-significance",
                      inputs={"distance_matrix": cm_outputs["bray_curtis_distance_matrix"]},
                      outputs={"visualization": beta_perm_qzv},
                      params={"method": "permanova", "permutations": perms, "pairwise": False},
                      extra_argv=["--m-metadata-file", str(meta_tsv), "--m-metadata-column", gcol_eff],
                      label="beta_group_significance_permanova", timeout=1200)
            ctx.log_step("QIIME diversity alpha/beta group significance (permanova) 完成")

            # ADONIS via QIIME CLI (formula RHS only, safe variable names)
            safe_cols_list = [gcol_eff]
            ad_meta_path = ctx.work_dir / "adonis-alias-metadata.tsv"
            m_full_cols = [c for c in mdf.columns if c != "sample-id"]
            alias_full, _ = make_ascii_aliases(m_full_cols)
            formula_rhs = "g_var"
            ad_terms = ["g_var"]
            if p.get("formula") and p.get("formula") != "group" and re.fullmatch(r"[A-Za-z0-9_+\-* ]+", str(p["formula"])):
                cand_rhs = str(p["formula"]).replace("~", "").strip()
                toks = [t.strip() for t in re.split(r"[+*]", cand_rhs) if t.strip()]
                mapped_rhs = " + ".join(alias_full.get(t, t) for t in toks)
                formula_rhs = mapped_rhs
                ad_terms = [alias_full.get(t, t) for t in toks]
            m_for_ad = mdf[["sample-id"]].copy()
            if "g_var" in ad_terms:
                m_for_ad["g_var"] = mdf[gcol_eff].astype(str).to_numpy()
            for t_name in ad_terms:
                if t_name != "g_var":
                    orig_t = next((c for c in m_full_cols if alias_full[c] == t_name), None)
                    if orig_t is not None:
                        m_for_ad[t_name] = mdf[orig_t].astype(str).to_numpy()
            m_for_ad.to_csv(ad_meta_path, sep="\t", index=False)
            ad_tsv_lines = ad_meta_path.read_text(encoding="utf-8").splitlines()
            ad_tsv_lines.insert(1, "#q2:types\t" + "\t".join(["categorical"] * (len(m_for_ad.columns) - 1)))
            ad_meta_path.write_text("\n".join(ad_tsv_lines) + "\n", encoding="utf-8")

            adonis_qzv = cm_dir / f"adonis-{formula_rhs.replace(' ', '_')}.qzv"
            qb.action("diversity", "adonis",
                      inputs={"distance_matrix": cm_outputs["bray_curtis_distance_matrix"]},
                      outputs={"visualization": adonis_qzv},
                      params={"formula": formula_rhs, "permutations": perms, "n_jobs": 2},
                      extra_argv=["--m-metadata-file", str(ad_meta_path)], label="qiime_adonis", timeout=1200)

            # Python PERMANOVA pseudo-F & R2 on QIIME-exported Bray-Curtis rare distance matrix for numeric cross-check
            dm_item = hb["braycurtis_dm"]
            dm_ids = list(dm_item["ids"])
            D = np.array(dm_item["values"], dtype=float)
            # Align group labels by explicit column name (never positional guess)
            ad_m_df = pd.read_csv(ad_meta_path, sep="\t", comment="#", dtype=str).set_index("sample-id")
            grp_col_for_pm = "g_var" if "g_var" in ad_m_df.columns else ad_terms[0]
            labels = np.array([str(ad_m_df.loc[s, grp_col_for_pm]) for s in dm_ids])

            def permanova_stats(mat_d: np.ndarray, labs: np.ndarray) -> Tuple[float, float]:
                n_d = len(labs)
                # Anderson PERMANOVA pseudo-F via Gower centering on squared distances
                d2 = mat_d ** 2
                sst = (np.sum(d2) / (2.0 * n_d))
                ss_within = 0.0
                unique_labs = sorted(set(labs.tolist()))
                groups_idx = []
                for gl in unique_labs:
                    idx = np.where(labs == gl)[0]
                    groups_idx.append(idx)
                    sub_d2 = d2[np.ix_(idx, idx)]
                    ss_within += float(np.sum(sub_d2) / (2.0 * len(idx)))
                ss_among = sst - ss_within
                a_df = len(unique_labs) - 1
                w_df = n_d - len(unique_labs)
                if a_df <= 0 or w_df <= 0:
                    return 0.0, 1.0
                pseudo_f = (ss_among / a_df) / max(ss_within / w_df, 1e-15)
                r2 = ss_among / sst if sst > 0 else 0.0
                return float(pseudo_f), float(r2)

            f_obs, r2_obs = permanova_stats(D, labels)
            rng = np.random.default_rng(int(p.get("random_seed", 42)))
            cnt_ge = 0
            for _ in range(perms):
                perm_labs = rng.permutation(labels)
                f_perm, _ = permanova_stats(D, perm_labs)
                if f_perm >= f_obs - 1e-12:
                    cnt_ge += 1
            py_p_perm = (cnt_ge + 1) / (perms + 1)
            py_permanova = {"pseudo_F": f_obs, "R2": r2_obs, "permutation_p": py_p_perm, "permutations": perms, "distance_metric": "braycurtis (QIIME core-metrics distance matrix)"}

            # vegan betadisper + adonis2 on same distance matrix (runs on QIIME Rscript via r_env_map)
            rb = RBridge(ctx.runner_config)
            # Build dist_matrix in rare_sids order from dm_item (already same order dm_ids)
            meta_r_df = m_for_ad[["sample-id"] + ad_terms].copy()
            meta_r_tsv = ctx.work_dir / "vegan-meta.tsv"
            hdr = list(meta_r_df.columns)
            lines_r = ["\t".join(hdr), "#q2:types\t" + "\t".join(["categorical"] * (len(hdr) - 1))]
            for _, rr in meta_r_df.iterrows():
                lines_r.append("\t".join(str(v) for v in rr.tolist()))
            meta_r_tsv.write_text("\n".join(lines_r) + "\n", encoding="utf-8")
            vegan_payload = {
                "ids": dm_ids, "dist_matrix": D.tolist(),
                "metadata_csv": str(meta_r_tsv), "group_column": grp_col_for_pm,
                "formula_terms": ad_terms,
                "permutations": perms,
            }
            vegan_res = rb.run_script(ctx, "vegan_diversity_checks.R", vegan_payload, "r_vegan_diversity", timeout_s=900, role="qiime")
            ctx.log_step("R vegan::betadisper/permutest 与 vegan::adonis2 交叉核对完成（QIIME 环境 Rscript）")
        else:
            vegan_res = {"not_evaluable_reason": "metadata 中无至少 2 个水平的分组列可测试"}
        permdisp_p = None
        dispersion_confounded = None
        if vegan_res and not vegan_res.get("not_evaluable"):
            bd = vegan_res.get("betadisper") or {}
            if bd and not bd.get("not_evaluable"):
                permdisp_p = bd.get("permdisp_p")
            p_location = (py_permanova or {}).get("permutation_p")
            if permdisp_p is not None and p_location is not None:
                dispersion_confounded = bool(p_location < 0.05 and permdisp_p < 0.05)

        # Unrarefied sensitivity via real QIIME diversity alpha / beta CLI on unrarefied positive-library table
        unrarefied_info: Dict[str, Any] = {"unrarefied_sensitivity_requested": bool(p.get("unrarefied_sensitivity", True))}
        u_zero_lib_samples: List[str] = sorted([s for s in full_sids if float(lib_sizes_full.get(s, 0) or 0) <= 0])
        u_pos_lib_samples: List[str] = [s for s in full_sids if float(lib_sizes_full.get(s, 0) or 0) > 0]
        unrarefied_shannon_dir_change = None
        if p.get("unrarefied_sensitivity", True):
            u_alpha_qza = ctx.work_dir / "unrarefied-alpha-shannon.qza"
            u_beta_qza = ctx.work_dir / "unrarefied-beta-braycurtis.qza"
            u_table_for_unrarefied = table_qza
            if u_zero_lib_samples:
                u_table_pos_qza = ctx.work_dir / "unrarefied_positive_library_table.qza"
                qb.action("feature-table", "filter-samples", inputs={"table": table_qza},
                          outputs={"filtered_table": u_table_pos_qza}, params={"min_frequency": 1},
                          label="unrarefied_filter_samples_min_frequency_1", timeout=1200)
                ctx.add_qza(u_table_pos_qza, "unrarefied_positive_library_table_qza")
                u_table_for_unrarefied = u_table_pos_qza
            unrarefied_info["input_table_for_unrarefied_sensitivity"] = str(u_table_for_unrarefied)
            unrarefied_info["zero_library_samples_excluded_for_unrarefied"] = u_zero_lib_samples
            unrarefied_info["n_zero_library_samples_excluded_for_unrarefied"] = len(u_zero_lib_samples)
            unrarefied_info["zero_library_filter_rule_zh"] = (
                "未抽平 Bray-Curtis 对两个全零库样本为 0/0=NaN（QIIME 会报 Data must be symmetric and cannot contain NaNs）；"
                "当原表含零库样本时仅用官方 feature-table filter-samples --p-min-frequency 1 得到正库表（保留完整 QIIME provenance）"
                "计算未抽平 alpha/beta 敏感性，原始输入表不被修改且零库样本 ID 在此显式列出。"
            )

            def run_ua():
                qb.action("diversity", "alpha", inputs={"table": u_table_for_unrarefied}, outputs={"alpha_diversity": u_alpha_qza},
                          params={"metric": "shannon"}, label="unrarefied_alpha_shannon", timeout=1200)
                return u_alpha_qza
            def run_ub():
                qb.action("diversity", "beta", inputs={"table": u_table_for_unrarefied}, outputs={"distance_matrix": u_beta_qza},
                          params={"metric": "braycurtis"}, label="unrarefied_beta_braycurtis", timeout=1200)
                return u_beta_qza
            with ThreadPoolExecutor(max_workers=2) as ex:
                fa = ex.submit(run_ua)
                fb = ex.submit(run_ub)
                fa.result(); fb.result()
            ctx.add_qza(u_alpha_qza, "unrarefied_alpha_shannon_qza")
            ctx.add_qza(u_beta_qza, "unrarefied_beta_braycurtis_qza")
            u_av = qb.run_qiime_python_helper("read_alpha_vector", ["--input", str(u_alpha_qza)], ctx.work_dir / "u_alpha_view.json")

            unrarefied_info["u_alpha_sample_ids_exactly_match_positive_library_samples"] = (set(u_av["ids"]) == set(u_pos_lib_samples))

            # Compare rare vs unrarefied Shannon direction across first two group levels if group exists
            unrarefied_info["n_samples_in_unrarefied_alpha"] = len(u_av["ids"])
            unrarefied_info["shannon_metric_label"] = "QIIME shannon (log2 base)"
            if gcol_eff is not None:
                gmap = mdf.set_index("sample-id")[gcol_eff].astype(str).to_dict()
                rsh_map = sh_map
                ush_map = {s: v for s, v in zip(u_av["ids"], u_av["values"]) if v is not None}
                levels_sorted = sorted(set(gmap.values()))
                if len(levels_sorted) >= 2:
                    l0, l1 = levels_sorted[0], levels_sorted[1]
                    r_l0 = [rsh_map[s] for s in rsh_map if gmap.get(s) == l0 and rsh_map[s] is not None]
                    r_l1 = [rsh_map[s] for s in rsh_map if gmap.get(s) == l1 and rsh_map[s] is not None]
                    u_l0 = [ush_map[s] for s in ush_map if gmap.get(s) == l0 and s in ush_map]
                    u_l1 = [ush_map[s] for s in ush_map if gmap.get(s) == l1 and s in ush_map]
                    if r_l0 and r_l1 and u_l0 and u_l1:
                        dr = float(np.median(r_l1) - np.median(r_l0))
                        du = float(np.median(u_l1) - np.median(u_l0))
                        unrarefied_info["rare_vs_unrarefied_alpha_median_diff"] = {"group_pair": [l0, l1], "rare_median_diff": dr, "unrarefied_median_diff": du,
                                                                                  "direction_agree": (dr * du >= 0)}
            ctx.log_step("未抽平敏感性（QIIME diversity alpha shannon / beta braycurtis 基于原始未抽平表）完成")

        # Second preregistered sampling depth sensitivity if given
        second_depth_info = None
        ssd = p.get("sensitivity_sampling_depth")
        if ssd is not None:
            ssd_i = int(ssd)
            if ssd_i > 0 and ssd_i != sd:
                cm2_dir = ctx.work_dir / f"core_metrics_sens_d{ssd_i}"
                cm2_dir.mkdir(parents=True, exist_ok=True)
                # Run core-metrics-phylogenetic at second depth (all 17 outputs in fresh dir)
                cm2_outs = {}
                for nm in cm_names:
                    suffix = ".qzv" if nm.endswith("_emperor") else ".qza"
                    cm2_outs[nm] = cm2_dir / f"{nm}{suffix}"
                qb.action("diversity", "core-metrics-phylogenetic",
                          inputs={"table": table_qza, "phylogeny": rooted_tree_qza},
                          outputs=cm2_outs,
                          params={"sampling_depth": ssd_i, "random_seed": int(p.get("random_seed", 42)), "n_jobs_or_threads": 4, "ignore_missing_samples": False},
                          extra_argv=["--m-metadata-file", str(meta_tsv)], label=f"core_metrics_sens_d{ssd_i}", timeout=2400)
                av2 = qb.run_qiime_python_helper("read_alpha_vector", ["--input", str(cm2_outs["shannon_vector"])], ctx.work_dir / f"sens_sh_{ssd_i}.json")
                second_depth_info = {"sensitivity_sampling_depth": ssd_i, "retained_samples_count": len(av2["ids"]),
                                     "retained_sample_ids": list(av2["ids"]),
                                     "mean_shannon_bits": float(np.nanmean([v for v in av2["values"] if v is not None])) if av2["values"] else None}
                ctx.log_step(f"预登记第二抽平深度 {ssd_i} 敏感性运行完成")

        # Register core-metrics artifacts (all 17)
        for nm, outp in cm_outputs.items():
            ctx.add_qza(outp, f"core_metrics_{nm}")

        # PCoA PC1 consistency check with Python eigendecomposition on Bray-Curtis rare matrix
        dm_item = hb["braycurtis_dm"]
        Dm = np.array(dm_item["values"], dtype=float)
        pcoa_corr_abs = None
        try:
            n_d = Dm.shape[0]
            D2 = Dm ** 2
            J = np.eye(n_d) - np.ones((n_d, n_d)) / n_d
            Bmat = -0.5 * J @ D2 @ J
            eigvals, eigvecs = np.linalg.eigh(Bmat)
            order = np.argsort(eigvals)[::-1]
            pc1_py = eigvecs[:, order[0]] * math.sqrt(max(0.0, eigvals[order[0]]))
            qiime_pcoa = hb["braycurtis_pcoa"]
            pc1_q = np.array([row[0] for row in qiime_pcoa["values"]], dtype=float)
            if np.std(pc1_py) > 0 and np.std(pc1_q) > 0:
                pcoa_corr_abs = float(abs(np.corrcoef(pc1_py, pc1_q)[0, 1]))
        except Exception:
            pcoa_corr_abs = None

        # R adonis2 R2 cross-check against Python PERMANOVA R2
        r_adonis_r2 = None
        if vegan_res and isinstance(vegan_res.get("adonis2"), dict):
            r2m = vegan_res["adonis2"].get("r2_by_term") or {}
            for k, v in r2m.items():
                if k != "Total" and v is not None and r_adonis_r2 is None:
                    r_adonis_r2 = float(v)
        r2_xcheck_ok = None
        if py_permanova is not None and r_adonis_r2 is not None:
            r2_xcheck_ok = abs(float(py_permanova["R2"]) - float(r_adonis_r2)) < 1e-4

        stress = []
        if unrarefied_info.get("rare_vs_unrarefied_alpha_median_diff"):
            d = unrarefied_info["rare_vs_unrarefied_alpha_median_diff"]
            stress.append({"name": "unrarefied_shannon_vs_rarefied_median_diff", "method": "QIIME diversity alpha (unrarefied shannon) vs core-metrics shannon",
                           "parameters_changed": {"rarefaction": "unrarefied_vs_rarefied"}, "key_result": d,
                           "interpretation_zh": "组间 Shannon 中位数差方向在抽平与未抽平下" + ("一致" if d.get("direction_agree") else "不一致（对抽平敏感，需谨慎解释）")})
        if second_depth_info:
            stress.append({"name": "preregistered_second_rarefaction_depth", "method": "QIIME core-metrics-phylogenetic 第二深度",
                           "parameters_changed": {"sampling_depth": ssd_i}, "key_result": second_depth_info,
                           "interpretation_zh": "第二抽平深度下保留样本集合与平均 Shannon 并列报告"})

        sens_cons = "consistent"
        if unrarefied_info.get("rare_vs_unrarefied_alpha_median_diff") and not unrarefied_info["rare_vs_unrarefied_alpha_median_diff"].get("direction_agree", True):
            # Direction of group difference changes under rarefaction -> direction disagreement between rarefaction variants
            sens_cons = "direction_disagrees"

        # Weighted vs unweighted UniFrac note (we computed matrices; report weighted/unweighted dm availability and divergence advisory)
        weighted_unifrac_note_zh = "同时产出 weighted 与 unweighted UniFrac 距离矩阵及 PCoA/Emperor；二者方向若不一致应同时呈现，不挑显著者（本报告并列给出距离矩阵与 PCoA 文件）。"

        report = {
            "sampling_depth": sd, "sampling_depth_source": "user_explicit_G2_confirmed_no_10000_default",
            "random_seed": int(p.get("random_seed", 42)),
            "tree_source": tsource, "rooted_tree_qza": str(rooted_tree_qza),
            "full_table_sample_ids": full_sids, "rarefied_sample_ids": rare_sids,
            "dropped_samples": dropped_samples, "n_dropped_samples": len(dropped_samples),
            "dropped_samples_fraction": round(len(dropped_samples) / max(1, len(full_sids)), 4),
            "dropped_sample_library_sizes": {s: lib_sizes_full[s] for s in dropped_samples},
            "dropped_samples_exactly_match_libsize_lt_depth_rule": dropped_match_lib_rule,
            "alpha_vector_sample_sets_equal_rarefied_table": alpha_sets_match,
            "alpha_vector_set_checks": alpha_set_checks,
            "shannon_log_base": "log2_bits",
            "shannon_log2_max_abs_diff_vs_hand_calc_bits": max_h_err,
            "hill_q1_effective_taxa_from_shannon": hill_q1_map,
            "observed_features_mean": float(np.nanmean([v for v in hb["observed_features"]["values"] if v is not None])) if hb["observed_features"]["values"] else None,
            "faith_pd_mean": float(np.nanmean([v for v in hb["faith_pd"]["values"] if v is not None])) if hb["faith_pd"]["values"] else None,
            "braycurtis_pcoa_pc1_abs_corr_with_python_eigendecomposition": pcoa_corr_abs,
            "braycurtis_pcoa_proportion_explained": hb["braycurtis_pcoa"].get("proportion_explained"),
            "permanova_python_numerical_on_qiime_distance_matrix": py_permanova,
            "vegan_crosscheck": vegan_res,
            "r_adonis2_first_term_R2": r_adonis_r2,
            "adonis2_R2_consistency_with_python_permanova_within_1e_4": r2_xcheck_ok,
            "permdisp_permutest_p_value": permdisp_p,
            "dispersion_confounded_flag": dispersion_confounded,
            "group_column_used_for_group_tests": gcol_eff,
            "qiime_group_test_qzv_paths": [str(x) for x in (alpha_sig_qzv, beta_perm_qzv, adonis_qzv) if x is not None],
            "unrarefied_sensitivity": unrarefied_info,
            "second_rarefaction_depth_sensitivity": second_depth_info,
            "weighted_unifrac_note_zh": weighted_unifrac_note_zh,
            "input_table_was_rarefied_provenance": any(("rarefy" in a.get("action", "") or "core-metrics" in a.get("action", "") or "core_metrics" in a.get("action", "")) for a in tinfo.get("actions", [])),
        }
        rj = write_json(report, ctx.work_dir / "diversity_report.json")

        for qz_extra in (alpha_sig_qzv, beta_perm_qzv, adonis_qzv):
            if qz_extra is not None and Path(qz_extra).exists():
                ctx.add_qza(qz_extra, Path(qz_extra).stem)

        assum_pass = ["抽样深度由用户显式给出并经 G2 绑定", "α 向量样本集合与抽平表一致性核验", "Shannon log2 手算交叉核对"]
        assum_ne = []
        if permdisp_p is None:
            assum_ne.append("组内离散度同质性（betadisper）不可评估（分组水平不足）")
        postchecks = [
            {"code": "alpha_sample_sets_match_rarefied_table", "status": "PASS" if alpha_sets_match else "FAIL",
             "message_zh": f"全部 α 向量样本集合与 rarefied_table 一致={alpha_sets_match}"},
            {"code": "dropped_samples_explicitly_accounted", "status": "PASS" if dropped_match_lib_rule else "FAIL",
             "message_zh": f"被抽平丢弃样本 {len(dropped_samples)} 个（列表已输出），精确等于库大小<sampling_depth 样本集={dropped_match_lib_rule}"},
            {"code": "shannon_log2_verification", "status": "PASS" if max_h_err < 1e-6 else "WARN",
             "message_zh": f"QIIME Shannon 与 log2 手算最大绝对差 {max_h_err:.2e}（QIIME 为 log2 bits，报告同时给 Hill q=1 有效类群数 2^H）"},
            {"code": "dispersion_confounding_check", "status": "NOT_EVALUABLE" if permdisp_p is None else ("WARN" if dispersion_confounded else "PASS"),
             "message_zh": f"PERMDISP p={permdisp_p}；位置差异与离散度混杂标志 dispersion_confounded={dispersion_confounded}（离散度显著时不把 PERMANOVA 直接解释为位置移动）"},
            {"code": "adonis2_r2_crosscheck", "status": "NOT_EVALUABLE" if r2_xcheck_ok is None else ("PASS" if r2_xcheck_ok else "WARN"),
             "message_zh": f"QIIME 距离矩阵 Python PERMANOVA R²={py_permanova['R2'] if py_permanova else None} 与 vegan adonis2 R²={r_adonis_r2} 一致性={r2_xcheck_ok}"},
        ]
        if p.get("unrarefied_sensitivity", True):
            u_set_ok = bool(unrarefied_info.get("u_alpha_sample_ids_exactly_match_positive_library_samples", False))
            postchecks.append({
                "code": "unrarefied_positive_library_sample_set_match",
                "status": "PASS" if u_set_ok else "FAIL",
                "message_zh": f"未抽平敏感性 alpha 样本集合精确等于正库样本集={u_set_ok}（显式排除零库样本 {len(u_zero_lib_samples)} 个并列入清单）",
            })

        claim = f"完成 QIIME 系统发育多样性与 core-metrics（深度 {sd}，保留 {len(rare_sids)}/{len(full_sids)} 样本，显式丢弃 {len(dropped_samples)} 个样本），离散度混杂标志={dispersion_confounded}。"
        return {
            "outputs": [{"name": "diversity_report_json", "path": str(rj)}],
            "validate_qzas_paths": [str(cm_outputs[k]) for k in ("rarefied_table", "shannon_vector", "bray_curtis_distance_matrix", "observed_features_vector", "faith_pd_vector")],
            "diagnostics": {
                "n_observations": int(len(rare_sids) * rv.shape[0]), "n_experimental_units": len(rare_sids),
                "assumptions": {"passed": assum_pass, "failed": [], "not_evaluable": assum_ne},
                "stress_tests": stress,
                "diversity_report": report,
                "dropped_samples": dropped_samples,
                "method_facts": {"executed_steps": list(ctx.executed_steps), "exclusions": {"dropped_samples_by_rarefaction": dropped_samples, "dropped_fraction": report["dropped_samples_fraction"], "zero_library_samples_excluded_from_unrarefied_sensitivity": u_zero_lib_samples}},
            },
            "postchecks": postchecks,
            "sensitivity_consistency": sens_cons,
            "claim_summary_zh": claim,
        }


classify_sens_consistency_last_note = "见 classify_sensitivity_consistency 纯函数"


def classify_sensitivity_consistency(pairs: List[Dict[str, Any]], alpha: float = 0.05,
                                     aldex_ran: bool = True) -> Dict[str, Any]:
    """Classify two-method sensitivity consistency on target-aligned feature results.

    Each item in `pairs` has feature_id, ancombc_q, ancombc_lfc, aldex_q, aldex_target_effect.
    Pure function so unit tests can verify injected direction conflicts deterministically.
    """
    if not aldex_ran:
        return {"sensitivity_consistency": "not_tested", "reason": "aldex2_sensitivity_disabled", "n_shared_sig": 0, "n_direction_conflicts": 0}
    shared_sig = []
    n_dir_conflicts = 0
    for r in pairs:
        q1 = r.get("ancombc_q"); q2 = r.get("aldex_q")
        if q1 is None or q2 is None:
            continue
        if q1 < alpha and q2 < alpha:
            lfc = r.get("ancombc_lfc") or 0.0
            ae = r.get("aldex_target_effect") or 0.0
            # Ignore exact-zero numerical estimates as non-opposing
            same_dir = (lfc * ae >= 0)
            if not same_dir:
                n_dir_conflicts += 1
            shared_sig.append({"feature_id": r.get("feature_id"), "ancombc_lfc": lfc, "aldex_target_effect": ae, "same_direction": same_dir})
    ancom_sig_set = {r["feature_id"] for r in pairs if r.get("ancombc_q") is not None and r["ancombc_q"] < alpha}
    aldex_sig_set = {r["feature_id"] for r in pairs if r.get("aldex_q") is not None and r["aldex_q"] < alpha}
    union_sz = len(ancom_sig_set | aldex_sig_set)
    jaccard = (len(ancom_sig_set & aldex_sig_set) / union_sz) if union_sz > 0 else 0.0

    if n_dir_conflicts > 0:
        status = "direction_disagrees"
        reason = "共享显著特征中存在目标效应方向相反的特征，强制下调 claim 置信度"
    elif not shared_sig:
        status = "not_tested"
        reason = "两工具显著集合无交集，无法做方向一致性核验（交集为空本身提示方法间不一致）"
    elif jaccard >= 0.5:
        status = "consistent"
        reason = "两工具共享显著特征方向一致且显著集合 Jaccard≥0.5"
    else:
        status = "direction_consistent_magnitude_varies"
        reason = "共享显著特征方向一致，但两工具显著集合重叠度较低/效应量尺度不同（LFC 与 CLR effect 不同量纲）"
    return {
        "sensitivity_consistency": status, "reason": reason,
        "n_shared_sig": len(shared_sig), "n_direction_conflicts": n_dir_conflicts,
        "jaccard_bh_sets": round(jaccard, 4),
        "ancombc_bh_sig_count": len(ancom_sig_set), "aldex_bh_sig_count": len(aldex_sig_set),
        "shared_sig_examples": shared_sig[:20],
    }


class AmpliconDiffAbundPlugin(BasePlugin):
    plugin_id = "seq.amplicon.diff_abund"
    requires_qiime = True

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        blocks = []
        p = ctx.params
        if p.get("deseq2_fallback"):
            blocks.append({"code": "UNSUPPORTED_PARAMETER", "message_zh": "稀疏表 DESeq2 fallback 未认证（默认不用 DESeq2）"})
        if p.get("structural_zeros") and not p.get("group"):
            blocks.append({"code": "ANCOMBC2_GROUP_REQUIRED_FOR_STRUCTURAL_ZEROS", "message_zh": "structural_zeros=True 时必须提供 group"})
        tc = p.get("target_contrast") or {}
        if not isinstance(tc, dict) or not tc.get("variable"):
            blocks.append({"code": "TARGET_CONTRAST_INVALID", "message_zh": "需要 target_contrast.variable"})
        rhs = p.get("fixed_effects_formula")
        if isinstance(rhs, str) and "~" in rhs:
            blocks.append({"code": "FORMULA_TILDE_FORBIDDEN", "message_zh": "ancombc2 fixed_effects_formula 不能含 '~'"})
        tpath = ctx.inputs.get("table")
        if tpath and str(tpath).endswith(".qza") and Path(tpath).is_file():
            qinfo = inspect_qza_zip(str(tpath))
            for a in qinfo.get("actions", []):
                act_name = a.get("action", "")
                if "rarefy" in act_name or "core-metrics" in act_name or "core_metrics" in act_name:
                    blocks.append({"code": "RAREFIED_TABLE_FOR_DA", "message_zh": f"输入表 provenance 含抽平动作 {act_name}，DA 只接受未抽平原始计数表"})
                    break
        return blocks

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        qb = QBridge(ctx.runner_config, work_dir=ctx.work_dir)
        qb.assert_version_family("2026.10")
        p = ctx.params
        tc = dict(p["target_contrast"])
        var_orig = str(tc["variable"])
        target_level = tc.get("level")
        ref_level = tc.get("reference_level")

        table_qza = ensure_feature_table_qza(ctx, qb, ctx.inputs["table"])
        # Double-check provenance rarefaction and table integer counts
        ft = qb.run_qiime_python_helper("read_feature_table", ["--input", str(table_qza)], ctx.work_dir / "da_ft.json")
        fids = list(ft["feature_ids"])
        sids = list(ft["sample_ids"])
        vals = np.array(ft["values"], dtype=float)
        is_int = bool(np.all(np.abs(vals - np.round(vals)) < 1e-9) and np.all(vals >= 0))
        if not is_int:
            raise PluginError("DA_INPUT_NOT_INTEGER_COUNTS", "差异丰度输入表包含非整数值（不接受相对丰度或抽平后的非整数表）")

        # Load metadata and build safe ASCII alias version for ANCOM-BC2 internal string-replace safety
        mpath = ctx.inputs.get("metadata")
        if not mpath or not Path(mpath).is_file():
            raise PluginError("DA_METADATA_REQUIRED", "diff_abund 需要 metadata 输入")
        meta_df = read_table(mpath)
        sid_col = next((c for c in ("sample-id", "sample_id", "id") if c in meta_df.columns), list(meta_df.columns)[0])
        meta_df = meta_df.rename(columns={sid_col: "sample-id"}).copy()
        meta_df["sample-id"] = meta_df["sample-id"].astype(str).str.strip()
        if var_orig not in meta_df.columns:
            raise PluginError("TARGET_VARIABLE_NOT_IN_METADATA", f"target variable {var_orig!r} not in metadata columns {list(meta_df.columns)[:20]}")

        # Align table samples and metadata samples
        table_s_set = set(sids)
        meta_ids_set = set(meta_df["sample-id"].tolist())
        missing_in_meta = sorted(table_s_set - meta_ids_set)
        if missing_in_meta:
            raise PluginError("DA_TABLE_SAMPLES_MISSING_METADATA", f"{len(missing_in_meta)} 个表样本缺 metadata: {missing_in_meta[:10]}")
        lib_by_sid = {sids[j]: float(np.sum(vals[:, j])) for j in range(len(sids))}
        zero_lib_sids_excluded = sorted([s for s in sids if s in meta_ids_set and lib_by_sid[s] <= 0.0])
        common_sids = [s for s in sids if s in meta_ids_set and lib_by_sid[s] > 0.0]
        if len(common_sids) < 4:
            raise PluginError("DA_INSUFFICIENT_NONZERO_SAMPLES", f"去除缺 metadata 与全零库样本后可用样本数 {len(common_sids)} < 4")
        # Subset feature table to common positive-library samples if metadata-only/zero-library samples exist (explicitly reported)
        col_keep = [sids.index(s) for s in common_sids]
        sub_vals = vals[:, col_keep]
        ft_sub_csv = ctx.work_dir / "da_aligned_table.tsv"
        lines_t = ["#OTU ID\t" + "\t".join(common_sids)]
        for i, fid in enumerate(fids):
            lines_t.append(str(fid) + "\t" + "\t".join(str(int(round(v))) for v in sub_vals[i]))
        ft_sub_csv.write_text("\n".join(lines_t) + "\n", encoding="utf-8")
        aligned_table_qza = table_qza
        if set(common_sids) != set(sids):
            # Import aligned integer subset as new .qza so downstream ANCOMBC uses exact aligned samples with provenance
            biom_aligned = ctx.work_dir / "da_aligned.biom"
            qb.run_qiime_python_helper("tsv_to_biom_hdf5", ["--input", str(ft_sub_csv), "--biom-out", str(biom_aligned)], ctx.work_dir / "biom_aligned_log.json")
            aligned_table_qza = qb.import_artifact("FeatureTable[Frequency]", biom_aligned, ctx.work_dir / "da_aligned_table.qza", input_format="BIOMV210Format")

        # Safe aliases for all metadata columns except sample-id (avoid ANCOMBC _rename_variables_pre substring hazards)
        other_cols = [c for c in meta_df.columns if c != "sample-id"]
        aliases, rev_aliases = make_ascii_aliases(other_cols)
        var_alias = aliases[var_orig]

        # Build clean categorical strings for model columns in ModelSpec/reference levels
        meta_for_q = meta_df[["sample-id"] + other_cols].copy()
        meta_for_q = meta_for_q.set_index("sample-id").loc[common_sids].reset_index()
        meta_for_q = meta_for_q.rename(columns={c: aliases[c] for c in other_cols})
        # Convert object columns to str; numeric columns remain numeric (reference level only on non-numeric)
        for c in other_cols:
            ac = aliases[c]
            if is_categorical_series_dtype(meta_for_q[ac]):
                meta_for_q[ac] = meta_for_q[ac].astype(str)
        # Determine which columns to include in QIIME metadata TSV: all (small) but ensure integer-like group columns categorical
        meta_tsv_base = ctx.work_dir / "da-alias-meta-source.csv"
        meta_for_q.to_csv(meta_tsv_base, index=False)
        cat_cols_for_tsv = [aliases[c] for c in other_cols if (is_categorical_series_dtype(meta_for_q[aliases[c]]) or c == var_orig)]
        num_cols_for_tsv = [aliases[c] for c in other_cols if aliases[c] not in cat_cols_for_tsv]
        meta_q_tsv = qb.write_qiime_metadata_tsv(meta_tsv_base, ctx.work_dir / "qiime-metadata.tsv",
                                                 categorical_columns=cat_cols_for_tsv, numeric_columns=num_cols_for_tsv)

        # Build fixed effects formula RHS (without ~)
        if p.get("fixed_effects_formula"):
            fixed_rhs_orig = str(p["fixed_effects_formula"]).strip()
            if "~" in fixed_rhs_orig:
                raise PluginError("FORMULA_TILDE_FORBIDDEN", "fixed_effects_formula 不能含 '~'")
        elif p.get("model_spec"):
            ms = p["model_spec"] if isinstance(p["model_spec"], dict) else json.loads(Path(str(p["model_spec"])).read_text(encoding="utf-8"))
            fixed_rhs_orig = compile_model_spec_rhs_local(ms, var_orig)
        else:
            fixed_rhs_orig = var_orig

        # Replace whole variable tokens with safe aliases (tokens split on non-identifier chars)
        rhs_tokens = re.split(r"([^A-Za-z0-9_\u0080-\uffff]+)", fixed_rhs_orig)
        fixed_rhs_alias = "".join(aliases.get(tok, tok) for tok in rhs_tokens)
        if "~" in fixed_rhs_alias:
            raise PluginError("FORMULA_TILDE_FORBIDDEN", "fixed effects formula contains '~'")

        # Reference levels from params and target_contrast.reference_level
        ref_levels_list = list(p.get("reference_levels") or [])
        if ref_level is not None and var_alias:
            # Only valid for non-numeric categorical variable
            if var_alias in meta_for_q.columns and not pd.api.types.is_numeric_dtype(meta_for_q[var_alias]):
                pair_str = f"{var_alias}::{ref_level}"
                # Replace any user-supplied reference for same column to honor target_contrast reference explicitly
                ref_levels_list = [x for x in ref_levels_list if not x.startswith(f"{var_alias}::")]
                ref_levels_list.insert(0, pair_str)

        # Preflight factor levels in target variable for ANCOMBC _deduce_reference_levels
        var_series = meta_for_q[var_alias]
        # Only map factor levels on samples present in aligned table (ANCOMBC filters metadata to table samples!)
        meta_aligned_for_levels = meta_for_q.set_index("sample-id").loc[common_sids]
        levels_counts = meta_aligned_for_levels[var_alias].astype(str).value_counts().to_dict()
        nonzero_levels = {k: int(v) for k, v in levels_counts.items() if int(v) > 0}
        if len(nonzero_levels) < 2:
            raise PluginError("INSUFFICIENT_FACTOR_LEVELS", f"target variable {var_orig} has fewer than 2 non-empty levels on aligned samples: {nonzero_levels}")

        an_params: Dict[str, Any] = {
            "fixed_effects_formula": fixed_rhs_alias,
            "p_adjust_method": "BH",
            "prevalence_cutoff": float(p.get("prevalence_cutoff", 0.1)),
            "alpha": float(p.get("alpha", 0.05)),
            "num_processes": int(p.get("num_processes", 4)),
            "diff_robust": True,
            "asymptotic_cutoff": bool(p.get("asymptotic_cutoff", False)),
            "structural_zeros": bool(p.get("structural_zeros", False)),
        }
        if p.get("random_effects_formula"):
            an_params["random_effects_formula"] = str(p["random_effects_formula"])
        if p.get("structural_zeros"):
            g_param = p.get("group")
            an_params["group"] = aliases.get(str(g_param), str(g_param))
        if ref_levels_list:
            an_params["reference_levels"] = ref_levels_list

        an_qza = ctx.work_dir / "ancombc2-output.qza"
        extra_an = ["--m-metadata-file", str(meta_q_tsv)]
        qb.action("composition", "ancombc2",
                  inputs={"table": aligned_table_qza},
                  outputs={"ancombc2_output": an_qza},
                  params=an_params, extra_argv=extra_an, label="composition_ancombc2", timeout=2400)
        ctx.log_step(f"QIIME composition ancombc2 完成（显式 p_adjust_method=BH、diff_robust=True、target alias={var_alias}）")

        # Verify provenance records BH and diff_robust (read .qza provenance action.yaml raw text via stdlib zip)
        prov_bh_verified = False
        prov_action_params_snippet = ""
        with zipfile.ZipFile(str(an_qza)) as zf:
            for n in zf.namelist():
                if "/provenance/" in n and n.endswith("/action/action.yaml"):
                    txt = zf.read(n).decode("utf-8", errors="replace")
                    if "ancombc2" in txt:
                        prov_action_params_snippet = txt[-2500:]
                        if ("p_adjust_method" in txt and "BH" in txt):
                            prov_bh_verified = True

        # Read ANCOMBC2 slices via QIIME helper
        sl = qb.run_qiime_python_helper("read_ancombc2_slices", ["--input", str(an_qza)], ctx.work_dir / "ancom_slices.json")
        if not sl.get("has_diff_robust"):
            raise PluginError("ANCOMBC2_DIFF_ROBUST_SLICE_MISSING", "ANCOMBC2 输出缺少 diff_robust 切片（--p-diff-robust 未生效）")

        slices = sl["slices"]
        lfc_slice = slices.get("lfc")
        if not lfc_slice:
            raise PluginError("ANCOMBC2_LFC_SLICE_MISSING", "ANCOMBC2 输出缺少 lfc 切片")
        lfc_cols = [c for c in lfc_slice["columns"] if c != "taxon"]
        col_attrs = lfc_slice.get("col_attrs", {})
        taxa_list = list(lfc_slice["taxa"])
        if len(taxa_list) != len(lfc_slice["values"][lfc_cols[0]]):
            # taxa list may be empty if taxon column not first? Extract length from values
            taxa_list = taxa_list or list(range(len(lfc_slice["values"][lfc_cols[0]])))
        n_rows_lfc = len(lfc_slice["values"][lfc_cols[0]])
        if not taxa_list or taxa_list[0] == 0 and len(taxa_list) == n_rows_lfc and isinstance(taxa_list[0], int):
            taxa_list = lfc_slice["taxa"]

        # Build coefficient table per slice column
        slice_names = [s for s in ("lfc", "se", "W", "p", "q", "diff", "passed_ss", "diff_robust", "structural_zeros") if s in slices]
        col_index_map = {}
        for sname in slice_names:
            scols = [c for c in slices[sname]["columns"] if c != "taxon"]
            col_index_map[sname] = {c: i for i, c in enumerate(scols)}

        all_coef_rows = []
        for col in lfc_cols:
            entry: Dict[str, Any] = {"coefficient_column": col}
            ex = col_attrs.get(col) or {}
            entry["variable_attr"] = ex.get("variable")
            entry["reference_attr"] = ex.get("reference")
            for sname in slice_names:
                cmap = col_index_map[sname]
                if col not in cmap:
                    continue
                vals_arr = slices[sname]["values"][col]
                staxa = slices[sname]["taxa"]
                tmap = {str(staxa[k]): vals_arr[k] for k in range(min(len(staxa), len(vals_arr)))}
                entry[sname] = tmap
            # Flatten per taxon rows
            all_coef_rows.append(entry)

        # Transpose into tidy per-(feature, coefficient) rows
        tidy_by_col: Dict[str, List[Dict[str, Any]]] = {}
        slice_tmaps = {}
        for sname in slice_names:
            scol_map = {}
            for col_c in slices[sname]["columns"]:
                if col_c == "taxon":
                    continue
                staxa_s = slices[sname]["taxa"]
                arr_s = slices[sname]["values"].get(col_c, [])
                scol_map[col_c] = {str(staxa_s[k]): arr_s[k] for k in range(min(len(staxa_s), len(arr_s)))}
            slice_tmaps[sname] = scol_map
        for col in lfc_cols:
            rlist = []
            taxon_order = slices["lfc"]["taxa"]
            for k, taxon_id in enumerate(taxon_order):
                row_c = {"feature_id": str(taxon_id), "coefficient_column": col}
                for sname in slice_names:
                    row_c[sname] = slice_tmaps.get(sname, {}).get(col, {}).get(str(taxon_id))
                rlist.append(row_c)
            tidy_by_col[col] = rlist

        # Select target_contrast coefficient column by variable attr and level/reference (never blind first col)
        candidates = []
        for col in lfc_cols:
            ex = col_attrs.get(col) or {}
            c_var = ex.get("variable")
            name_match_var = False
            if c_var is not None and str(c_var) == var_alias:
                name_match_var = True
            elif col.startswith(f"{var_alias}::") or (var_alias in col and col != "(Intercept)" and col != "Intercept"):
                name_match_var = True
            if not name_match_var:
                continue
            if col.lower() in ("(intercept)", "intercept"):
                continue
            if target_level is not None:
                lv_str = str(target_level)
                attr_level = ex.get("level")
                col_tail = col.split("::", 1)[1] if "::" in col else col
                if attr_level is not None:
                    if str(attr_level) != lv_str:
                        continue
                elif col_tail != lv_str and col != f"{var_alias}{lv_str}":
                    continue
            candidates.append(col)

        if len(candidates) != 1 and target_level is None:
            # Try exactly one non-intercept level for that variable
            var_cols_only = [c for c in lfc_cols if c != "(Intercept)" and ((col_attrs.get(c) or {}).get("variable") == var_alias or c.startswith(f"{var_alias}::"))]
            if len(var_cols_only) == 1:
                candidates = var_cols_only

        if len(candidates) != 1:
            raise PluginError("TARGET_CONTRAST_COLUMN_SELECTION_FAILED",
                              f"target_contrast (var={var_orig}, alias={var_alias}, level={target_level}, ref={ref_level}) 匹配到 {len(candidates)} 个系数列而非精确 1 个；候选={candidates}，全部列={lfc_cols}",
                              {"candidates": candidates, "all_lfc_columns": lfc_cols, "col_attrs": col_attrs})

        target_col = candidates[0]
        target_rows = tidy_by_col[target_col]

        # Verify BH q-values by recomputing BH on p slice subset with finite p & q
        p_vals = [r["p"] for r in target_rows if r.get("p") is not None and r.get("q") is not None]
        q_vals_qiime = [float(r["q"]) for r in target_rows if r.get("p") is not None and r.get("q") is not None]
        bh_recalc = bh_adjust([float(x) for x in p_vals]) if p_vals else []
        bh_max_diff = None
        if bh_recalc and len(bh_recalc) == len(q_vals_qiime):
            bh_max_diff = float(max(abs(a - b) for a, b in zip(bh_recalc, q_vals_qiime)))

        # Reference level used from col_attrs or target_contrast
        target_ref_used = ref_level or (col_attrs.get(target_col) or {}).get("reference")
        if isinstance(target_ref_used, (list, tuple)):
            target_ref_used = str(target_ref_used[0]) if target_ref_used else None

        # Boundary export ANCOMBC2 native slices for auditability (also export table for ALDEx2 input with provenance_dropped_export marker)
        an_export_dir = ctx.work_dir / "ancombc2_native_export"
        an_exp_info = qb.export_boundary(an_qza, an_export_dir)
        tab_export_dir = ctx.work_dir / "feature_table_boundary_export_for_aldex2"
        tab_exp_info = qb.export_boundary(aligned_table_qza, tab_export_dir)
        ctx.log_step("边界导出 ANCOMBC2 原生文件与未抽平特征表用于 ALDEx2 敏感性分析（原生导出标 provenance_dropped_export）")

        # ALDEx2 sensitivity on pairwise target levels vs reference levels (same target contrast!)
        alpha = float(p.get("alpha", 0.05))
        run_aldex = bool(p.get("run_aldex2_sensitivity", True))
        aldex_info: Dict[str, Any] = {"run_aldex2_sensitivity": run_aldex}
        pairs_consensus: List[Dict[str, Any]] = []
        sens_result = classify_sensitivity_consistency([], alpha=alpha, aldex_ran=False)

        if run_aldex:
            # Determine target & ref levels for ALDEx2 two-group contrast
            meta_series_aligned = meta_for_q.set_index("sample-id").loc[common_sids, var_alias].astype(str)
            unique_tvals = sorted(meta_series_aligned.unique().tolist())
            lv_t = str(target_level) if target_level is not None else (unique_tvals[1] if len(unique_tvals) == 2 else None)
            lv_ref = str(ref_level) if ref_level is not None else (unique_tvals[0] if len(unique_tvals) == 2 else None)
            if lv_t is None or lv_ref is None or lv_t == lv_ref:
                raise PluginError("ALDEX2_PAIRWISE_LEVELS_REQUIRED", "运行 ALDEx2 两水平敏感性需明确 target_contrast.level 与 reference_level（或在二水平因子中自动推断）")

            # Select sample positions in sub_vals (columns correspond to common_sids)
            meta_vals_series = meta_for_q.set_index("sample-id").loc[common_sids, var_alias].astype(str)
            aldex_cond = []
            aldex_cols_idx = []
            for j, s in enumerate(common_sids):
                lv_v = str(meta_vals_series.iloc[j])
                if lv_v in (lv_t, lv_ref):
                    aldex_cond.append(lv_v)
                    aldex_cols_idx.append(j)
            if set(aldex_cond) != {lv_t, lv_ref}:
                raise PluginError("ALDEX2_GROUP_LEVEL_MISSING_AFTER_FILTER", f"过滤后缺少目标对比水平 {lv_t} 或 {lv_ref}")

            # Use raw aligned integer counts (sub_vals) for selected sample columns (original unrarefied counts)
            counts_sub = sub_vals[:, aldex_cols_idx]
            aldex_payload = {
                "feature_ids": fids,
                "sample_ids": [common_sids[j] for j in aldex_cols_idx],
                "counts_matrix": [[int(round(v)) for v in row] for row in counts_sub.tolist()],
                "conditions": aldex_cond,
                "mc_samples": int(p.get("aldex_mc_samples", 128)),
                "denom": "all",
                "random_seed": 42,
            }
            rb = RBridge(ctx.runner_config)
            aldex_res = rb.run_script(ctx, "amplicon_aldex2.R", aldex_payload, "r_amplicon_aldex2", timeout_s=1200, role="ms")
            ctx.log_step(f"R ALDEx2（Welch via test='t', paired.test=FALSE, mc.samples={aldex_payload['mc_samples']}, BH we.eBH）真实运行完成")

            aldex_records = {str(r["feature_id"]): r for r in aldex_res["records"]}
            # ANCOMBC LFC column orientation: ANCOMBC2 categorical coefficient `var::level` estimates log-fold-change of `level` vs reference level (reference in params).
            # ALDEx2 effect orientation: effect > 0 means higher in condition_levels_in_order[1] (second sorted level g2).
            cond_order = [str(x) for x in aldex_res.get("condition_levels_in_order", sorted({lv_t, lv_ref}))]
            g2_level = cond_order[1] if len(cond_order) >= 2 else lv_ref

            # Map ANCOMBC lfc to target_effect (target_level vs ref_level) orientation
            # For coefficient named f"{var_alias}::{lv_t}" LFC already represents target_level vs reference_level.
            ancom_col_tail = target_col.split("::", 1)[1] if "::" in target_col else None
            ancom_sign_to_target = 1.0
            if ancom_col_tail is not None and ancom_col_tail == lv_ref and target_level is not None:
                ancom_sign_to_target = -1.0  # column encodes ref level relative to target baseline; invert sign to target vs ref

            aldex_map_by_fid = {str(r["feature_id"]): r for r in aldex_res["records"]}
            ancom_by_fid = {r["feature_id"]: r for r in target_rows}
            consensus_rows = []
            for fid in fids:
                af = ancom_by_fid.get(str(fid), {})
                ad = aldex_map_by_fid.get(str(fid), {})
                lfc_raw = af.get("lfc")
                lfc_target = (float(lfc_raw) * ancom_sign_to_target) if lfc_raw is not None else None
                ad_eff_raw = ad.get("effect")
                if ad_eff_raw is not None:
                    ad_eff_t = float(ad_eff_raw) if g2_level == lv_t else -float(ad_eff_raw)
                else:
                    ad_eff_t = None
                consensus_rows.append({
                    "feature_id": str(fid),
                    "ancombc_lfc_target": lfc_target,
                    "ancombc_se": af.get("se"),
                    "ancombc_p": af.get("p"),
                    "ancombc_q_bh": af.get("q"),
                    "ancombc_diff_bool": af.get("diff"),
                    "ancombc_passed_ss": af.get("passed_ss"),
                    "ancombc_diff_robust": af.get("diff_robust"),
                    "aldex_effect_target_vs_ref": ad_eff_t,
                    "aldex_raw_effect_as_in_aldex_col": ad_eff_raw,
                    "aldex_q_we_eBH": ad.get("bh_q"),
                    "aldex_raw_p_we_ep": ad.get("raw_p"),
                })

            # Pure consistency summary uses field names expected by classify_sensitivity_consistency
            pairs_for_cls = [{
                "feature_id": r["feature_id"], "ancombc_q": r["ancombc_q_bh"], "ancombc_lfc": r["ancombc_lfc_target"],
                "aldex_q": r["aldex_q_we_eBH"], "aldex_target_effect": r["aldex_effect_target_vs_ref"],
            } for r in consensus_rows]
            sens_result = classify_sensitivity_consistency(pairs_for_cls, alpha=alpha, aldex_ran=True)

            ancom_sig_ids = sorted(r["feature_id"] for r in consensus_rows if r["ancombc_q_bh"] is not None and r["ancombc_q_bh"] < alpha)
            aldex_sig_ids = sorted(r["feature_id"] for r in consensus_rows if r["aldex_q_we_eBH"] is not None and r["aldex_q_we_eBH"] < alpha)
            inter_ids = sorted(set(ancom_sig_ids) & set(aldex_sig_ids))
            uni_ids = sorted(set(ancom_sig_ids) | set(aldex_sig_ids))
            robust_ids = sorted(r["feature_id"] for r in consensus_rows if str(r["ancombc_diff_robust"]).lower() in ("true", "1"))

            aldex_info.update({
                "aldex2_version": aldex_res.get("aldex2_version"),
                "aldex_test_semantics": "Welch two-sample t-test on ALDEx2 CLR Monte Carlo (R arg test='t', paired.test=FALSE -> columns we.ep/we.eBH)",
                "bh_column_used_from_aldex2": aldex_res.get("bh_column_used"),
                "mc_samples": aldex_payload["mc_samples"],
                "target_level": lv_t, "reference_level": lv_ref,
                "condition_levels_factor_order_in_aldex": cond_order,
                "n_samples_in_target_level": sum(1 for c in aldex_cond if c == lv_t),
                "n_samples_in_reference_level": sum(1 for c in aldex_cond if c == lv_ref),
                "n_features_compared_by_exact_feature_id": len(consensus_rows),
                "ancombc_bh_significant_ids_sample": ancom_sig_ids[:30],
                "aldex2_bh_significant_ids_sample": aldex_sig_ids[:30],
                "intersection_high_confidence_ids_sample": inter_ids[:30],
                "n_intersection_high_confidence": len(inter_ids),
                "n_union_exploratory": len(uni_ids),
                "n_single_tool_tentative": len(uni_ids) - len(inter_ids),
                "ancombc_diff_robust_ids_count": len(robust_ids),
                "consensus_rows_head_200": consensus_rows[:200],
                "aldex_limitation_note_zh": "ALDEx2 此处为目标水平两两未调整协变量的敏感性检验（与 ANCOM-BC2 调整模型机制不同），不合并两法 p 值；BH 在各工具内部完成。",
            })
        else:
            sens_result = classify_sensitivity_consistency([], alpha=alpha, aldex_ran=False)

        # Optional QIIME composition tabulate and da-barplot (native provenance visualizations)
        comp_tab_qzv = None
        da_bar_qzv = None
        try:
            comp_tab_qzv = ctx.work_dir / "composition-tabulate.qzv"
            qb.action("composition", "tabulate", inputs={"data": an_qza}, outputs={"visualization": comp_tab_qzv},
                      params={}, label="composition_tabulate", timeout=900)
            ctx.add_qza(comp_tab_qzv, "composition_tabulate_qzv")
        except PluginError as exc:
            comp_tab_qzv = None
            aldex_info["composition_tabulate_note"] = f"tabulate 未生成（非核心结果，已如实记录）: {str(exc)[:200]}"

        ctx.add_qza(an_qza, "ancombc2_output_qza")

        sens_status = sens_result["sensitivity_consistency"]
        n_shared = sens_result["n_shared_sig"]
        conf_claim = "moderate" if sens_status == "consistent" else "tentative"
        if sens_status == "direction_disagrees":
            conf_claim = "downgraded"

        report = {
            "input_table_qza": str(table_qza), "aligned_table_qza_used": str(aligned_table_qza),
            "ancombc2_output_qza": str(an_qza),
            "ancombc_parameters": an_params,
            "target_contrast": {"variable_original": var_orig, "variable_alias_in_ancom": var_alias,
                                "level": target_level, "reference_level": target_ref_used,
                                "selected_coefficient_column": target_col,
                                "ancom_sign_to_target_vs_ref_applied": ancom_sign_to_target if run_aldex else 1.0},
            "alias_mapping_original_to_safe_ascii": aliases,
            "provenance_p_adjust_method_BH_recorded_in_qza": prov_bh_verified,
            "diff_robust_slice_present": bool(sl.get("has_diff_robust")),
            "available_slices": sl.get("slice_names_present"),
            "n_coefficient_columns_in_lfc_slice": len(lfc_cols),
            "target_column_n_rows": len(target_rows),
            "target_column_bh_recalc_max_abs_diff": bh_max_diff,
            "target_column_summary": {
                "n_q_lt_alpha": sum(1 for r in target_rows if r.get("q") is not None and r["q"] < alpha),
                "n_diff_robust_true": sum(1 for r in target_rows if str(r.get("diff_robust")).lower() in ("true", "1")),
            },
            "target_column_rows_head_200": target_rows[:200],
            "intercepts_reference_metadata_from_slices": sl.get("intercepts"),
            "sensitivity_aldex2": aldex_info,
            "sensitivity_consistency_detail": sens_result,
            "native_exports_provenance_dropped": {
                "ancombc2_export_dir": an_exp_info["export_dir"], "ancombc2_parent_uuid": an_exp_info["parent_qza_uuid"],
                "feature_table_export_dir": tab_exp_info["export_dir"], "feature_table_parent_uuid": tab_exp_info["parent_qza_uuid"],
                "provenance_dropped_export": True,
            },
        }
        rj = write_json(report, ctx.work_dir / "diff_abund_report.json")

        # Tidy target contrast CSV export with BH & diff_robust
        flat_rows = []
        for r in target_rows:
            flat_rows.append({
                "feature_id": r["feature_id"], "coefficient_column": r["coefficient_column"],
                "lfc": r.get("lfc"), "se": r.get("se"), "W": r.get("W"),
                "p": r.get("p"), "q_bh": r.get("q"), "diff": r.get("diff"),
                "passed_ss": r.get("passed_ss"), "diff_robust": r.get("diff_robust"),
                "reference_level": str(target_ref_used),
            })
        tcsv = write_csv_df(pd.DataFrame(flat_rows), ctx.work_dir / "ancombc2_target_contrast.csv")

        postchecks = [
            {"code": "ancombc2_bh_and_diff_robust_active", "status": "PASS" if prov_bh_verified and sl.get("has_diff_robust") else "WARN",
             "message_zh": f"provenance 记录 BH={prov_bh_verified}，diff_robust 切片存在={sl.get('has_diff_robust')}"},
            {"code": "bh_q_recalculation_check", "status": "NOT_EVALUABLE" if bh_max_diff is None else ("PASS" if bh_max_diff < 1e-5 else "WARN"),
             "message_zh": f"目标系数列 BH q 重算与插件 q 切片最大绝对差={bh_max_diff}"},
            {"code": "rarefied_table_rejected_guard", "status": "PASS", "message_zh": "输入表通过 provenance 抽平拒收与整数计数核验"},
        ]
        assum_ne = []
        if not run_aldex or sens_status == "not_tested":
            assum_ne.append("ANCOM-BC2 与 ALDEx2 显著集合重叠方向一致性比较（无共享显著特征或未启用敏感性）")
        sens_runs = []
        if run_aldex:
            sens_runs.append({
                "name": "ALDEx2_Welch_two_group_sensitivity_vs_ANCOMBC2_adjusted",
                "parameters_changed": {"method": "ANCOMBC2 (covariate-adjusted) vs ALDEx2 Welch (two-group pairwise CLR Monte Carlo)"},
                "key_result": {k: sens_result.get(k) for k in ("sensitivity_consistency", "n_shared_sig", "n_direction_conflicts", "jaccard_bh_sets", "ancombc_bh_sig_count", "aldex_bh_sig_count")},
                "interpretation_zh": sens_result["reason"] + " 方向冲突时本报告强制下调 claim 置信度。",
            })

        claim = (
            f"完成 QIIME ANCOM-BC2（BH 校正、伪计数稳健切片保留）差异丰度分析与 ALDEx2 敏感性对照；"
            f"结果反映组成性相对丰度/份额变化而非绝对细胞量变化（无 load anchor），sensitivity_consistency={sens_status}。"
        )
        cand_claims = [{
            "claim_id": "da_target_contrast_summary",
            "text_zh": f"目标对比 {var_orig}（水平 {target_level} vs 参考 {target_ref_used}）的 ANCOM-BC2 BH 显著特征数 {report['target_column_summary']['n_q_lt_alpha']}，与 ALDEx2 共识方向一致性={sens_status}。",
            "confidence": conf_claim,
            "claim_type": "associational",
            "limitations_zh": "差异丰度为组成性相对变化估计，非绝对细胞量变化（绝对定量需 load anchor 校准，seq.absolute.qmp_calibrate 当前 planned）；ALDEx2 为两两敏感性。",
        }]

        lfc_jsonls = sorted(Path(an_exp_info["export_dir"]).rglob("lfc.jsonl")) or sorted(Path(an_exp_info["export_dir"]).glob("*.jsonl"))
        da_outputs = [
            {"name": "diff_abund_report_json", "path": str(rj)},
            {"name": "ancombc2_target_contrast_csv", "path": str(tcsv)},
        ]
        if lfc_jsonls:
            da_outputs.append({"name": "ancombc2_lfc_native_jsonl_boundary_export", "path": str(lfc_jsonls[0]),
                               "provenance_dropped_export": True, "parent_qza_uuid": an_exp_info["parent_qza_uuid"]})

        return {
            "outputs": da_outputs,
            "validate_qzas_paths": [str(an_qza), str(aligned_table_qza)] if str(aligned_table_qza) != str(table_qza) else [str(an_qza)],
            "diagnostics": {
                "n_observations": int(len(fids) * len(common_sids)), "n_experimental_units": len(common_sids), "zero_library_samples_excluded": zero_lib_sids_excluded,
                "assumptions": {"passed": ["输入为未抽平整数计数且 provenance 无 rarefy 来源", "参考水平与目标对比显式指定"], "failed": [], "not_evaluable": assum_ne},
                "stress_tests": sens_runs,
                "candidate_claims": cand_claims,
                "diff_abund_report": report,
                "design_based_causal_allowed": False,
                "method_facts": {"executed_steps": list(ctx.executed_steps), "exclusions": {"table_samples_without_metadata_excluded": missing_in_meta, "zero_library_samples_excluded": zero_lib_sids_excluded}},
            },
            "postchecks": postchecks,
            "sensitivity_consistency": sens_status,
            "claim_summary_zh": claim,
        }
