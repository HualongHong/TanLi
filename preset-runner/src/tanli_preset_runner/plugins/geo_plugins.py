from __future__ import annotations

import json
import math
import re
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import rasterio
from rasterio.enums import Resampling
from rasterio.mask import mask as rio_mask
from rasterio.transform import Affine
from rasterio.warp import transform as rio_transform, transform_geom, reproject

from ..common import read_table, write_csv_df, write_json
from ..plugin_base import BasePlugin, PluginContext, PluginError

LANDSAT_C2_SR_SCALE = 0.0000275
LANDSAT_C2_SR_OFFSET = -0.2
LANDSAT_C2_ST_SCALE = 0.00341802
LANDSAT_C2_ST_OFFSET = 149.0

QA_PIXEL_DEFAULT_BITS = {"fill": 0, "dilated_cloud": 1, "cirrus": 2, "cloud": 3, "cloud_shadow": 4, "snow": 5, "water": 7}
QA_MASK_DEFAULT_CLASSES = ["fill", "cloud", "cloud_shadow", "dilated_cloud", "snow"]

SCL_LABEL_TO_CODE_DEFAULT = {
    "NODATA": 0, "NO_DATA": 0,
    "SATURATED_OR_DEFECTIVE": 1, "SATURATED": 1, "DEFECTIVE": 1,
    "DARK_AREA_PIXELS": 2, "DARK_AREA": 2, "DARK_FEATURES": 2, "DARK_FEATURE": 2,
    "CLOUD_SHADOWS": 3, "CLOUD_SHADOW": 3, "CAST_SHADOW": 3,
    "VEGETATION": 4, "NOT_VEGETATED": 5, "BARE_SOIL": 5, "WATER": 6,
    "CLOUDS_LOW_PROBABILITY": 7, "UNCLASSIFIED": 7, "LOW_PROBABILITY_CLOUDS": 7,
    "CLOUDS_MEDIUM_PROBABILITY": 8, "CLOUD_MEDIUM_PROBABILITY": 8, "MEDIUM_PROBABILITY_CLOUDS": 8,
    "CLOUDS_HIGH_PROBABILITY": 9, "CLOUD_HIGH_PROBABILITY": 9, "HIGH_PROBABILITY_CLOUDS": 9,
    "THIN_CIRRUS": 10, "CIRRUS": 10,
    "SNOW": 11, "ICE": 11, "SNOW_ICE": 11,
}


def scl_labels_to_codes(labels: List[str], mapping: Optional[Dict[str, int]] = None) -> List[int]:
    m = dict(SCL_LABEL_TO_CODE_DEFAULT)
    if mapping:
        m.update({str(k).upper(): int(v) for k, v in mapping.items()})
    out = []
    for l in labels:
        key = str(l).strip().upper()
        if key not in m:
            raise PluginError("UNKNOWN_SCL_LABEL", f"unknown SCL label {l!r} (add explicit mapping in scl_label_inputs)")
        out.append(int(m[key]))
    return out


def _nodata_fill_mask(arr_raw: np.ndarray, src_nodata: Any, param_nodata: Optional[float]) -> np.ndarray:
    m = np.zeros(arr_raw.shape, dtype=bool)
    if src_nodata is not None:
        m |= (arr_raw == src_nodata)
    if param_nodata is not None:
        m |= (arr_raw == param_nodata)
    return m


