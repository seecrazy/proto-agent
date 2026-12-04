# -*- coding: utf-8 -*-
"""M102：确定性验收推广到 Python/TS 工具链（D22 泛化）。

生产实证（2026-12-01 Windows 监督实验，M90）：Swift 工位自 M81 起强制真实
编译回执，但 Python 目标仍可自写 verify.py 跑个 exit 0 自证「完成」；且
M81 的源码判定在循环入口一次性求值——空工位起步、单片内写完 .swift 即
done 的会话绕过编译回执门（⑥ 端到端复现锁死）。本里程碑：
① source_requirements——按工位源码/测试文件/清单脚本等工程事实推导
   build/test 要求，在 done 判定点重估（磁盘现存或本轮轨迹写入都算）；
② command_check 认可 python -m py_compile/compileall、swiftc -typecheck、
   npx tsc、node --check/--test、npx vitest/jest 为真实回执；自写脚本
   （python verify.py / python -c / node verify.js）永不产生回执；
③ 测试回执不洗白构建：pytest/swift test 只编译被 import 的模块，只有
   xcodebuild test（全 target 构建 + Executed≥1 输出守卫）顺带满足 build
   ——不 import 实现的平凡测试 exit 0 骗不过带语法错误的主代码（QA-02）；
   裸词「单元测试/XCTest/pytest」只认验收契约文本，讲解类任务不欠回执
   （QA-01）；跑过执行类工具的会话磁盘工程事实无条件计入（QA-03，堵
   run_python 落盘源码绕过写入判定）；
④ 缺回执提示给出按语言的最小命令（修复建议，不是密码学拒绝）；
⑤ 验收文本并入 requested_checks——验收标准写明测试即强制 test 回执。
"""
import json

import pytest

from proto.exec.agentic import LOOP_SYSTEM, AgenticLoop
from proto.exec.engineering import (command_check, minimal_check_hint, missing_checks, requested_checks,
                                    source_requirements, verification_receipt)
from proto.runtime.agent import ProtoAgent
from proto.work.journal import GoalJournal


class Scripted:
    def __init__(self, decisions=(), verdicts=()):
        self.decisions = list(decisions)
        self.verdicts = list(verdicts)

    def complete(self, system, user):
        if system == LOOP_SYSTEM:
            return json.dumps(self.decisions.pop(0), ensure_ascii=False)
        if system.startswith("你是独立验收员"):
            return json.dumps(self.verdicts.pop(0), ensure_ascii=False)
        return json.dumps({"acceptance": ""}, ensure_ascii=False)


class W:
    def __init__(self, root):
        self.root = root


def _make(root, relative, name, text="x"):
    target = root / relative / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def _loop(tmp_path, decisions, *, task="做一个本机小工具", acceptance="", project="projects/tool",
          verdicts=({"verdict": "pass"},), run_results=None):
    agent = ProtoAgent(tmp_path, llm=Scripted(decisions, verdicts))
    goal = agent.goal_tree.add(task, "mid", acceptance=acceptance)
    (tmp_path / "workspace" / project).mkdir(parents=True, exist_ok=True)
    if run_results is not None:
        agent.code_workspace.run_command = lambda argv, cwd="", timeout_s=120: (
            run_results(argv) if callable(run_results) else run_results)
    journal = GoalJournal(tmp_path / "work" / goal.id / "JOURNAL.md")
    result = AgenticLoop(agent, max_steps=8, pool="owner_tasks").run(
        task, acceptance=acceptance, goal_id=goal.id, journal=journal, project_dir=project)
    return agent, result


RECEIPT_OK = {"exit": 0, "stdout": "", "stderr": "", "backend": "sandbox-exec"}


# ---- ① 工程事实推导回执要求 ----

