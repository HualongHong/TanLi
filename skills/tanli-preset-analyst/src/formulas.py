from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

M_PROTON_U = 1.007276466621
M_H_ATOM_U = 1.00782503223
M_ELECTRON_U = 0.000548579909065


def suva254(absorbance_254: Optional[float], path_cm: float, doc_mg_l: Optional[float],
            basis: str = "decadic") -> Dict[str, Any]:
    """SUVA254 in L m^-1 mg^-1 (L/(mg m)).

    Standard decadic convention: SUVA254 = 100 * A254 / (path_cm * DOC_mg_L).
    Never multiply by 2.303 for decadic SUVA254; Napierian variant is explicit basis='napierian'.
    """
    if path_cm is None or float(path_cm) <= 0:
        raise ValueError("path_cm must be > 0")
    factor = 1.0 if basis == "decadic" else (2.302585092994046 if basis == "napierian" else None)
    if factor is None:
        raise ValueError("basis must be 'decadic' or 'napierian'")
    unit_label = "L m^-1 mg^-1" if basis == "decadic" else "L m^-1 mg^-1 (Napierian absorbance basis, 2.303-scaled)"
    if doc_mg_l is None or float(doc_mg_l) <= 0 or absorbance_254 is None:
        return {
            "value": None, "unit": unit_label, "status": "NOT_EVALUABLE",
            "reason_code": "MISSING_DOC_OR_ABSORBANCE", "basis": basis,
            "formula": "factor*100*A254/(path_cm*DOC_mg_L)",
        }
    val = factor * 100.0 * float(absorbance_254) / (float(path_cm) * float(doc_mg_l))
    return {
        "value": val, "unit": unit_label, "status": "OK", "basis": basis,
        "formula": "factor*100*A254/(path_cm*DOC_mg_L)", "factor": factor,
        "absorbance_254": float(absorbance_254), "path_cm": float(path_cm), "doc_mg_l": float(doc_mg_l),
    }


def decadic_absorption_coefficient(a254: float, path_cm: float) -> Dict[str, Any]:
    if path_cm <= 0:
        raise ValueError("path_cm must be > 0")
    a_dec_cm = float(a254) / float(path_cm)
    return {
        "decadic_per_cm": a_dec_cm,
        "napierian_per_cm": a_dec_cm * 2.302585092994046,
        "note_zh": "十进制吸收系数 a=A/l（ln 底换算因子为 ln10=2.302585）；absorbance 不等于 cm^-1 吸收系数。",
    }


def absorbance_from_transmittance_pct(t_pct: float) -> float:
    t = float(t_pct) / 100.0
    if t <= 0:
        raise ValueError("transmittance T <= 0 is physically invalid for log10 transmittance (BLOCK)")
    return -math.log10(t)


def transmittance_pct_from_absorbance(absorbance: float) -> float:
    return 100.0 * (10.0 ** (-float(absorbance)))


def _linregress(xs: List[float], ys: List[float]) -> Dict[str, float]:
    n = len(xs)
    if n < 2:
        raise ValueError("need at least 2 points for linear regression")
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0:
        raise ValueError("zero variance in x")
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    r2 = (sxy * sxy) / (sxx * syy) if syy > 0 else 1.0
    return {"slope": slope, "intercept": intercept, "r_squared": r2, "n": n}


def spectral_slope(wavelengths_nm: List[float], absorbances: List[float],
                   lo_nm: float, hi_nm: float, path_cm: float = 1.0) -> Dict[str, Any]:
    if path_cm <= 0:
        raise ValueError("path_cm must be > 0")
    if lo_nm >= hi_nm:
        raise ValueError("lo_nm must be < hi_nm")
    xs: List[float] = []
    ys: List[float] = []
    for w, a in zip(wavelengths_nm, absorbances):
        if lo_nm <= float(w) <= hi_nm:
            a_dec = float(a) / float(path_cm)
            if a_dec <= 0:
                raise ValueError("non-positive absorption coefficient in slope window; cannot take ln(a)")
            xs.append(float(w))
            ys.append(math.log(a_dec))
    if len(xs) < 3:
        return {"status": "NOT_EVALUABLE", "reason_code": "INSUFFICIENT_POINTS_IN_WINDOW",
                "n_points": len(xs), "lo_nm": lo_nm, "hi_nm": hi_nm, "slope_per_nm": None}
    reg = _linregress(xs, ys)
    return {
        "status": "OK",
        "slope_per_nm": reg["slope"],
        "slope_um_per_nm": reg["slope"] * 1000.0,
        "intercept": reg["intercept"],
        "r_squared": reg["r_squared"],
        "n_points": reg["n"],
        "lo_nm": lo_nm,
        "hi_nm": hi_nm,
        "convention": "OLS of ln(a_lambda) with a_lambda decadic absorption coefficient; S275-295 typically negative",
    }


def slope_ratio(s275_295: float, s350_400: float) -> Dict[str, Any]:
    if s350_400 == 0:
        return {"status": "NOT_EVALUABLE", "value": None, "reason_code": "ZERO_DENOMINATOR"}
    sr = float(s275_295) / float(s350_400)
    return {"status": "OK", "value": sr, "formula": "S275-295 / S350-400 (both on ln(a) negative-slope convention)"}


def mass_error_ppm(measured_mz: float, theoretical_mz: float) -> float:
    if theoretical_mz == 0:
        raise ValueError("theoretical_mz cannot be 0")
    return (float(measured_mz) - float(theoretical_mz)) / float(theoretical_mz) * 1e6


def proton_vs_hydrogen_atom_diff_da(n_protons: int = 1) -> Dict[str, float]:
    diff = (M_H_ATOM_U - M_PROTON_U) * int(n_protons)
    return {
        "mass_diff_da": diff,
        "ppm_at_mz_300": diff / 300.0 * 1e6,
        "m_proton_u": M_PROTON_U,
        "m_h_atom_u": M_H_ATOM_U,
        "m_electron_u": M_ELECTRON_U,
    }


def moran_expected(n: int) -> float:
    if n < 2:
        raise ValueError("Moran's I expectation requires n >= 2")
    return -1.0 / (n - 1)


def shannon_bits_to_nats(h_bits: float) -> float:
    return float(h_bits) * math.log(2.0)


def shannon_hill_q1_from_bits(h_bits: float) -> float:
    return 2.0 ** float(h_bits)


def inner_filter_correction_factor(abs_ex: float, abs_em: float) -> float:
    return 10.0 ** ((float(abs_ex) + float(abs_em)) / 2.0)


FORMULA_NAMES = [
    "suva254", "decadic_absorption_coefficient", "absorbance_from_transmittance_pct",
    "transmittance_pct_from_absorbance", "spectral_slope", "slope_ratio",
    "mass_error_ppm", "proton_vs_hydrogen_atom_diff_da", "moran_expected",
    "shannon_bits_to_nats", "shannon_hill_q1_from_bits", "inner_filter_correction_factor",
]
