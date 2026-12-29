"""snapshots 单元测试：只增不改（#12 原地修改必被检出）。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from snapshots import SnapshotError, SnapshotStore  # noqa: E402


def test_create_refuse_overwrite_and_verify(tmp_path):
    store = SnapshotStore(tmp_path)
    rec = store.create("snap-1", {"counts": {"a": 1}}, source_state_hash="h1",
                       timepoint=10, created_at="2026-12-29T00:00:00Z")
    assert rec["content_sha256"]
    assert store.verify("snap-1") == []
    with pytest.raises(SnapshotError):
        store.create("snap-1", {"counts": {"a": 2}}, source_state_hash="h1",
                     timepoint=10)


def test_regression_tampered_snapshot_detected(tmp_path):
    """反模式 #12：最终报告计数在 198→200→202 间被悄悄修订。快照原地修改必失败。"""
    store = SnapshotStore(tmp_path)
    store.create("snap-206", {"artifact_count": 504}, source_state_hash="h-final",
                 timepoint=206, created_at="2026-12-29T00:00:00Z")
    p = tmp_path / "snap-206.json"
    import json
    data = json.loads(p.read_text(encoding="utf-8"))
    data["payload"]["artifact_count"] = 501  # 静默修订
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert store.verify("snap-206")  # 非空 = 检出


def test_state_hash_swap_detected(tmp_path):
    store = SnapshotStore(tmp_path)
    store.create("snap-1", {"x": 1}, source_state_hash="h-A", timepoint=5,
                 created_at="2026-12-29T00:00:00Z")
    import json
    p = tmp_path / "snap-1.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data["source_state_hash"] = "h-B"  # 换绑别的状态哈希
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert store.verify("snap-1")


def test_bad_id_rejected(tmp_path):
    store = SnapshotStore(tmp_path)
    with pytest.raises(SnapshotError):
        store.create("../escape", {}, source_state_hash="h", timepoint=1)
