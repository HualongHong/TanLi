from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

# Canonical unit name -> (dimension_key, scale_to_base, offset_to_base)
# base = value * scale_to_base + offset_to_base ; value = (base - offset_to_base) / scale_to_base
_UNIT_TABLE: Dict[str, Tuple[str, float, float]] = {
    "kg": ("mass", 1.0, 0.0),
    "g": ("mass", 1e-3, 0.0),
    "mg": ("mass", 1e-6, 0.0),
    "ug": ("mass", 1e-9, 0.0),
    "µg": ("mass", 1e-9, 0.0),
    "μg": ("mass", 1e-9, 0.0),
    "t": ("mass", 1e3, 0.0),
    "L": ("volume", 1.0, 0.0),
    "l": ("volume", 1.0, 0.0),
    "mL": ("volume", 1e-3, 0.0),
    "ml": ("volume", 1e-3, 0.0),
    "uL": ("volume", 1e-6, 0.0),
    "µL": ("volume", 1e-6, 0.0),
    "m3": ("volume", 1e3, 0.0),
    "kg/L": ("mass_conc", 1.0, 0.0),
    "g/L": ("mass_conc", 1e-3, 0.0),
    "mg/L": ("mass_conc", 1e-6, 0.0),
    "ug/L": ("mass_conc", 1e-9, 0.0),
    "µg/L": ("mass_conc", 1e-9, 0.0),
    "μg/L": ("mass_conc", 1e-9, 0.0),
    "mg/mL": ("mass_conc", 1e-3, 0.0),
    "g/kg": ("mass_fraction", 1e-3, 0.0),
    "mg/kg": ("mass_fraction", 1e-6, 0.0),
    "ug/kg": ("mass_fraction", 1e-9, 0.0),
    "µg/kg": ("mass_fraction", 1e-9, 0.0),
    "ppm": ("mass_fraction", 1e-6, 0.0),
    "ppb": ("mass_fraction", 1e-9, 0.0),
    "mol/L": ("molar_conc", 1.0, 0.0),
    "mmol/L": ("molar_conc", 1e-3, 0.0),
    "umol/L": ("molar_conc", 1e-6, 0.0),
    "µmol/L": ("molar_conc", 1e-6, 0.0),
    "nmol/L": ("molar_conc", 1e-9, 0.0),
    "mol/m3": ("molar_conc", 1e-3, 0.0),
    "K": ("temperature", 1.0, 0.0),
    "degC": ("temperature", 1.0, 273.15),
    "°C": ("temperature", 1.0, 273.15),
    "1": ("dimensionless", 1.0, 0.0),
    "ratio": ("dimensionless", 1.0, 0.0),
    "fraction": ("dimensionless", 1.0, 0.0),
    "%": ("dimensionless", 0.01, 0.0),
    "s": ("time", 1.0, 0.0),
    "min": ("time", 60.0, 0.0),
    "h": ("time", 3600.0, 0.0),
    "d": ("time", 86400.0, 0.0),
    "m": ("length", 1.0, 0.0),
    "cm": ("length", 0.01, 0.0),
    "mm": ("length", 1e-3, 0.0),
    "km": ("length", 1e3, 0.0),
    "nm": ("length", 1e-9, 0.0),
}


class UnitError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _lookup(unit: str) -> Tuple[str, float, float]:
    if unit in _UNIT_TABLE:
        return _UNIT_TABLE[unit]
    u = unit.strip()
    if u in _UNIT_TABLE:
        return _UNIT_TABLE[u]
    raise UnitError("UNKNOWN_UNIT", "unknown unit %r; declare an explicit registered unit" % unit)


def convert(value: float, from_unit: str, to_unit: str) -> Dict[str, Any]:
    dim1, s1, o1 = _lookup(from_unit)
    dim2, s2, o2 = _lookup(to_unit)
    if dim1 != dim2:
        raise UnitError("DIMENSION_MISMATCH", "cannot convert %s (%s) to %s (%s) without explicit conversion context" % (from_unit, dim1, to_unit, dim2))
    v = float(value)
    base = v * s1 + o1
    out = (base - o2) / s2
    return {
        "value": out,
        "from_unit": from_unit,
        "to_unit": to_unit,
        "dimension": dim1,
        "offset_applied": o1 != 0.0 or o2 != 0.0,
    }


def are_same_dimension(u1: str, u2: str) -> bool:
    try:
        return _lookup(u1)[0] == _lookup(u2)[0]
    except UnitError:
        return False


def wet_to_dry(value_wet: float, moisture_fraction: float) -> Dict[str, Any]:
    m = float(moisture_fraction)
    if not (0.0 <= m < 1.0):
        raise UnitError("INVALID_MOISTURE_FRACTION", "moisture_fraction must be in [0, 1), got %s" % moisture_fraction)
    return {"value": float(value_wet) / (1.0 - m), "basis": "dry_mass", "moisture_fraction": m}


def dry_to_wet(value_dry: float, moisture_fraction: float) -> Dict[str, Any]:
    m = float(moisture_fraction)
    if not (0.0 <= m < 1.0):
        raise UnitError("INVALID_MOISTURE_FRACTION", "moisture_fraction must be in [0, 1), got %s" % moisture_fraction)
    return {"value": float(value_dry) * (1.0 - m), "basis": "wet_mass", "moisture_fraction": m}


def molar_to_mass(value: float, from_unit: str, to_unit: str, molar_mass_g_mol: Optional[float]) -> Dict[str, Any]:
    dim1, _, _ = _lookup(from_unit)
    dim2, _, _ = _lookup(to_unit)
    if dim1 != "molar_conc" or dim2 != "mass_conc":
        raise UnitError("INVALID_CONVERSION_PAIR", "molar_to_mass requires molar_conc -> mass_conc units")
    if molar_mass_g_mol is None or float(molar_mass_g_mol) <= 0:
        raise UnitError("MOLAR_MASS_REQUIRED", "molar_mass_g_mol must be explicitly supplied and > 0")
    mol_l = convert(value, from_unit, "mol/L")["value"]
    g_l = mol_l * float(molar_mass_g_mol)
    return convert(g_l, "g/L", to_unit)
