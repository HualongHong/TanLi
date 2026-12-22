from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

import pytest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _block_socket(*args, **kwargs):
    raise AssertionError("OUTBOUND SOCKET FORBIDDEN IN OFFLINE SKILL TESTS")


@pytest.fixture(autouse=True)
def _offline_sandbox(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _block_socket)
    monkeypatch.setattr(socket.socket, "connect_ex", _block_socket)
    monkeypatch.setattr(socket, "getaddrinfo", _block_socket)
    for key in list(os.environ.keys()):
        ku = key.upper()
        if any(tok in ku for tok in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")):
            monkeypatch.delenv(key, raising=False)
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        monkeypatch.setenv(k, "http://127.0.0.1:9")
    for k in ("no_proxy", "NO_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.setenv(k, "")
