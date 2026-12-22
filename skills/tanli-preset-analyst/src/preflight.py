from __future__ import annotations

import csv
import math
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from contracts import ContractError, assert_valid, load_manifest, validate
from fingerprint import hash_input_path, inspect_qza_zip
from model_spec import ModelSpecError, assert_no_injection, check_dag_has_directed_cycle, compile_r_formula
from units import UnitError, are_same_dimension, convert

IUPAC_BASES = set("ACGTRYSWKMBDHVN")
PRIMER_PRESETS = {
    "SILVA_515F_806R": {"forward": "GTGYCAGCMGCCGCGGTAA", "reverse": "GGACTACNVGGGTWTCTAAT",
                         "region_note": "16S V4-515f-806r primers (SILVA 144 V4 classifier training primers)"},
}

UNCERTIFIED_PARAM_HINTS = {
    "seq.amplicon.feature_qc": {"split_column"},
    "seq.amplicon.diversity": {"sepp_reference", "use_sepp"},
    "seq.amplicon.diff_abund": {"deseq2_fallback"},
    "seq.amplicon.raw_qc_denoise": {"sepp_insertion"},
    "ms.mzml.ingest_qc": {"vendor_raw_decode"},
    "stat.gam": set(),
    "stat.ml": {"shap_values"},
}


class PreflightException(Exception):
    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def read_delimited_preview(path: str, max_rows: int = 20000) -> Tuple[List[str], List[Dict[str, str]], bool]:
    p = Path(path)
    if p.suffix.lower() not in (".csv", ".tsv", ".txt"):
        return [], [], False
    delim = "\t" if p.suffix.lower() == ".tsv" else ","
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        first = f.readline()
        if first.count("\t") > first.count(",") and delim == ",":
            delim = "\t"
        f.seek(0)
        reader = csv.reader(f, delimiter=delim)
        all_first = next(reader, None)
        if not all_first:
            return [], [], False
        header = all_first
        # QIIME metadata TSV second line #q2:types
        next_row = next(reader, None)
        rows: List[Dict[str, str]] = []
        truncated = False
        start_data = 0
        if next_row is not None:
            if next_row and str(next_row[0]).startswith("#q2:types"):
                pass
            else:
                rows.append(dict(zip(header, next_row + [""] * max(0, len(header) - len(next_row)))))
        for i, r in enumerate(reader):
            if i >= max_rows:
                truncated = True
                break
            padded = (r + [""] * len(header))[:len(header)]
            rows.append(dict(zip(header, padded)))
        return header, rows, truncated


def _batch_group_design_rank(rows: List[Dict[str, str]], group_col: str, batch_col: str) -> Tuple[int, int, int, int]:
    pairs = []
    for r in rows:
        g = (r.get(group_col) or "").strip()
        b = (r.get(batch_col) or "").strip()
        if g and b:
            pairs.append((g, b))
    groups = sorted({g for g, _ in pairs})
    batches = sorted({b for _, b in pairs})
    if len(groups) < 2 or len(batches) < 2:
        return 0, len(groups), len(batches), len(pairs)
    expected_rank = 1 + (len(groups) - 1) + (len(batches) - 1)
    # 0/1 两因子设计矩阵 [1, G, B] 的秩 = ng + nb - c（c 为 group-batch 二部图连通分量数）。
    # 用 union-find 精确求秩，避免对上万行预览数据做大矩阵高斯消元（O(m·n²) → 近线性）。
    parent: Dict[str, str] = {x: x for x in [*groups, *batches]}

    def _find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for g, b in set(pairs):
        rg, rb = _find(g), _find(b)
        if rg != rb:
            parent[rb] = rg
    n_components = len({_find(x) for x in parent})
    rank = len(groups) + len(batches) - n_components
    return rank, len(groups), len(batches), expected_rank


def _load_json_param_file(path_or_obj: Any) -> Any:
    if isinstance(path_or_obj, (dict, list)):
        return path_or_obj
    if isinstance(path_or_obj, str) and Path(path_or_obj).is_file() and path_or_obj.endswith(".json"):
        import json
        return json.loads(Path(path_or_obj).read_text(encoding="utf-8"))
    return None


