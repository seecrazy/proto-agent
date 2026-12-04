# -*- coding: utf-8 -*-
"""测试套件的公共夹具。"""
import json
import os
import sys
import tempfile
import urllib.parse

import pytest

from proto.tools.webtools import WebToolkit

_REAL_FETCH = WebToolkit._default_fetch
_SEARCH = json.dumps({"items": [{"full_name": "example/demo", "stargazers_count": 12,
                                 "description": "离线测试用示例仓库"}]})


def _offline_fetch(self, url, accept="text/html"):
    """没注入 fetch 的 WebToolkit 不出公网。

    自主学习会实时请求 GitHub；网络一慢，带 3–5 秒期限的心跳用例就跟着变红
    （2026-11-24 实测一次 tick 6.5 秒）。测试要量的是机制，不是 GitHub 的延迟。
    指向本机回环地址的请求（测试自建的假服务）照常真实发出。
    """
    host = urllib.parse.urlparse(url).hostname or ""
    if host in ("127.0.0.1", "localhost", "::1"):
        return _REAL_FETCH(self, url, accept)
    if "/search/repositories" in url:
        return _SEARCH
    if url.endswith("README.md"):
        return 200, "# Demo\n\n离线测试用 README。\n"
    return 200, "<html><body><p>offline test page</p></body></html>"


@pytest.fixture(autouse=True)
def _no_live_internet(monkeypatch):
    monkeypatch.setattr(WebToolkit, "_default_fetch", _offline_fetch)


# ---- M91：平台能力探测与共享跳过标记 ----------------------------------
# 原则：环境不可达（无沙盒后端/无符号链接权限/无 POSIX 权限位）用显式 skip
# 表达，不用 FAILED 污染绿灯信号；skip 的理由写清需要什么能力、怎么获得。


def pytest_configure(config):
    """ZCode 宿主进程会把 Electron fallback 垫片目录（node.cmd/npm.cmd）注入
    PATH；node.CMD 过不了内联 `-e` harness 的 cmd 引号重排——stdout/stderr 丢
    失、读线程 UnicodeDecodeError（2026-12-04 ABoost 宿主两次全量实证，stash
    对照确认与仓库代码无关）。测试套件只认真实 node.exe：垫片目录按「未安装」
    剥离，让既有 skip 分支带理由接管；PATH 里别处的真 node 不受影响。"""
    parts = os.environ.get("PATH", "").split(os.pathsep)
    kept = [item for item in parts if "node-fallback" not in item.replace("\\", "/").lower()]
    if kept != parts:
        os.environ["PATH"] = os.pathsep.join(kept)


def _symlink_available() -> bool:
    with tempfile.TemporaryDirectory() as folder:
        target = os.path.join(folder, "target")
        with open(target, "w", encoding="utf-8"):
            pass
        try:
            os.symlink(target, os.path.join(folder, "link"))
            return True
        except (OSError, NotImplementedError):
            return False


SYMLINK_AVAILABLE = _symlink_available()

requires_symlink = pytest.mark.skipif(
    not SYMLINK_AVAILABLE,
    reason="需要符号链接（Windows 需开发者模式或管理员权限，WinError 1314）")

requires_posix_mode_bits = pytest.mark.skipif(
    os.name == "nt",
    reason="POSIX 权限位断言（0600 等）：Windows chmod 只映射只读标志")

requires_auto_execution_backend = pytest.mark.skipif(
    os.name == "nt",
    reason="需要隔离执行后端（sandbox-exec/runsc）让 run_* 按 WORKSPACE_WRITE 自动放行；"
           "Windows 无隔离后端，按设计失败关闭")


def sandbox_test_backend() -> str:
    """进化沙盒机制用例的测试后端：机制（评分/归档/超时）不需要真隔离，
    Windows 上显式 subprocess（类内合法后端），POSIX 维持 auto。"""
    return "subprocess" if os.name == "nt" else "auto"


@pytest.fixture()
def subprocess_execution(monkeypatch):
    """直调 run_python/run_command 的机制用例在 Windows 上显式启用未隔离后端。
    只影响被装饰用例（不自动放行 Router 审批——那是另一组语义）。"""
    if os.name == "nt":
        monkeypatch.setenv("PROTO_EXEC_BACKEND", "subprocess")

