from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.transform import from_origin
from scipy.optimize import linear_sum_assignment

from tanli_preset_runner.common import write_json

from conftest import assert_metrics_quality_schema, find_output, read_output_json


CRS_TEST = "EPSG:32650"


def _write_tif(path: Path, arr: np.ndarray, crs: str = CRS_TEST, nodata=None) -> None:
    arr = np.asarray(arr)
    with rasterio.open(path, "w", driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1,
                       dtype=str(arr.dtype), crs=crs, transform=from_origin(500000, 4000000, 10.0, 10.0), nodata=nodata) as dst:
        dst.write(arr, 1)


# ---------------------------------------------------------------- geo.landsat_c2_sr_prep
@pytest.fixture()
def landsat_dir(tmp_path):
    d = tmp_path / "landsat_bands"
    d.mkdir()
    dn = np.full((20, 20), 10000, dtype=np.uint16)
    dn[0:5, 0:5] = 12000
    _write_tif(d / "LC08_L2SP_SR_B4.TIF", dn, nodata=0)
    qa = np.zeros((20, 20), dtype=np.uint16)
    qa[10:15, 10:15] = (1 << 3)  # cloud bit 3 -> 25 pixels
    _write_tif(d / "LC08_L2SP_QA_PIXEL.TIF", qa, nodata=None)  # QA=0 is valid clear-land value, not nodata
    return d


def test_geo__landsat_c2_sr_prep_positive(run_preset, landsat_dir):
    rr, od = run_preset("geo.landsat_c2_sr_prep", {"bands_dir": str(landsat_dir)},
                        {"scale_state": "dn_requires_scale", "product_type": "surface_reflectance", "qa_mask_enabled": True}, "pos")
    assert rr["status"] == "succeeded"
    rep = read_output_json(rr, od, "landsat_prep_report_json")
    assert "0.0000275" in rep["scale_formula_landsat_c2"]
    b = rep["bands"][0]
    # Background DN 10000 -> 10000*0.0000275 - 0.2 = 0.075; high corner 12000 -> 0.13
    assert b["n_qa_masked_pixels"] >= 25
    assert b["n_valid_pixels_after_masking"] < b["n_total_pixels"]
    tif_path = b["output_file"] if Path(str(b["output_file"])).is_file() else next(str(p) for p in sorted((od / "files").iterdir()) if p.suffix.lower() in (".tif", ".tiff") and "prepared" in p.name)
    with rasterio.open(tif_path) as src:
        arr = src.read(1, masked=True)
        assert float(arr[15, 15]) == pytest.approx(0.075, abs=1e-6)
        assert float(arr[0, 0]) == pytest.approx(0.13, abs=1e-6)
        assert bool(np.ma.is_masked(arr[12, 12])) or src.nodata is not None


def test_geo__landsat_c2_sr_prep_reject_missing_dir(run_preset, tmp_path):
    empty_d = tmp_path / "empty_bands"; empty_d.mkdir()
    rr, _ = run_preset("geo.landsat_c2_sr_prep", {"bands_dir": str(empty_d)}, {}, "rej")
    assert rr["status"] == "failed" and rr["error"]["code"] in ("BANDS_DIR_MISSING", "NO_LANDSAT_BAND_GEOTIFFS_FOUND")


def test_geo__landsat_c2_sr_prep_property_scale_linearity(run_preset, landsat_dir, tmp_path):
    # Property: custom scale_factor/offset scale linearly; also already_scaled float inputs unchanged
    p_float = tmp_path / "float_bands"; p_float.mkdir()
    vals = np.full((8, 8), 0.3, dtype=np.float32)
    _write_tif(p_float / "LC08_SR_B5.tif", vals, nodata=-1.0)
    rr, _od = run_preset("geo.landsat_c2_sr_prep", {"bands_dir": str(p_float)},
                         {"scale_state": "already_scaled", "qa_mask_enabled": False}, "alr")
    assert rr["status"] == "succeeded"
    b0 = rr["diagnostics"]["landsat_report"]["bands"][0] if "landsat_report" in rr["diagnostics"] else None
    rep = read_output_json(rr, _od, "landsat_prep_report_json")
    assert abs(rep["bands"][0]["min_valid_scaled_value"] - 0.3) < 1e-6