def run_preflight(preset_id: str, inputs: Optional[Dict[str, str]] = None,
                  parameters: Optional[Dict[str, Any]] = None,
                  metadata_files: Optional[List[str]] = None) -> Dict[str, Any]:
    inputs = dict(inputs or {})
    user_params = dict(parameters or {})
    manifest = load_manifest(preset_id)
    blocks: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    not_evaluable: List[str] = []

    def block(code: str, msg: str, details: Optional[Dict[str, Any]] = None) -> None:
        blocks.append({"code": code, "message_zh": msg, "details": details or {}})

    def warn(code: str, msg: str) -> None:
        warnings.append({"code": code, "message_zh": msg})

    status = manifest["status"]
    if status == "planned":
        return {
            "ok": False, "runnable": False, "preset_id": preset_id, "preset_status": "planned",
            "grade": "YELLOW", "reason_code": "PRESET_NOT_IMPLEMENTED",
            "blocks": [], "warnings": [{"code": "PRESET_NOT_IMPLEMENTED", "message_zh": "该预设仅提供 SPEC 契约与 planned 清单，本版本未实现执行插件；run 将返回 PRESET_NOT_IMPLEMENTED。"}],
            "not_evaluable_hints": [], "resolved_params": {}, "human_gates_required": list(manifest.get("human_gates", [])),
            "certified_parameters": [], "preflight_engine": "skill-stdlib/v1",
        }

    # 1. Parameter schema + certified parameter subset
    pschema = manifest.get("parameters_schema", {})
    props = pschema.get("properties", {}) or {}
    cert_set = set(manifest.get("certified_parameters", []) or list(props.keys()))

    unknown_keys = sorted(k for k in user_params if k not in props)
    for k in unknown_keys:
        block("UNKNOWN_PARAMETER", "参数 %r 不在该预设声明的参数 Schema 中（拒绝静默忽略）。" % k)

    uncert_keys = sorted(k for k in user_params if k in props and k not in cert_set)
    for k in uncert_keys:
        block("UNSUPPORTED_PARAMETER", "参数 %r 在 SPEC 中声明但不在本版本已认证参数子集内（UNSUPPORTED_PARAMETER，绝不静默忽略）。" % k)
    # Also intercept explicit known uncertified hints even if not in properties
    for k in UNCERTIFIED_PARAM_HINTS.get(preset_id, set()):
        if k in user_params and k not in uncert_keys:
            block("UNSUPPORTED_PARAMETER", "参数 %r 属于未认证参数边界。" % k)

    resolved: Dict[str, Any] = {}
    for k, spec in props.items():
        if isinstance(spec, dict) and "default" in spec and k not in user_params:
            resolved[k] = spec["default"]
    for k, v in user_params.items():
        if k in props:
            resolved[k] = v

    for rk in pschema.get("required", []):
        if rk not in resolved or resolved[rk] is None:
            block("MISSING_REQUIRED_PARAMETER", "缺少必填参数 %r（无隐式魔法默认值）。" % rk)

    schema_errors = validate(resolved, pschema) if not uncert_keys else []
    if schema_errors:
        for e in schema_errors[:12]:
            block("PARAMETER_SCHEMA_INVALID", "参数 Schema 校验失败: %s" % e)

    # 2. Ports & input existence
    ports = {p["port"]: p for p in manifest.get("accepted_inputs", [])}
    for port, pdef in ports.items():
        if pdef.get("required") and port not in inputs:
            block("MISSING_REQUIRED_INPUT", "缺少必填输入端口 %r（期望语义类型 %s）。" % (port, pdef.get("semantic_type")))
    for port in inputs:
        if port not in ports and port not in ("metadata", "metadata_file", "taxonomy", "phylogeny", "reference_fasta", "reference_taxonomy", "absorbance", "blank", "doc_table", "id_map", "model_coefficients", "qiime_metadata_tsv"):
            block("UNKNOWN_INPUT_PORT", "输入端口 %r 未在预设声明的端口列表中。" % port)
        elif port in inputs and inputs[port]:
            if not Path(inputs[port]).exists():
                block("INPUT_PATH_NOT_FOUND", "输入路径不存在：%s" % inputs[port])

    gates = list(manifest.get("human_gates", []) or [])

    def add_gate(g: str) -> None:
        if g not in gates:
            gates.append(g)

    meta_paths = list(metadata_files or [])
    for cand_port in ("metadata", "metadata_file", "qiime_metadata_tsv"):
        if cand_port in inputs and inputs[cand_port] and Path(inputs[cand_port]).is_file() and inputs[cand_port] not in meta_paths:
            meta_paths.append(inputs[cand_port])

    # Load primary metadata preview if available
    meta_header: List[str] = []
    meta_rows: List[Dict[str, str]] = []
    meta_path_used = None
    for mp in meta_paths:
        if Path(mp).is_file() and Path(mp).suffix.lower() in (".csv", ".tsv", ".txt"):
            meta_header, meta_rows, _trunc = read_delimited_preview(mp)
            meta_path_used = mp
            break

    # 3. Domain-specific preflight hooks
    if preset_id == "core.ingest_profile":
        for p in inputs.values():
            if Path(p).is_file() and Path(p).name.lower() == ".env":
                block("FORBIDDEN_SECRET_INPUT", "拒绝读取或画像 .env 文件。")

    elif preset_id == "core.crossmodal_align":
        if not inputs.get("id_map") and not resolved.get("join_keys"):
            block("CROSSMODAL_KEY_MAPPING_REQUIRED", "crossmodal_align 需要显式键映射表 id_map 输入或显式 join_keys 参数，禁止盲猜行序对齐。")
        agg = resolved.get("n_to_m_policy", "error")
        if agg == "row_order" and not resolved.get("allow_positional_join_confirmed"):
            block("ROW_ORDER_JOIN_FORBIDDEN", "禁止按行序位置连接跨模态数据（必须显式声明实验单元键映射）。")

    elif preset_id == "core.cv_design":
        strategy = resolved.get("cv_strategy", "group")
        if strategy in ("group", "spatial_group") and not resolved.get("group_column"):
            block("CV_GROUP_COLUMN_REQUIRED", "group 交叉验证必须显式给出 group_column。")
        if strategy in ("spatial", "spatial_group", "spatial_block") and resolved.get("buffer_m") is not None and float(resolved["buffer_m"]) <= 0:
            block("INVALID_SPATIAL_BUFFER", "空间块 buffer_m 必须 > 0。")
        if meta_rows and resolved.get("group_column"):
            gc = resolved["group_column"]
            if gc not in meta_header:
                block("COLUMN_NOT_FOUND_IN_METADATA", "group_column %s 不在 metadata 列中" % gc)

    elif preset_id == "seq.amplicon.raw_qc_denoise":
        pmode = resolved.get("primer_mode", "cutadapt_primers")
        pset = resolved.get("primer_preset")
        if pmode == "primers_already_removed":
            add_gate("G2")
            warn("PRIMER_REMOVAL_ASSERTED_BY_USER", "用户声明引物已去除；cutadapt 切除将被审计跳过并需 G2 批准。")
        else:
            ff = resolved.get("front_f") or (PRIMER_PRESETS.get(pset, {}).get("forward") if pset else None)
            fr = resolved.get("front_r") or (PRIMER_PRESETS.get(pset, {}).get("reverse") if pset else None)
            if not ff or not fr:
                block("PRIMER_SEQUENCES_REQUIRED", "默认 cutadapt 引物模式需要 front_f/front_r 或受支持的 primer_preset（如 SILVA_515F_806R）。")
            else:
                for label, seq in (("front_f", ff), ("front_r", fr)):
                    s = seq[1:] if seq.startswith("^") else seq
                    if any(ch not in IUPAC_BASES for ch in s.upper()):
                        block("INVALID_IUPAC_PRIMER", "%s 含有非 IUPAC 碱基字符" % label)
        mo = resolved.get("min_overlap", 12)
        if isinstance(mo, int) and mo < 12 and mo >= 4:
            warn("MIN_OVERLAP_HEURISTIC_LOW", "min_overlap < 12（仍满足插件 >=4 约束，但低重叠易错误合并）。")
        for side in ("f", "r"):
            tl = resolved.get("trim_left_" + side, 0)
            tc = resolved.get("trunc_len_" + side, 0)
            if isinstance(tl, int) and isinstance(tc, int) and tc != 0 and tl >= tc:
                block("TRIM_LEFT_GE_TRUNC_LEN", "trim_left_%s (%s) 必须小于非零 trunc_len_%s (%s)（插件约束）。" % (side, tl, side, tc))

    elif preset_id == "seq.amplicon.feature_qc":
        dm = resolved.get("decontam_method", "auto")
        meta_hdr_set = set(meta_header)
        ctrl_col = resolved.get("control_column", "is_negative_control")
        conc_col = resolved.get("concentration_column", "dna_concentration")
        if dm in ("prevalence", "combined"):
            if not meta_header or ctrl_col not in meta_hdr_set:
                block("DECONTAM_CONTROL_MISSING", "decontam 方法 %s 需要阴性对照标记列 %r，但 metadata 中不存在该列。" % (dm, ctrl_col))
        if dm in ("frequency", "combined"):
            if not meta_header or conc_col not in meta_hdr_set:
                block("DECONTAM_CONCENTRATION_MISSING", "decontam 方法 %s 需要非空 DNA 浓度列 %r（frequency 依据浓度-污染频率关系）。" % (dm, conc_col))
        if dm == "auto" and meta_header and ctrl_col not in meta_hdr_set and conc_col not in meta_hdr_set:
            warn("CONTAMINATION_CHECK_NOT_EVALUABLE_NO_CONTROL_OR_CONC", "未提供阴性对照标记或 DNA 浓度列：污染自动评分记为 NOT_EVALUABLE（不伪造通过）。")
            not_evaluable.append("decontam_identify")
        remove_ids = resolved.get("remove_feature_ids") or []
        if remove_ids:
            add_gate("G2")
            warn("FEATURE_REMOVAL_REQUIRES_G2", "指定了 remove_feature_ids：须经 G2 批准才会生成过滤后的新 .qza，原始表与分数表保留。")
        if resolved.get("taxa_filter_organelles"):
            add_gate("G2")

    elif preset_id == "seq.amplicon.diversity":
        sd = resolved.get("sampling_depth")
        if isinstance(sd, bool) or not isinstance(sd, int) or sd < 1:
            block("SAMPLING_DEPTH_INVALID", "sampling_depth 必须为显式正整数（>=1），禁止盲用 10000 或 min(sample_sums)。")
        table_in = inputs.get("table") or ""
        if table_in.endswith(".qza") and Path(table_in).is_file():
            try:
                qinfo = inspect_qza_zip(table_in)
                if qinfo["is_qzv"]:
                    block("QZV_AS_ACTION_INPUT", "不能将终态可视化 .qzv 作为计算输入。")
                if qinfo["checksums_present"] and not qinfo["checksums_ok"]:
                    block("QZA_CHECKSUM_FAILED", "输入 .qza 内部 checksums.md5 校验未通过。")
            except Exception as exc:
                block("QZA_INSPECTION_FAILED", "无法解析输入 .qza 结构: %s" % exc)
        if not meta_header:
            warn("NO_METADATA_NO_GROUP_TESTS", "未提供 metadata：仅计算群落指标本身，组间显著性检验将标 NOT_EVALUABLE。")
            not_evaluable.append("group_significance_tests")

    elif preset_id == "seq.amplicon.diff_abund":
        tc = resolved.get("target_contrast")
        if tc is not None:
            if not isinstance(tc, dict) or not tc.get("variable"):
                block("TARGET_CONTRAST_INVALID", "target_contrast 必须为包含 variable（及 level/reference_level 或 levels 对比）的对象。")
            elif isinstance(tc, dict) and tc.get("variable"):
                vname = tc["variable"]
                if isinstance(vname, str) and any(x in vname for x in ("~", ";", "`")):
                    block("INVALID_TARGET_VARIABLE", "target_contrast.variable 含非法字符")
        fixed_rhs = resolved.get("fixed_effects_formula")
        if isinstance(fixed_rhs, str) and fixed_rhs:
            try:
                assert_no_injection(fixed_rhs, "fixed_effects_formula")
            except ModelSpecError as exc:
                block(exc.code, str(exc))
            if "~" in fixed_rhs:
                block("FORMULA_TILDE_FORBIDDEN", "ancombc2 fixed_effects_formula 只接受 RHS（不能包含 '~'，插件 _validate_formula 会报错）。")
        model_spec = _load_json_param_file(resolved.get("model_spec"))
        if model_spec and isinstance(model_spec, dict):
            if not meta_header and "columns" not in resolved:
                warn("MODEL_SPEC_COLUMNS_DEFERRED_TO_RUNNER", "未提供 metadata 预览列名，ModelSpec 列白名单核验延迟到运行器预检执行。")
            try:
                allowed = meta_header or list(resolved.get("metadata_columns") or []) or None
                if allowed:
                    compile_r_formula(model_spec, allowed, target="ancombc2")
                else:
                    # compile only syntax/term structure by allowing referenced columns
                    refs = []
                    for t in model_spec.get("terms", []):
                        refs.extend(t.get("columns") or [])
                        if t.get("column"):
                            refs.append(t["column"])
                        if t.get("by"):
                            refs.append(t["by"])
                    if model_spec.get("outcome"):
                        refs.append(model_spec["outcome"])
                    compile_r_formula(model_spec, list(set(refs)), target="ancombc2")
            except ModelSpecError as exc:
                block(exc.code, str(exc))
        if resolved.get("structural_zeros") and not resolved.get("group"):
            block("ANCOMBC2_GROUP_REQUIRED_FOR_STRUCTURAL_ZEROS", "structural_zeros=True 时必须显式提供 group 参数（上游插件源码会直接抛 ValueError）。")
        if resolved.get("reference_levels"):
            rls = resolved["reference_levels"]
            if not isinstance(rls, list) or any(not isinstance(x, str) or "::" not in x for x in rls):
                block("INVALID_REFERENCE_LEVELS", "reference_levels 必须为 ['列名::水平', ...] 格式列表。")
        for tbl_key in ("table", "feature_table"):
            tpath = inputs.get(tbl_key)
            if tpath and tpath.endswith(".qza") and Path(tpath).is_file():
                try:
                    qinfo = inspect_qza_zip(tpath)
                    tokens = qinfo["action_tokens"]
                    if any("rarefy" in tk or "core-metrics" in tk or "core_metrics" in tk for tk in tokens):
                        block("RAREFIED_TABLE_FOR_DA", "差异丰度输入 .qza 的 provenance 链包含 rarefy/core-metrics 抽平来源；DA 必须使用未抽平整数计数表。")
                except Exception as exc:
                    block("QZA_INSPECTION_FAILED", "检查 DA 输入 .qza provenance 失败: %s" % exc)
        if meta_rows and isinstance(tc, dict) and tc.get("variable") in meta_header:
            vc = Counter((r.get(tc["variable"]) or "").strip() for r in meta_rows)
            levels = {k: v for k, v in vc.items() if k}
            ref = tc.get("reference_level")
            if ref is not None and ref not in levels:
                block("REFERENCE_LEVEL_NOT_IN_DATA", "reference_level %r 不在 metadata 列 %s 的取值中（已有水平: %s）" % (ref, tc["variable"], sorted(levels.keys())[:10]))
            low_levels = [k for k, c in levels.items() if c < 2]
            if len(levels) < 2 or low_levels:
                block("INSUFFICIENT_FACTOR_LEVELS", "因子 %s 有效水平不足 2 个或存在样本数为 0/1 的退化水平: %s" % (tc["variable"], low_levels))
            elif any(c < 5 for c in levels.values()):
                warn("SMALL_LEVEL_SAMPLE_SIZE_HEURISTIC", "因子某些水平样本量 <5（统计功效与渐近近似受限，提示而非阻断）。")

    elif preset_id == "ms.icpms.cal_qc":
        cu = resolved.get("concentration_unit")
        if cu:
            try:
                if not are_same_dimension(cu, "mg/L"):
                    block("INVALID_ICPMS_CONCENTRATION_UNIT", "concentration_unit %s 不是质量浓度量纲" % cu)
            except UnitError:
                block("UNKNOWN_CONCENTRATION_UNIT", "未知浓度单位 %s" % cu)
        if meta_header and "run_order" not in meta_header and "run_order_column" not in resolved:
            warn("RUN_ORDER_MISSING_TIME_SEQUENCE_NOT_EVALUABLE", "metadata 中无 run_order：漂移/时序类检查（CCV 序列漂移、内标时序趋势）将输出 NOT_EVALUABLE 而非 PASS。")
            not_evaluable.append("sequence_drift_time_checks")

    elif preset_id == "ms.mzml.ingest_qc":
        mz_in = inputs.get("mzml") or inputs.get("file") or ""
        if mz_in and mz_in.lower().endswith(".gz"):
            block("UNSUPPORTED_PARAMETER", "已认证参数子集仅支持未压缩 .mzML 路径输入（.mzML.gz 请先解压）。")

    elif preset_id == "ms.lcms.untargeted_preprocess":
        ppm = resolved.get("ppm")
        if isinstance(ppm, (int, float)) and (ppm <= 0 or ppm > 100):
            warn("PPM_OUTSIDE_TYPICAL_RANGE", "ppm=%s 超出常见高分辨 LC-MS (0,100] 范围，请确认仪器与峰宽参数匹配。" % ppm)
        bcol = resolved.get("batch_column", "batch")
        gcol = resolved.get("group_column", "group")
        if meta_rows and bcol in meta_header and gcol in meta_header:
            rank, ng, nb, erank = _batch_group_design_rank(meta_rows, gcol, bcol)
            if rank < erank:
                block("BATCH_GROUP_CONFOUNDED", "batch(%s)×group(%s) 交叉设计矩阵秩亏（rank=%d < 期望 %d，group 数 %d、batch 数 %d）：组间差异与批次不可区分，阻断 drift/batch 校正。" % (bcol, gcol, rank, erank, ng, nb))

    elif preset_id in ("geo.landsat_c2_sr_prep", "geo.sentinel2_sr_prep"):
        if resolved.get("target_crs") is not None and not str(resolved.get("target_crs")).strip():
            block("EMPTY_TARGET_CRS", "target_crs 不能为空字符串。")
        if preset_id == "geo.sentinel2_sr_prep":
            warn("SENTINEL2_OFFSET_BY_METADATA_NOT_DATE", "Sentinel-2 BOA_ADD_OFFSET 将按输入元数据 processing_baseline/collection/BOA_ADD_OFFSET 读取，不按采集年份猜测（兼容 Collection-1 历史重处理）。")

    elif preset_id == "geo.stac_discover_extract":
        if not (inputs.get("aoi_geojson") or inputs.get("points_csv") or inputs.get("aoi")):
            block("MISSING_AOI_OR_POINTS", "geo.stac_discover_extract 需要 aoi_geojson（GeoJSON）或 points_csv 输入之一。")
        if not resolved.get("target_crs"):
            block("TARGET_CRS_REQUIRED", "必须显式指定 target_crs（如 EPSG:32650）。")

    elif preset_id == "spectra.uvvis.qc_index":
        pc = resolved.get("path_cm", 1.0)
        if not isinstance(pc, (int, float)) or pc <= 0:
            block("INVALID_PATH_CM", "path_cm（光程，单位 cm）必须 > 0。")
        if resolved.get("doc_mg_l") is None:
            warn("SUVA254_DOC_MISSING", "未提供 DOC (mg/L)：SUVA254 将输出 NOT_EVALUABLE（不会伪造数值）。")
            not_evaluable.append("suva254")

    elif preset_id == "spectra.eem.parafac":
        mode = resolved.get("mode", "fit")
        k = resolved.get("n_components", 3)
        if mode == "fit" and (not isinstance(k, int) or isinstance(k, bool) or k < 2 or k > 12):
            block("INVALID_PARAFAC_COMPONENTS", "n_components 在 fit 模式下必须为 [2, 12] 整数。")
        if mode == "project" and not inputs.get("model_coefficients"):
            block("MISSING_MODEL_FOR_PROJECTION", "mode='project' 需要 model_coefficients 输入（冻结拟合模型系数与预处理参数）。")
        if resolved.get("skip_ife"):
            add_gate("G2")
            warn("IFE_SKIPPED_REQUIRES_G2", "skip_ife=True 将记录 ife_corrected=false 并要求 G2 批准。")

    elif preset_id == "spectra.plate_fluor.enzyme_kinetics":
        wcol = resolved.get("well_column") or "well"
        rcol = resolved.get("well_role_column") or "well_role"
        scol = resolved.get("sample_id_column") or "sample_id"
        pcol = resolved.get("pair_id_column")
        mwp = resolved.get("moisture_basis", "dry_weight")
        mfp = resolved.get("moisture_fraction")
        if mfp is not None and isinstance(mfp, (int, float)) and not isinstance(mfp, bool):
            if mwp == "wet_weight" and not (0.0 <= float(mfp) < 1.0):
                block("INVALID_MOISTURE_FRACTION", "moisture_basis=wet_weight 时含水率须在 [0, 1) 内。")
            elif mwp == "dry_weight" and float(mfp) < 0.0:
                block("INVALID_MOISTURE_FRACTION", "moisture_basis=dry_weight 时含水率须 >= 0。")
        wstrategy = resolved.get("window_strategy", "initial_preferred_longest")
        if wstrategy == "manual_fixed":
            mts, mte = resolved.get("manual_t_start"), resolved.get("manual_t_end")
            if mts is None or mte is None:
                block("MANUAL_WINDOW_BOUNDS_REQUIRED", "window_strategy=manual_fixed 必须显式给出 manual_t_start 与 manual_t_end（单位随 time_unit）。")
            elif isinstance(mts, (int, float)) and isinstance(mte, (int, float)) and float(mts) >= float(mte):
                block("INVALID_MANUAL_WINDOW_BOUNDS", "manual_t_start 必须严格小于 manual_t_end。")
        st_min, st_max = resolved.get("search_t_min"), resolved.get("search_t_max")
        if st_min is not None and st_max is not None and isinstance(st_min, (int, float)) and isinstance(st_max, (int, float)) and float(st_min) >= float(st_max):
            block("INVALID_SEARCH_TIME_BOUNDS", "search_t_min 必须小于 search_t_max（单位随 time_unit）。")
        bg_mode = resolved.get("background_mode", "sample_matched_inhibitor")
        allow_unsub = bool(resolved.get("allow_unsubtracted_fallback", False))
        if bg_mode == "unsubtracted_only_if_authorized" and not allow_unsub:
            block("UNSUBTRACTED_MODE_NOT_AUTHORIZED", "background_mode='unsubtracted_only_if_authorized' 必须同时设 allow_unsubtracted_fallback=true。")
        nmode = resolved.get("normalization_mode", "dry_soil_mass_per_well")
        if nmode == "extract_aliquot":
            ev = resolved.get("extract_volume_ml")
            ed = resolved.get("extract_dry_soil_g")
            ew = resolved.get("extract_soil_mass_wet_g")
            bad_ex = False
            if not isinstance(ev, (int, float)) or isinstance(ev, bool) or float(ev) <= 0:
                bad_ex = True
            if ed is None and ew is None:
                bad_ex = True
            for ev_c in (ed, ew):
                if ev_c is not None and (not isinstance(ev_c, (int, float)) or isinstance(ev_c, bool) or float(ev_c) <= 0):
                    bad_ex = True
            if ed is None and ew is not None and mfp is None:
                bad_ex = True
            if bad_ex:
                block("EXTRACT_PARAMETERS_REQUIRED", "extract_aliquot 模式须给正 extract_volume_ml 与正 extract_dry_soil_g（或 extract_soil_mass_wet_g 加含水率 moisture_fraction）。")
        else:
            for mk in ("soil_dry_mass_g", "soil_mass_wet_g"):
                mv = resolved.get(mk)
                if mv is not None and isinstance(mv, (int, float)) and not isinstance(mv, bool) and float(mv) <= 0:
                    block("INVALID_SOIL_MASS_PARAMETER", "%s 若给定必须 > 0。" % mk)
        eta_v = resolved.get("inhibition_efficiency")
        if eta_v is None or not resolved.get("inhibition_efficiency_verified", False):
            warn("INHIBITION_EFFICIENCY_UNVERIFIED", "抑制效率 η 未独立验证（默认按 η=1 计算）：对应假设在运行结果中记 NOT_EVALUABLE，审查将自动降级为 WARN_HUMAN。")
            not_evaluable.append("inhibitor_efficiency_unverified")
        if not resolved.get("inhibitor_quenching_checked", False):
            warn("INHIBITOR_QUENCHING_UNCHECKED", "未声明抑制剂荧光猝灭加标检查：抑制剂可能猝灭 4-MU 等荧光团的前提未闭环。")

        wm_path = inputs.get("well_map") or ""
        wm_hdr, wm_rows, wm_trunc = ([], [], False)
        if wm_path and Path(wm_path).is_file():
            wm_hdr, wm_rows, wm_trunc = read_delimited_preview(wm_path)
        if wm_hdr:
            missing_wm_cols = [c for c in (wcol, rcol, scol) if c not in wm_hdr]
            if missing_wm_cols:
                block("WELL_MAP_COLUMNS_MISSING", "well_map 缺少必需列 %s" % missing_wm_cols)
            if pcol is not None and pcol not in wm_hdr:
                block("PAIR_ID_COLUMN_NOT_FOUND", "pair_id_column=%r 不在 well_map 列中" % pcol)
            if not wm_trunc and not missing_wm_cols:
                well_vals = [(r.get(wcol) or "").strip() for r in wm_rows]
                role_vals = [(r.get(rcol) or "").strip() for r in wm_rows]
                sid_vals = [(r.get(scol) or "").strip() for r in wm_rows]
                if any(w == "" for w in well_vals):
                    block("EMPTY_WELL_ID_IN_WELL_MAP", "well_map 存在空白孔位 ID。")
                if len(set(well_vals)) != len(well_vals):
                    block("DUPLICATE_WELL_IN_WELL_MAP", "well_map 的 well 列存在重复孔位。")
                allowed_roles = {"sample", "inhibitor_control", "abiotic_control", "substrate_blank", "reagent_blank"}
                bad_r = sorted(set(rv for rv in role_vals if rv not in allowed_roles))
                if bad_r:
                    block("INVALID_WELL_ROLE", "well_role 含非法角色 %s" % bad_r)
                sample_idx = [i for i, rv in enumerate(role_vals) if rv == "sample"]
                inh_idx = [i for i, rv in enumerate(role_vals) if rv == "inhibitor_control"]
                if not sample_idx:
                    block("NO_SAMPLE_WELLS_IN_WELL_MAP", "well_map 中没有任何 well_role=sample 的样品孔。")
                if any(not sid_vals[i] for i in sample_idx + inh_idx):
                    block("SAMPLE_ID_MISSING_FOR_ROLE", "sample 或 inhibitor_control 行的 sample_id 不能为空。")
                if bg_mode == "sample_matched_inhibitor" and not allow_unsub and sample_idx:
                    inh_sid_set = set(sid_vals[i] for i in inh_idx if sid_vals[i])
                    missing_bg_sids = sorted(set(sid_vals[i] for i in sample_idx if sid_vals[i] and sid_vals[i] not in inh_sid_set))
                    if missing_bg_sids:
                        block("INHIBITOR_BACKGROUND_MISSING", "样品 %s 缺少同样品 inhibitor_control 背景孔；默认禁止跨样品借背景，须显式设 allow_unsubtracted_fallback=true 才能降级。" % missing_bg_sids[:10])
                kin_path = inputs.get("kinetics_table") or ""
                if kin_path and Path(kin_path).is_file() and resolved.get("input_layout", "long") == "long" and resolved.get("unmapped_kinetics_well_policy", "error") == "error":
                    kh, kr, kt = read_delimited_preview(kin_path)
                    if kh and not kt and wcol in kh and role_vals:
                        mapped_w = set(well_vals)
                        unmapped_k = sorted(set((r.get(wcol) or "").strip() for r in kr if (r.get(wcol) or "").strip() and (r.get(wcol) or "").strip() not in mapped_w))
                        if unmapped_k:
                            block("WELL_ROLE_UNDECLARED", "动力学长表含未在 well_map 声明角色的孔 %s；可显式设 unmapped_kinetics_well_policy='ignore_with_log'。" % unmapped_k[:10])

    elif preset_id == "stat.glm":
        fam = resolved.get("family", "gaussian")
        link = resolved.get("link")
        if link is not None:
            allowed_links = {
                "gaussian": ("identity", "log"), "binomial": ("logit", "probit", "cloglog", "log"),
                "poisson": ("log", "identity"), "Gamma": ("log", "inverse", "identity"),
                "negativebinomial": ("log",), "nb": ("log",),
            }
            if fam in allowed_links and link not in allowed_links[fam]:
                block("GLM_LINK_FAMILY_MISMATCH", "link %s 不在 family %s 白名单链接中" % (link, fam))

    elif preset_id == "stat.gam":
        if resolved.get("interval") == "simultaneous":
            block("UNSUPPORTED_PARAMETER", "stat.gam 当前认证参数子集仅支持点态区间 (pointwise)；interval='simultaneous' 返回 UNSUPPORTED_PARAMETER，不把点态冒称同时区间。")

    elif preset_id == "stat.ml":
        cv_s = resolved.get("cv_strategy")
        if cv_s == "random" and resolved.get("group_column") and not resolved.get("allow_random_cv_override"):
            block("GROUP_LEAKAGE_RANDOM_CV_REJECTED", "声明了 group_column 却使用 random CV（技术重复跨折泄漏风险）；请使用 group 分割或经 G2 显式豁免（REFORMS 机器核查）。")
        if cv_s == "random" and resolved.get("group_column") and resolved.get("allow_random_cv_override"):
            add_gate("G2")

    elif preset_id == "stat.sem.cb":
        sem = _load_json_param_file(resolved.get("sem_spec"))
        if sem and isinstance(sem, dict):
            est = sem.get("estimator", resolved.get("estimator", "MLR"))
            missing = sem.get("missing", resolved.get("missing", "fiml"))
            if missing == "fiml" and est in ("WLSMV", "wlsmv"):
                warn("WLSMV_FIML_MISMATCH", "WLSMV 有序分类估计不支持连续 ML 的 FIML；请使用 pairwise/listwise 缺失策略，运行器将按兼容矩阵拒绝冲突组合。")
                block("ESTIMATOR_MISSING_INCOMPATIBLE", "WLSMV 与 missing='fiml' 组合不兼容（lavaan 兼容性约束）。")

    elif preset_id == "stat.sem.piecewise":
        ps = _load_json_param_file(resolved.get("piecewise_spec"))
        if ps and isinstance(ps, dict):
            models = ps.get("local_models", []) or []
            nodes: List[str] = []
            edges: List[Tuple[str, str]] = []
            for lm in models:
                resp = lm.get("response")
                if not resp:
                    continue
                if resp not in nodes:
                    nodes.append(resp)
                for pr in lm.get("predictors", []) or []:
                    if pr not in nodes:
                        nodes.append(pr)
                    edges.append((pr, resp))
            cyc = check_dag_has_directed_cycle(nodes, edges)
            if cyc:
                block("RECIPROCAL_LOOP_UNSUPPORTED", "piecewise SEM 有向因果图存在环 %s；非递归网络未认证，preflight 拒绝。" % " -> ".join(cyc))
            for lm in models:
                if not lm.get("predictors"):
                    warn("ISOLATED_COMPONENT_POSSIBLE", "局部方程 response=%s 无 predictors，可能增加独立分离声明为 0（饱和 k=0 时返回 not_testable_saturated）。" % lm.get("response"))

    grade = "GREEN"
    if blocks:
        grade = "RED"
    elif warnings or not_evaluable:
        grade = "YELLOW"

    return {
        "ok": not blocks,
        "runnable": not blocks and status == "implemented",
        "preset_id": preset_id,
        "preset_status": status,
        "grade": grade,
        "blocks": blocks,
        "warnings": warnings,
        "not_evaluable_hints": not_evaluable,
        "resolved_params": resolved if not blocks else resolved,
        "human_gates_required": gates,
        "certified_parameters": manifest.get("certified_parameters", []),
        "preflight_engine": "skill-stdlib/v1",
    }