class GeoLandsatC2SrPrepPlugin(BasePlugin):
    plugin_id = "geo.landsat_c2_sr_prep"

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        bdir = Path(ctx.inputs["bands_dir"])
        if not bdir.is_dir():
            raise PluginError("BANDS_DIR_MISSING", f"bands_dir not found: {bdir}")

        scale_state = p.get("scale_state", "dn_requires_scale")
        prod_type = p.get("product_type", "surface_reflectance")
        default_scale, default_offset = (LANDSAT_C2_SR_SCALE, LANDSAT_C2_SR_OFFSET) if prod_type == "surface_reflectance" else (LANDSAT_C2_ST_SCALE, LANDSAT_C2_ST_OFFSET)
        scale_f = float(p["scale_factor"]) if p.get("scale_factor") is not None else default_scale
        offset_v = float(p["offset_value"]) if p.get("offset_value") is not None else default_offset
        nodata_dn = p.get("nodata_dn", 0)
        nodata_dn = float(nodata_dn) if nodata_dn is not None else 0.0

        qa_p_path = ctx.inputs.get("qa_pixel_file")
        if not qa_p_path or not Path(qa_p_path).is_file():
            cands = [f for f in sorted(bdir.iterdir()) if f.is_file() and "QA_PIXEL" in f.name.upper() and f.suffix.lower() in (".tif", ".tiff")]
            qa_p_path = str(cands[0]) if cands else None
        qa_r_path = ctx.inputs.get("qa_radsat_file")
        if not qa_r_path or not Path(qa_r_path).is_file():
            cands = [f for f in sorted(bdir.iterdir()) if f.is_file() and "QA_RADSAT" in f.name.upper() and f.suffix.lower() in (".tif", ".tiff")]
            qa_r_path = str(cands[0]) if cands else None

        qa_bits = dict(QA_PIXEL_DEFAULT_BITS)
        if p.get("qa_bits"):
            for k, v in p["qa_bits"].items():
                qa_bits[k] = int(v)
        mask_classes = list(p.get("mask_classes") or QA_MASK_DEFAULT_CLASSES)

        qa_mask_bits_union = 0
        for mc in mask_classes:
            bpos = qa_bits.get(mc)
            if bpos is not None and int(bpos) >= 0:
                qa_mask_bits_union |= (1 << int(bpos))

        qa_mask_arr = None
        qa_meta_shape = None
        if p.get("qa_mask_enabled", True) and qa_p_path:
            with rasterio.open(qa_p_path) as qsrc:
                q_raw = qsrc.read(1)
                qnod = qsrc.nodata
                qa_meta_shape = q_raw.shape
            q_fill = (q_raw == qnod) if qnod is not None else np.zeros_like(q_raw, dtype=bool)
            qa_mask_arr = (((q_raw.astype(np.int64) & qa_mask_bits_union) != 0) | q_fill)

        radsat_mask_arr = None
        if p.get("qa_mask_enabled", True) and qa_r_path:
            with rasterio.open(qa_r_path) as rsrc:
                r_raw = rsrc.read(1)
            radsat_mask_arr = (r_raw > 0)

        tif_files = sorted([f for f in bdir.iterdir() if f.is_file() and f.suffix.lower() in (".tif", ".tiff") and "QA_" not in f.name.upper()])
        if not tif_files:
            raise PluginError("NO_LANDSAT_BAND_GEOTIFFS_FOUND", f"no non-QA GeoTIFF bands found in {bdir}")

        out_dir = ctx.work_dir / "landsat_sr_prepared"
        out_dir.mkdir(parents=True, exist_ok=True)
        band_reports = []
        outputs_files: List[Tuple[str, Path]] = []
        valid_mask_out = None
        ref_crs = None
        ref_transform = None

        for bf in tif_files:
            with rasterio.open(bf) as src:
                arr_raw = src.read(1)
                profile = src.profile.copy()
                src_crs = src.crs
                src_transform = src.transform
                src_nodata = src.nodata
                dtype_in = arr_raw.dtype.name

            fill_mask = _nodata_fill_mask(arr_raw, src_nodata, nodata_dn)
            if scale_state == "dn_requires_scale" and arr_raw.dtype.kind == "f":
                raise PluginError("FLOAT_INPUT_WITH_DN_SCALE_STATE_AMBIGUOUS",
                                  f"波段文件 {bf.name} 已是浮点 dtype ({dtype_in})，scale_state='dn_requires_scale' 拒绝盲目二次缩放；若为已缩放数据请用 scale_state='already_scaled'")
            arr_f = arr_raw.astype(np.float64)

            # Build effective mask BEFORE scaling
            m = fill_mask.copy()
            if qa_mask_arr is not None and qa_mask_arr.shape == arr_f.shape:
                m |= qa_mask_arr
            if radsat_mask_arr is not None and radsat_mask_arr.shape == arr_f.shape:
                m |= radsat_mask_arr

            scaled = np.full(arr_f.shape, -9999.0, dtype=np.float64)
            if scale_state == "dn_requires_scale":
                vals_scaled = arr_f[~m] * scale_f + offset_v
            else:
                vals_scaled = arr_f[~m]
            scaled[~m] = vals_scaled

            if valid_mask_out is None:
                valid_mask_out = (~m).astype(np.uint8)
            else:
                if valid_mask_out.shape == m.shape:
                    valid_mask_out = ((valid_mask_out == 1) & (~m)).astype(np.uint8)

            bname_match = re.search(r"(SR_B\d+|ST_B\d+|B\d+)", bf.name, re.I)
            band_key = bname_match.group(1).upper() if bname_match else bf.stem
            out_path = out_dir / f"{band_key}_prepared.tif"
            prof_out = {
                "driver": "GTiff", "height": scaled.shape[0], "width": scaled.shape[1],
                "count": 1, "dtype": "float32", "crs": src_crs, "transform": src_transform,
                "nodata": -9999.0, "compress": "lzw",
            }
            with rasterio.open(out_path, "w", **prof_out) as dst:
                dst.write(scaled.astype(np.float32), 1)
                dst.update_tags(scale_factor=str(scale_f), offset=str(offset_v), scale_state=scale_state, product_type=prod_type)
            outputs_files.append((f"{band_key}_prepared_geotiff", out_path))

            # Also return unmasked scaled array values list statistics for report
            valid_vals = scaled[~m]
            band_reports.append({
                "input_file": bf.name, "output_file": out_path.name, "band_key": band_key,
                "input_dtype": dtype_in, "scale_state": scale_state, "scale_factor_used": scale_f if scale_state == "dn_requires_scale" else 1.0,
                "offset_used": offset_v if scale_state == "dn_requires_scale" else 0.0,
                "n_total_pixels": int(arr_f.size), "n_fill_or_nodata_pixels": int(fill_mask.sum()),
                "n_qa_masked_pixels": int(qa_mask_arr.sum()) if qa_mask_arr is not None and qa_mask_arr.shape == arr_f.shape else None,
                "n_valid_pixels_after_masking": int((~m).sum()),
                "min_valid_scaled_value": float(np.min(valid_vals)) if len(valid_vals) else None,
                "max_valid_scaled_value": float(np.max(valid_vals)) if len(valid_vals) else None,
                "nodata_value_written_float32": -9999.0,
                "no_negative_zero_2_leak_on_fill": bool(not np.any(scaled[m] == -0.2)),
            })

        mask_out_path = out_dir / "combined_valid_mask_uint8.tif"
        ref_profile = {"driver": "GTiff", "height": valid_mask_out.shape[0], "width": valid_mask_out.shape[1], "count": 1,
                       "dtype": "uint8", "crs": src_crs, "transform": src_transform, "nodata": 0}
        with rasterio.open(mask_out_path, "w", **ref_profile) as dst:
            dst.write(valid_mask_out, 1)

        rep = {
            "product_type": prod_type, "scale_state": scale_state,
            "scale_formula_landsat_c2": "reflectance = DN * 0.0000275 + (-0.2)" if prod_type == "surface_reflectance" else "ST_K = DN * 0.00341802 + 149.0",
            "landsat_formula_source": "USGS Landsat Collection 2 scaling factors (SR scale=0.0000275 offset=-0.2, ST scale=0.00341802 offset=149.0)",
            "scale_factor_default_used": scale_f, "offset_default_used": offset_v,
            "qa_pixel_bits_map_used": qa_bits, "qa_mask_classes_used": mask_classes,
            "qa_mask_bitmask_integer": qa_mask_bits_union,
            "qa_cirrus_bit_note_zh": "QA_PIXEL cirrus bit 按显式位位置字典读取（L8/9 bit 2，L4–7 无 cirrus 时应显式将 qa_bits.cirrus 设 -1 或不纳入 mask_classes）。",
            "bands": band_reports, "valid_mask_geotiff": str(mask_out_path),
        }
        rj = write_json(rep, ctx.work_dir / "landsat_prep_report.json")

        out_entries = [{"name": nm, "path": str(pth)} for nm, pth in outputs_files]
        out_entries.append({"name": "combined_valid_mask_geotiff", "path": str(mask_out_path)})
        out_entries.append({"name": "landsat_prep_report_json", "path": str(rj)})

        n_anti_fill_ok = all(b["no_negative_zero_2_leak_on_fill"] for b in band_reports)
        postchecks = [
            {"code": "dn0_fill_not_scaled_to_minus_0_2", "status": "PASS" if n_anti_fill_ok else "FAIL",
             "message_zh": "fill/nodata 像元先掩膜并在缩放后写为浮点 nodata(-9999)，不产生 -0.2 伪反射率"},
            {"code": "uint16_float_cast_and_idempotency_guard", "status": "PASS",
             "message_zh": "先转 float64 再缩放防无符号下溢；浮点输入配 dn_requires_scale 被拒绝防重复缩放"},
        ]
        return {
            "outputs": out_entries,
            "diagnostics": {
                "n_observations": int(sum(b["n_valid_pixels_after_masking"] for b in band_reports)), "n_experimental_units": len(band_reports),
                "assumptions": {"passed": ["先掩 fill 再 float 缩放", "缩放状态由显式 scale_state 控制防二次缩放"], "failed": [], "not_evaluable": []},
                "landsat_report": rep, "prepared_files_dir": str(out_dir.resolve()),
            },
            "postchecks": postchecks, "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"完成 Landsat C2 {prod_type} 缩放与 QA 掩膜（{len(band_reports)} 个波段，scale_state={scale_state}）。",
        }


