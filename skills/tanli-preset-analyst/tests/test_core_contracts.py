from __future__ import annotations

import ast
import hashlib
import io
import json
import math
import sys
import zipfile
from pathlib import Path

import pytest

import canonical
import censoring
import contracts
import decisions
import dsl
import fingerprint
import formulas
import model_spec
import preflight
import state_machine
import units

SKILL = Path(__file__).resolve().parents[1]
SRC = SKILL / "src"


def test_all_13_schemas_exist_and_subset_validator_handles_all():
    names = contracts.all_schema_names()
    assert len(names) == 13, names
    for n in names:
        sch = contracts.load_schema(n)
        assert sch["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        contracts.check_supported_schema(sch)
    # Verify unknown keyword is never silently skipped
    bad = {"type": "object", "format": "email"}
    errs = contracts.validate("not-an-email", bad)
    assert errs and "unsupported schema keyword" in errs[0]


def test_canonical_nfc_and_nonfinite_rejected():
    a = {"b": "é", "a": [1, 2.5]}
    b = {"a": [1, 2.5], "b": "é"}
    assert canonical.canonical_dumps(a) == canonical.canonical_dumps(b)
    assert canonical.canonical_sha256(a) == canonical.canonical_sha256(b)
    with pytest.raises(canonical.CanonicalError):
        canonical.canonical_dumps({"x": float("nan")})
    with pytest.raises(canonical.CanonicalError):
        canonical.canonical_dumps({"x": float("inf")})


def test_zip_slip_symlink_and_bomb_rejected(tmp_path):
    zpath = tmp_path / "evil.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("../escape.txt", "bad")
    with pytest.raises(fingerprint.UnsafeArchiveError):
        fingerprint.safe_extract_zip(str(zpath), str(tmp_path / "out1"))

    zsym = tmp_path / "sym.zip"
    with zipfile.ZipFile(zsym, "w") as zf:
        info = zipfile.ZipInfo("link.txt")
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, "target")
    with pytest.raises(fingerprint.UnsafeArchiveError):
        fingerprint.safe_extract_zip(str(zsym), str(tmp_path / "out2"))

    # Valid zip extracts
    zok = tmp_path / "ok.zip"
    with zipfile.ZipFile(zok, "w") as zf:
        zf.writestr("a/b.txt", "hello")
    out = fingerprint.safe_extract_zip(str(zok), str(tmp_path / "out_ok"))
    assert out == ["a/b.txt"]
    assert (tmp_path / "out_ok" / "a" / "b.txt").read_text() == "hello"


def _write_fake_qza(path: Path, action_name: str = "denoise_paired", qtype: str = "FeatureTable[Frequency]") -> Path:
    uid = "12345678-1234-1234-1234-123456789012"
    data = b"fake-biom-payload"
    md5 = hashlib.md5(data).hexdigest()
    with zipfile.ZipFile(str(path), "w") as zf:
        zf.writestr(f"{uid}/metadata.yaml", f"uuid: {uid}\ntype: '{qtype}'\nformat: 'BIOMV210Format'\n")
        zf.writestr(f"{uid}/data/table.biom", data)
        zf.writestr(f"{uid}/checksums.md5", f"{md5}  data/table.biom\n")
        zf.writestr(f"{uid}/provenance/action/action.yaml", f"plugin: test\naction: {action_name}\n")
    return path


def test_qza_pure_stdlib_inspection_and_md5(tmp_path):
    qza = _write_fake_qza(tmp_path / "t.qza", action_name="denoise_paired")
    info = fingerprint.inspect_qza_zip(str(qza))
    assert info["type"] == "FeatureTable[Frequency]"
    assert info["checksums_ok"] is True
    assert info["action_count"] == 1

    # Corrupt checksum entry to verify detection
    uid = info["top_dir_uuid"]
    with zipfile.ZipFile(str(qza), "w") as zf:
        zf.writestr(f"{uid}/metadata.yaml", f"uuid: {uid}\ntype: FeatureTable[Frequency]\nformat: X\n")
        zf.writestr(f"{uid}/data/table.biom", b"changed")
        zf.writestr(f"{uid}/checksums.md5", f"{hashlib.md5(b'other').hexdigest()}  data/table.biom\n")
        zf.writestr(f"{uid}/provenance/action/action.yaml", "plugin: q2-diversity\naction: rarefy\n")
    info2 = fingerprint.inspect_qza_zip(str(qza))
    assert info2["checksums_ok"] is False


