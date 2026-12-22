from __future__ import annotations

import array
import base64
import hashlib
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .plugin_base import PluginError

MZML_NS = "http://psi.hupo.org/ms/mzml"
_XSD_CACHE_DIR = Path.home() / ".cache/tanli-preset-analyst/downloads"
_OBO_CACHE: Optional[Dict[str, Any]] = None

CV_ACC: Dict[str, Tuple[str, str]] = {
    "ms level": ("MS:1000511", "ms level"),
    "retention time": ("MS:1000894", "retention time"),
    "scan start time": ("MS:1000016", "scan start time"),
    "base peak intensity": ("MS:1000505", "base peak intensity"),
    "m/z array": ("MS:1000514", "m/z array"),
    "intensity array": ("MS:1000515", "intensity array"),
    "64-bit float": ("MS:1000523", "64-bit float"),
    "32-bit float": ("MS:1000521", "32-bit float"),
    "zlib compression": ("MS:1000574", "zlib compression"),
    "no compression": ("MS:1000576", "no compression"),
    "total ion current": ("MS:1000285", "total ion current"),
    "base peak m/z": ("MS:1000504", "base peak m/z"),
    "centroid spectrum": ("MS:1000127", "centroid spectrum"),
    "profile spectrum": ("MS:1000128", "profile spectrum"),
    "positive polarity acquisition": ("MS:1000077", "positive polarity acquisition"),
    "negative polarity acquisition": ("MS:1000076", "negative polarity acquisition"),
    "selected ion m/z": ("MS:1000744", "selected ion m/z"),
    "collision-induced dissociation": ("MS:1000133", "collision-induced dissociation"),
    "MS1 spectrum": ("MS:1000579", "MS1 spectrum"),
    "MSn spectrum": ("MS:1000580", "MSn spectrum"),
    "electrospray ionization": ("MS:1000073", "electrospray ionization"),
    "quadrupole": ("MS:1000081", "quadrupole"),
    "orbitrap": ("MS:1000484", "orbitrap"),
    "electron multiplier": ("MS:1000253", "electron multiplier"),
    "mzML format": ("MS:1000584", "mzML format"),
    "PSI-MS CV Quality Control Vocabulary": ("MS:4000000", "PSI-MS CV Quality Control Vocabulary"),
    "number of MS1 spectra": ("MS:4000059", "number of MS1 spectra"),
    "number of MS2 spectra": ("MS:4000060", "number of MS2 spectra"),
    "chromatography duration": ("MS:4000053", "chromatography duration"),
}


def load_cv_map(obo_path: Optional[str] = None) -> Dict[str, Any]:
    global _OBO_CACHE
    p = Path(obo_path or (_XSD_CACHE_DIR / "psi-ms.obo"))
    if not p.is_file():
        raise PluginError("OBO_CACHE_MISSING", f"psi-ms.obo cache not found: {p}")
    if _OBO_CACHE is not None and _OBO_CACHE["path"] == str(p):
        return _OBO_CACHE
    text = p.read_text(encoding="utf-8")
    id_to_name: Dict[str, str] = {}
    name_to_id: Dict[str, str] = {}
    for blk in re.findall(r"\[Term\]\n(.*?)(?=\n\[Term\]|\Z)", text, re.S):
        nm = re.search(r"^name: (.+)$", blk, re.M)
        idm = re.search(r"^id: (\S+)", blk, re.M)
        if nm and idm:
            n, i = nm.group(1).strip(), idm.group(1).strip()
            id_to_name[i] = n
            name_to_id.setdefault(n, i)
    ver_m = re.search(r"^data-version: (.+)$", text, re.M)
    sha = hashlib.sha256(p.read_bytes()).hexdigest()
    acc = {}
    for key, (fallback_id, obo_name) in CV_ACC.items():
        real_id = name_to_id.get(obo_name, fallback_id)
        real_name = id_to_name.get(real_id, obo_name)
        acc[key] = (real_id, real_name)
    _OBO_CACHE = {
        "path": str(p), "sha256": sha, "version": ver_m.group(1).strip() if ver_m else "unknown",
        "id_to_name": id_to_name, "name_to_id": name_to_id, "acc": acc,
    }
    return _OBO_CACHE