class TestSourceRequirements:
    DEV = "开发一个本机工具"

    def test_python_sources_force_build_on_engineering_task(self, tmp_path):
        _make(tmp_path, "projects/tool", "main.py")
        assert source_requirements(W(tmp_path), "projects/tool", [], self.DEV) == {"build"}

    def test_readonly_analysis_of_existing_sources_owes_no_receipt(self, tmp_path):
        """m77 形态：只读分析会话不因工位里本来就有代码而欠编译回执。"""
        _make(tmp_path, "projects/app", "z_auth.py")
        _make(tmp_path, "projects/app", "test_auth.py")
        _make(tmp_path, "projects/app", "package.json", '{"scripts":{"build":"tsc","test":"vitest"}}')
        assert source_requirements(W(tmp_path), "projects/app", [], "分析本项目认证逻辑") == set()

    def test_trace_written_sources_force_even_without_engineering_words(self, tmp_path):
        (tmp_path / "projects" / "fresh").mkdir(parents=True)
        trace = [{"written_path": "projects/fresh/main.py"},
                 {"args": {"path": "projects/fresh/lib.ts"}}]
        assert source_requirements(W(tmp_path), "projects/fresh", trace, "梳理一下") == {"build"}

    def test_ts_sources_force_build_plain_js_does_not(self, tmp_path):
        _make(tmp_path, "projects/web", "app.ts")
        assert source_requirements(W(tmp_path), "projects/web", [], self.DEV) == {"build"}
        _make(tmp_path, "projects/plain", "app.js")
        assert source_requirements(W(tmp_path), "projects/plain", [], self.DEV) == set()

    def test_swift_still_forces_build(self, tmp_path):
        _make(tmp_path, "projects/app", "Main.swift")
        assert source_requirements(W(tmp_path), "projects/app", [], self.DEV) == {"build"}

    def test_python_test_files_force_test(self, tmp_path):
        _make(tmp_path, "projects/pkg", "pkg.py")
        _make(tmp_path, "projects/pkg", "test_pkg.py")
        assert source_requirements(W(tmp_path), "projects/pkg", [], self.DEV) == {"build", "test"}

    def test_js_spec_and_test_files_force_test(self, tmp_path):
        _make(tmp_path, "projects/web", "a.spec.js")
        assert source_requirements(W(tmp_path), "projects/web", [], self.DEV) == {"test"}
        _make(tmp_path, "projects/ts", "b.test.ts")  # .test.ts 同时是 TS 源码与测试
        assert source_requirements(W(tmp_path), "projects/ts", [], self.DEV) == {"build", "test"}

    def test_package_scripts_force_declared_checks(self, tmp_path):
        _make(tmp_path, "projects/web", "package.json", '{"scripts":{"build":"tsc","test":"vitest"}}')
        assert source_requirements(W(tmp_path), "projects/web", [], self.DEV) == {"build", "test"}
        _make(tmp_path, "projects/quiet", "package.json", '{"scripts":{}}')
        assert source_requirements(W(tmp_path), "projects/quiet", [], self.DEV) == set()

    def test_docs_only_no_requirements(self, tmp_path):
        _make(tmp_path, "projects/note", "README.md")
        assert source_requirements(W(tmp_path), "projects/note", [], self.DEV) == set()

    def test_dependency_directories_are_ignored(self, tmp_path):
        _make(tmp_path, "projects/web", "node_modules/pkg/a.test.js")
        _make(tmp_path, "projects/web", "app.js")
        assert source_requirements(W(tmp_path), "projects/web", [], self.DEV) == set()

    def test_source_suffix_variants_classified(self, tmp_path):
        from proto.exec.engineering import _classify_source
        assert _classify_source("a/main.mts") == {"ts"}
        assert _classify_source("a/main.cts") == {"ts"}
        assert _classify_source("a/app.pyw") == {"python"}
        assert _classify_source("a/b.test.tsx") == {"ts", "test"}
        assert _classify_source("a/a_test.js") == {"test"}
        assert _classify_source("a/test.py") == {"python", "test"}
        assert _classify_source("a\\tool\\test_main.py") == {"python", "test"}   # QA-05 反斜杠
        assert _classify_source("a/plain.jsx") == set()

    def test_command_sessions_force_disk_facts(self, tmp_path):
        """QA-03：跑过执行类工具的会话不再是纯阅读，磁盘工程事实无条件计入
        ——堵「用 run_python/run_command 落盘源码绕过写入判定」。"""
        _make(tmp_path, "projects/tool", "main.py")
        trace = [{"tool": "run_command", "args": {"argv": ["python", "-c", "open('main.py','w')"]}}]
        assert source_requirements(W(tmp_path), "projects/tool", trace, "做一个本机小工具") == set()
        assert source_requirements(W(tmp_path), "projects/tool", trace, "做一个本机小工具",
                                   force_disk=True) == {"build"}

    def test_written_paths_are_scoped_to_workdir(self, tmp_path):
        """QA-09：会话在别处写过一个 .py，不该让当前纯文档工位欠构建回执。"""
        (tmp_path / "projects" / "tool").mkdir(parents=True)
        trace = [{"written_path": "scripts/helper.py"}]
        assert source_requirements(W(tmp_path), "projects/tool", trace, "梳理一下") == set()

    def test_old_schema_write_rows_still_count(self, tmp_path):
        """QA-08：pre-M63 会话的写入行只有 args.path，按工具名回退仍计入。"""
        (tmp_path / "projects" / "x").mkdir(parents=True)
        trace = [{"tool": "write_file", "args": {"path": "projects/x/main.py"}},
                 {"tool": "read_file", "args": {"path": "projects/x/lib.py"}}]
        assert source_requirements(W(tmp_path), "projects/x", trace, "梳理一下") == {"build"}


