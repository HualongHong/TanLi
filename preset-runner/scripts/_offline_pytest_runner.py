#!/usr/bin/env python3
"""Offline pytest bootstrap: blocks outbound IP sockets BEFORE importing pytest or conftest.

Usage: python3 -B _offline_pytest_runner.py --gnupg-home <dir> --junitxml <path> [pytest args...]
Pure stdlib except pytest itself (provided by the invoking interpreter).
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
from pathlib import Path


def _block_outbound_ip(*args, **kwargs):
    raise AssertionError("OUTBOUND_NETWORK_FORBIDDEN_BY_OFFLINE_BOOTSTRAP")


def _guard_connect(self, address, *args, **kwargs):
    fam = getattr(self, "family", None)
    if fam in (socket.AF_INET, socket.AF_INET6):
        raise AssertionError("OUTBOUND_IP_CONNECT_FORBIDDEN: %r" % (address,))
    return _orig_connect(self, address, *args, **kwargs)


def _guard_connect_ex(self, address, *args, **kwargs):
    fam = getattr(self, "family", None)
    if fam in (socket.AF_INET, socket.AF_INET6):
        raise AssertionError("OUTBOUND_IP_CONNECT_EX_FORBIDDEN: %r" % (address,))
    return _orig_connect_ex(self, address, *args, **kwargs)


_orig_connect = socket.socket.connect
_orig_connect_ex = socket.socket.connect_ex


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gnupg-home", required=True)
    ap.add_argument("--junitxml", default="")
    ap.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = ap.parse_args()

    gpg = Path(args.gnupg_home)
    gpg.mkdir(parents=True, exist_ok=True, mode=0o700)
    cfg = gpg / "gpg.conf"
    existing = cfg.read_text(encoding="utf-8") if cfg.is_file() else ""
    if "no-auto-key-retrieve" not in existing:
        with cfg.open("a", encoding="utf-8") as f:
            f.write("\nno-auto-key-retrieve\n")

    for key in list(os.environ.keys()):
        ku = key.upper()
        if any(tok in ku for tok in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")):
            os.environ.pop(key, None)
        if ku.startswith("PYTHON"):
            os.environ.pop(key, None)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    for pk in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy"):
        os.environ[pk] = "http://127.0.0.1:9"
    for nk in ("no_proxy", "NO_PROXY"):
        os.environ[nk] = ""
    os.environ["GNUPGHOME"] = str(gpg.resolve())
    os.environ["TANLI_OFFLINE_BOOTSTRAP"] = "1"

    socket.socket.connect = _guard_connect  # type: ignore[method-assign]
    socket.socket.connect_ex = _guard_connect_ex  # type: ignore[method-assign]
    socket.create_connection = _block_outbound_ip  # type: ignore[assignment]
    socket.getaddrinfo = _block_outbound_ip  # type: ignore[assignment]

    import pytest

    pargs = list(args.pytest_args)
    if pargs and pargs[0] == "--":
        pargs = pargs[1:]
    if args.junitxml:
        pargs.extend(["--junitxml", args.junitxml, "-p", "no:cacheprovider"])
    return int(pytest.main(pargs))


if __name__ == "__main__":
    sys.exit(main())