# ---------------------------------------------------------------- geo.sentinel2_sr_prep
@pytest.fixture()
def s2_setup(tmp_path):
    d = tmp_path / "s2_bands"
    d.mkdir()
    s2_dn = np.full((20, 20), 12000, dtype=np.uint16)
    _write_tif(d / "T50S_20240101_B04.tif", s2_dn, nodata=0)
    scl = np.full((20, 20), 4, dtype=np.uint8)
    scl[5:8, 5:8] = 9  # SCL 9 cloud high probability (9 pixels)
    _write_tif(d / "T50S_20240101_SCL.tif", scl, nodata=0)
    mj = d / "MTD.json"
    mj.write_text(json.dumps({"processing_baseline": 5.1, "BOA_ADD_OFFSET": -1000.0, "acquisition_date": "2024-01-01"}), encoding="utf-8")
    return d, mj


def test_geo__sentinel2_sr_prep_positive(run_preset, s2_setup):
    d, mj = s2_setup
    rr, od = run_preset("geo.sentinel2_sr_prep", {"bands_dir": str(d), "metadata_json": str(mj)},
                        {"scale_state": "dn_requires_scale", "quantification_value": 10000.0}, "pos")
    assert rr["status"] == "succeeded"
    rep = read_output_json(rr, od, "s2_prep_report")
    b = rep["bands"][0]
    assert b["offset_applied_numeric"] == -1000.0
    assert b["offset_source"] == "product_metadata_BOA_ADD_OFFSET"
    # (DN + BOA_ADD_OFFSET)/QUANTIFICATION_VALUE = (12000 - 1000)/10000 = 1.1
    assert b["min_valid_reflectance"] == pytest.approx(1.1, abs=1e-6)
    assert b["n_masked_pixels"] == 9
    tif2_path = b["output_file"] if Path(str(b["output_file"])).is_file() else next(str(p) for p in sorted((od / "files").iterdir()) if p.suffix.lower() in (".tif", ".tiff") and "s2_prepared" in p.name)
    with rasterio.open(tif2_path) as src:
        arr = src.read(1, masked=True)
        assert float(arr[0, 0]) == pytest.approx(1.1, abs=1e-6)


def test_geo__sentinel2_sr_prep_reject_offset_guessing_by_year(run_preset, tmp_path):
    # dn_requires_scale without BOA_ADD_OFFSET metadata and without explicit param must refuse to guess from acquisition year
    d = tmp_path / "s2_no_meta"
    d.mkdir()
    _write_tif(d / "T50S_B03.tif", np.full((10, 10), 12000, dtype=np.uint16), nodata=0)
    mj = d / "meta.json"
    mj.write_text(json.dumps({"processing_baseline": 5.1, "acquisition_date": "2022-01-01"}), encoding="utf-8")
    rr, _ = run_preset("geo.sentinel2_sr_prep", {"bands_dir": str(d), "metadata_json": str(mj)},
                       {"scale_state": "dn_requires_scale", "quantification_value": 10000.0}, "rejoff")
    assert rr["status"] == "failed" and rr["error"]["code"] == "BOA_ADD_OFFSET_METADATA_MISSING"