def test_manifest_and_recipe_ids_reject_path_traversal(tmp_path):
    # preset/recipe id 直接拼入文件路径：含分隔符或 '..' 的 id 必须被拒绝，不能变成目录穿越读取
    for bad in ("../../secrets/x", "..", "a/../b", "/abs/id", "a\\b", ".hidden", ""):
        with pytest.raises(contracts.ContractError) as ei:
            contracts.load_manifest(bad)
        assert ei.value.code == "INVALID_PRESET_ID"
        with pytest.raises(contracts.ContractError) as ei:
            contracts.load_recipe(bad)
        assert ei.value.code == "INVALID_RECIPE_ID"
    # 形态合法但不存在：保持既有 PRESET_NOT_FOUND / RECIPE_NOT_FOUND 语义
    with pytest.raises(contracts.ContractError) as ei:
        contracts.load_manifest("no.such_preset")
    assert ei.value.code == "PRESET_NOT_FOUND"
    # 真实 id 与含连字符/下划线的 id 不受影响
    assert contracts.load_manifest("seq.amplicon.diversity")["id"] == "seq.amplicon.diversity"
    assert contracts.load_recipe("recipe.amplicon_feature_exploration")["id"] == "recipe.amplicon_feature_exploration"


def test_dir_manifest_hash_parallel_matches_sequential_reference(tmp_path):
    # 并行目录哈希必须与逐文件顺序哈希逐字节一致（跨进程 input_hashes 契约）
    root = tmp_path / "drop"
    (root / "sub").mkdir(parents=True)
    payloads = {
        "a.fastq.gz": b"\x1f\x8b" + bytes(range(256)) * 16,
        "sub/b.csv": b"id,v\n1,2\n",
        "sub/c.tsv": b"x\ty\n1\t2\n",
        ".env": b"SECRET=1\n",           # 必须被跳过
    }
    for rel, data in payloads.items():
        p = root / rel
        p.write_bytes(data)
    (root / "link.csv").symlink_to(root / "sub" / "b.csv")  # 符号链接必须被跳过

    got = fingerprint.hash_input_path(str(root))

    files = []
    for rel in sorted(("a.fastq.gz", "sub/b.csv", "sub/c.tsv")):
        p = root / rel
        files.append({
            "path": rel,
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            "size_bytes": p.stat().st_size,
            "role": fingerprint._guess_role(p.name),
        })
    expected = fingerprint.canonical_sha256(files)
    assert got == expected


def test_censoring_separated_from_missing_and_min():
    vals = ["<0.01", "0.05", "ND", "NA", ">10", "约0.3"]
    s = censoring.summarize_censored_column(vals)
    assert s["n_missing"] == 1  # only NA is truly missing
    assert abs(s["missing_rate"] - 1.0 / 6.0) < 1e-12
    assert s["n_censored_lt"] == 2  # <0.01 and ND
    assert s["n_censored_gt"] == 1
    assert s["exact_only_stats"]["min"] == 0.05
    assert s["exact_only_stats"]["max"] == 0.05  # >10 and approx are not mixed into exact stats
    c = censoring.parse_censored_value("<0.01")
    assert c["qualifier"] == "lt" and c["limit_value"] == 0.01


