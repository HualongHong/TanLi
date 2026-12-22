from __future__ import annotations

import base64
import collections
import csv
import gzip
import hashlib
import json
import random
import socket
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER_ROOT = REPO_ROOT / "preset-runner"
SKILL_ROOT = REPO_ROOT / "skills" / "tanli-preset-analyst"
if str(RUNNER_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(RUNNER_ROOT / "src"))

from jsonschema import Draft202012Validator, Draft7Validator  # noqa: E402

from tanli_preset_runner.common import hash_input_path, sha256_file, write_json  # noqa: E402
from tanli_preset_runner.plugin_base import run_plugin  # noqa: E402
from tanli_preset_runner.plugins import get_plugin_registry  # noqa: E402
from tanli_preset_runner.qiime_bridge import QBridge  # noqa: E402


def load_runner_cfg() -> dict:
    p = Path.home() / ".local/share/tanli-preset-analyst/config/runner_config.json"
    if not p.is_file():
        raise RuntimeError(f"runner_config.json not found at {p}; run setup_envs.py stages first")
    return json.loads(p.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def runner_cfg() -> dict:
    return load_runner_cfg()


@pytest.fixture(scope="session")
def reg() -> dict:
    return get_plugin_registry()


@pytest.fixture(scope="session", autouse=True)
def offline_socket_guard():
    orig_connect = socket.socket.connect
    orig_connect_ex = socket.socket.connect_ex
    orig_create_connection = socket.create_connection

    def deny_connect(self, address, *args, **kwargs):
        raise OSError(f"OFFLINE_SOCKET_GUARD_BLOCKED outbound socket.connect to {address!r}")

    def deny_connect_ex(self, address, *args, **kwargs):
        raise OSError(f"OFFLINE_SOCKET_GUARD_BLOCKED outbound socket.connect_ex to {address!r}")

    def deny_create_connection(address, *args, **kwargs):
        raise OSError(f"OFFLINE_SOCKET_GUARD_BLOCKED socket.create_connection to {address!r}")

    socket.socket.connect = deny_connect
    socket.socket.connect_ex = deny_connect_ex
    socket.create_connection = deny_create_connection
    try:
        yield
    finally:
        socket.socket.connect = orig_connect
        socket.socket.connect_ex = orig_connect_ex
        socket.create_connection = orig_create_connection


@pytest.fixture(autouse=True)
def clean_offline_env(monkeypatch, runner_cfg):
    for k in list(__import__("os").environ.keys()):
        ku = k.upper()
        if any(t in ku for t in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")):
            monkeypatch.delenv(k, raising=False)
    for pk in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        monkeypatch.setenv(pk, "http://127.0.0.1:9")
    for nk in ("no_proxy", "NO_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.setenv(nk, "")
    monkeypatch.setenv("GNUPGHOME", runner_cfg["gnupg_home"])
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")


def validate_instance(obj: dict, schema_name: str) -> None:
    sp = SKILL_ROOT / "schemas" / f"{schema_name}.schema.json"
    schema = json.loads(sp.read_text(encoding="utf-8"))
    if schema.get("$schema", "").startswith("http://json-schema.org/draft-07"):
        Draft7Validator(schema).validate(obj)
    else:
        Draft202012Validator(schema).validate(obj)


def call_plugin(runner_cfg: dict, reg: dict, pid: str, inputs: dict, params: dict, out_dir: Path, run_tag: str | None = None) -> tuple[dict, Path]:
    out_d = Path(out_dir)
    if out_d.exists():
        import shutil
        shutil.rmtree(str(out_d))
    out_d.mkdir(parents=True, exist_ok=True)
    tag = run_tag or pid.replace(".", "_")
    plan = {
        "schema_version": "run-plan/v1",
        "preset_id": pid,
        "preset_version": "0.1.0",
        "plan_id": f"plan_{tag}",
        "run_id": f"run_{tag}",
        "inputs": {k: str(v) for k, v in inputs.items()},
        "input_hashes": {k: hash_input_path(v) for k, v in inputs.items()},
        "parameters": dict(params),
        "resolved_params": dict(params),
        "plan_sha256": hashlib.sha256(tag.encode("utf-8")).hexdigest(),
    }
    rr = run_plugin(reg[pid], plan, out_d, runner_cfg, RUNNER_ROOT)
    validate_instance(rr, "run-result-v1")
    return rr, out_d


@pytest.fixture()
def run_preset(runner_cfg, reg, tmp_path):
    def _run(pid: str, inputs: dict, params: dict, subtag: str = "run", out_dir: Path | None = None):
        od = Path(out_dir) if out_dir is not None else (tmp_path / f"{subtag}_{pid.replace('.', '_')}")
        return call_plugin(runner_cfg, reg, pid, inputs, params, od, run_tag=f"{subtag}_{pid.replace('.', '_')}")
    return _run


def assert_metrics_quality_schema(rr: dict) -> None:
    sp = SKILL_ROOT / "schemas" / "quality-metric-v1.schema.json"
    schema = json.loads(sp.read_text(encoding="utf-8"))
    v = Draft202012Validator(schema)
    for m in rr.get("metrics", []):
        v.validate(m)


def find_output(rr: dict, out_dir: Path, name_or_substr: str) -> Path:
    for o in rr.get("outputs", []):
        if o["name"] == name_or_substr:
            p = Path(out_dir) / o["path"]
            assert p.is_file(), p
            return p
    for o in rr.get("outputs", []):
        if name_or_substr in o["name"] or name_or_substr in Path(o["path"]).name:
            p = Path(out_dir) / o["path"]
            assert p.is_file(), p
            return p
    raise AssertionError(f"output {name_or_substr!r} not in {[o['name'] for o in rr.get('outputs', [])]}")


def read_output_json(rr: dict, out_dir: Path, name_or_substr: str) -> dict:
    return json.loads(find_output(rr, out_dir, name_or_substr).read_text(encoding="utf-8"))


def qza_paths_by_name(rr: dict) -> dict:
    return {a["name"]: a["path"] for a in rr.get("qiime_artifacts", [])}


def _read_fastq_seq_qual(path: Path) -> list[tuple[str, str]]:
    out = []
    with gzip.open(path, "rt", encoding="ascii") as f:
        while True:
            h = f.readline()
            if not h:
                break
            s = f.readline().rstrip("\r\n")
            f.readline()
            q = f.readline().rstrip("\r\n")
            out.append((s, q))
    return out


@pytest.fixture(scope="session")
def fixture_bundle(tmp_path_factory) -> dict:
    fx_p = RUNNER_ROOT / "tests" / "fixtures" / "q2_dada2_paired_fixture.json"
    raw_bytes = fx_p.read_bytes()
    fx = json.loads(raw_bytes.decode("utf-8"))
    work = tmp_path_factory.mktemp("q2_fixture_session")
    orig_dir = work / "orig_fastq"
    orig_dir.mkdir(parents=True, exist_ok=True)
    for fn, info in fx["fastq_gz_files"].items():
        raw = base64.b64decode(info["base64_gz"])
        assert hashlib.sha256(raw).hexdigest() == info["sha256"], f"fixture gz SHA mismatch {fn}"
        assert hashlib.sha256(gzip.decompress(raw)).hexdigest() == info["decompressed_sha256"]
        (orig_dir / fn).write_bytes(raw)

    exp_r1: dict[str, collections.Counter] = {}
    exp_r2: dict[str, collections.Counter] = {}
    iupac_exp = {
        "A": "A", "C": "C", "G": "G", "T": "T", "R": "AG", "Y": "CT", "S": "GC", "W": "AT",
        "K": "GT", "M": "AC", "B": "CGT", "D": "AGT", "H": "ACT", "V": "ACG", "N": "ACGT",
    }
    rng = random.Random(2026)
    f_pat, r_pat = "GTGYCAGCMGCCGCGGTAA", "GGACTACNVGGGTWTCTAAT"
    primed_dir = work / "primed_fastq"
    primed_dir.mkdir(parents=True, exist_ok=True)
    man_rows = ["sample_id,forward,reverse"]
    for sid, pr in fx["expected_sample_pairs"].items():
        r1s = _read_fastq_seq_qual(orig_dir / pr["forward"])
        r2s = _read_fastq_seq_qual(orig_dir / pr["reverse"])
        assert len(r1s) == len(r2s)
        exp_r1[sid] = collections.Counter(r1s)
        exp_r2[sid] = collections.Counter(r2s)
        f_new, r_new = f"{sid}_R1.fastq.gz", f"{sid}_R2.fastq.gz"
        with gzip.open(orig_dir / pr["forward"], "rt", encoding="ascii") as fo1, gzip.open(orig_dir / pr["reverse"], "rt", encoding="ascii") as fo2, \
                gzip.open(primed_dir / f_new, "wt", compresslevel=6) as f1, gzip.open(primed_dir / r_new, "wt", compresslevel=6) as f2:
            while True:
                h1 = fo1.readline()
                h2 = fo2.readline()
                if not h1 or not h2:
                    assert (h1 == "" and h2 == "")
                    break
                s1 = fo1.readline().rstrip("\r\n"); fo1.readline(); q1 = fo1.readline().rstrip("\r\n")
                s2 = fo2.readline().rstrip("\r\n"); fo2.readline(); q2 = fo2.readline().rstrip("\r\n")
                pf = "".join(rng.choice(iupac_exp[ch]) for ch in f_pat)
                pr_s = "".join(rng.choice(iupac_exp[ch]) for ch in r_pat)
                f1.write(f"{h1.rstrip()}\n{pf}{s1}\n+\n{'I' * len(pf)}{q1}\n")
                f2.write(f"{h2.rstrip()}\n{pr_s}{s2}\n+\n{'I' * len(pr_s)}{q2}\n")
        man_rows.append(f"{sid},{f_new},{r_new}")

    man_csv = primed_dir / "pairing.csv"
    man_csv.write_text("\n".join(man_rows) + "\n", encoding="utf-8")
    meta_rows = ["sample_id,group,is_negative_control,dna_concentration"]
    for i, sid in enumerate(sorted(fx["expected_sample_pairs"].keys())):
        grp = "ctrl" if i % 2 == 0 else "treat"
        if sid == "BLANK":
            meta_rows.append(f"{sid},ctrl,True,0.01")
        else:
            meta_rows.append(f"{sid},{grp},{'True' if i == 0 else 'False'},{100 - 5 * i}")
    meta_csv = work / "amp_meta.csv"
    meta_csv.write_text("\n".join(meta_rows) + "\n", encoding="utf-8")

    return {
        "fx": fx, "work": work, "orig_dir": orig_dir, "primed_dir": primed_dir, "man_csv": man_csv, "meta_csv": meta_csv,
        "exp_r1": exp_r1, "exp_r2": exp_r2, "f_pat": f_pat, "r_pat": r_pat,
        "read_fastq_seq_qual": _read_fastq_seq_qual,
    }


@pytest.fixture(scope="session")
def amp_raw_session(runner_cfg, reg, fixture_bundle, tmp_path_factory):
    out_d = tmp_path_factory.mktemp("amp_raw_session")
    inputs = {"fastq_dir": str(fixture_bundle["primed_dir"]), "pairing_manifest": str(fixture_bundle["man_csv"]), "metadata": str(fixture_bundle["meta_csv"])}
    params = {
        "primer_mode": "cutadapt_primers", "primer_preset": "SILVA_515F_806R",
        "front_f": fixture_bundle["f_pat"], "front_r": fixture_bundle["r_pat"],
        "times": 1, "trunc_len_f": 0, "trunc_len_r": 0, "n_threads": 4,
        "run_taxonomy": True, "classifier_mode": "pretrained_sklearn", "run_taxa_barplot": True,
    }
    rr, out_dir = call_plugin(runner_cfg, reg, "seq.amplicon.raw_qc_denoise", inputs, params, out_d / "run", run_tag="raw_qc_session")
    return rr, out_dir


def make_controlled_dataset(tmp_path: Path) -> dict:
    import numpy as np
    import pandas as pd

    rng_c = np.random.default_rng(7)
    n_s, n_f = 24, 45
    sids = [f"CS{i:02d}" for i in range(n_s)]
    fids = [f"ASV{i:03d}" for i in range(n_f)]
    grp_c = np.array(["g1"] * 12 + ["g2"] * 12)
    batch_c = np.array([("b1", "b2")[i % 2] for i in range(n_s)])  # 6 b1 and 6 b2 inside each group
    is_ctrl = np.array([i in (0, 1) for i in range(n_s)])  # CS00 and CS01 negative controls

    # Biomass concentration independent of group/batch (permuted); negative controls low biomass
    bio_concs = np.array(list(np.linspace(20.0, 120.0, 22)))
    rng_c.shuffle(bio_concs)
    conc_arr = np.zeros(n_s, dtype=float)
    conc_arr[is_ctrl] = 1.0
    conc_arr[~is_ctrl] = bio_concs
    conc_arr[23] = 2.5  # CS23 deliberately low-biomass/low-depth biological sample for rarefaction drop test

    mat = np.zeros((n_f, n_s), dtype=int)
    base_mu = rng_c.gamma(shape=2.0, scale=30.0, size=40) + 5.0  # 40 clean biological features (indices 0..39)
    # DA planted features 10..14 have 4x fold increase in g2 vs g1 (multiplied on per-biomass rate)
    for i_s in range(n_s):
        rates = base_mu.copy()
        if grp_c[i_s] == "g2":
            rates[10:15] *= 4.0
        mat[:40, i_s] = rng_c.poisson(rates * conc_arr[i_s])
    # 5 contaminant features (40..44): absolute counts do not scale with sample biomass, enriched in low-conc controls
    for f_c in range(40, 45):
        for i_s in range(n_s):
            lam = 900.0 if is_ctrl[i_s] else 120.0
            mat[f_c, i_s] = int(rng_c.poisson(lam))

    cnt_tsv = tmp_path / "controlled_counts.tsv"
    lines = ["#OTU ID\t" + "\t".join(sids)]
    for i, fid in enumerate(fids):
        lines.append(fid + "\t" + "\t".join(str(int(v)) for v in mat[i]))
    cnt_tsv.write_text("\n".join(lines) + "\n", encoding="utf-8")
    meta_df = pd.DataFrame({
        "sample_id": sids, "group": grp_c, "batch": batch_c,
        "is_negative_control": ["true" if x else "false" for x in is_ctrl],
        "dna_concentration": conc_arr,
    })
    meta_csv = tmp_path / "controlled_meta.csv"
    meta_df.to_csv(meta_csv, index=False)
    lib_sizes = mat.sum(axis=0)
    return {
        "table_tsv": cnt_tsv, "meta_csv": meta_csv, "sids": sids, "fids": fids,
        "mat": mat, "lib_sizes": lib_sizes, "grp_c": grp_c, "planted_da_ids": [fids[i] for i in range(10, 15)],
        "planted_contaminant_ids": [fids[i] for i in range(40, 45)],
    }


@pytest.fixture(scope="session")
def controlled_amp(tmp_path_factory) -> dict:
    d = tmp_path_factory.mktemp("amp_controlled_session")
    info = make_controlled_dataset(d)
    return info


@pytest.fixture(scope="session")
def controlled_tree_qza(runner_cfg, controlled_amp, tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("amp_tree_session")
    nodes = list(controlled_amp["fids"])
    rng_t = random.Random(11)
    while len(nodes) > 2:
        i1, i2 = sorted(rng_t.sample(range(len(nodes)), 2), reverse=True)
        a, b = nodes[i1], nodes[i2]
        for idx in (i1, i2):
            nodes.pop(idx)
        nodes.append(f"({a}:0.05,{b}:0.05)")
    nw = f"({nodes[0]}:0.05,{nodes[1]}:0.05);\n"
    nw_p = d / "tree.nwk"
    nw_p.write_text(nw, encoding="utf-8")
    qb = QBridge(runner_cfg, work_dir=d / "qb_work")
    return qb.import_artifact("Phylogeny[Rooted]", nw_p, d / "rooted_tree.qza", input_format="NewickFormat")


@pytest.fixture(scope="session")
def amp_fq_session(runner_cfg, reg, controlled_amp, tmp_path_factory):
    d = tmp_path_factory.mktemp("amp_fq_session")
    return call_plugin(runner_cfg, reg, "seq.amplicon.feature_qc",
                       {"table": str(controlled_amp["table_tsv"]), "metadata": str(controlled_amp["meta_csv"])},
                       {"decontam_method": "frequency", "control_column": "is_negative_control", "concentration_column": "dna_concentration"},
                       d / "run", run_tag="fq_session")


@pytest.fixture(scope="session")
def amp_div_session(runner_cfg, reg, controlled_amp, controlled_tree_qza, tmp_path_factory):
    d = tmp_path_factory.mktemp("amp_div_session")
    return call_plugin(runner_cfg, reg, "seq.amplicon.diversity",
                       {"table": str(controlled_amp["table_tsv"]), "phylogeny": str(controlled_tree_qza), "metadata": str(controlled_amp["meta_csv"])},
                       {"sampling_depth": 8000, "metadata_group_column": "group", "permutations": 99, "n_jobs": 2,
                        "unrarefied_sensitivity": True, "run_alpha_rarefaction": False},
                       d / "run", run_tag="div_session")


@pytest.fixture(scope="session")
def amp_da_session(runner_cfg, reg, controlled_amp, tmp_path_factory):
    d = tmp_path_factory.mktemp("amp_da_session")
    return call_plugin(runner_cfg, reg, "seq.amplicon.diff_abund",
                       {"table": str(controlled_amp["table_tsv"]), "metadata": str(controlled_amp["meta_csv"])},
                       {"target_contrast": {"variable": "group", "level": "g2", "reference_level": "g1"},
                        "fixed_effects_formula": "group + batch", "p_adjust_method": "BH",
                        "run_aldex2_sensitivity": True, "aldex_mc_samples": 64, "prevalence_cutoff": 0.1},
                       d / "run", run_tag="da_session")


@pytest.fixture(scope="session")
def mzml_test_files(tmp_path_factory) -> Path:
    import numpy as np
    from tanli_preset_runner.mzml_io import write_mzml

    d = tmp_path_factory.mktemp("mzml_gauss_session")
    centers = [35.0, 55.0, 80.0]
    base_mzs = [200.1, 350.5, 455.3]
    meta_rows = []
    for fi in range(8):
        grp = "A" if fi < 3 else ("B" if fi < 6 else "QC")
        scans = []
        for si in range(50):
            rt = 10.0 + si * 2.0
            mzs, ints = [], []
            for pi, (c_rt, bmz) in enumerate(zip(centers, base_mzs)):
                amp = (150000.0 if grp == "A" else 40000.0) if pi == 0 else ((30000.0 if grp == "A" else 120000.0) if pi == 1 else 90000.0)
                inten = amp * np.exp(-0.5 * ((rt - c_rt) / 5.0) ** 2) + 500.0
                mzs.append(bmz + (fi - 3.5) * 0.0001)
                ints.append(float(inten))
            scans.append({"ms_level": 1, "rt_seconds": rt, "mz": mzs, "intensity": ints})
            scans.append({"ms_level": 2, "rt_seconds": rt + 0.5, "mz": [mzs[0] - 80.0, mzs[0] - 50.0], "intensity": [100.0, 300.0], "precursor_mz": mzs[0]})
        fn = f"lc_{fi}.mzML"
        write_mzml(d / fn, scans)
        meta_rows.append({"file": fn, "sample_type": ("qc" if grp == "QC" else "sample"), "group": ("C" if grp == "QC" else grp), "batch": "b1", "run_order": fi + 1})
    pd = __import__("pandas")
    pd.DataFrame(meta_rows).to_csv(d / "metadata.csv", index=False)
    return d