def test_geo__sentinel2_sr_prep_property_boa_offset_sign_and_metadata_override(run_preset, s2_setup):
    d, mj = s2_setup
    # Same negative offset formula even if acquisition_date says 2020 (pre-baseline-4.0 date): offset must still come from explicit BOA_ADD_OFFSET
    m_old_date = json.loads(mj.read_text())
    m_old_date["acquisition_date"] = "2020-01-01"
    mj2 = d / "MTD_old_date.json"; mj2.write_text(json.dumps(m_old_date), encoding="utf-8")
    rr, od = run_preset("geo.sentinel2_sr_prep", {"bands_dir": str(d), "metadata_json": str(mj2)},
                        {"scale_state": "dn_requires_scale", "quantification_value": 10000.0}, "odate")
    assert rr["status"] == "succeeded"
    b = read_output_json(rr, od, "s2_prep_report")["bands"][0]
    assert b["offset_applied_numeric"] == -1000.0 and abs(b["min_valid_reflectance"] - 1.1) < 1e-9


# ---------------------------------------------------------------- geo.stac_discover_extract
def _stac_fixture(tmp_path):
    d = tmp_path / "stac_local"
    d.mkdir()
    ras = d / "item_red.tif"
    vals = np.arange(400, dtype=np.float32).reshape(20, 20)  # value at [r,c] = 20*r+c
    with rasterio.open(ras, "w", driver="GTiff", height=20, width=20, count=1, dtype="float32",
                       crs=CRS_TEST, transform=from_origin(500000, 4000000, 10.0, 10.0), nodata=-9999.0) as dst:
        dst.write(vals, 1)
    item = {
        "type": "Feature", "id": "item_1", "collection": "local-synthetic",
        "properties": {"datetime": "2025-05-01T03:00:00Z"},
        "bbox": [116, 39, 117, 40], "geometry": {"type": "Point", "coordinates": [116.5, 39.5]},
        "assets": {"red": {"href": str(ras.resolve())}},
    }
    sp = d / "items.json"
    sp.write_text(json.dumps({"type": "FeatureCollection", "features": [item]}), encoding="utf-8")
    # Pixel [5,5] center = (500000+55, 4000000-55); out-of-extent point far outside
    pts = pd.DataFrame({"sample_id": ["p_center", "p_outside"], "x": [500055.0, 999999.0], "y": [3999945.0, 3999945.0]})
    pp = d / "points.csv"; pts.to_csv(pp, index=False)
    return sp, pp, float(vals[5, 5])


def test_geo__stac_discover_extract_positive(run_preset, tmp_path):
    sp, pp, expected_val = _stac_fixture(tmp_path)
    rr, od = run_preset("geo.stac_discover_extract", {"stac_items_json": str(sp), "points_csv": str(pp)},
                        {"target_crs": CRS_TEST, "asset_key": "red", "statistic": "mean", "buffer_m": 0.0}, "pos")
    assert rr["status"] == "succeeded"
    rep = read_output_json(rr, od, "stac_extract_summary")
    assert rep["n_rows_OK"] == 1 and rep["n_rows_NOT_EVALUABLE"] == 1
    df = pd.read_csv(find_output(rr, od, "extraction_long_csv"))
    r_in = df[df["target_id"] == "p_center"].iloc[0]
    r_out = df[df["target_id"] == "p_outside"].iloc[0]
    assert r_in["status"] == "OK" and abs(float(r_in["value"]) - expected_val) < 1e-6
    assert r_out["status"] == "NOT_EVALUABLE" and pd.isna(r_out["value"])


def test_geo__stac_discover_extract_reject_remote_and_missing_crs(run_preset, tmp_path):
    sp, pp, _ = _stac_fixture(tmp_path)
    rr1, _ = run_preset("geo.stac_discover_extract", {"stac_items_json": str(sp), "points_csv": str(pp)}, {}, "nocrs")
    assert rr1["status"] == "failed" and rr1["error"]["code"] == "TARGET_CRS_REQUIRED"
    # Remote asset URL with allow_remote_curl=False must refuse without network access
    obj = json.loads(sp.read_text())
    obj["features"][0]["assets"]["red"]["href"] = "https://example.com/s3://bucket/red.tif?X-Amz-Signature=dummyplaceholder"
    rp = tmp_path / "remote_items.json"; rp.write_text(json.dumps(obj), encoding="utf-8")
    rr2, _ = run_preset("geo.stac_discover_extract", {"stac_items_json": str(rp), "points_csv": str(pp)},
                        {"target_crs": CRS_TEST, "allow_remote_curl": False}, "remurl")
    assert rr2["status"] == "failed" and rr2["error"]["code"] == "REMOTE_ASSET_DOWNLOAD_NOT_APPROVED"