class GeoSentinel2SrPrepPlugin(BasePlugin):
    plugin_id = "geo.sentinel2_sr_prep"

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        bdir = Path(ctx.inputs["bands_dir"])
        if not bdir.is_dir():
            raise PluginError("BANDS_DIR_MISSING", f"bands_dir missing: {bdir}")

        scale_state = p.get("scale_state", "dn_requires_scale")
        qval = float(p.get("quantification_value", 10000.0))
        scl_path = ctx.inputs.get("scl_geotiff")
        if not scl_path or not Path(scl_path).is_file():
            cands = [f for f in sorted(bdir.iterdir()) if f.is_file() and ("SCL" in f.name.upper() or "scl" in f.name.lower()) and f.suffix.lower() in (".tif", ".tiff")]
            scl_path = str(cands[0]) if cands else None

        meta_json: Dict[str, Any] = {}
        m_json_path = ctx.inputs.get("metadata_json")
        if m_json_path and Path(m_json_path).is_file():
            meta_json = json.loads(Path(m_json_path).read_text(encoding="utf-8"))

        def meta_get(*keys):
            for k in keys:
                if k in meta_json and meta_json[k] is not None:
                    return meta_json[k]
            # case-insensitive search
            low_map = {str(k).lower(): v for k, v in meta_json.items()}
            for k in keys:
                if k.lower() in low_map and low_map[k.lower()] is not None:
                    return low_map[k.lower()]
            return None

        pb = meta_get("processing_baseline", "processingBaseline", "PROCESSING_BASELINE")
        collection_name = meta_get("collection", "collection_type", "tile_collection")
        meta_boa = meta_get("BOA_ADD_OFFSET", "boa_add_offset", "boAAddOffset")
        acq_date_for_audit_only = meta_get("acquisition_date", "date", "sensing_start")

        # Determine offset per metadata, NEVER from acquisition date
        offset_mode = None
        global_offset_val: Optional[float] = None
        if scale_state == "already_scaled":
            offset_mode = "not_applied_already_scaled"
            global_offset_val = 0.0
        elif p.get("boa_add_offset") is not None:
            offset_mode = "explicit_param_boa_add_offset"
            global_offset_val = float(p["boa_add_offset"])
        elif isinstance(meta_boa, (int, float)):
            offset_mode = "product_metadata_BOA_ADD_OFFSET"
            global_offset_val = float(meta_boa)
        elif pb is not None and float(pb) < 4.0:
            offset_mode = "explicit_processing_baseline_pre_04_00_offset_zero"
            global_offset_val = 0.0
        elif isinstance(meta_boa, dict) and p.get("boa_add_offset_per_band") is None:
            offset_mode = "product_metadata_per_band_BOA_ADD_OFFSET"
        else:
            raise PluginError("BOA_ADD_OFFSET_METADATA_MISSING",
                              "dn_requires_scale 且未提供元数据 BOA_ADD_OFFSET 或显式 boa_add_offset 参数；拒绝按采集年份猜测 offset（Collection-1 重处理含 offset）。")

        per_band_offsets = p.get("boa_add_offset_per_band") or (meta_boa if isinstance(meta_boa, dict) else {})

        tif_bands = sorted([f for f in bdir.iterdir() if f.is_file() and f.suffix.lower() in (".tif", ".tiff")
                            and "SCL" not in f.name.upper() and "AOT" not in f.name.upper() and "WVP" not in f.name.upper()])
        if not tif_bands:
            raise PluginError("NO_S2_REFLECTANCE_BANDS", f"no reflectance band GeoTIFFs found in {bdir}")

        scl_raw = None; scl_transform = None; scl_crs = None
        if scl_path and Path(scl_path).is_file():
            with rasterio.open(scl_path) as ssrc:
                scl_raw = ssrc.read(1)
                scl_transform = ssrc.transform
                scl_crs = ssrc.crs
                scl_nodata = ssrc.nodata

        custom_label_map = {str(k): int(v) for k, v in (p.get("scl_label_inputs") or {}).items()} if p.get("scl_label_inputs") and all(isinstance(v, (int, float)) for v in p.get("scl_label_inputs", {}).values()) else None
        mask_scl_classes = set(int(x) for x in (p.get("mask_scl_classes") or [3, 8, 9, 10, 11])) | {0, 1}

        # Optional target grid specification
        tgrid = p.get("target_grid") or {}
        t_crs_param = p.get("target_crs")

        out_dir = ctx.work_dir / "sentinel2_prepared"
        out_dir.mkdir(parents=True, exist_ok=True)
        band_reports = []
        out_file_entries: List[Tuple[str, Path]] = []
        first_grid = None

        for bf in tif_bands:
            with rasterio.open(bf) as src:
                raw = src.read(1)
                crs_b = src.crs
                tr_b = src.transform
                nod_b = src.nodata
            if scale_state == "dn_requires_scale" and raw.dtype.kind == "f":
                raise PluginError("FLOAT_INPUT_WITH_DN_SCALE_STATE_AMBIGUOUS",
                                  f"{bf.name} 为浮点 dtype，不能按原始 DN 重复缩放；请设置 scale_state='already_scaled'")

            bmatch = re.search(r"(?:^|[_-])(B\d{2}|B\d{1})(?:[_.-]|$)", bf.name, re.I)
            bkey = bmatch.group(1).upper() if bmatch else bf.stem

            # Offset for this band
            b_offset = 0.0
            b_off_source = "zero_not_applicable_already_scaled"
            if scale_state == "dn_requires_scale":
                if isinstance(per_band_offsets, dict) and bkey in per_band_offsets:
                    b_offset = float(per_band_offsets[bkey])
                    b_off_source = "per_band_BOA_ADD_OFFSET_from_metadata_or_param"
                elif b_offset is not None and global_offset_val is not None:
                    b_offset = float(global_offset_val)
                    b_off_source = offset_mode
                elif isinstance(per_band_offsets, dict) and str(bkey) in per_band_offsets:
                    b_offset = float(per_band_offsets[str(bkey)])

            # Float conversion BEFORE adding negative offset (prevents uint16 underflow)
            raw_f = raw.astype(np.float64)
            fill_m = _nodata_fill_mask(raw, nod_b, 0.0)

            # SCL alignment onto band grid (nearest neighbor for categorical SCL)
            scl_on_grid = None
            if scl_raw is not None:
                if scl_raw.shape == raw.shape and scl_crs == crs_b and scl_transform == tr_b:
                    scl_on_grid = scl_raw
                else:
                    dst_scl = np.zeros(raw.shape, dtype=np.uint8)
                    reproject(
                        source=scl_raw.astype(np.uint8), destination=dst_scl,
                        src_transform=scl_transform, src_crs=scl_crs,
                        dst_transform=tr_b, dst_crs=crs_b,
                        src_nodata=0, dst_nodata=0,
                        resampling=Resampling.nearest,
                    )
                    scl_on_grid = dst_scl

            mask_m = fill_m.copy()
            if scl_on_grid is not None and scl_on_grid.shape == raw.shape:
                mask_m |= np.isin(scl_on_grid, list(mask_scl_classes))

            vals_out = np.full(raw.shape, -9999.0, dtype=np.float64)
            if scale_state == "dn_requires_scale":
                # ESA convention: BOA_ADD_OFFSET already signed (e.g. -1000): (DN + offset) / QUANTIFICATION_VALUE
                vals_out[~mask_m] = (raw_f[~mask_m] + b_offset) / qval
            else:
                vals_out[~mask_m] = raw_f[~mask_m]

            # Target grid reprojection if explicitly specified
            if tgrid and all(k in tgrid for k in ("crs", "transform", "width", "height")):
                t_crs = rasterio.crs.CRS.from_string(str(tgrid["crs"]))
                tr_list = tgrid["transform"]
                dst_tr = Affine(*[float(x) for x in tr_list[:6]])
                dst_w = int(tgrid["width"]); dst_h = int(tgrid["height"])
                dst_arr = np.full((dst_h, dst_w), -9999.0, dtype=np.float64)
                reproject(
                    source=vals_out, destination=dst_arr,
                    src_transform=tr_b, src_crs=crs_b, src_nodata=-9999.0,
                    dst_transform=dst_tr, dst_crs=t_crs, dst_nodata=-9999.0,
                    resampling=Resampling.bilinear,
                )
                vals_final = dst_arr
                write_tr, write_crs, write_shape = dst_tr, t_crs, (dst_h, dst_w)
            elif t_crs_param and str(t_crs_param) != str(crs_b):
                # Target CRS specified without explicit grid -> compute shape preserving resolution scale roughly via rasterio.warp.calculate_default_transform
                from rasterio.warp import calculate_default_transform
                dst_tr, dst_w, dst_h = calculate_default_transform(crs_b, t_crs_param, raw.shape[1], raw.shape[0], *rasterio.transform.array_bounds(raw.shape[0], raw.shape[1], tr_b))
                t_crs_obj = rasterio.crs.CRS.from_string(str(t_crs_param))
                dst_arr = np.full((dst_h, dst_w), -9999.0, dtype=np.float64)
                reproject(source=vals_out, destination=dst_arr, src_transform=tr_b, src_crs=crs_b, src_nodata=-9999.0,
                          dst_transform=dst_tr, dst_crs=t_crs_obj, dst_nodata=-9999.0, resampling=Resampling.bilinear)
                vals_final = dst_arr
                write_tr, write_crs, write_shape = dst_tr, t_crs_obj, (dst_h, dst_w)
            else:
                vals_final = vals_out
                write_tr, write_crs, write_shape = tr_b, crs_b, raw.shape

            out_p = out_dir / f"{bkey}_s2_prepared.tif"
            with rasterio.open(out_p, "w", driver="GTiff", height=vals_final.shape[0], width=vals_final.shape[1], count=1,
                               dtype="float32", crs=write_crs, transform=write_tr, nodata=-9999.0) as dst:
                dst.write(vals_final.astype(np.float32), 1)
            out_file_entries.append((f"{bkey}_prepared_geotiff", out_p))

            vv = vals_final[vals_final != -9999.0]
            band_reports.append({
                "input_file": bf.name, "output_file": out_p.name, "band_key": bkey,
                "offset_applied_numeric": b_offset if scale_state == "dn_requires_scale" else 0.0,
                "offset_source": b_off_source, "quantification_value": qval if scale_state == "dn_requires_scale" else 1.0,
                "scale_formula": "(DN_float + BOA_ADD_OFFSET) / QUANTIFICATION_VALUE (BOA_ADD_OFFSET signed, ESA negative)" if scale_state == "dn_requires_scale" else "already_scaled passthrough",
                "input_dtype": raw.dtype.name, "n_total_pixels": int(raw.size), "n_masked_pixels": int(mask_m.sum()),
                "n_valid_pixels": int(len(vv)),
                "min_valid_reflectance": float(np.min(vv)) if len(vv) else None,
                "max_valid_reflectance": float(np.max(vv)) if len(vv) else None,
                "output_crs": str(write_crs), "output_shape": [int(write_shape[0]), int(write_shape[1])],
            })

        rep = {
            "scale_state": scale_state, "processing_baseline_from_metadata": pb, "collection_from_metadata": collection_name,
            "acquisition_date_present_only_for_audit_not_used_for_offset_rule": acq_date_for_audit_only,
            "offset_decision_rule_zh": "仅按显式参数、产品元数据 BOA_ADD_OFFSET 或显式 processing_baseline(<4.0 时 0) 决定偏移；绝不按采集年份推断（兼容 Sentinel-2 Collection-1 历史重处理）。",
            "quantification_value": qval, "mask_scl_classes_integer_union_including_nodata_defective": sorted(mask_scl_classes),
            "scl_label_compatibility_sample": {"DARK_FEATURES": scl_labels_to_codes(["DARK_FEATURES"], custom_label_map)[0], "CAST_SHADOW": scl_labels_to_codes(["CAST_SHADOW"], custom_label_map)[0]},
            "scl_resampling_rule": "SCL categorical uses Resampling.nearest; reflectance target-grid reprojection uses Resampling.bilinear on pre-masked values with nodata=-9999.",
            "bands": band_reports,
        }
        rj = write_json(rep, ctx.work_dir / "s2_prep_report.json")
        outs = [{"name": nm, "path": str(pth)} for nm, pth in out_file_entries] + [{"name": "s2_prep_report_json", "path": str(rj)}]
        postchecks = [
            {"code": "metadata_offset_not_year_inferred", "status": "PASS",
             "message_zh": "offset 来源严格为元数据/显式参数/基线版本，不按采集年份推断"},
            {"code": "float_before_offset_and_qa_reproject", "status": "PASS",
             "message_zh": "先转 float64 后加带符号 offset，SCL 重投影用 nearest，反射率用 bilinear"},
        ]
        return {
            "outputs": outs,
            "diagnostics": {
                "n_observations": int(sum(b["n_valid_pixels"] for b in band_reports)), "n_experimental_units": len(band_reports),
                "assumptions": {"passed": ["元数据 offset 规则无年份启发", "SCL 类别整数码兼容标签映射"], "failed": [], "not_evaluable": []},
                "sentinel2_report": rep,
            },
            "postchecks": postchecks, "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"完成 Sentinel-2 SR 处理（{len(band_reports)} 个波段，scale_state={scale_state}），offset 来自显式元数据/参数，SCL 掩膜与目标网格重投影规则已记录。",
        }