def _lname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _cv_list(elem: ET.Element) -> List[Dict[str, str]]:
    out = []
    for ch in elem:
        if _lname(ch.tag) == "cvParam":
            out.append(dict(ch.attrib))
    return out


def _find_cv(cvs: List[Dict[str, str]], accession: str) -> Optional[Dict[str, str]]:
    for c in cvs:
        if c.get("accession") == accession:
            return c
    return None


def _pack_floats(values: List[float], bits: int, compress: bool) -> str:
    arr = array.array("d" if bits == 64 else "f", [float(v) for v in values])
    raw = arr.tobytes()
    if sys.byteorder != "little":
        arr.byteswap()
        raw = arr.tobytes()
    if compress:
        raw = zlib.compress(raw, level=6)
    return base64.b64encode(raw).decode("ascii")


def write_mzml(path: str | Path, scans: List[Dict[str, Any]], ms_obo_version: Optional[str] = None) -> Path:
    """Write schema-valid mzML 1.1.1 (non-indexed mzML) using stdlib only.

    Each scan dict: {ms_level (1 or 2), rt_seconds, mz: list, intensity: list,
    polarity: 'positive'|'negative' (default positive), precursor_mz: float (for MS2),
    bits: 64 (default), compress: True (default), centroid: True (default)}.
    """
    cv = load_cv_map()

    def cvname(key: str) -> Tuple[str, str]:
        return cv["acc"][key]

    def cv_el(parent: ET.Element, key: str, value: Optional[str] = None,
              unit: bool = False) -> ET.Element:
        acc, nm = cvname(key)
        attrs = {"cvRef": "MS", "accession": acc, "name": nm}
        if value is not None:
            attrs["value"] = str(value)
        if unit:
            attrs["unitCvRef"] = "UO"
            attrs["unitAccession"] = "UO:0000010"
            attrs["unitName"] = "second"
        return ET.SubElement(parent, "cvParam", attrs)

    ET.register_namespace("", MZML_NS)
    root = ET.Element("mzML", {
        "xmlns": MZML_NS,
        "id": "tanli-synthetic-mzML",
        "version": "1.1.1",
    })
    cvlist = ET.SubElement(root, "cvList", {"count": "2"})
    ET.SubElement(cvlist, "cv", {
        "id": "MS", "fullName": "Proteomics Standards Initiative Mass Spectrometry Ontology",
        "version": str(ms_obo_version or cv.get("version") or "4.2.24"),
        "URI": "https://raw.githubusercontent.com/HUPO-PSI/psi-ms-CV/master/psi-ms.obo",
    })
    ET.SubElement(cvlist, "cv", {
        "id": "UO", "fullName": "Unit Ontology", "version": "1.0.0",
        "URI": "http://www.obolibrary.org/obo/uo.owl",
    })

    fd = ET.SubElement(root, "fileDescription")
    fc = ET.SubElement(fd, "fileContent")
    cv_el(fc, "MS1 spectrum")
    cv_el(fc, "MSn spectrum")
    sfl = ET.SubElement(fd, "sourceFileList", {"count": "1"})
    sf = ET.SubElement(sfl, "sourceFile", {
        "id": "SF1", "name": Path(path).name, "location": Path(path).resolve().as_uri(),
    })
    cv_el(sf, "mzML format")

    swl = ET.SubElement(root, "softwareList", {"count": "1"})
    sw = ET.SubElement(swl, "software", {"id": "SW1", "version": "1.0.0"})
    ET.SubElement(sw, "userParam", {"name": "generator", "value": "tanli-preset-analyst stdlib mzML writer"})

    icl = ET.SubElement(root, "instrumentConfigurationList", {"count": "1"})
    ic = ET.SubElement(icl, "instrumentConfiguration", {"id": "IC1"})
    cl = ET.SubElement(ic, "componentList", {"count": "3"})
    src_c = ET.SubElement(cl, "source", {"order": "1"})
    cv_el(src_c, "electrospray ionization")
    ana_c = ET.SubElement(cl, "analyzer", {"order": "2"})
    cv_el(ana_c, "orbitrap")
    det_c = ET.SubElement(cl, "detector", {"order": "3"})
    cv_el(det_c, "electron multiplier")

    dpl = ET.SubElement(root, "dataProcessingList", {"count": "1"})
    dp = ET.SubElement(dpl, "dataProcessing", {"id": "DP1"})
    pm = ET.SubElement(dp, "processingMethod", {"order": "1", "softwareRef": "SW1"})
    ET.SubElement(pm, "userParam", {"name": "processing", "value": "centroided spectra synthesis"})

    run = ET.SubElement(root, "run", {
        "id": "RUN1", "defaultInstrumentConfigurationRef": "IC1", "defaultSourceFileRef": "SF1",
    })
    sl = ET.SubElement(run, "spectrumList", {
        "count": str(len(scans)), "defaultDataProcessingRef": "DP1",
    })

    for idx, sc in enumerate(scans):
        mz = [float(v) for v in sc.get("mz", [])]
        inten = [float(v) for v in sc.get("intensity", [])]
        if len(mz) != len(inten):
            raise ValueError("m/z and intensity arrays must have equal length when writing mzML")
        n = len(mz)
        ms_level = int(sc.get("ms_level", 1))
        rt = float(sc.get("rt_seconds", 0.0))
        bits = int(sc.get("bits", 64))
        comp = bool(sc.get("compress", True))
        centroid = bool(sc.get("centroid", True))
        pol = sc.get("polarity", "positive")

        spec = ET.SubElement(sl, "spectrum", {
            "id": f"controllerType=0 controllerNumber=1 scan={idx + 1}",
            "index": str(idx), "defaultArrayLength": str(n),
        })
        cv_el(spec, "ms level", str(ms_level))
        cv_el(spec, "centroid spectrum" if centroid else "profile spectrum")
        cv_el(spec, "positive polarity acquisition" if pol == "positive" else "negative polarity acquisition")
        tic = float(sc["tic"]) if "tic" in sc and sc["tic"] is not None else sum(inten)
        cv_el(spec, "total ion current", repr(tic))
        if n > 0:
            bpi = max(inten)
            bmz = mz[inten.index(bpi)]
            cv_el(spec, "base peak intensity", repr(bpi))
            cv_el(spec, "base peak m/z", repr(bmz))

        scan_list = ET.SubElement(spec, "scanList", {"count": "1"})
        scan_el = ET.SubElement(scan_list, "scan", {"instrumentConfigurationRef": "IC1"})
        cv_el(scan_el, "scan start time", repr(rt), unit=True)

        if ms_level >= 2:
            pl = ET.SubElement(spec, "precursorList", {"count": "1"})
            pr = ET.SubElement(pl, "precursor", {})
            sil = ET.SubElement(pr, "selectedIonList", {"count": "1"})
            si = ET.SubElement(sil, "selectedIon")
            pmz = sc.get("precursor_mz")
            if pmz is None and mz:
                pmz = mz[max(range(len(inten)), key=lambda i: inten[i])]
            cv_el(si, "selected ion m/z", repr(float(pmz or 0.0)))
            act = ET.SubElement(pr, "activation")
            cv_el(act, "collision-induced dissociation")

        bdal = ET.SubElement(spec, "binaryDataArrayList", {"count": "2"})
        for arr_key, arr_vals in (("m/z array", mz), ("intensity array", inten)):
            bda = ET.SubElement(bdal, "binaryDataArray", {"encodedLength": str(len(_pack_floats(arr_vals, bits, comp)))})
            cv_el(bda, "64-bit float" if bits == 64 else "32-bit float")
            cv_el(bda, "zlib compression" if comp else "no compression")
            cv_el(bda, arr_key)
            bin_el = ET.SubElement(bda, "binary")
            bin_el.text = _pack_floats(arr_vals, bits, comp)

    ET.indent(root, space="  ")
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(str(out), encoding="utf-8", xml_declaration=True)
    return out