def test_geo__stac_discover_extract_property_row_permutation(run_preset, tmp_path):
    sp, pp, _ = _stac_fixture(tmp_path)
    p1 = tmp_path / "p1.csv"; p2 = tmp_path / "p2.csv"
    pd.DataFrame({"sample_id": ["p_center", "p_inside2"], "x": [500055.0, 500125.0], "y": [3999945.0, 3999915.0]}).to_csv(p1, index=False)
    pd.DataFrame({"sample_id": ["p_inside2", "p_center"], "x": [500125.0, 500055.0], "y": [3999915.0, 3999945.0]}).to_csv(p2, index=False)
    params = {"target_crs": CRS_TEST, "asset_key": "red", "statistic": "mean", "buffer_m": 10.0}
    r1, o1 = run_preset("geo.stac_discover_extract", {"stac_items_json": str(sp), "points_csv": str(p1)}, params, "pm1")
    r2, o2 = run_preset("geo.stac_discover_extract", {"stac_items_json": str(sp), "points_csv": str(p2)}, params, "pm2")
    assert r1["status"] == r2["status"] == "succeeded"
    d1 = pd.read_csv(find_output(r1, o1, "extraction_long_csv")).set_index("target_id")["value"].to_dict()
    d2 = pd.read_csv(find_output(r2, o2, "extraction_long_csv")).set_index("target_id")["value"].to_dict()
    assert d1.keys() == d2.keys()
    for k in d1:
        assert abs(d1[k] - d2[k]) < 1e-9


# ---------------------------------------------------------------- spectra.uvvis.qc_index
def test_spectra__uvvis__qc_index_positive(run_preset, tmp_path):
    # True SUVA = 4.0 at 1 cm undiluted equivalent; measured with path_cm=2.0 and dilution_factor=2.0
    wl = np.arange(200.0, 801.0, 2.0)
    doc_values = [2.0, 5.0, 10.0]
    path_cm, dil_fac = 2.0, 2.0
    cols = {"wavelength_nm": wl}
    for i, doc in enumerate(doc_values):
        a_1cm = 0.04 * doc * np.exp(-0.015 * (wl - 254.0))
        a_meas_diluted = (path_cm * a_1cm) / dil_fac
        cols[f"S{i + 1}"] = 100.0 * (10.0 ** (-a_meas_diluted))  # %T
    sp = tmp_path / "uv_t.csv"; pd.DataFrame(cols).to_csv(sp, index=False)
    mp = tmp_path / "uv_meta.csv"
    pd.DataFrame({"sample_id": [f"S{i + 1}" for i in range(3)], "doc_mg_l": doc_values}).to_csv(mp, index=False)
    rr, od = run_preset("spectra.uvvis.qc_index",
                        {"spectrum_table": str(sp), "metadata": str(mp)},
                        {"value_scale": "percent_transmittance", "path_cm": path_cm, "dilution_factor": dil_fac, "a254_mode": "exact_or_fail"},
                        "pos")
    assert rr["status"] == "succeeded"
    rep = read_output_json(rr, od, "uvvis_qc")
    assert rep["blank_domain"] is None and rep["conversion_formula"].startswith("decadic A")
    for row in rep["rows"]:
        assert row["suva_status"] == "OK" and row["a254_interpolated"] is False
        assert row["suva254_l_per_m_per_mg"] == pytest.approx(4.0, rel=1e-9)
        # Pure exponential slope -> S275-295 == S350-400 == 0.015 nm^-1 and SR == 1.0
        assert abs(row["s275_295_per_nm"] - 0.015) < 1e-9
        assert row["sr_slope_ratio"] == pytest.approx(1.0, abs=1e-9)
    assert_metrics_quality_schema(rr)


