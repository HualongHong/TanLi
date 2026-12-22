#!/usr/bin/env python3
"""为当前本地克隆启用版本控制的 .githooks（只修改 .git/config，不碰远端）。"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOK_FILES = ("pre-commit", "pre-push")


def _git(args: list[str]) -> str:
    proc = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败：{proc.stderr.strip()}")
    return proc.stdout.strip()


def main() -> int:
    try:
        top = Path(_git(["rev-parse", "--show-toplevel"])).resolve()
        if top != ROOT.resolve():
            raise RuntimeError(f"脚本不在目标仓库根目录中运行：{top} != {ROOT}")

        hooks_dir = ROOT / ".githooks"
        for name in HOOK_FILES:
            hook = hooks_dir / name
            if not hook.is_file():
                raise RuntimeError(f"缺少钩子文件：{hook}")
            if os.name == "posix":
                hook.chmod(0o755)

        _git(["config", "core.hooksPath", ".githooks"])
        configured = _git(["config", "--get", "core.hooksPath"])
        if configured != ".githooks":
            raise RuntimeError(f"core.hooksPath 校验失败：{configured!r}")
    except RuntimeError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1

    print("[OK] 已启用 .githooks：")
    print("  - pre-commit：检查暂存区快照中的密钥、私有文稿、数据文件与异常链接")
    print("  - pre-push  ：检查本次将上传的新 Git 对象（含历史提交中的敏感 blob）")
    print("手动核验：python3 scripts/check_git_safety.py repo")
    print("注意：.git/config 不随仓库上传；每次新克隆后都需重新运行本脚本（同时补齐钩子执行权限）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
