# -*- coding: utf-8 -*-
"""M88：命令超时必须强制到进程组——超时不是建议，是护栏。

生产实证（2026-11-30 21:15）：`xcodebuild test` 步骤 elapsed 1747s 远超 900s
上限仍未返回。机制：subprocess.run 超时只 SIGKILL 直接子进程，xcodebuild 的
孙进程（子 xcodebuild/xctest）继承 stdout/stderr 管道并继续存活，
communicate() 等管道关闭=永远。连带后果：杀进程组排障时，命令因没有独立
会话而与控制台同组，killpg 把控制台一起带走。
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from proto.tools.codetools import CodeTools

HOLD = "import subprocess, time; subprocess.Popen(['sleep', '300']); time.sleep(300)"


def _backend():
    if sys.platform == "darwin":
        return "sandbox-exec"
    return os.environ.get("PROTO_TEST_RUNSC", "subprocess")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 进程组")
def test_run_command_timeout_kills_grandchildren_holding_pipes(tmp_path, monkeypatch):
    monkeypatch.setenv("PROTO_EXEC_BACKEND", _backend())
    tools = CodeTools(tmp_path / "ws")
    started = time.monotonic()
    result = tools.run_command(["python3", "-c", HOLD], cwd="", timeout_s=3)
    elapsed = time.monotonic() - started
    assert result["timeout"] is True and result["reason"] == "timeout"
    assert elapsed < 25, f"超时后 {elapsed:.0f}s 才返回——管道被孙进程握死了"
    time.sleep(1.0)                                     # 给系统一点时间回收
    leftover = subprocess.run(["pgrep", "-f", "sleep 300"], capture_output=True, text=True)
    assert leftover.stdout.strip() == "", "孙进程应在超时时整组清掉"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 进程组")
def test_run_python_timeout_kills_grandchildren_holding_pipes(tmp_path, monkeypatch):
    monkeypatch.setenv("PROTO_EXEC_BACKEND", _backend())
    tools = CodeTools(tmp_path / "ws")
    started = time.monotonic()
    result = tools.run_python(HOLD, timeout_s=3)
    elapsed = time.monotonic() - started
    assert result["timeout"] is True
    assert elapsed < 25, f"超时后 {elapsed:.0f}s 才返回——管道被孙进程握死了"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 进程组")
def test_command_runs_in_its_own_session(tmp_path, monkeypatch):
    """命令必须独立会话：将来排障 killpg 命令组时，绝不误伤控制台自己。"""
    monkeypatch.setenv("PROTO_EXEC_BACKEND", _backend())
    tools = CodeTools(tmp_path / "ws")
    marker = tmp_path / "ws" / "pgid.txt"
    code = "import os; open(%r, 'w').write(str(os.getpgrp()))" % str(marker)
    result = tools.run_command(["python3", "-c", code], cwd="", timeout_s=30)
    assert result["exit"] == 0, result
    assert int(marker.read_text()) != os.getpgrp(), "命令不得与控制台同进程组"


# ---- M89：构建目录保留策略（磁盘不是无限资源） -------------------------------

def test_build_dir_sweep_keeps_newest_and_ignores_others(tmp_path, monkeypatch):
    """生产实证：26 个 .proto-build-* 把 245G 盘写满，ENOSPC 连控制台都死了。
    跑 xcodebuild 前自动清到最新 keep 个；证据 xcresult 由 -resultBundlePath
    另存在工位顶层（.proto-result-*.xcresult），不依赖构建目录存活。"""
    from proto.tools.codetools import sweep_build_artifacts
    project = tmp_path / "projects" / "app"
    for i in range(6):
        d = project / f".proto-build-{i:02d}"
        d.mkdir(parents=True)
        (d / "x.txt").write_text("regenerable", encoding="utf-8")
        os.utime(d, (1000 + i * 10, 1000 + i * 10))
    keepers = [project / ".proto-build-05", project / ".proto-build-04", project / ".proto-build-03"]
    evidence = project / ".proto-result-final.xcresult"
    evidence.mkdir()
    removed = sweep_build_artifacts(tmp_path / "projects", keep=3)
    assert sorted(removed) == [".proto-build-00", ".proto-build-01", ".proto-build-02"]
    for d in keepers:
        assert d.is_dir()
    assert evidence.is_dir()                                  # 证据目录绝不动
    sources = project / "Sources"
    sources.mkdir()
    assert sweep_build_artifacts(tmp_path / "projects", keep=3) == []
    assert sources.is_dir()                                   # 非 .proto-build 目录原样保留


def test_xcodebuild_command_triggers_the_sweep(tmp_path, monkeypatch):
    import proto.tools.codetools as ct
    monkeypatch.setenv("PROTO_EXEC_BACKEND", "sandbox-exec" if sys.platform == "darwin" else "subprocess")
    (tmp_path / "p").mkdir()
    tools = CodeTools(tmp_path)
    monkeypatch.setattr(CodeTools, "_sandbox_exec_profile", lambda self, tmp: "(version 1)\n(allow default)\n")
    calls = []

    def bounded(cmd, cwd, env, timeout_s):
        return 0, b"", b"", False

    def sweep(projects_root, keep=3):
        calls.append(projects_root)
        return []

    monkeypatch.setattr(ct, "_run_bounded", bounded)
    monkeypatch.setattr(ct, "sweep_build_artifacts", sweep)
    tools.run_command(["xcodebuild", "-project", "W.xcodeproj", "build"], cwd="p")
    assert calls == [tmp_path / "projects"]                     # 跑 xcodebuild 先扫一遍
    tools.run_command(["python3", "-c", "print(1)"], cwd="p")
    assert len(calls) == 1                                      # 普通命令不重复扫