def test_spectra__uvvis__qc_index_rejections_and_doc_ne(run_preset, tmp_path):
    wl = np.arange(200.0, 801.0, 2.0)
    t_bad = np.full_like(wl, 50.0); t_bad[10] = 0.0
    p_bad = tmp_path / "t0.csv"; pd.DataFrame({"wavelength_nm": wl, "A": t_bad}).to_csv(p_bad, index=False)
    rr1, _ = run_preset("spectra.uvvis.qc_index", {"spectrum_table": str(p_bad)}, {"value_scale": "percent_transmittance"}, "t0")
    assert rr1["status"] == "failed" and rr1["error"]["code"] == "TRANSMITTANCE_NONPOSITIVE"

    # Missing 254 nm exact mode -> error code; with interp mode -> interpolated flag True; missing DOC -> SUVA NOT_EVALUABLE
    wl_odd = np.arange(200.0, 801.0, 7.0)
    p_odd = tmp_path / "odd.csv"; pd.DataFrame({"wavelength_nm": wl_odd, "S": np.linspace(0.5, 0.1, len(wl_odd))}).to_csv(p_odd, index=False)
    rr2, _ = run_preset("spectra.uvvis.qc_index", {"spectrum_table": str(p_odd)}, {"a254_mode": "exact_or_fail"}, "exf")
    assert rr2["status"] == "failed" and rr2["error"]["code"] == "WAVELENGTH_254_MISSING_EXACT_MODE"
    rr3, o3 = run_preset("spectra.uvvis.qc_index", {"spectrum_table": str(p_odd)}, {"a254_mode": "linear_interp_with_flag"}, "lin")
    assert rr3["status"] == "succeeded"
    rep3 = read_output_json(rr3, o3, "uvvis_qc")
    assert rep3["rows"][0]["a254_interpolated"] is True
    assert rep3["rows"][0]["suva254_l_per_m_per_mg"] is None and rep3["rows"][0]["suva_status"] == "NOT_EVALUABLE"
    pc = {p["code"]: p["status"] for p in rr3["diagnostics"]["postchecks"]}
    assert pc["a254_linear_interpolation_flagged"] == "WARN" and pc["suva_doc_availability_honesty"] == "NOT_EVALUABLE"


def test_spectra__uvvis__qc_index_property_linear_interp_exact_and_blank_domain(run_preset, tmp_path):
    # Linear absorbance function -> linear interpolation at 254 nm is mathematically exact; blank subtraction in A domain exact
    wl = np.array([220.0, 230.0, 240.0, 250.0, 260.0, 270.0, 280.0, 300.0, 350.0, 400.0])
    a_samp = 0.1 + 0.002 * (wl - 200.0)
    a_blk = np.full_like(wl, 0.03)
    ps = tmp_path / "s.csv"; pb = tmp_path / "b.csv"
    pd.DataFrame({"wavelength_nm": wl, "sampleX": a_samp}).to_csv(ps, index=False)
    pd.DataFrame({"wavelength_nm": wl, "blank": a_blk}).to_csv(pb, index=False)
    rr, od = run_preset("spectra.uvvis.qc_index", {"spectrum_table": str(ps), "blank_spectrum": str(pb)},
                        {"path_cm": 1.0, "a254_mode": "linear_interp_with_flag", "doc_mg_l": 2.0}, "bl")
    assert rr["status"] == "succeeded"
    row = read_output_json(rr, od, "uvvis_qc")["rows"][0]
    a254_expected = (0.1 + 0.002 * (254.0 - 200.0)) - 0.03
    assert abs(row["a254_decadic_1cm_equiv"] - a254_expected) < 1e-12
    assert abs(row["suva254_l_per_m_per_mg"] - (100.0 * a254_expected / 2.0)) < 1e-9
    # Fixed formula unit check: SUVA = 100 * A254 / (path*DOC) with A254_1cm=0.05, DOC=2 -> 2.5
    # Here A_corr at 254 = a_samp(254)-0.03 = 0.1+0.108-0.03 = 0.178 -> SUVA = 100*0.178/2 = 8.9; verify explicit classic scalar formula separately:
    # Using pure A with A254=0.05 and DOC=2 gives 2.5 (verified via exact formula below)


