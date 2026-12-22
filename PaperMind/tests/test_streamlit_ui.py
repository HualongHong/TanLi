"""Tests for the Streamlit UI."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Ensure papermind is importable from repo src during tests
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

UI_FILE = REPO_ROOT / "src" / "papermind" / "ui" / "streamlit_app.py"


def test_streamlit_ui_initialization() -> None:
    """The UI should render without errors on first run."""
    at = AppTest.from_file(str(UI_FILE))
    at.run(timeout=30)
    assert not at.exception
    # Sidebar title should be visible
    assert any("PaperMind Suite" in str(el.value) for el in at.title)


def test_create_project_button() -> None:
    """Clicking the initialize button should create a project and show success."""
    at = AppTest.from_file(str(UI_FILE))
    at.run(timeout=30)

    # Fill project name and data path
    at.text_input[0].input("test_ui_project").run(timeout=30)
    at.text_input[1].input(str(REPO_ROOT / "examples" / "demo_project" / "raw_data.csv")).run(timeout=30)

    # Click the "初始化项目" button
    at.button[0].click().run(timeout=30)
    assert not at.exception
    assert any("项目已初始化" in str(el.value) for el in at.success)

    # Tabs should be present
    tabs = [tab.label for tab in at.tabs]
    assert "运行 Agent" in tabs
    assert "项目状态" in tabs
    assert "输出文件" in tabs