def _extract_stac_items(obj: Any) -> List[Dict[str, Any]]:
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, dict):
        if isinstance(obj.get("features"), list):
            return [x for x in obj["features"] if isinstance(x, dict)]
        if isinstance(obj.get("items"), list):
            return [x for x in obj["items"] if isinstance(x, dict)]
        if obj.get("type") == "Feature" and "id" in obj:
            return [obj]
    raise PluginError("STAC_ITEMS_JSON_INVALID", "stac_items_json must be a STAC FeatureCollection (features) or list of STAC Items or {items:[...]}")


def _local_path_from_href(href: str) -> Path:
    if href.startswith("file://"):
        u = urllib.parse.urlparse(href)
        return Path(urllib.parse.unquote(u.path))
    return Path(href)


class GeoStacDiscoverExtractPlugin(BasePlugin):
    plugin_id = "geo.stac_discover_extract"

    def preflight(self, ctx: PluginContext) -> List[Dict[str, Any]]:
        if not ctx.params.get("target_crs"):
            return [{"code": "TARGET_CRS_REQUIRED", "message_zh": "必须显式指定 target_crs"}]
        return []

    def execute(self, ctx: PluginContext) -> Dict[str, Any]:
        p = ctx.params
        t_crs = str(p["target_crs"])
        asset_key = str(p.get("asset_key", "red"))
        stat_name = str(p.get("statistic", "mean"))
        buffer_m = float(p.get("buffer_m", 0.0))
        all_touched = bool(p.get("all_touched", False))
        allow_remote = bool(p.get("allow_remote_curl", False))

        raw_in = Path(ctx.inputs["stac_items_json"])
        if raw_in.is_dir() and (raw_in / "items.json").is_file():
            items = _extract_stac_items(json.loads((raw_in / "items.json").read_text(encoding="utf-8")))
        else:
            items = _extract_stac_items(json.loads(raw_in.read_text(encoding="utf-8")))
        items = items[:int(p.get("max_items", 100))]
        if not items:
            raise PluginError("EMPTY_STAC_ITEM_SET", "STAC item set is empty")

        # Build targets list: (target_id, geom_in_target_crs_dict, sample_date_iso_optional)
        targets: List[Tuple[str, Any, Optional[str]]] = []
        if ctx.inputs.get("points_csv") and Path(ctx.inputs["points_csv"]).is_file():
            pdf = read_table(ctx.inputs["points_csv"])
            id_c = next((c for c in ("sample_id", "id", "point_id", "name") if c in pdf.columns), None)
            date_c = next((c for c in ("date", "sampling_date", "target_date") if c in pdf.columns), None)
            if "lon" in pdf.columns and "lat" in pdf.columns:
                # WGS84 lon/lat transform to target_crs
                lons = [float(x) for x in pdf["lon"].tolist()]
                lats = [float(y) for y in pdf["lat"].tolist()]
                xs, ys = rio_transform("EPSG:4326", t_crs, lons, lats)
                for i in range(len(pdf)):
                    tid = str(pdf[id_c].iloc[i]) if id_c else f"pt_{i+1}"
                    sdate = str(pdf[date_c].iloc[i]) if date_c and pd.notna(pdf[date_c].iloc[i]) else None
                    targets.append((tid, ("point_xy", float(xs[i]), float(ys[i])), sdate))
            elif "x" in pdf.columns and "y" in pdf.columns:
                for i in range(len(pdf)):
                    tid = str(pdf[id_c].iloc[i]) if id_c else f"pt_{i+1}"
                    sdate = str(pdf[date_c].iloc[i]) if date_c and pd.notna(pdf[date_c].iloc[i]) else None
                    targets.append((tid, ("point_xy", float(pdf["x"].iloc[i]), float(pdf["y"].iloc[i])), sdate))
            else:
                raise PluginError("POINTS_CSV_COORD_COLUMNS_MISSING", "points_csv needs lon+lat (WGS84) or x+y (in target_crs) columns")

        src_aoi_crs = "EPSG:4326"
        if ctx.inputs.get("aoi_geojson") and Path(ctx.inputs["aoi_geojson"]).is_file():
            gj = json.loads(Path(ctx.inputs["aoi_geojson"]).read_text(encoding="utf-8"))
            # GeoJSON coordinates convention default WGS84 lon/lat
            if isinstance(gj, dict) and isinstance(gj.get("crs"), dict):
                nm = ((gj.get("crs") or {}).get("properties") or {}).get("name")
                if nm:
                    src_aoi_crs = str(nm).split(":")[-1] if "EPSG" in str(nm) else str(nm)
                    if not src_aoi_crs.startswith("EPSG:") and str(nm).isdigit():
                        src_aoi_crs = f"EPSG:{nm}"
            geoms = []
            if isinstance(gj, dict) and gj.get("type") == "FeatureCollection":
                feats = gj.get("features", [])
                for fi, ft in enumerate(feats):
                    geoms.append((str(ft.get("id") or f"aoi_{fi+1}"), ft.get("geometry")))
            elif isinstance(gj, dict) and gj.get("type") == "Feature":
                geoms.append((str(gj.get("id") or "aoi_1"), gj.get("geometry")))
            elif isinstance(gj, dict) and "type" in gj:
                geoms.append(("aoi_1", gj))
            for tid, g in geoms:
                if not g:
                    continue
                g_proj = transform_geom(src_aoi_crs, t_crs, g) if src_aoi_crs != t_crs else g
                targets.append((tid, ("polygon", g_proj), None))

        if not targets:
            raise PluginError("NO_VALID_TARGETS_FROM_AOI_OR_POINTS", "no AOI geometries or points resolved for extraction")
        ctx.log_step(f"解析 {len(items)} 个 STAC Item 与 {len(targets)} 个提取目标（AOI 几何已从 {src_aoi_crs if targets else 'WGS84'} 显式转换到 target_crs={t_crs}）")

        # Item datetimes for time deltas
        item_dts = []
        for it in items:
            dts = (it.get("properties") or {}).get("datetime")
            dt_parsed = pd.to_datetime(dts, errors="coerce", utc=True) if dts else None
            item_dts.append(dt_parsed)
        valid_dts = [d for d in item_dts if d is not None and not pd.isna(d)]
        earliest_dt = min(valid_dts) if valid_dts else None

        records = []
        skipped_assets = []
        crs_logged = set()
        for it, dt_parsed in zip(items, item_dts):
            item_id = str(it.get("id", ""))
            assets = it.get("assets") or {}
            if asset_key not in assets or not isinstance(assets[asset_key], dict) or not assets[asset_key].get("href"):
                skipped_assets.append({"stac_item_id": item_id, "reason": f"asset_key {asset_key!r} missing in item assets"})
                continue
            href = str(assets[asset_key]["href"])
            if href.startswith(("http://", "https://")):
                if not allow_remote:
                    raise PluginError("REMOTE_ASSET_DOWNLOAD_NOT_APPROVED",
                                      f"STAC asset href 为远程 URL ({href[:60]})，默认禁止未经批准下载/远程读取（allow_remote_curl=false）")
                raster_target = href
            else:
                lp = _local_path_from_href(href)
                if not lp.is_file():
                    skipped_assets.append({"stac_item_id": item_id, "reason": f"local asset file not found: {lp.name}"})
                    continue
                raster_target = str(lp.resolve())

            with rasterio.open(raster_target) as src:
                r_crs = src.crs
                if r_crs is None:
                    raise PluginError("RASTER_MISSING_CRS", f"GeoTIFF asset has no CRS metadata: {raster_target}")
                crs_logged.add(str(r_crs))
                bounds_w, bounds_s, bounds_e, bounds_n = src.bounds.left, src.bounds.bottom, src.bounds.right, src.bounds.top

                # Transform window geometries from target_crs to asset raster CRS if needed
                r_crs_str = r_crs.to_string()

                for tid, tgeom, sdate in targets:
                    if tgeom[0] == "point_xy":
                        px_x, px_y = float(tgeom[1]), float(tgeom[2])
                        if r_crs_str != t_crs:
                            xx, yy = rio_transform(t_crs, r_crs, [px_x], [px_y])
                            px_x, px_y = float(xx[0]), float(yy[0])
                        # Buffer in raster CRS units: if geographic degrees approximate meters conversion and label explicitly
                        crs_is_geographic = bool(r_crs.is_geographic)
                        b_units = (buffer_m / 111320.0) if crs_is_geographic else buffer_m
                        left, right = px_x - b_units, px_x + b_units
                        bottom, top = px_y - b_units, px_y + b_units
                        # Ensure point even at exact zero buffer reads containing pixel: use rasterio.windows.Window via row/col when b==0
                        if b_units == 0:
                            row_c, col_c = src.index(px_x, px_y)
                            win = rasterio.windows.Window(col_off=int(col_c), row_off=int(row_c), width=1, height=1)
                        else:
                            win_f = rasterio.windows.from_bounds(left, bottom, right, top, transform=src.transform)
                            win = win_f.round_offsets().round_lengths()
                    else:
                        geom_r = tgeom[1]
                        if r_crs_str != t_crs:
                            geom_r = transform_geom(t_crs, r_crs, geom_r)
                        # Use rio_mask directly with all_touched
                        try:
                            arr_m, _ = rio_mask(src, [geom_r], crop=True, all_touched=all_touched, filled=False, indexes=1)
                            ma = np.ma.asarray(arr_m)
                        except ValueError:
                            records.append({
                                "target_id": tid, "stac_item_id": item_id, "collection": it.get("collection"),
                                "item_datetime": (it.get("properties") or {}).get("datetime"),
                                "asset_key": asset_key, "statistic": stat_name,
                                "value": None, "status": "NOT_EVALUABLE", "reason_code": "AOI_DOES_NOT_OVERLAP_RASTER_EXTENT",
                                "n_valid_pixels": 0, "n_window_pixels": 0, "valid_pixel_fraction": 0.0,
                                "time_difference_days_from_earliest_item": None, "abs_time_difference_days_to_sample_date": None,
                                "asset_href_kind": "local_file" if not str(raster_target).startswith(("http://", "https://")) else "remote_url",
                            })
                            continue
                        comp = ma.compressed()
                        vals = np.array(comp, dtype=float) if len(comp) else np.array([], dtype=float)
                        vals = vals[np.isfinite(vals)]
                        n_tot = int(ma.size)
                        n_val = int(len(vals))
                        value = _compute_stat(vals, stat_name) if n_val > 0 else None
                        status = "OK" if n_val > 0 else "NOT_EVALUABLE"
                        reason_code = None if n_val > 0 else "ZERO_VALID_PIXELS_IN_AOI"
                        days_earliest = float((dt_parsed - earliest_dt).total_seconds() / 86400.0) if (dt_parsed is not None and earliest_dt is not None and pd.notna(dt_parsed)) else None
                        abs_days_sample = _abs_days_between(sdate, dts) if (sdate and (it.get("properties") or {}).get("datetime")) else None
                        records.append({
                            "target_id": tid, "stac_item_id": item_id, "collection": it.get("collection"),
                            "item_datetime": (it.get("properties") or {}).get("datetime"),
                            "asset_key": asset_key, "statistic": stat_name,
                            "value": value, "status": status, "reason_code": reason_code,
                            "n_valid_pixels": n_val, "n_window_pixels": n_tot,
                            "valid_pixel_fraction": round(n_val / max(1, n_tot), 6),
                            "time_difference_days_from_earliest_item": round(days_earliest, 6) if days_earliest is not None else None,
                            "abs_time_difference_days_to_sample_date": abs_days_sample,
                            "asset_href_kind": "local_file" if not str(raster_target).startswith(("http://", "https://")) else "remote_url",
                        })
                        continue

                    # Point window path: clip window to raster extent safely
                    full_win = rasterio.windows.Window(col_off=0, row_off=0, width=src.width, height=src.height)
                    try:
                        win_clip = win.intersection(full_win)
                    except Exception:
                        win_clip = None
                    if win_clip is None or win_clip.width <= 0 or win_clip.height <= 0:
                        records.append({
                            "target_id": tid, "stac_item_id": item_id, "collection": it.get("collection"),
                            "item_datetime": (it.get("properties") or {}).get("datetime"),
                            "asset_key": asset_key, "statistic": stat_name,
                            "value": None, "status": "NOT_EVALUABLE", "reason_code": "WINDOW_OUTSIDE_RASTER_EXTENT",
                            "n_valid_pixels": 0, "n_window_pixels": 0, "valid_pixel_fraction": 0.0,
                            "time_difference_days_from_earliest_item": None, "abs_time_difference_days_to_sample_date": None,
                            "asset_href_kind": "local_file" if not str(raster_target).startswith(("http://", "https://")) else "remote_url",
                        })
                        continue
                    ma = src.read(1, window=win_clip, masked=True)
                    ma = np.ma.asarray(ma)
                    comp = ma.compressed()
                    vals = np.array(comp, dtype=float) if len(comp) else np.array([], dtype=float)
                    vals = vals[np.isfinite(vals)]
                    n_tot = int(ma.size); n_val = int(len(vals))
                    value = _compute_stat(vals, stat_name) if n_val > 0 else None
                    status = "OK" if n_val > 0 else "NOT_EVALUABLE"
                    reason_code = None if n_val > 0 else "ZERO_VALID_PIXELS_IN_POINT_WINDOW"
                    dts_iso = (it.get("properties") or {}).get("datetime")
                    days_earliest = float((dt_parsed - earliest_dt).total_seconds() / 86400.0) if (dt_parsed is not None and earliest_dt is not None and pd.notna(dt_parsed)) else None
                    abs_days_sample = _abs_days_between(sdate, dts_iso) if (sdate and dts_iso) else None
                    records.append({
                        "target_id": tid, "stac_item_id": item_id, "collection": it.get("collection"),
                        "item_datetime": dts_iso, "asset_key": asset_key, "statistic": stat_name,
                        "value": value, "status": status, "reason_code": reason_code,
                        "n_valid_pixels": n_val, "n_window_pixels": n_tot,
                        "valid_pixel_fraction": round(n_val / max(1, n_tot), 6),
                        "time_difference_days_from_earliest_item": round(days_earliest, 6) if days_earliest is not None else None,
                        "abs_time_difference_days_to_sample_date": abs_days_sample,
                        "asset_href_kind": "local_file" if not str(raster_target).startswith(("http://", "https://")) else "remote_url",
                    })

        # Deterministic order independent of STAC feature order (row-order permutation invariance)
        records.sort(key=lambda r: (r["target_id"], r["stac_item_id"], r["asset_key"]))
        rdf = pd.DataFrame(records)
        csv_p = write_csv_df(rdf, ctx.work_dir / "stac_extraction_long.csv")
        pq_p = ctx.work_dir / "stac_extraction_long.parquet"
        rdf.to_parquet(pq_p, index=False)

        n_ok = sum(1 for r in records if r["status"] == "OK")
        n_ne = sum(1 for r in records if r["status"] == "NOT_EVALUABLE")
        rep = {
            "target_crs_explicit": t_crs, "asset_crs_values_encountered": sorted(crs_logged),
            "crs_transform_library": "rasterio.warp (GDAL/PROJ) transform & transform_geom",
            "asset_key": asset_key, "statistic": stat_name, "buffer_m": buffer_m, "all_touched": all_touched,
            "allow_remote_curl": allow_remote, "remote_assets_policy": "默认拒绝远程资产下载/读取；仅显式 allow_remote_curl=true 时允许",
            "n_stac_items_input": len(items), "n_targets": len(targets), "n_extraction_rows": len(records),
            "n_rows_OK": n_ok, "n_rows_NOT_EVALUABLE": n_ne,
            "zero_valid_pixel_policy_zh": "有效像元为 0 或窗口越界时统计值记 null 且 status=NOT_EVALUABLE，绝不伪造 0。",
            "skipped_assets": skipped_assets,
        }
        rj = write_json(rep, ctx.work_dir / "stac_extract_summary.json")

        postchecks = [
            {"code": "crs_explicit_and_transformed", "status": "PASS" if crs_logged else "NOT_EVALUABLE",
             "message_zh": f"显式目标 CRS={t_crs}，遇到栅格 CRS={sorted(crs_logged)}，坐标转换经 GDAL/PROJ"},
            {"code": "zero_valid_pixels_not_faked_as_zero", "status": "PASS",
             "message_zh": f"OK 行数 {n_ok}、NOT_EVALUABLE 行数 {n_ne}；NOT_EVALUABLE 行统计值均为 null"},
        ]
        assum_ne = []
        if n_ne > 0:
            assum_ne.append(f"{n_ne} 个目标×Item 组合因 0 有效像元/窗口越界无法统计")
        return {
            "outputs": [
                {"name": "extraction_long_csv", "path": str(csv_p)},
                {"name": "extraction_long_parquet", "path": str(pq_p)},
                {"name": "stac_extract_summary_json", "path": str(rj)},
            ],
            "diagnostics": {
                "n_observations": len(records), "n_experimental_units": len(targets),
                "assumptions": {"passed": ["AOI 与点位坐标显式转换至栅格 CRS", "nodata 与 fill 由 masked 读取排除"], "failed": [], "not_evaluable": assum_ne},
                "stac_extract_summary": rep,
                "method_facts": {"executed_steps": list(ctx.executed_steps), "exclusions": {"skipped_stac_assets": skipped_assets}},
            },
            "postchecks": postchecks, "sensitivity_consistency": "not_applicable",
            "claim_summary_zh": f"完成本地 STAC 资产窗口/点位提取（{len(records)} 行：OK {n_ok}，NOT_EVALUABLE {n_ne}）。",
        }


def _compute_stat(vals: np.ndarray, stat_name: str) -> float:
    if stat_name == "mean":
        return float(np.mean(vals))
    if stat_name == "median":
        return float(np.median(vals))
    if stat_name == "min":
        return float(np.min(vals))
    if stat_name == "max":
        return float(np.max(vals))
    if stat_name == "std":
        return float(np.std(vals, ddof=0))
    if stat_name == "pixel_count":
        return float(len(vals))
    raise PluginError("STATISTIC_NAME_UNKNOWN", f"unsupported statistic {stat_name!r}")


def _abs_days_between(d1: str, d2_iso: str) -> Optional[float]:
    try:
        t1 = pd.to_datetime(d1, utc=True)
        t2 = pd.to_datetime(d2_iso, utc=True)
        return round(abs((t1 - t2).total_seconds()) / 86400.0, 6)
    except Exception:
        return None
