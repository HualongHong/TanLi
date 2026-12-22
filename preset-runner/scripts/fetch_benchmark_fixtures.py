#!/usr/bin/env python3
"""Fetch public test fixtures and reference assets (explicit online setup stage only).

Outputs either outside the repository ($HOME/.cache/tanli-preset-analyst) or into
preset-runner/tests/fixtures/*.json (small, SHA-256 recorded, license bundled).
Never reads .env or uses paid APIs. Imports are side-effect free.
"""
from __future__ import annotations

import base64
import concurrent.futures
import csv
import gzip
import hashlib
import io
import json
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

HOME = Path.home()
DATA_HOME = HOME / ".local/share/tanli-preset-analyst"
CACHE_HOME = HOME / ".cache/tanli-preset-analyst"
SILVA_DIR = CACHE_HOME / "silva"
DL_DIR = CACHE_HOME / "downloads"
GNUPGHOME_SILVA = DATA_HOME / "gnupg-silva"
VENV_PYTHON = DATA_HOME / "venvs" / "py312" / "bin" / "python"

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_JSON = REPO_ROOT / "preset-runner" / "tests" / "fixtures" / "q2_dada2_paired_fixture.json"

Q2_DADA2_COMMIT = "8bbf5158d6c71b37b57a0e1f6e2b1cb69b9e96d7"
Q2_DADA2_RAW = f"https://raw.githubusercontent.com/qiime2/q2-dada2/{Q2_DADA2_COMMIT}/"
Q2_DADA2_SEQ_DIR = "q2_dada2/tests/data/sample_seqs_paired"
Q2_DADA2_EXPECTED_DIR = "q2_dada2/tests/data/expected"

SILVA_BASE = "https://www.arb-silva.de/fileadmin/silva_databases/current/QIIME2/2026.7/SSU/V4-515f-806r/uniform/"
SILVA_QZA_NAME = "SILVA_144_SSURef_NR99_uniform_classifier_V4-515f-806r.qza"
SILVA_QZA_EXPECTED_SIZE = 79326205
SILVA_QZA_EXPECTED_MD5 = "683a71dcd81ce90d724add22d2ad4d0f"
SILVA_DOI = "10.82364/144/SSU/Ref-NR99/QIIME2/2026.7/V4-515f-806r/uniform"
SILVA_DOC_URL = "https://www.arb-silva.de/documentation/classifiers/qiime-2"

EPA6020B_URL = "https://www.epa.gov/sites/default/files/2015-12/documents/6020b.pdf"

UA = {"User-Agent": "TanLi-Preset-Analyst-FixtureFetch/0.1"}


def log(msg: str) -> None:
    print(f"[fetch_fixtures {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def candidate_urls(url: str) -> list[str]:
    m = re.match(r"^https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.+)$", url)
    if m:
        org, repo, ref, rest = m.groups()
        return [
            f"https://fastly.jsdelivr.net/gh/{org}/{repo}@{ref}/{rest}",
            f"https://cdn.jsdelivr.net/gh/{org}/{repo}@{ref}/{rest}",
            url,
        ]
    return [url]


def curl_get_bytes(url: str, timeout: int = 90) -> bytes:
    proc = subprocess.run(
        ["curl", "-fsSL", "--connect-timeout", "10", "--max-time", str(timeout),
         "--speed-limit", "10240", "--speed-time", "25", "-A", UA["User-Agent"], url],
        capture_output=True, timeout=timeout + 20, check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"curl rc={proc.returncode}: {proc.stderr.decode('utf-8', errors='replace')[-200:]}")
    return proc.stdout


def fetch_bytes(url: str, retries: int = 4, timeout: int = 90) -> bytes:
    urls = candidate_urls(url)
    last = None
    for attempt in range(1, retries + 1):
        for u in urls:
            try:
                return curl_get_bytes(u, timeout=min(timeout, 90) if u != url or len(urls) == 1 else 15)
            except Exception as exc:
                last = exc
                log(f"fetch {u} attempt {attempt}/{retries} failed: {str(exc)[-160:]}")
        time.sleep(min(10, attempt * 2))
    raise RuntimeError(f"failed to fetch {url} from all mirrors after {retries} rounds: {last}")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch_to_cache(url: str, dest: Path, expected_size: int | None = None, expected_md5: str | None = None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        if expected_size is None or dest.stat().st_size == expected_size:
            if expected_md5 is None or hashlib.md5(dest.read_bytes()).hexdigest() == expected_md5:
                log(f"cached {dest} ({dest.stat().st_size} B)")
                return dest
    tmp = dest.with_name(dest.name + ".part")
    if tmp.exists():
        tmp.unlink()
    run_cmd_curl_stream(url, tmp, max_time=900)
    size = tmp.stat().st_size
    if expected_size is not None and size != expected_size:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"{url} size {size} != expected {expected_size}")
    if expected_md5 is not None:
        md5v = hashlib.md5(tmp.read_bytes()).hexdigest()
        if md5v != expected_md5:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"{url} md5 {md5v} != expected {expected_md5}")
    tmp.replace(dest)
    log(f"saved {dest} ({size} B)")
    return dest