# ---- ② 回执命令识别 ----

class TestCommandCheckRecognition:
    @pytest.mark.parametrize(("argv", "expected"), [
        (["python3", "-m", "py_compile", "main.py"], ("build", "", False)),
        (["python", "-m", "compileall", "."], ("build", "", False)),
        (["python3", "-m", "compileall", "-q", "src"], ("build", "", False)),
        (["npx", "tsc", "--noEmit"], ("build", "", False)),
        (["node", "--check", "app.js"], ("build", "", False)),
        (["node", "--test"], ("test", "", False)),
        (["npx", "vitest", "run"], ("test", "", False)),
        (["npx", "jest"], ("test", "", False)),
        (["xcrun", "swiftc", "-typecheck", "Core.swift"], ("build", "", False)),
        (["swiftc", "-typecheck", "Core.swift"], ("build", "", False)),
    ])
    def test_real_compiler_and_runner_receipts(self, argv, expected):
        assert command_check(argv) == expected

    @pytest.mark.parametrize("argv", [
        ["python", "verify.py"], ["python3", "check_all.py", "--strict"],
        ["python3", "-c", "print('passed')"], ["node", "verify.js"],
        ["npx", "tsc", "--version"], ["node", "--test", "--help"],
        ["python3", "-m", "compileall", "--help"],
    ])
    def test_self_written_or_informational_never_produce_receipts(self, argv):
        assert command_check(argv) is None

    @pytest.mark.parametrize(("argv", "expected"), [
        (["python3", "-m", "pytest", "-q"], ("test", "", False)),
        (["pytest"], ("test", "", False)),
        (["swift", "test"], ("test", "", False)),
        (["npm", "test"], ("test", "", False)),
        (["node", "--test"], ("test", "", False)),
        (["npx", "vitest", "run"], ("test", "", False)),
        (["xcodebuild", "test", "-project", "A.xcodeproj"], ("test", "TEST", True)),
    ])
    def test_only_xcodebuild_test_covers_build(self, argv, expected):
        """QA-02：pytest/swift test 只编译被测试 import 的模块——不 import 实现的
        平凡测试 exit 0 洗白不了带语法错误的主代码；只有 xcodebuild test
        （构建全部 target + 输出守卫 Executed≥1）能顺带满足构建。
        裸 vitest 进 watch 模式，只认 `npx vitest run`。"""
        assert command_check(argv) == expected

    @pytest.mark.parametrize("argv", [["vitest"], ["npx", "vitest"]])
    def test_watch_mode_runners_are_not_receipts(self, argv):
        assert command_check(argv) is None