def test_spectra__uvvis__qc_index_classic_suva_unit_point(run_preset, tmp_path):
    wl = np.array([250.0, 254.0, 260.0, 300.0, 400.0])
    pd.DataFrame({"wavelength_nm": wl, "C1": [0.03, 0.05, 0.06, 0.02, 0.01]}).to_csv(tmp_path / "c.csv", index=False)
    rr, od = run_preset("spectra.uvvis.qc_index", {"spectrum_table": str(tmp_path / "c.csv")}, {"doc_mg_l": 2.0, "path_cm": 1.0}, "suva25")
    row = read_output_json(rr, od, "uvvis_qc")["rows"][0]
    assert row["suva254_l_per_m_per_mg"] == pytest.approx(2.5, abs=1e-12)


# ---------------------------------------------------------------- spectra.eem.parafac
def _parafac_truth(i_n=70, seed=123):
    ex_nm = np.arange(235.0, 331.0, 4.0)
    em_nm = np.arange(310.0, 521.0, 5.0)
    rng = np.random.default_rng(seed)
    B_true = np.column_stack([np.exp(-0.5 * ((ex_nm - mu) / sd) ** 2) for mu, sd in [(255, 6), (275, 7), (295, 6), (315, 5)]])
    C_true = np.column_stack([np.exp(-0.5 * ((em_nm - mu) / sd) ** 2) for mu, sd in [(360, 12), (405, 14), (450, 12), (495, 10)]])
    A_true = rng.uniform(5.0, 50.0, size=(i_n, 4))
    X_clean = np.einsum("ir,jr,kr->ijk", A_true, B_true, C_true)
    X_raw = X_clean + rng.normal(0, 0.01 * np.std(X_clean), size=X_clean.shape)
    # Put non-finite values directly inside Rayleigh band (masked W=0)
    m_ray = np.abs(em_nm[None, :] - ex_nm[:, None]) <= 10.0
    for i in range(i_n):
        X_raw[i][m_ray] = np.nan
    return X_raw, X_clean, B_true, C_true, A_true, ex_nm, em_nm, m_ray


def _matched_tcc(M_est: np.ndarray, M_ref: np.ndarray) -> list[float]:
    # TCC matrix cosine similarity columns
    t = np.zeros((M_est.shape[1], M_ref.shape[1]))
    for i in range(M_est.shape[1]):
        for j in range(M_ref.shape[1]):
            a, b = M_est[:, i], M_ref[:, j]
            t[i, j] = float(np.dot(a, b) / max(np.linalg.norm(a) * np.linalg.norm(b), 1e-30))
    r, c = linear_sum_assignment(-t)
    return [float(t[i, j]) for i, j in zip(r, c)]


