"""
ReviewLog 模块单元测试。
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from src.review_log import ReviewLog


def test_init_and_append():
    with tempfile.TemporaryDirectory() as tmp:
        log_path = Path(tmp) / "review-log-test.md"
        log = ReviewLog(log_path, paper_id="test-paper")
        log.init("Test Paper Title", "Water Research", {"author": "tester"})

        log.append_run(
            run_id="v1",
            phase_outputs={
                "阶段一": "初步理解摘要...\n质询记录...",
                "阶段二": "检索式...\n独创性比对...",
            },
            human_decisions=["用户确认检索式覆盖充分"],
            final_report="最终评审报告...",
            ratings={"立题评估": 3, "创新性评估": 3, "行文结构评估": 2, "语言使用评估": 3},
        )

        content = log.read()
        assert "Test Paper Title" in content
        assert "运行 v1" in content
        assert "3/5" in content
        assert "用户确认检索式覆盖充分" in content


def test_compare_versions():
    with tempfile.TemporaryDirectory() as tmp:
        log_path = Path(tmp) / "review-log-test.md"
        log = ReviewLog(log_path)
        log.init("Test", "Journal")

        log.append_run(
            run_id="v1",
            phase_outputs={"阶段一": "..."},
            human_decisions=[],
            ratings={"立题评估": 3, "创新性评估": 3},
        )
        log.append_run(
            run_id="v2",
            phase_outputs={"阶段一": "..."},
            human_decisions=[],
            ratings={"立题评估": 4, "创新性评估": 3},
        )

        summary = log.compare_versions()
        assert any("立题评估" in s for s in summary)
        assert any("提升" in s for s in summary)


def test_compress():
    with tempfile.TemporaryDirectory() as tmp:
        log_path = Path(tmp) / "review-log-test.md"
        log = ReviewLog(log_path)
        log.init("Test", "Journal")

        for i in range(1, 8):
            log.append_run(
                run_id=f"v{i}",
                phase_outputs={"阶段一": f"output {i}" * 100},
                human_decisions=[],
                ratings={"立题评估": 3},
            )

        original_size = log_path.stat().st_size
        log.compress(max_runs=3)
        compressed_size = log_path.stat().st_size

        # 压缩后应保留最近 3 次完整记录，其余被摘要化
        content = log.read()
        assert "历史运行摘要（已压缩）" in content
        assert content.count("运行 v7") >= 1
        # 压缩后文件应更小（或至少不大）
        assert compressed_size <= original_size


def test_atomic_write_leaves_no_tmp_litter():
    with tempfile.TemporaryDirectory() as tmp:
        log_path = Path(tmp) / "review-log-atomic.md"
        log = ReviewLog(log_path, paper_id="atomic-paper")
        log.init("Atomic Title", "Nature")
        for i in range(7):
            log.append_run(run_id=f"v{i+1}", phase_outputs={"阶段一": "产出"},
                           human_decisions=[], ratings={"立题评估": 3})
        log.compress(max_runs=3)
        leftovers = [p for p in Path(tmp).iterdir()
                     if p.name != "review-log-atomic.md"]
        assert leftovers == []
        assert len(log.get_run_ids()) == 7


if __name__ == "__main__":
    test_init_and_append()
    test_compare_versions()
    test_compress()
    test_atomic_write_leaves_no_tmp_litter()
    print("All tests passed.")