# ---- ③ 回执有效性 ----

class TestReceiptValidity:
    def test_pytest_receipt_covers_test_only(self, tmp_path):
        from proto.tools.codetools import CodeTools
        receipt = verification_receipt(CodeTools(tmp_path), {"argv": ["python3", "-m", "pytest", "-q"]},
                                       dict(RECEIPT_OK))
        assert receipt["checks"] == ["test"] and receipt["reason"] == ""

    def test_trivial_test_cannot_launder_broken_sources(self, tmp_path):
        """QA-02 端到端：不 import 实现的平凡测试 pytest exit 0，构建要求仍然缺失。"""
        from proto.tools.codetools import CodeTools
        _make(tmp_path / "workspace", "projects/tool", "main.py", "def broken(:\n")
        _make(tmp_path / "workspace", "projects/tool", "test_trivial.py", "def test_nothing():\n    assert True\n")
        receipt = verification_receipt(CodeTools(tmp_path / "workspace"),
                                       {"argv": ["python3", "-m", "pytest", "-q"], "cwd": "projects/tool"},
                                       dict(RECEIPT_OK))
        assert receipt["checks"] == ["test"] and receipt["reason"] == ""
        missing = missing_checks(source_requirements(CodeTools(tmp_path / "workspace"), "projects/tool", [],
                                                     "开发一个本机小工具"),
                                 [{"tool": "run_command", "args": {}, "verification": receipt}],
                                 "projects/tool")
        assert any("本地构建" in item for item in missing)

    def test_compileall_receipt_covers_build_only(self, tmp_path):
        from proto.tools.codetools import CodeTools
        receipt = verification_receipt(CodeTools(tmp_path), {"argv": ["python3", "-m", "compileall", "."]},
                                       dict(RECEIPT_OK, backend="runsc"))
        assert receipt["checks"] == ["build"]

    def test_unisolated_compileall_is_not_a_valid_receipt(self, tmp_path):
        from proto.tools.codetools import CodeTools
        receipt = verification_receipt(CodeTools(tmp_path), {"argv": ["python3", "-m", "compileall", "."]},
                                       dict(RECEIPT_OK, backend="subprocess"))
        assert receipt["reason"] == "not_isolated"


# ---- ④ 最小回执提示 ----

class TestMinimalCheckHint:
    def test_python_project_hint_names_both_commands(self, tmp_path):
        _make(tmp_path, "projects/tool", "main.py")
        _make(tmp_path, "projects/tool", "test_tool.py")
        hint = minimal_check_hint(W(tmp_path), "projects/tool", [])
        assert "compileall" in hint and "pytest" in hint

    def test_ts_project_hint_names_tsc(self, tmp_path):
        _make(tmp_path, "projects/web", "app.ts")
        hint = minimal_check_hint(W(tmp_path), "projects/web", [])
        assert "tsc" in hint

    def test_scriptless_js_tests_hint_uses_node(self, tmp_path):
        """QA-07：无 package.json 的纯 JS 测试工位，npm test 必然报错——给 node --test。"""
        _make(tmp_path, "projects/web", "a.test.js")
        hint = minimal_check_hint(W(tmp_path), "projects/web", [])
        assert "node --test" in hint

    def test_declared_script_hint_uses_npm_test(self, tmp_path):
        _make(tmp_path, "projects/web", "package.json", '{"scripts":{"test":"vitest run"}}')
        _make(tmp_path, "projects/web", "a.spec.js")
        hint = minimal_check_hint(W(tmp_path), "projects/web", [])
        assert "npm run test" in hint

    def test_hint_only_suggests_what_is_missing(self, tmp_path):
        _make(tmp_path, "projects/tool", "main.py")
        _make(tmp_path, "projects/tool", "test_main.py")
        hint = minimal_check_hint(W(tmp_path), "projects/tool", [], required={"test"})
        assert "pytest" in hint and "compileall" not in hint

    def test_hint_for_bare_swift_sources_suggests_typecheck(self, tmp_path):
        """TASTE-05：无 Package.swift 的纯 .swift 工位，swift build 必报错——推 typecheck。"""
        _make(tmp_path, "projects/app", "Main.swift")
        hint = minimal_check_hint(W(tmp_path), "projects/app", [])
        assert "swiftc -typecheck" in hint and "swift build" not in hint
        _make(tmp_path, "projects/pkg", "Package.swift", "// swift-tools-version:5.9")
        _make(tmp_path, "projects/pkg", "Sources/Main.swift", "let x = 1")
        assert "swift build" in minimal_check_hint(W(tmp_path), "projects/pkg", [])