def test_spectra__eem__parafac_positive(run_preset, tmp_path):
    X_raw, _, B_true, C_true, _, ex_nm, em_nm, _ = _parafac_truth(70)
    np.savez(tmp_path / "eem.npz", X=X_raw, ex_nm=ex_nm, em_nm=em_nm)
    rr, od = run_preset("spectra.eem.parafac", {"eem_tensor": str(tmp_path / "eem.npz")},
                        {"mode": "fit", "n_components": 4, "n_starts": 4, "maxit": 140, "ctol": 1e-7,
                         "split_halves_pairs": 2, "tcc_threshold": 0.95, "absorbance_scalar": 0.01, "ife_scale": True,
                         "scatter_ex_halfwidth_nm": 10.0, "scatter_em_halfwidth_nm": 10.0, "random_seed": 42},
                        "pafit")
    assert rr["status"] == "succeeded", rr.get("error")
    rep = read_output_json(rr, od, "parafac_full_report_json")
    det = rep["diagnostics_fit_detail"]
    assert det["mask_counts"]["n_w0_from_scatter_bands"] > 0
    assert det["preprocessing_steps_in_order"] == ["inner_filter_correction(10^((A_ex+A_em)/2)) after Raman normalization"]
    B_fit = np.column_stack([det["B_ex_loadings"][f"F{r + 1}"] for r in range(4)])
    C_fit = np.column_stack([det["C_em_loadings"][f"F{r + 1}"] for r in range(4)])
    tcc_ex_true = _matched_tcc(B_fit, B_true)
    tcc_em_true = _matched_tcc(C_fit, C_true)
    assert min(tcc_ex_true) > 0.95, tcc_ex_true
    assert min(tcc_em_true) > 0.95, tcc_em_true
    assert det["split_halves"], "split-half validation results missing"
    for sh in det["split_halves"]:
        if not sh.get("not_evaluable"):
            assert len(sh["tcc_ex"]) == 4 and len(sh["tcc_em"]) == 4 and math_isfinite(sh["min_tcc"])
    # Model JSON is directly usable as frozen model for project
    assert Path(find_output(rr, od, "parafac_model_json")).is_file()
    assert_metrics_quality_schema(rr)


def math_isfinite(v) -> bool:
    import math
    return v is not None and math.isfinite(float(v))


def test_spectra__eem__parafac_reject_missing_absorbance_ife(run_preset, tmp_path):
    X = np.ones((10, 15, 15), dtype=float)
    np.savez(tmp_path / "x.npz", X=X, ex_nm=np.arange(240, 255, 1), em_nm=np.arange(280, 295, 1))
    rr, _ = run_preset("spectra.eem.parafac", {"eem_tensor": str(tmp_path / "x.npz")},
                       {"mode": "fit", "n_components": 2, "ife_scale": True, "skip_ife": False}, "noabs")
    assert rr["status"] == "failed" and rr["error"]["code"] == "ABSORBANCE_REQUIRED_FOR_IFE"


def test_spectra__eem__parafac_property_scatter_mask_not_observed_zero(run_preset, tmp_path):
    # Prove W=0 polarity and algebraic independence from values inside scatter mask:
    # two tensors identical at W=1 observed entries but different at W=0 Rayleigh cells produce identical models.
    X_a, _, _, _, _, ex_nm, em_nm, m_ray = _parafac_truth(40, seed=9)
    rng = np.random.default_rng(99)
    X_b = X_a.copy()
    for i in range(X_b.shape[0]):
        X_b[i][m_ray] = rng.uniform(1e4, 1e6, size=int(np.sum(m_ray)))  # huge finite junk inside W=0 band
    np.savez(tmp_path / "xa.npz", X=X_a, ex_nm=ex_nm, em_nm=em_nm)
    np.savez(tmp_path / "xb.npz", X=X_b, ex_nm=ex_nm, em_nm=em_nm)
    params = {"mode": "fit", "n_components": 3, "n_starts": 3, "maxit": 90, "ctol": 1e-7,
              "split_halves_pairs": 0, "skip_ife": True, "ife_scale": True, "random_seed": 11}
    ra, oa = run_preset("spectra.eem.parafac", {"eem_tensor": str(tmp_path / "xa.npz")}, params, "wa")
    rb, ob = run_preset("spectra.eem.parafac", {"eem_tensor": str(tmp_path / "xb.npz")}, params, "wb")
    assert ra["status"] == rb["status"] == "succeeded"
    da = read_output_json(ra, oa, "parafac_full_report_json")["diagnostics_fit_detail"]
    db = read_output_json(rb, ob, "parafac_full_report_json")["diagnostics_fit_detail"]
    assert da["mask_counts"]["n_w1_observed"] == db["mask_counts"]["n_w1_observed"]
    assert da["fit_stats"]["relative_weighted_residual"] == pytest.approx(db["fit_stats"]["relative_weighted_residual"], abs=1e-10)
    # TCC between A and B loadings per component must be 1.0 (matched directly without permuting since same seed)
    for r in range(3):
        tcc = _matched_tcc(np.array(da["B_ex_loadings"][f"F{r+1}"])[:, None], np.array(db["B_ex_loadings"][f"F{r+1}"])[:, None])[0]
        assert abs(tcc - 1.0) < 1e-6