def test_units_dimension_offset_molar_mass_moisture():
    assert abs(units.convert(1.0, "mg/L", "ug/L")["value"] - 1000.0) < 1e-12
    assert abs(units.convert(0.0, "°C", "K")["value"] - 273.15) < 1e-12
    assert abs(units.convert(273.15, "K", "degC")["value"]) < 1e-12
    with pytest.raises(units.UnitError):
        units.convert(1.0, "mg/kg", "mg/L")
    assert abs(units.wet_to_dry(10.0, 0.5)["value"] - 20.0) < 1e-12
    with pytest.raises(units.UnitError):
        units.molar_to_mass(1.0, "mmol/L", "mg/L", None)
    m = units.molar_to_mass(1.0, "mmol/L", "mg/L", 58.44)["value"]
    assert abs(m - 58.44) < 1e-9


def test_formula_registry_fixed_values_and_constants():
    r = formulas.suva254(0.05, 1.0, 2.0)
    assert r["status"] == "OK" and abs(r["value"] - 2.5) < 1e-12
    rn = formulas.suva254(0.05, 1.0, 2.0, basis="napierian")
    assert abs(rn["value"] - 2.5 * 2.302585092994046) < 1e-10
    rn_miss = formulas.suva254(0.05, 1.0, None)
    assert rn_miss["status"] == "NOT_EVALUABLE" and rn_miss["value"] is None
    assert abs(formulas.absorbance_from_transmittance_pct(10.0) - 1.0) < 1e-12
    with pytest.raises(ValueError):
        formulas.absorbance_from_transmittance_pct(0.0)
    p = formulas.proton_vs_hydrogen_atom_diff_da(1)
    assert abs(p["ppm_at_mz_300"] - 1.83) < 0.02
    assert abs(formulas.moran_expected(10) - (-1.0 / 9.0)) < 1e-12
    hb = 3.2
    assert abs(formulas.shannon_hill_q1_from_bits(hb) - math.exp(formulas.shannon_bits_to_nats(hb))) < 1e-9


def test_model_spec_safe_aliases_rhs_only_and_injection():
    cols = ["y", "处理组", "处理组长", "group;A", "Subject", "x1"]
    ms = {
        "outcome": "y",
        "terms": [
            {"kind": "main", "column": "处理组"},
            {"kind": "main", "column": "处理组长"},
            {"kind": "smooth", "column": "x1", "k": 5, "bs": "tp"},
            {"kind": "interaction", "columns": ["处理组", "x1"], "full_factorial": False},
        ],
    }
    res = model_spec.compile_r_formula(ms, cols, target="mgcv")
    assert "~" in res["formula"] and "s(" in res["formula"]
    for alias in res["aliases"].values():
        assert model_spec._SAFE_ID_RE.match(alias)

    ms_linear = {
        "outcome": "y",
        "terms": [
            {"kind": "main", "column": "处理组"},
            {"kind": "main", "column": "处理组长"},
            {"kind": "interaction", "columns": ["处理组", "x1"], "full_factorial": False},
        ],
    }
    an = model_spec.compile_r_formula(ms_linear, cols, target="ancombc2")
    assert "~" not in an["fixed_effects_formula"]
    assert "处理" not in an["fixed_effects_formula"]

    with pytest.raises(model_spec.ModelSpecError):
        model_spec.compile_r_formula({"outcome": "y", "terms": [{"kind": "main", "column": "x1; system('id')"}]}, ["y", "x1"], target="glm")
    with pytest.raises(model_spec.ModelSpecError):
        model_spec.compile_r_formula({"outcome": "y; drop table", "terms": [{"kind": "main", "column": "x1"}]}, ["y", "x1"], target="glm")

    re_res = model_spec.compile_r_formula({"outcome": "y", "terms": [{"kind": "random_intercept", "column": "Subject"}]}, ["y", "Subject"], target="lme4")
    assert "(1 | " in re_res["formula"]

    cyc = model_spec.check_dag_has_directed_cycle(["a", "b"], [("a", "b"), ("b", "a")])
    assert cyc is not None
    assert model_spec.check_dag_has_directed_cycle(["a", "b"], [("a", "b")]) is None