def run_cmd_curl_stream(url: str, dest: Path, max_time: int = 600) -> None:
    proc = subprocess.run(
        ["curl", "-fL", "-sS", "--connect-timeout", "15", "--max-time", str(max_time),
         "--speed-limit", "10240", "--speed-time", "30", "--retry", "2",
         "-A", UA["User-Agent"], "-o", str(dest), url],
        capture_output=True, timeout=max_time + 60, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"curl stream failed rc={proc.returncode}: {proc.stderr.decode('utf-8', errors='replace')[-300:]}")


def setup_isolated_gnupg() -> str:
    if GNUPGHOME_SILVA.exists():
        GNUPGHOME_SILVA.chmod(0o700)
    else:
        GNUPGHOME_SILVA.mkdir(parents=True, mode=0o700)
        GNUPGHOME_SILVA.chmod(0o700)
    gpg_conf = GNUPGHOME_SILVA / "gpg.conf"
    gpg_conf.write_text("no-auto-key-retrieve\nkeyserver hkps://127.0.0.1:9\n", encoding="utf-8")
    return str(GNUPGHOME_SILVA)


def fetch_large_parallel_ranges(url: str, dest: Path, total_size: int, expected_md5: str,
                                n_chunks: int = 48, workers: int = 24) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size == total_size and hashlib.md5(dest.read_bytes()).hexdigest() == expected_md5:
        log(f"reusing already verified SILVA file {dest}")
        return dest
    chunk_dir = dest.parent / (".chunks_" + dest.name)
    chunk_dir.mkdir(parents=True, exist_ok=True)
    bounds = []
    step = total_size // n_chunks
    for i in range(n_chunks):
        s = i * step
        e = (total_size - 1) if i == n_chunks - 1 else ((i + 1) * step - 1)
        bounds.append((i, s, e))

    def fetch_chunk(spec):
        i, s, e = spec
        want = e - s + 1
        final_part = chunk_dir / ("chunk_%03d.done" % i)
        tmp = chunk_dir / ("chunk_%03d.part" % i)
        if final_part.is_file() and final_part.stat().st_size == want:
            return i, final_part
        for attempt in range(1, 9):
            tmp.unlink(missing_ok=True)
            proc = subprocess.run(
                ["curl", "-fsSL", "--connect-timeout", "10", "--max-time", "600",
                 "--speed-limit", "2048", "--speed-time", "45",
                 "-r", "%d-%d" % (s, e), "-o", str(tmp), url],
                capture_output=True, timeout=660, check=False,
            )
            if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size == want:
                tmp.replace(final_part)
                log(f"chunk {i+1}/{n_chunks} complete ({want} B, attempt {attempt})")
                return i, final_part
            log(f"chunk {i} attempt {attempt} failed rc={proc.returncode} size={tmp.stat().st_size if tmp.is_file() else 0} want={want}")
            time.sleep(min(15, attempt * 2))
        raise RuntimeError(f"chunk {i} failed after retries")

    completed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_chunk, b): b[0] for b in bounds}
        for fut in concurrent.futures.as_completed(futs):
            completed.append(fut.result()[0])
    log(f"all {len(completed)}/{n_chunks} chunks downloaded; assembling and verifying MD5/SHA-256")

    tmp_out = dest.with_name(dest.name + ".assembling.part")
    with tmp_out.open("wb") as out:
        for i in range(n_chunks):
            p = chunk_dir / ("chunk_%03d.done" % i)
            out.write(p.read_bytes())
    size_got = tmp_out.stat().st_size
    md5_got = hashlib.md5(tmp_out.read_bytes()).hexdigest()
    sha_got = sha256_bytes(tmp_out.read_bytes())
    if size_got != total_size or md5_got != expected_md5:
        raise RuntimeError(f"assembled file verification failed: size={size_got}, md5={md5_got}")
    tmp_out.replace(dest)
    (SILVA_DIR / "silva_sha256_verified.txt").write_text(sha_got + "  " + dest.name + "\n", encoding="utf-8")
    return dest


