# -*- coding: utf-8 -*-
"""运维脚本回归：start-console.sh 必须从仓库根解析 proto 包并转发正确参数。

M78 教训：脚本移入 scripts/ 后 `cd "$(dirname "$0")"` 落在 scripts/ 内，
`python3 -m proto.web` 找不到包——`bash -n` 只查语法，查不了工作目录。
本测试用 PATH 桩替换 python3 记录 cwd 与 argv，不起服务、不占端口。
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

# §8：环境不可达带理由跳过——无 bash 的 Windows 宿主（如沙盒化 CI/插件环境）
# 会让 subprocess 直接 FileNotFoundError，不是脚本回归
requires_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="需要 bash 执行 start-console.sh")


def _normalize_path(text):
    """Windows 上脚本经 Git-Bash 运行时 pwd 输出 POSIX 风格（/d/Users/…）；
    归一成解析后的本地路径再比较。macOS/Linux 上是恒等变换。"""
    text = text.strip()
    if len(text) > 3 and text[0] == "/" and text[1].isalpha() and text[2] == "/":
        text = f"{text[1].upper()}:{text[2:]}"
    return str(Path(text).resolve()).replace("\\", "/").lower()


@requires_bash
def test_start_console_runs_from_repo_root_and_forwards_args(tmp_path):
    shim = tmp_path / "bin"
    shim.mkdir()
    recorded = tmp_path / "recorded.txt"
    (shim / "python3").write_text(
        "#!/bin/sh\n"
        'pwd >> "$PROTO_RECORD"\n'
        'printf "%s\\n" "$@" >> "$PROTO_RECORD"\n',
        encoding="utf-8")
    (shim / "python3").chmod(0o755)
    env = dict(os.environ,
               PATH=f"{shim}{os.pathsep}{os.environ['PATH']}",
               PROTO_RECORD=str(recorded),
               PROTO_CONSOLE_PORT="1")  # 端口 1 无监听，稳定绕开防双开分支
    proc = subprocess.run(["bash", str(REPO / "scripts" / "start-console.sh")],
                          env=env, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    lines = recorded.read_text(encoding="utf-8").splitlines()
    assert _normalize_path(lines[0]) == _normalize_path(str(REPO)), \
        "工作目录必须是仓库根（proto 包按 cwd 解析）"
    assert lines[1:] == ["-u", "-m", "proto.web",
                         "--data-dir", "./proto_data", "--port", "1"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 脚本回归（.bat/.ps1）")
def test_start_console_windows_script_runs_from_repo_root_and_forwards_args(tmp_path):
    """M92：start-console.bat → .ps1 链路——工作目录必须是仓库根、参数原样转发。

    用 PROTO_PYTHON 注入记录型桩（.bat），不起服务、不占端口；端口 1 无监听，
    稳定绕开防双开分支（与 bash 版同一手法）。"""
    shim = tmp_path / "bin"
    shim.mkdir()
    recorded = tmp_path / "recorded.txt"
    stub = shim / "python.bat"
    stub.write_bytes((
        "@echo off\r\n"
        f'>>"{recorded}" echo %CD%\r\n'
        f'>>"{recorded}" echo %*\r\n').encode("utf-8"))
    env = dict(os.environ,
               PROTO_PYTHON=str(stub),
               PROTO_CONSOLE_PORT="1",
               PROTO_RECORD=str(recorded))
    proc = subprocess.run(["cmd", "/c", str(REPO / "scripts" / "start-console.bat")],
                          env=env, capture_output=True, timeout=60,
                          encoding="utf-8", errors="replace")   # 控制台输出按本地代码页
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = [line.strip() for line in recorded.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert _normalize_path(lines[0]) == _normalize_path(str(REPO)), \
        "工作目录必须是仓库根（proto 包按 cwd 解析）"
    assert lines[1].split() == ["-u", "-m", "proto.web",
                                "--data-dir", "./proto_data", "--port", "1"]