def decode_binary_array(bda: ET.Element) -> Tuple[str, List[float], bool]:
    cvs = _cv_list(bda)
    accs = {c.get("accession") for c in cvs}
    is_mz = "MS:1000514" in accs
    is_int = "MS:1000515" in accs
    kind = "mz" if is_mz else ("intensity" if is_int else "other")

    is_zlib = "MS:1000574" in accs
    no_comp = "MS:1000576" in accs
    if not is_zlib and not no_comp:
        raise PluginError("MZML_UNKNOWN_COMPRESSION", "binaryDataArray lacks recognized compression CV (neither zlib nor no compression)")

    is_64 = "MS:1000523" in accs
    is_32 = "MS:1000521" in accs
    if is_64 == is_32:
        raise PluginError("MZML_AMBIGUOUS_FLOAT_TYPE", "binaryDataArray must specify exactly one float precision CV")

    binary_el = None
    for ch in bda:
        if _lname(ch.tag) == "binary":
            binary_el = ch
            break
    if binary_el is None or not (binary_el.text or "").strip():
        payload = b"" if (binary_el is not None and binary_el.text is None) else b""
        if binary_el is not None and not (binary_el.text or "").strip() and len(binary_el) == 0:
            raw_comp = b""
        else:
            raise PluginError("MZML_MISSING_BINARY_TEXT", "binary element missing")
    else:
        txt = "".join((binary_el.text or "").split())
        try:
            raw_comp = base64.b64decode(txt.encode("ascii"), validate=True)
        except Exception as exc:
            raise PluginError("MZML_BASE64_CORRUPT", f"invalid base64 in binaryDataArray: {exc}")

    if is_zlib:
        try:
            raw = zlib.decompress(raw_comp)
        except Exception as exc:
            raise PluginError("MZML_ZLIB_CORRUPT", f"zlib decompression failed: {exc}")
    else:
        raw = raw_comp

    fmt = "<d" if is_64 else "<f"
    sz = struct.calcsize(fmt)
    if len(raw) % sz != 0:
        raise PluginError("MZML_BYTE_LENGTH_INVALID", f"decoded byte length {len(raw)} not multiple of {sz}")
    count = len(raw) // sz
    vals = list(struct.unpack("<" + ("d" if is_64 else "f") * count, raw)) if count else []
    if any(not math.isfinite(v) for v in vals):
        raise PluginError("MZML_NONFINITE_ARRAY_VALUES", "decoded binary array contains NaN/Inf")
    return kind, vals, is_zlib