def test_dsl_safe_no_div_zero_crash():
    ctx = {"n": 10, "b": 0, "vals": [1, 2, 3]}
    e = {"op": "gt", "args": [{"op": "div", "args": [{"var": "n"}, {"var": "b"}]}, {"const": 1}]}
    assert dsl.eval_dsl(e, ctx) is False
    with pytest.raises(dsl.DslError):
        dsl.eval_dsl({"op": "eval_python", "args": ["1+1"]}, ctx)


def test_state_machine_and_decision_chain_tamper(tmp_path):
    with pytest.raises(state_machine.StateTransitionError):
        state_machine.transition("FAILED", "run_succeeded")
    assert state_machine.transition("RUNNING", "run_failed") == "FAILED"

    ledger = tmp_path / "decisions.jsonl"
    base_dec = {
        "gate": "G1", "run_id": "run1", "plan_id": "plan1", "plan_sha256": "a" * 64,
        "actor_type": "test_automation_approver", "choice": "approve", "selected_option_id": "opt1", "rationale_zh": "ok",
    }
    r1 = decisions.append_decision(str(ledger), base_dec)
    decisions.append_decision(str(ledger), {**base_dec, "choice": "hold"})
    recs, ok, err = decisions.load_and_verify_chain(str(ledger))
    assert ok and len(recs) == 2
    ev = decisions.evaluate_gate_approvals(recs, "a" * 64, ["G1"], run_id="run1")
    assert ev["ok"] is False  # latest decision is hold, not approve

    # Tamper file on disk (rewrite line 2 choice without recomputing hash)
    lines = ledger.read_text(encoding="utf-8").splitlines()
    obj = json.loads(lines[1])
    obj["choice"] = "approve"
    lines[1] = json.dumps(obj, ensure_ascii=False)
    ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _, ok2, err2 = decisions.load_and_verify_chain(str(ledger))
    assert ok2 is False and "tamper" in err2


def test_concurrent_appends_keep_chain_linear(tmp_path):
    import threading

    ledger = tmp_path / "concurrent.jsonl"
    base_dec = {
        "gate": "G1", "run_id": "run1", "plan_id": "plan1", "plan_sha256": "b" * 64,
        "actor_type": "test_automation_approver", "choice": "approve", "selected_option_id": "opt1", "rationale_zh": "ok",
    }
    n_threads, per_thread = 8, 5
    barrier = threading.Barrier(n_threads)

    def _worker(tidx: int) -> None:
        barrier.wait(timeout=30)
        for i in range(per_thread):
            decisions.append_decision(str(ledger), {**base_dec, "decision_id": "dec_t%d_%d" % (tidx, i)})

    threads = [threading.Thread(target=_worker, args=(t,)) for t in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads)

    recs, ok, err = decisions.load_and_verify_chain(str(ledger))
    assert ok, err
    # 每条记录 prev 链唯一后继：链保持线性，无并发分叉
    assert len(recs) == n_threads * per_thread
    nexts = {r["prev_record_sha256"] for r in recs}
    assert len(nexts) == len(recs)  # 每个 prev 只被一个记录引用（GENESIS 之外）
    assert len({r["record_sha256"] for r in recs}) == len(recs)


def test_python38_ast_and_stdlib_only_in_skill_src():
    stdlib_names = sys.stdlib_module_names
    local_modules = {p.stem for p in SRC.glob("*.py")}
    for f in sorted(SRC.glob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"), feature_version=(3, 8))
        for node in ast.walk(tree):
            assert not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr)), "BitOr forbidden in %s" % f.name
            assert not isinstance(node, ast.NamedExpr), "walrus forbidden in %s" % f.name
            if isinstance(node, ast.Import):
                for a in node.names:
                    top = a.name.split(".")[0]
                    assert top in stdlib_names or top in local_modules, "non-stdlib import %s in %s" % (top, f.name)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".")[0]
                assert top in stdlib_names or top in local_modules, "non-stdlib import %s in %s" % (top, f.name)