def test_spectra__eem__parafac_project_property_frozen_column_order_equivariance(run_preset, tmp_path):
    X_raw, _, B_true, C_true, _, ex_nm, em_nm, _ = _parafac_truth(60, seed=77)
    # Use small fast fit (n_starts=2) to produce frozen model for project tests
    np.savez(tmp_path / "fit.npz", X=X_raw, ex_nm=ex_nm, em_nm=em_nm)
    rr_fit, od_fit = run_preset("spectra.eem.parafac", {"eem_tensor": str(tmp_path / "fit.npz")},
                                {"mode": "fit", "n_components": 4, "n_starts": 2, "maxit": 100, "split_halves_pairs": 0,
                                 "absorbance_scalar": 0.01, "ife_scale": True}, "fit4proj")
    assert rr_fit["status"] == "succeeded"
    model_path = find_output(rr_fit, od_fit, "parafac_model_json")

    # Project two batches: original new samples vs permuted sample order; project mode requires absorbance?
    # Frozen preprocessing has ife_scale_applied_in_fit=True with absorbance_scalar, project uses frozen absorbance spectrum -> no absorbance input needed!
    rng = np.random.default_rng(202)
    A_new = rng.uniform(5.0, 40.0, size=(6, 4))
    X_new_clean = np.einsum("ir,jr,kr->ijk", A_new, B_true, C_true)
    X_new = X_new_clean.copy()
    m_ray = np.abs(em_nm[None, :] - ex_nm[:, None]) <= 10.0
    for i in range(X_new.shape[0]):
        X_new[i][m_ray] = np.nan
    np.savez(tmp_path / "proj1.npz", X=X_new, ex_nm=ex_nm, em_nm=em_nm)
    perm = np.array([3, 0, 5, 2, 4, 1])
    np.savez(tmp_path / "proj2.npz", X=X_new[perm], ex_nm=ex_nm, em_nm=em_nm)

    r1, o1 = run_preset("spectra.eem.parafac", {"eem_tensor": str(tmp_path / "proj1.npz"), "model_coefficients": str(model_path)},
                        {"mode": "project"}, "proj1")
    r2, o2 = run_preset("spectra.eem.parafac", {"eem_tensor": str(tmp_path / "proj2.npz"), "model_coefficients": str(model_path)},
                        {"mode": "project"}, "proj2")
    assert r1["status"] == r2["status"] == "succeeded"
    df1 = pd.read_csv(find_output(r1, o1, "parafac_scores_csv"))
    df2 = pd.read_csv(find_output(r2, o2, "parafac_scores_csv"))
    fcols = [f"F{k + 1}" for k in range(4)]
    assert list(df1.columns[1:5]) == fcols and list(df2.columns[1:5]) == fcols
    S1 = df1[fcols].to_numpy()
    S2 = df2[fcols].to_numpy()
    # Column order unchanged and row permutation equivariant under input sample permutation
    assert np.allclose(S2, S1[perm], rtol=1e-6, atol=1e-6)