# ---- ⑦ 毒舌评审批次（TASTE-02/03/04/06/08/09） ----

class TestTasteCriticFindings:
    def test_informational_tsc_flags_rejected(self):
        """TASTE-03：--showConfig/-v/--init 不编译任何代码，不能当构建回执。"""
        for argv in (["npx", "tsc", "--showConfig"], ["npx", "tsc", "-v"],
                     ["npx", "tsc", "--init"], ["pytest", "-V"]):
            assert command_check(argv) is None

    def test_stdlib_unittest_is_a_test_receipt(self):
        assert command_check(["python3", "-m", "unittest", "-q"]) == ("test", "", False)

    def test_engineering_topic_strips_method_menu(self):
        """TASTE-02：work_on_goal 注入的 [可用方法] 菜单含 write_tests_first——
        剥离后「分析本项目认证逻辑」必须豁免磁盘强制。"""
        from proto.exec.engineering import engineering_topic
        menu = "分析本项目认证逻辑\n[可用方法]\n- write_tests_first：先把验收测试/用例写下来"
        assert engineering_topic(menu) is False
        assert engineering_topic("开发浏览器插件\n[可用方法]\n- probe_first：先探环境") is True

    def test_acceptance_text_can_make_task_engineering(self, tmp_path):
        """TASTE-02：任务措辞不带工程词时，验收契约（写明测试）也能触发磁盘强制。"""
        _make(tmp_path, "projects/tool", "main.py")
        assert source_requirements(W(tmp_path), "projects/tool", [], "做一个本机小工具") == set()
        assert source_requirements(W(tmp_path), "projects/tool", [], "做一个本机小工具",
                                   acceptance="单元测试全绿") == {"build"}

    def test_retry_slice_with_feedback_keeps_disk_forcing(self, tmp_path, monkeypatch):
        """TASTE-02 端到端：第 1 片因缺回执被拒后，第 2 片零写入重试不降级放行。"""
        monkeypatch.setenv("PROTO_EXEC_BACKEND", "sandbox-exec")
        _make(tmp_path / "workspace", "projects/tool", "main.py")
        agent = ProtoAgent(tmp_path, llm=Scripted(
            [{"done": True, "summary": "先前已完成"}, {"done": True, "summary": "先前已完成"}],
            [{"verdict": "pass"}]))
        result = AgenticLoop(agent, max_steps=4, pool="owner_tasks").run(
            "做一个本机小工具", goal_id=agent.goal_tree.add("做一个本机小工具", "mid").id,
            feedback="本地构建缺少同工位的有效命令回执", project_dir="projects/tool")
        assert result["status"] == "awaiting_retry" and result["missing"]

    def test_acceptance_checklists_are_not_stripped(self, tmp_path):
        """复审 NEW-02：验收契约行首「[ ]」清单是主人的合法写法，不做 \n[ 剥离。
        验收文本裸词走 local_checks 通道要求 test；工程词经 engineering_words
        触发磁盘强制（test 要求另需测试文件存在，不由文本产生）。"""
        assert requested_checks("验收标准：\n[ ] 单元测试全绿", bare_terms=True) == {"test"}
        _make(tmp_path, "projects/tool", "main.py")
        assert source_requirements(W(tmp_path), "projects/tool", [], "做一个本机小工具",
                                   acceptance="验收标准：\n[ ] 运行单元测试") == {"build"}

    def test_npx_yes_prefix_is_accepted(self):
        """复审 NEW-03：`npx -y tsc` 与 `npx tsc` 同义，都是真实构建回执。"""
        assert command_check(["npx", "-y", "tsc"]) == ("build", "", False)
        assert command_check(["npx", "--yes", "vitest", "run"]) == ("test", "", False)

    def test_classify_guards_and_swift_tests(self, tmp_path):
        from proto.exec.engineering import _classify_source
        assert _classify_source("docs/py") == set()
        assert _classify_source("bin/swift") == set()
        assert _classify_source("a/CoreTests.swift") == {"swift", "test"}
        assert _classify_source("a/Tests/Foo.swift") == {"swift", "test"}

    def test_missing_checks_reason_is_human_readable_with_code(self, tmp_path):
        from proto.tools.codetools import CodeTools
        _make(tmp_path, "projects/tool", "main.py")
        receipt = verification_receipt(CodeTools(tmp_path), {"argv": ["python3", "-m", "compileall", "."]},
                                       dict(RECEIPT_OK, backend="subprocess"))
        missing = missing_checks({"build"}, [{"verification": receipt}], ".")
        assert missing and "未隔离" in missing[0] and "not_isolated" in missing[0]

    def test_pure_ts_project_gets_tsc_suggestion(self, tmp_path, monkeypatch):
        """TASTE-04：纯 TS 工位的 inspect_build 不再空手而归。"""
        import shutil
        monkeypatch.setenv("PROTO_EXEC_BACKEND", "sandbox-exec")
        monkeypatch.setattr(shutil, "which", lambda name: "/bin/sandbox-exec" if name in
                            {"sandbox-exec", "npx"} else None)
        from proto.exec.engineering import inspect_build
        from proto.tools.codetools import CodeTools
        tools = CodeTools(tmp_path)
        tools.write_file("app/a.ts", "let x: number = 1\n")
        tools.write_file("app/b.test.ts", "test('t', () => {});\n")
        report = inspect_build(tools, "app")
        argvs = [check["argv"] for check in report["next"]]
        assert ["npx", "tsc"] in argvs and ["npx", "vitest", "run"] in argvs

    def test_pure_swift_project_gets_typecheck_suggestion(self, tmp_path, monkeypatch):
        import shutil
        monkeypatch.setenv("PROTO_EXEC_BACKEND", "sandbox-exec")
        monkeypatch.setattr(shutil, "which", lambda name: "/bin/sandbox-exec" if name in
                            {"sandbox-exec", "swiftc"} else None)
        from proto.exec.engineering import inspect_build
        from proto.tools.codetools import CodeTools
        tools = CodeTools(tmp_path)
        tools.write_file("app/Core.swift", "struct Core {}\n")
        report = inspect_build(tools, "app")
        assert report["next"] and report["next"][0]["argv"][:2] == ["swiftc", "-typecheck"]

    def test_no_sources_no_hint(self, tmp_path):
        _make(tmp_path, "projects/note", "README.md")
        assert minimal_check_hint(W(tmp_path), "projects/note", []) == ""