def clean_pgp_armor_from_html(html_bytes: bytes) -> bytes:
    import html as _html
    txt = html_bytes.decode("utf-8", errors="replace")
    m = re.search(r"-----BEGIN PGP PUBLIC KEY BLOCK-----.*?-----END PGP PUBLIC KEY BLOCK-----", txt, re.S)
    if not m:
        raise RuntimeError("PGP PUBLIC KEY BLOCK not found in input")
    seg = m.group(0)
    seg = re.sub(r"<br\s*/?>", "\n", seg, flags=re.I)
    seg = re.sub(r"</?(?:pre|p|div|code)[^>]*>", "\n", seg, flags=re.I)
    seg = re.sub(r"<[^>]+>", "", seg)
    seg = _html.unescape(seg).replace("\xa0", "")
    lines = [l.strip() for l in seg.splitlines() if l.strip()]
    assert lines[0] == "-----BEGIN PGP PUBLIC KEY BLOCK-----" and lines[-1] == "-----END PGP PUBLIC KEY BLOCK-----"
    b64_parts = []
    crc = None
    for l in lines[1:-1]:
        if l.startswith("="):
            crc = l[1:]
        else:
            b64_parts.append(l)
    b64 = "".join(b64_parts)
    b64_lines = [b64[i:i + 64] for i in range(0, len(b64), 64)]
    armor = "\n".join(["-----BEGIN PGP PUBLIC KEY BLOCK-----", ""] + b64_lines + (["=" + crc] if crc else []) + ["-----END PGP PUBLIC KEY BLOCK-----", ""])
    return armor.encode("ascii")


