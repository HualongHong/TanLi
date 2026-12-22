from __future__ import annotations

import json
from pathlib import Path

import contracts
import preflight

SKILL = Path(__file__).resolve().parents[1]
PID = "spectra.plate_fluor.enzyme_kinetics"


def _write_tables(tmp_path: Path, missing_s2_bg: bool = False):
    tmp_path.mkdir(parents=True, exist_ok=True)
    wm_rows = [
        "well,well_role,sample_id",
        "A01,sample,S1",
        "B01,inhibitor_control,S1",
        "A02,sample,S2",
    ]
    if not missing_s2_bg:
        wm_rows.append("B02,inhibitor_control,S2")

    kin = tmp_path / "kin.csv"
    rows = ["well,time,fluorescence"]
    well_slopes = {"A01": 5.0, "B01": 1.0, "A02": 4.0, "B02": 1.0}
    for wline in wm_rows[1:]:
        w = wline.split(",")[0]
        slope = well_slopes[w]
        for t in range(6):
            rows.append(f"{w},{t},{50 + slope * t:.2f}")
    kin.write_text("\n".join(rows) + "\n", encoding="utf-8")
    wm = tmp_path / "wm.csv"
    wm.write_text("\n".join(wm_rows) + "\n", encoding="utf-8")

    cal = tmp_path / "cal.csv"
    cal.write_text("concentration,signal\n0,10\n2,14\n4,18\n8,26\n10,30\n", encoding="utf-8")
    return kin, wm, cal


def test_plate_fluor_preflight_gates_and_xlsx_tolerance(tmp_path):
    manifest = contracts.load_manifest(PID)
    contracts.check_supported_schema(manifest["parameters_schema"])
    contracts.assert_valid(manifest, contracts.load_schema("preset-manifest-v1"), "preset-manifest-v1")
    cat = json.loads((SKILL / "presets/catalog.json").read_text(encoding="utf-8"))
    assert PID in cat["implemented_preset_ids"]
    assert sum(1 for p in cat["presets"] if p["status"] == "implemented") == 21
    assert sum(1 for p in cat["presets"] if p["status"] == "planned") == 25

    kin, wm, cal = _write_tables(tmp_path)
    inputs = {"kinetics_table": str(kin), "well_map": str(wm), "standard_curve": str(cal)}
    ok = preflight.run_preflight(PID, inputs, {"soil_dry_mass_g": 0.02})
    assert ok["ok"] is True and ok["runnable"] is True and ok["grade"] == "YELLOW"
    assert "inhibitor_efficiency_unverified" in ok["not_evaluable_hints"]

    clean = preflight.run_preflight(PID, inputs, {
        "soil_dry_mass_g": 0.02, "inhibition_efficiency": 1.0,
        "inhibition_efficiency_verified": True, "inhibitor_quenching_checked": True,
    })
    assert clean["ok"] is True and clean["runnable"] is True and clean["grade"] == "GREEN", clean

    unknown = preflight.run_preflight(PID, inputs, {"bogus_param": 1})
    assert unknown["runnable"] is False and any(b["code"] == "UNKNOWN_PARAMETER" for b in unknown["blocks"])

    for params, expected_code in [
        ({"window_strategy": "manual_fixed"}, "MANUAL_WINDOW_BOUNDS_REQUIRED"),
        ({"window_strategy": "manual_fixed", "manual_t_start": 5, "manual_t_end": 2}, "INVALID_MANUAL_WINDOW_BOUNDS"),
        ({"moisture_basis": "wet_weight", "moisture_fraction": 1.2, "soil_mass_wet_g": 1.0}, "INVALID_MOISTURE_FRACTION"),
        ({"moisture_basis": "dry_weight", "moisture_fraction": -0.2, "soil_mass_wet_g": 1.0}, "INVALID_MOISTURE_FRACTION"),
        ({"normalization_mode": "extract_aliquot"}, "EXTRACT_PARAMETERS_REQUIRED"),
        ({"background_mode": "unsubtracted_only_if_authorized"}, "UNSUBTRACTED_MODE_NOT_AUTHORIZED"),
        ({"inhibition_efficiency": 0.0}, "PARAMETER_SCHEMA_INVALID"),
        ({"inhibition_efficiency": 1.5}, "PARAMETER_SCHEMA_INVALID"),
        ({"search_t_min": 10.0, "search_t_max": 2.0}, "INVALID_SEARCH_TIME_BOUNDS"),
    ]:
        res = preflight.run_preflight(PID, inputs, params)
        codes = {b["code"] for b in res["blocks"]}
        assert res["runnable"] is False and expected_code in codes, (params, codes)

    kin_m, wm_m, cal_m = _write_tables(tmp_path / "m", missing_s2_bg=True)
    r_miss = preflight.run_preflight(PID, {"kinetics_table": str(kin_m), "well_map": str(wm_m), "standard_curve": str(cal_m)}, {"soil_dry_mass_g": 0.02})
    assert [b["code"] for b in r_miss["blocks"]] == ["INHIBITOR_BACKGROUND_MISSING"]
    r_allow = preflight.run_preflight(PID, {"kinetics_table": str(kin_m), "well_map": str(wm_m), "standard_curve": str(cal_m)},
                                      {"soil_dry_mass_g": 0.02, "allow_unsubtracted_fallback": True})
    assert r_allow["runnable"] is True

    kin_un = tmp_path / "kin_un.csv"
    kin_un.write_text(kin.read_text(encoding="utf-8") + "Z99,0,10\nZ99,1,11\n", encoding="utf-8")
    r_un = preflight.run_preflight(PID, {**inputs, "kinetics_table": str(kin_un)}, {"soil_dry_mass_g": 0.02})
    assert any(b["code"] == "WELL_ROLE_UNDECLARED" for b in r_un["blocks"])
    r_un_ok = preflight.run_preflight(PID, {**inputs, "kinetics_table": str(kin_un)},
                                      {"soil_dry_mass_g": 0.02, "unmapped_kinetics_well_policy": "ignore_with_log"})
    assert r_un_ok["runnable"] is True

    fake_xlsx = tmp_path / "wm.xlsx"
    fake_xlsx.write_bytes(b"PK\x03\x04placeholder-binary-not-parsed-by-stdlib-preview")
    r_bin = preflight.run_preflight(PID, {"kinetics_table": str(kin), "well_map": str(fake_xlsx), "standard_curve": str(cal)},
                                    {"soil_dry_mass_g": 0.02})
    assert not any(b["code"] == "WELL_MAP_COLUMNS_MISSING" for b in r_bin["blocks"])
    assert r_bin["runnable"] is True

    r_missing_port = preflight.run_preflight(PID, {"kinetics_table": str(kin)}, {"soil_dry_mass_g": 0.02})
    assert {b["code"] for b in r_missing_port["blocks"]} >= {"MISSING_REQUIRED_INPUT"}