def parse_mzml(path: str | Path) -> Dict[str, Any]:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(str(p))
    file_sha = hashlib.sha256(p.read_bytes()).hexdigest()

    # Validate XML well-formedness first with iterparse (also blocks DTD entity expansion? stdlib ET blocks external entities by default in Python 3.8+)
    header_attrs = {}
    file_content_cvs: List[str] = []
    cv_list_versions: Dict[str, str] = {}
    spectra_info: List[Dict[str, Any]] = []

    # First pass header metadata (iterparse until spectrumList start or root end to capture cvList and fileDescription)
    for event, elem in ET.iterparse(str(p), events=("start", "end")):
        ln = _lname(elem.tag)
        if event == "start" and ln in ("mzML", "indexedmzML"):
            header_attrs = dict(elem.attrib)
        if event == "end" and ln == "cv":
            cv_list_versions[elem.attrib.get("id", "")] = elem.attrib.get("version", "")
        if event == "end" and ln == "fileContent":
            file_content_cvs = [c.attrib.get("accession", "") for c in elem if _lname(c.tag) == "cvParam"]
        if event == "start" and ln == "spectrumList":
            # Don't clear parent before we process children via second pass
            break
        if event == "end" and ln in ("cv", "fileContent"):
            elem.clear()

    for event, elem in ET.iterparse(str(p), events=("end",)):
        if _lname(elem.tag) != "spectrum":
            continue
        attrs = dict(elem.attrib)
        spec_cvs = _cv_list(elem)
        ms_level_cv = _find_cv(spec_cvs, "MS:1000511")
        ms_level = int(ms_level_cv.get("value")) if ms_level_cv is not None and ms_level_cv.get("value") is not None else None
        centroid = _find_cv(spec_cvs, "MS:1000127") is not None
        profile = _find_cv(spec_cvs, "MS:1000128") is not None
        pol_pos = _find_cv(spec_cvs, "MS:1000077") is not None
        pol_neg = _find_cv(spec_cvs, "MS:1000076") is not None
        tic_cv = _find_cv(spec_cvs, "MS:1000285")
        tic_cv_val = float(tic_cv["value"]) if tic_cv is not None and tic_cv.get("value") not in (None, "") else None

        rt_sec = None
        rt_raw_unit = None
        precursor_mz = None
        mz_arr: List[float] = []
        int_arr: List[float] = []
        array_lengths_mismatch = False
        bda_count = 0

        for ch in elem:
            cln = _lname(ch.tag)
            if cln == "scanList":
                for sc in ch:
                    if _lname(sc.tag) == "scan":
                        scv = _cv_list(sc)
                        obo_now = load_cv_map()
                        sst_acc = obo_now["name_to_id"].get("scan start time", "MS:1000016")
                        rcv = _find_cv(scv, sst_acc) or _find_cv(scv, "MS:1000016") or _find_cv(scv, "MS:1000894")
                        if rcv is not None and rcv.get("value") not in (None, ""):
                            rt_val = float(rcv["value"])
                            ua = rcv.get("unitAccession")
                            rt_raw_unit = ua
                            if ua in (None, "UO:0000010", "MS:1000038"):
                                rt_sec = rt_val
                            elif ua == "UO:0000031":
                                rt_sec = rt_val * 60.0
                            else:
                                rt_sec = rt_val
            elif cln == "precursorList":
                for pr in ch:
                    if _lname(pr.tag) == "precursor":
                        for sub in pr.iter():
                            if _lname(sub.tag) == "cvParam" and sub.attrib.get("accession") == "MS:1000744":
                                if sub.attrib.get("value") not in (None, ""):
                                    precursor_mz = float(sub.attrib["value"])
            elif cln == "binaryDataArrayList":
                for bda in ch:
                    if _lname(bda.tag) == "binaryDataArray":
                        bda_count += 1
                        kind, vals, _z = decode_binary_array(bda)
                        if kind == "mz":
                            mz_arr = vals
                        elif kind == "intensity":
                            int_arr = vals

        if len(mz_arr) != len(int_arr):
            array_lengths_mismatch = True
        default_len = int(attrs.get("defaultArrayLength", len(mz_arr)))
        if default_len != len(mz_arr) and len(mz_arr) == len(int_arr):
            array_lengths_mismatch = True

        tic_recomputed = float(sum(int_arr)) if int_arr and not array_lengths_mismatch else None
        bpc = float(max(int_arr)) if int_arr and not array_lengths_mismatch else None
        tic_rel_diff = None
        if tic_cv_val is not None and tic_recomputed is not None and tic_cv_val > 0:
            tic_rel_diff = abs(tic_recomputed - tic_cv_val) / tic_cv_val

        spectra_info.append({
            "id": attrs.get("id", ""),
            "index": int(attrs.get("index", len(spectra_info))),
            "ms_level": ms_level,
            "rt_seconds": rt_sec,
            "polarity": "positive" if pol_pos else ("negative" if pol_neg else "unknown"),
            "centroid_cv": centroid,
            "profile_cv": profile,
            "centroid_profile_conflict": bool(centroid and profile),
            "tic_cv_value": tic_cv_val,
            "tic_recomputed": tic_recomputed,
            "tic_rel_diff": tic_rel_diff,
            "bpc": bpc,
            "n_peaks": len(mz_arr) if not array_lengths_mismatch else None,
            "precursor_mz": precursor_mz if ms_level and ms_level >= 2 else None,
            "array_length_mismatch": array_lengths_mismatch,
            "binary_array_count": bda_count,
        })
        elem.clear()

    ms1 = [s for s in spectra_info if s["ms_level"] == 1]
    ms2 = [s for s in spectra_info if s["ms_level"] == 2 and s["ms_level"] is not None]
    rts = [s["rt_seconds"] for s in spectra_info if s["rt_seconds"] is not None]
    rt_min = min(rts) if rts else None
    rt_max = max(rts) if rts else None
    duration_sec = (rt_max - rt_min) if (rt_min is not None and rt_max is not None) else None

    return {
        "file_path": str(p.resolve()),
        "file_sha256": file_sha,
        "file_size_bytes": p.stat().st_size,
        "mzml_version_attr": header_attrs.get("version"),
        "cv_list_versions": cv_list_versions,
        "file_content_cvs": file_content_cvs,
        "n_spectra_total": len(spectra_info),
        "n_ms1": len(ms1),
        "n_ms2": len(ms2),
        "rt_min_seconds": rt_min,
        "rt_max_seconds": rt_max,
        "chromatographic_duration_seconds": duration_sec,
        "tic_cv_mismatches_count": sum(1 for s in spectra_info if s["tic_rel_diff"] is not None and s["tic_rel_diff"] > 1e-4),
        "centroid_profile_conflicts": sum(1 for s in spectra_info if s["centroid_profile_conflict"]),
        "array_length_mismatches": sum(1 for s in spectra_info if s["array_length_mismatch"]),
        "polarity_counts": {
            "positive": sum(1 for s in spectra_info if s["polarity"] == "positive"),
            "negative": sum(1 for s in spectra_info if s["polarity"] == "negative"),
            "unknown": sum(1 for s in spectra_info if s["polarity"] == "unknown"),
        },
        "ms2_precursor_mz_min": min((s["precursor_mz"] for s in ms2 if s["precursor_mz"] is not None), default=None),
        "ms2_precursor_mz_max": max((s["precursor_mz"] for s in ms2 if s["precursor_mz"] is not None), default=None),
        "bpc_median_ms1": float(sorted(s["bpc"] for s in ms1 if s["bpc"] is not None)[len([s for s in ms1 if s["bpc"] is not None]) // 2]) if any(s["bpc"] is not None for s in ms1) else None,
        "tic_ms1_total": float(sum(s["tic_recomputed"] or 0.0 for s in ms1)),
        "spectra": spectra_info,
    }


def validate_mzml_xsd(mzml_path: str | Path, xsd_path: Optional[str] = None) -> Dict[str, Any]:
    try:
        from lxml import etree
    except ImportError:
        return {"status": "NOT_EVALUABLE", "reason_code": "LXML_NOT_AVAILABLE", "passed": False}
    xp = Path(xsd_path or (_XSD_CACHE_DIR / "mzml_xsd" / "mzML1.1.1.xsd"))
    if not xp.is_file():
        return {"status": "NOT_EVALUABLE", "reason_code": "LOCAL_XSD_CACHE_MISSING", "passed": False}
    try:
        schema = etree.XMLSchema(etree.parse(str(xp)))
        doc = etree.parse(str(mzml_path))
        ok = schema.validate(doc)
        errs = [str(e)[:300] for e in schema.error_log[:10]]
        return {"status": "PASS" if ok else "FAIL", "passed": bool(ok), "xsd_path": str(xp), "error_count": len(schema.error_log), "errors_preview": errs}
    except Exception as exc:
        return {"status": "FAIL", "passed": False, "error": str(exc)[:400]}