def fetch_silva() -> dict:
    qza_path = fetch_large_parallel_ranges(
        SILVA_BASE + SILVA_QZA_NAME, SILVA_DIR / SILVA_QZA_NAME,
        SILVA_QZA_EXPECTED_SIZE, SILVA_QZA_EXPECTED_MD5, n_chunks=48, workers=24,
    )
    md5_text = fetch_bytes(SILVA_BASE + SILVA_QZA_NAME + ".md5").decode("utf-8").strip()
    md5_expected_from_sidecar = md5_text.split()[0]
    md5_actual = hashlib.md5(qza_path.read_bytes()).hexdigest()
    if md5_actual != md5_expected_from_sidecar or md5_actual != SILVA_QZA_EXPECTED_MD5:
        raise RuntimeError(f"SILVA MD5 mismatch: actual={md5_actual}, sidecar={md5_expected_from_sidecar}")

    doi_text = fetch_bytes(SILVA_BASE + SILVA_QZA_NAME + ".doi").decode("utf-8").strip()
    (SILVA_DIR / f"{SILVA_QZA_NAME}.md5").write_text(md5_text + "\n", encoding="utf-8")
    (SILVA_DIR / f"{SILVA_QZA_NAME}.doi").write_text(doi_text + "\n", encoding="utf-8")
    readme_bytes = fetch_bytes(SILVA_BASE + "README")
    (SILVA_DIR / "README").write_bytes(readme_bytes)
    sha256_actual = sha256_bytes(qza_path.read_bytes())

    key_path = SILVA_DIR / "silva_public_key.asc"
    html_bytes = fetch_bytes(SILVA_DOC_URL, retries=4, timeout=60)
    pubkey_pem = clean_pgp_armor_from_html(html_bytes)
    pubkey_source = SILVA_DOC_URL + " (inline PGP PUBLIC KEY BLOCK, HTML tags stripped)"
    key_path = SILVA_DIR / "silva_public_key.asc"
    key_path.write_bytes(pubkey_pem)
    homedir = setup_isolated_gnupg()
    env = {"PATH": "/usr/bin:/bin", "HOME": str(HOME), "GNUPGHOME": homedir, "LC_ALL": "C"}
    subprocess.run(["/usr/bin/gpg", "--batch", "--homedir", homedir, "--import", str(key_path)],
                   env=env, check=True, capture_output=True, timeout=60)
    listing = subprocess.run(["/usr/bin/gpg", "--batch", "--homedir", homedir, "--list-keys", "--with-colons"],
                             env=env, check=True, capture_output=True, text=True, timeout=60).stdout
    fprs = [line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr:")]
    keyids = [line.split(":")[4] for line in listing.splitlines() if line.startswith("pub:")]
    info = {
        "classifier_path": str(qza_path),
        "source_url": SILVA_BASE + SILVA_QZA_NAME,
        "size_bytes": qza_path.stat().st_size,
        "sha256": sha256_actual,
        "md5": md5_actual,
        "md5_sidecar": md5_text,
        "doi": doi_text,
        "expected_doi": SILVA_DOI,
        "readme_sha256": sha256_bytes(readme_bytes),
        "primers_declared": "GTGYCAGCMGCCGCGGTAA-GGACTACNVGGGTWTCTAAT",
        "region": "V4-515f-806r",
        "training_qiime_version_readme": "2026.7.0",
        "public_key_path": str(key_path),
        "public_key_sha256": sha256_bytes(pubkey_pem),
        "public_key_source": pubkey_source,
        "gnupg_home": homedir,
        "gpg_fingerprints": fprs,
        "gpg_keyids": keyids,
        "signature_name_expected": "SILVA-Pipeline-Official",
        "qiime_signature_verified": False,
    }
    (SILVA_DIR / "silva_asset_info.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log(f"SILVA cached & MD5 verified, GPG key imported (fingerprints={fprs}, source={pubkey_source})")
    return info


def fetch_q2_dada2_fixture() -> dict:
    log("fetching q2-dada2 official paired fixture files from raw.githubusercontent.com (no GitHub API quota)...")
    manifest_text = fetch_bytes(Q2_DADA2_RAW + f"{Q2_DADA2_SEQ_DIR}/MANIFEST").decode("utf-8")
    rows = list(csv.DictReader(io.StringIO(manifest_text)))
    if not rows or list(rows[0].keys()) != ["sample-id", "filename", "direction"]:
        raise RuntimeError(f"unexpected MANIFEST header: {rows[:1]}")

    seq_files = [r["filename"] for r in rows]
    text_relpaths = [
        "LICENSE",
        f"{Q2_DADA2_SEQ_DIR}/MANIFEST",
        f"{Q2_DADA2_SEQ_DIR}/metadata.yml",
        f"{Q2_DADA2_EXPECTED_DIR}/paired-default-stats.tsv",
        f"{Q2_DADA2_EXPECTED_DIR}/paired-default.tsv",
        f"{Q2_DADA2_EXPECTED_DIR}/paired-default.fasta",
    ]
    all_binary = [(fn, f"{Q2_DADA2_SEQ_DIR}/{fn}") for fn in seq_files]

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        bin_futs = {ex.submit(fetch_bytes, Q2_DADA2_RAW + rel, 6, 120): (fn, rel) for fn, rel in all_binary}
        txt_futs = {ex.submit(fetch_bytes, Q2_DADA2_RAW + rel, 6, 120): rel for rel in text_relpaths}
        fastqs = {}
        for fut in concurrent.futures.as_completed(bin_futs):
            fn, rel = bin_futs[fut]
            raw = fut.result()
            try:
                decompressed = gzip.decompress(raw).decode("utf-8")
            except Exception as exc:
                raise RuntimeError(f"downloaded fastq.gz not valid gzip ({fn}): {exc}")
            fastqs[fn] = {
                "relative_path": rel,
                "source_url": Q2_DADA2_RAW + rel,
                "sha256": sha256_bytes(raw),
                "size_bytes": len(raw),
                "base64_gz": base64.b64encode(raw).decode("ascii"),
                "decompressed_sha256": sha256_bytes(decompressed.encode("utf-8")),
            }
        texts = {}
        for fut in concurrent.futures.as_completed(txt_futs):
            rel = txt_futs[fut]
            raw = fut.result()
            texts[rel] = {
                "source_url": Q2_DADA2_RAW + rel,
                "sha256": sha256_bytes(raw),
                "size_bytes": len(raw),
                "text": raw.decode("utf-8"),
            }

    license_text = texts["LICENSE"]["text"]
    if "Redistribution" not in license_text or "3" not in license_text:
        raise RuntimeError("LICENSE does not look like BSD-3-Clause text")

    pairs = {}
    for r in rows:
        sid = r["sample-id"]
        pairs.setdefault(sid, {})[r["direction"]] = r["filename"]
    for sid, d in pairs.items():
        if set(d) != {"forward", "reverse"}:
            raise RuntimeError(f"sample {sid} missing forward/reverse in upstream MANIFEST")

    payload = {
        "fixture_id": "q2_dada2_upstream_sample_seqs_paired_v1",
        "upstream_repo": "https://github.com/qiime2/q2-dada2",
        "upstream_commit": Q2_DADA2_COMMIT,
        "license_spdx": "BSD-3-Clause",
        "license_text": license_text,
        "upstream_manifest_csv": manifest_text,
        "upstream_metadata_yml": texts[f"{Q2_DADA2_SEQ_DIR}/metadata.yml"]["text"],
        "expected_stats_tsv": texts[f"{Q2_DADA2_EXPECTED_DIR}/paired-default-stats.tsv"]["text"],
        "expected_table_tsv": texts[f"{Q2_DADA2_EXPECTED_DIR}/paired-default.tsv"]["text"],
        "expected_fasta": texts[f"{Q2_DADA2_EXPECTED_DIR}/paired-default.fasta"]["text"],
        "file_hashes": {k: v["sha256"] for k, v in sorted(fastqs.items())},
        "source_urls": {k: v["source_url"] for k, v in sorted(fastqs.items())},
        "fastq_gz_files": {k: v for k, v in sorted(fastqs.items())},
        "upstream_text_files": texts,
        "expected_sample_pairs": pairs,
        "notes": (
            "Official q2-dada2 paired-end test fixture. Reads are 151 bp and already primer-free; "
            "MANIFEST is authoritative for R1/R2 pairing (numeric middle indices differ between R1 and R2). "
            "Decode base64_gz into a temp directory and verify each sha256 before use."
        ),
    }
    canon = json.dumps({k: payload[k] for k in ("file_hashes", "upstream_manifest_csv", "expected_stats_tsv", "expected_table_tsv")}, sort_keys=True, separators=(",", ":"))
    payload["canonical_truth_sha256"] = sha256_bytes(canon.encode("utf-8"))
    # Semantic self-consistency checks on upstream expected truth (independent of CDN transport)
    tsv_lines = [l for l in payload["expected_table_tsv"].splitlines() if l.strip() and not l.startswith("# Constructed")]
    header_cols = tsv_lines[0].split("\t")
    n_sample_cols = len(header_cols) - 1
    feat_rows = tsv_lines[1:]
    total_counts = sum(float(cell) for row in feat_rows for cell in row.split("\t")[1:])
    assert len(feat_rows) == 18, f"expected 18 ASVs in upstream paired-default.tsv, got {len(feat_rows)}"
    assert n_sample_cols == 11, f"expected 11 sample columns, got {n_sample_cols}"
    assert abs(total_counts - 243.0) < 1e-6, f"expected 243 total non-chimeric reads, got {total_counts}"
    st_lines = [l for l in payload["expected_stats_tsv"].splitlines() if l.strip() and not l.startswith("#q2:types")]
    st_hdr = st_lines[0].split("\t")
    nc_idx = st_hdr.index("non-chimeric")
    st_rows = [l.split("\t") for l in st_lines[1:] if not l.startswith("#")]
    assert sum(int(r[nc_idx]) for r in st_rows) == 243
    assert len(st_rows) == 11 and len(pairs) == 11
    for fn, meta in fastqs.items():
        raw_gz = base64.b64decode(meta["base64_gz"])
        assert hashlib.sha256(raw_gz).hexdigest() == meta["sha256"]
        seqs = [l for l in gzip.decompress(raw_gz).decode("utf-8").splitlines()[1::4]]
        if fn.startswith("BLANK"):
            assert len(seqs) == 0, f"{fn} should be empty BLANK"
        else:
            assert len(seqs) == 100, f"{fn} expected 100 reads, got {len(seqs)}"
            assert all(len(s) == 151 for s in seqs), f"{fn} expected 151 bp reads"
    log("upstream fixture semantic self-checks PASSED (18 ASVs, 243 non-chimeric reads, 11 samples, 151bp/100 pairs)")
    FIXTURE_JSON.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    size_kb = FIXTURE_JSON.stat().st_size / 1024
    if FIXTURE_JSON.stat().st_size > 1024 * 1024:
        raise RuntimeError(f"fixture json exceeds 1 MiB: {size_kb:.1f} KB")
    log(f"wrote {FIXTURE_JSON} ({size_kb:.1f} KB, 22 gz files + MANIFEST + expected outputs)")
    return {"path": str(FIXTURE_JSON.relative_to(REPO_ROOT)), "size_bytes": FIXTURE_JSON.stat().st_size,
            "canonical_truth_sha256": payload["canonical_truth_sha256"]}


def fetch_epa_and_ms_standards() -> dict:
    out = {}
    pdf_path = fetch_to_cache(EPA6020B_URL, DL_DIR / "6020b.pdf")
    out["epa6020b_pdf"] = {"path": str(pdf_path), "sha256": sha256_bytes(pdf_path.read_bytes()), "size_bytes": pdf_path.stat().st_size}
    pages_json = DL_DIR / "epa6020b_pages.json"
    py_code = (
        "import json, sys\n"
        "from pypdf import PdfReader\n"
        "r = PdfReader(sys.argv[1])\n"
        "pages = [{'pdf_page_index': i + 1, 'label': r.page_labels[i] if getattr(r, 'page_labels', None) else str(i+1), 'text': p.extract_text() or ''} for i, p in enumerate(r.pages)]\n"
        "open(sys.argv[2], 'w', encoding='utf-8').write(json.dumps(pages, ensure_ascii=False, indent=1))\n"
        "print('pages', len(pages))\n"
    )
    proc = subprocess.run([str(VENV_PYTHON), "-c", py_code, str(pdf_path), str(pages_json)],
                          capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        log(f"pypdf extraction failed: {proc.stderr[-500:]}")
    else:
        log(f"EPA 6020B text extracted: {proc.stdout.strip()}")
    out["epa6020b_pages_json"] = str(pages_json)

    xsd_urls = {
        "mzML1.1.1.xsd": "https://raw.githubusercontent.com/HUPO-PSI/mzML/master/schema/schema_1.1/mzML1.1.1.xsd",
        "mzML1.1.1_idx.xsd": "https://raw.githubusercontent.com/HUPO-PSI/mzML/master/schema/schema_1.1/mzML1.1.1_idx.xsd",
        "mzML1.1.0.xsd": "https://raw.githubusercontent.com/HUPO-PSI/mzML/master/schema/schema_1.1/mzML1.1.0.xsd",
    }
    xsd_dir = DL_DIR / "mzml_xsd"
    xsd_dir.mkdir(parents=True, exist_ok=True)
    out["xsd"] = {}
    for name, url in xsd_urls.items():
        raw = fetch_bytes(url, retries=3, timeout=60)
        (xsd_dir / name).write_bytes(raw)
        out["xsd"][name] = {"sha256": sha256_bytes(raw), "path": str(xsd_dir / name), "source_url": url}

    mzqc_raw = fetch_bytes("https://raw.githubusercontent.com/HUPO-PSI/mzQC/main/schema/mzqc_schema.json", retries=3, timeout=45)
    mzqc_path = DL_DIR / "mzqc_schema.json"
    mzqc_path.write_bytes(mzqc_raw)
    out["mzqc_schema_json"] = {"path": str(mzqc_path), "sha256": sha256_bytes(mzqc_raw)}

    psi_url = "https://raw.githubusercontent.com/HUPO-PSI/psi-ms-CV/master/psi-ms.obo"
    psi_raw = fetch_bytes(psi_url, retries=3, timeout=60)
    psi_path = DL_DIR / "psi-ms.obo"
    psi_path.write_bytes(psi_raw)
    mver = re.search(rb"^data-version: (.+)$", psi_raw, re.M)
    out["psi_ms_obo"] = {
        "path": str(psi_path), "sha256": sha256_bytes(psi_raw), "source_url": psi_url,
        "data_version": mver.group(1).decode("utf-8").strip() if mver else None,
        "qc_metrics_namespace_note": "PSI CV header states MS:4000000-4999999 range is Mass spectrometry quality control metrics (QC namespace unified into MS namespace; no separate qc-cv.obo release artifact in psi-ms-CV).",
        "accession_resolution_rule": "Resolve accession by exact OBO Term name at runtime; never hardcode unverified QC/MS accession numbers.",
    }
    out["qc_cv_obo"] = None

    (DL_DIR / "standards_fetch_manifest.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def verify_silva_signature_with_qiime() -> dict:
    info = json.loads((SILVA_DIR / "silva_asset_info.json").read_text(encoding="utf-8"))
    qiime_prefix = DATA_HOME / "envs" / "qiime2-2026.10"
    qiime_bin = str(qiime_prefix / "bin" / "qiime")
    env = {
        "PATH": f"{qiime_prefix}/bin:/usr/bin:/bin",
        "HOME": str(HOME),
        "CONDA_PREFIX": str(qiime_prefix),
        "GNUPGHOME": info["gnupg_home"],
        "OMP_NUM_THREADS": "4",
        "OPENBLAS_NUM_THREADS": "4",
        "LC_ALL": "C.UTF-8",
    }
    ann = subprocess.run([qiime_bin, "tools", "annotation-list", "--input-path", info["classifier_path"]],
                         env=env, capture_output=True, text=True, timeout=120)
    (SILVA_DIR / "annotation_list.txt").write_text(ann.stdout + "\n" + ann.stderr, encoding="utf-8")
    sig_names = re.findall(r"SILVA[^\s'\"]*Official[^\s'\"]*|[A-Za-z0-9_.-]*Signature[A-Za-z0-9_.-]*|'([^']*Official[^']*)'", ann.stdout)
    name = info.get("signature_name_expected", "SILVA-Pipeline-Official")
    verify = subprocess.run(
        [qiime_bin, "tools", "signature-verify", "--input-path", info["classifier_path"], "--name", name],
        env=env, capture_output=True, text=True, timeout=180,
    )
    info["annotation_list_exit"] = ann.returncode
    info["annotation_list_snippet"] = ann.stdout[:1500] + ann.stderr[:500]
    info["qiime_signature_verify_exit"] = verify.returncode
    info["qiime_signature_verify_stdout"] = verify.stdout[-1000:]
    info["qiime_signature_verify_stderr"] = verify.stderr[-1000:]
    info["qiime_signature_verified"] = (verify.returncode == 0)
    info["signature_name_used"] = name
    (SILVA_DIR / "silva_asset_info.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if verify.returncode != 0:
        raise RuntimeError(f"qiime signature-verify failed: {verify.stdout}\n{verify.stderr}")
    log("QIIME tools signature-verify PASSED for SILVA classifier")
    return info


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", action="append",
                        choices=["silva", "q2dada2", "standards", "verify-signature", "all"],
                        default=None)
    args = parser.parse_args(argv)
    parts = args.part or ["all"]
    summary = {}
    for p in parts:
        if p in ("all", "silva"):
            summary["silva"] = fetch_silva()
        if p in ("all", "q2dada2"):
            summary["q2dada2_fixture"] = fetch_q2_dada2_fixture()
        if p in ("all", "standards"):
            summary["standards"] = fetch_epa_and_ms_standards()
        if p == "verify-signature":
            summary["silva_verified"] = verify_silva_signature_with_qiime()
    summary_path = CACHE_HOME / "fixtures_fetch_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log("done; summary written to " + str(summary_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