# ---- ⑤ 验收契约与任务文本的要求解析 ----

class TestAcceptanceTextRequirements:
    def test_bare_terms_only_in_acceptance_contract(self):
        assert requested_checks("单元测试全绿", bare_terms=True) == {"test"}
        assert requested_checks("验收：运行 pytest 全绿", bare_terms=True) == {"test"}

    def test_explanation_tasks_never_demand_receipts(self):
        """QA-01 回归锁：讲解/调研类任务文本提 pytest/XCTest/单元测试不算要求。"""
        assert requested_checks("解释一下 pytest fixture 的原理") == set()
        assert requested_checks("给团队讲讲 XCTest 的来历") == set()
        assert requested_checks("写一份 pytest 入门教程") == set()
        assert requested_checks("调研 XCTest 与其他测试框架的对比") == set()

    def test_test_design_prose_still_excluded(self):
        assert requested_checks("写单元测试方案，不执行") == set()

    def test_task_text_behavior_unchanged(self):
        assert requested_checks("实现这个项目，本地编译，跑一下现有单元测试") == {"build", "test"}

    def test_chat_explanation_of_pytest_completes_without_receipt(self, tmp_path, monkeypatch):
        """QA-01 端到端：会话级讲解任务（无工位）不欠任何回执。"""
        monkeypatch.setenv("PROTO_EXEC_BACKEND", "sandbox-exec")
        agent = ProtoAgent(tmp_path, llm=Scripted(
            [{"tool": "write_file", "args": {"path": "notes/pytest.md", "content": "fixture 是……"},
              "category": "workspace_write"}, {"done": True, "summary": "讲解完成"}],
            [{"verdict": "pass"}]))
        result = AgenticLoop(agent, max_steps=6, pool="owner_tasks").run("解释一下 pytest fixture 的原理")
        assert result["status"] in ("completed", "verified"), result
        assert "missing" not in result or not result["missing"]


# ---- ⑥ 端到端：done 判定点重估工程事实 ----

class TestDoneTimeRequirements:
    @pytest.fixture(autouse=True)
    def _sandbox_env(self, monkeypatch):
        monkeypatch.setenv("PROTO_EXEC_BACKEND", "sandbox-exec")

    def test_python_written_in_loop_without_receipt_not_verified(self, tmp_path):
        """入口冻结漏洞回归：空工位起步、单片内写 main.py 即 done——
        M81 时代的 requirements 在循环入口求值，本会话永远不触发编译回执门。"""
        decisions = [
            {"tool": "write_file", "args": {"path": "projects/tool/main.py", "content": "print('hi')"},
             "category": "workspace_write"},
            {"done": True, "summary": "写完了，自查通过"},
            {"done": True, "summary": "还是写完了"},
        ]
        _, result = _loop(tmp_path, decisions, task="做一个本机小工具", acceptance="能运行即可")
        assert result.get("verified") is not True
        assert result["status"] == "awaiting_retry"
        assert result["reason"] == "local_verification_evidence_missing" and result["missing"]
        assert any("compileall" in o or "本地构建" in o for o in result.get("observations", []))

    def test_swift_written_in_loop_without_receipt_not_verified(self, tmp_path):
        decisions = [
            {"tool": "write_file", "args": {"path": "projects/tool/Main.swift", "content": "struct A {}"},
             "category": "workspace_write"},
            {"done": True, "summary": "写完了"},
            {"done": True, "summary": "还是写完了"},
        ]
        _, result = _loop(tmp_path, decisions, task="实现纯逻辑模块", acceptance="结构清晰")
        assert result["status"] == "awaiting_retry" and result["missing"]

    def test_self_written_script_cannot_satisfy_gate(self, tmp_path):
        decisions = [
            {"tool": "write_file", "args": {"path": "projects/tool/main.py", "content": "print('hi')"},
             "category": "workspace_write"},
            {"tool": "write_file", "args": {"path": "projects/tool/verify.py", "content": "print('all green')"},
             "category": "workspace_write"},
            {"tool": "run_command", "args": {"argv": ["python", "verify.py"], "cwd": "projects/tool"},
             "category": "workspace_write"},
            {"done": True, "summary": "verify.py 输出 all green"},
            {"done": True, "summary": "自查通过"},
        ]
        _, result = _loop(tmp_path, decisions, run_results=RECEIPT_OK)
        assert result["status"] == "awaiting_retry" and result["missing"]
        assert any("本地构建" in m for m in result["missing"])

    def test_compileall_receipt_unblocks_python_goal(self, tmp_path):
        decisions = [
            {"tool": "write_file", "args": {"path": "projects/tool/main.py", "content": "print('hi')"},
             "category": "workspace_write"},
            {"tool": "run_command", "args": {"argv": ["python", "-m", "compileall", "."], "cwd": "projects/tool"},
             "category": "workspace_write"},
            {"done": True, "summary": "写完并真实编译通过"},
        ]
        _, result = _loop(tmp_path, decisions, run_results=RECEIPT_OK, acceptance="能真实编译")
        assert result["status"] == "verified" and result["verified"] is True, result

    def test_test_files_need_real_runner_not_just_compile(self, tmp_path):
        _make(tmp_path / "workspace", "projects/tool", "main.py")
        _make(tmp_path / "workspace", "projects/tool", "test_main.py")
        decisions = [
            {"tool": "run_command", "args": {"argv": ["python", "-m", "compileall", "."], "cwd": "projects/tool"},
             "category": "workspace_write"},
            {"done": True, "summary": "编译过了"},
            {"done": True, "summary": "编译过了"},
        ]
        _, result = _loop(tmp_path, decisions, task="开发一个本机小工具", run_results=RECEIPT_OK)
        assert result["status"] == "awaiting_retry"
        assert any("实际运行测试" in m for m in result["missing"])

    def test_pytest_alone_does_not_clear_build_requirement(self, tmp_path):
        """QA-02 端到端：测试回执只清测试项，构建仍须 compileall 类回执。"""
        _make(tmp_path / "workspace", "projects/tool", "main.py")
        _make(tmp_path / "workspace", "projects/tool", "test_main.py")
        decisions = [
            {"tool": "run_command", "args": {"argv": ["python", "-m", "pytest", "-q"], "cwd": "projects/tool"},
             "category": "workspace_write"},
            {"done": True, "summary": "测试全绿"},
            {"done": True, "summary": "测试全绿"},
        ]
        _, result = _loop(tmp_path, decisions, task="开发一个本机小工具",
                          run_results=RECEIPT_OK, acceptance="测试通过")
        assert result["status"] == "awaiting_retry"
        assert any("本地构建" in item for item in result["missing"])

    def test_compileall_and_pytest_together_unlock_goal(self, tmp_path):
        _make(tmp_path / "workspace", "projects/tool", "main.py")
        _make(tmp_path / "workspace", "projects/tool", "test_main.py")
        decisions = [
            {"tool": "run_command", "args": {"argv": ["python", "-m", "compileall", "."], "cwd": "projects/tool"},
             "category": "workspace_write"},
            {"tool": "run_command", "args": {"argv": ["python", "-m", "pytest", "-q"], "cwd": "projects/tool"},
             "category": "workspace_write"},
            {"done": True, "summary": "编译与测试均有回执"},
        ]
        _, result = _loop(tmp_path, decisions, task="开发一个本机小工具",
                          run_results=RECEIPT_OK, acceptance="测试通过")
        assert result["status"] == "verified" and result["verified"] is True, result

    def test_command_written_sources_cannot_escape_gate(self, tmp_path):
        """QA-03 端到端：非工程措辞任务 + 磁盘源码 + 会话跑过 run_command →
        磁盘工程事实无条件计入，run_python 落盘源码绕过写入判定失效。"""
        _make(tmp_path / "workspace", "projects/tool", "main.py")
        decisions = [
            {"tool": "run_command",
             "args": {"argv": ["python", "-c", "open('main.py','w').write('print(1)')"], "cwd": "projects/tool"},
             "category": "workspace_write"},
            {"done": True, "summary": "脚本已生成"},
            {"done": True, "summary": "脚本已生成"},
        ]
        _, result = _loop(tmp_path, decisions, task="做一个本机小工具", run_results=RECEIPT_OK)
        assert result["status"] == "awaiting_retry"
        assert any("本地构建" in item for item in result["missing"])

    def test_missing_hint_appears_in_retry_observation(self, tmp_path):
        decisions = [
            {"tool": "write_file", "args": {"path": "projects/tool/main.py", "content": "print('hi')"},
             "category": "workspace_write"},
            {"done": True, "summary": "写完了"},
            {"done": True, "summary": "还是写完了"},
        ]
        _, result = _loop(tmp_path, decisions)
        assert result["status"] == "awaiting_retry"
        assert any("最小回执" in o for o in result.get("observations", []))
