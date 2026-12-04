"""Read-only build discovery and small, runtime-owned verification receipts."""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path


ISOLATED = {"sandbox-exec", "runsc"}
XCODE_INPUTS = {"-project": (".xcodeproj", "project.pbxproj"),
                "-workspace": (".xcworkspace", "contents.xcworkspacedata")}
_PROGRAMS = ("xcodebuild", "swift", "swiftc", "python3", "python", "pytest", "node", "npm", "npx", "pnpm", "yarn")
_PYTHON = {"pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "tox.ini", "requirements.txt"}
_OTHER = {"Cargo.toml": "rust", "go.mod": "go", "pom.xml": "maven",
          "build.gradle": "gradle", "build.gradle.kts": "gradle"}
_MARKERS = _PYTHON | set(_OTHER) | {"Package.swift", "package.json", "pnpm-lock.yaml", "yarn.lock"}
_ENGINEERING = re.compile(r"编译|构建|代码|开发|测试|沙盒|工具链|xcode|swift|pytest|\bbuild\b|\btests?\b", re.I)
_BUILD = re.compile(r"(?:本地|本机)(?:上|环境中)?(?:实际|尝试)?(?:编译|构建)|\b(?:compile|build) (?:it )?locally\b", re.I)
_TEST = re.compile(r"(?:运行|执行|跑)(?:一下|一遍|一次|一轮|下|现有|相关|全部|所有|指定的|回归|单元|集成|冒烟|本地|自动化|的|\s)*(?:测试|单测|XCTest|pytest)"
                   r"|\brun (?:the |all |existing |local |unit |integration |regression )*(?:tests?|pytest)\b", re.I)
# QA-01（M102 对抗评审）：裸词只用于验收契约文本——任务正文里「讲解 pytest 原理」
# 「写 XCTest 教程」是讲解不是要求，误判会让会话级任务被回执门卡死
_TEST_BARE = re.compile(r"单元测试|\bXCTest\b|\bpytest\b", re.I)
_CAPABILITY_QUESTION = re.compile(
    r"(?:请问[，, ]*)?(?:你|本机|本地|这个环境|当前环境)?(?:为什么[说讲]?(?:你)?(?:在)?本[机地](?:不能|无法|没法)?|"
    r"(?:到底)?(?:能不能|可不可以|能否|是否支持|支持|可以|能)(?:在)?(?:本地|本机)?|(?:在)?(?:本地|本机)"
    r"(?:能不能|可不可以|能否|可以|能)?|(?:为什么)?(?:不能|无法|没法)(?:在)?(?:本机|本地)?)"
    r"\s*(?:编译|构建)(?:\s*(?:Swift|iOS(?:\s*App)?|iPhone(?:\s*App)?|App|(?:这个|当前|你的)?(?:代码|项目)))?"
    r"(?:不了|不行)?\s*(?:吗|么|呢)?[？?！!。 ]*", re.I)
_NO_CHECK = {"--help", "--version", "-help", "-version", "-h", "-V", "--dry-run", "-dry-run",
             "--collect-only", "--collectonly", "--co", "--fixtures", "--fixtures-per-test", "--setup-only", "--setup-plan",
             "--list-tests", "--listtests", "--listTests", "--if-present", "--showconfig", "--showConfig",
             "--no-run", "--skip-build", "--init"}


def xcode_manifest(folder, flag, name):
    suffix, marker = XCODE_INPUTS[flag]
    if not name.endswith(suffix) or Path(name).name != name or len(os.fsencode(name)) > 128:
        return None
    path = folder / name / marker
    try:
        if path.resolve() == path and path.is_file():
            return path
    except (OSError, RuntimeError):
        pass
    return None


def read_manifest(path, maximum=65536):
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("not_regular_manifest")
        data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("manifest_too_large")
    return data


def _package_scripts(folder, markers):
    try:
        data = json.loads(read_manifest(folder / "package.json"))
        scripts = data.get("scripts", {})
        if not isinstance(scripts, dict):
            return None, []
        manager = str(data.get("packageManager", "")).split("@", 1)[0]
        if manager not in ("npm", "pnpm", "yarn"):
            manager = "pnpm" if "pnpm-lock.yaml" in markers else "yarn" if "yarn.lock" in markers else "npm"
        return manager, [name for name in ("build", "test")
                         if isinstance(scripts.get(name), str) and scripts[name].strip()]
    except (OSError, ValueError, AttributeError, RecursionError):
        return None, []


_SWIFT_TARGET = re.compile(r'\.(target|testTarget)\(\s*name:\s*"([^"]+)"[^)]*?path:\s*"([^"]+)"', re.S)
_SWIFT_MAIN = re.compile(r"^\s*@main\b", re.M)


def _package_structure_hint(folder, manifest):
    """带 @main 的 App 入口和被测代码放在同一个 library target：`swift test` 链接时
    duplicate symbol '_main'（2026-11-24 生产实证：专家每片都先撞这一步）。"""
    targets = _SWIFT_TARGET.findall(manifest or "")
    if not any(kind == "testTarget" for kind, _, _ in targets):
        return ""
    for kind, name, path in targets:
        if kind != "target":
            continue
        try:
            source = (folder / path).resolve()
            source.relative_to(Path(folder).resolve())
        except (OSError, ValueError, RuntimeError):
            continue
        if not source.is_dir():
            continue
        for index, item in enumerate(sorted(source.rglob("*.swift"))):
            if index >= 32 or any(part.startswith(".") for part in item.relative_to(source).parts):
                continue
            try:
                if _SWIFT_MAIN.search(item.read_text(encoding="utf-8", errors="replace")[:4000]):
                    return (f"Swift 包里带 @main 的入口和被测代码都在 target「{name}」：`swift test` 链接时会 "
                            "duplicate symbol '_main'。iOS 应用以生成的 .xcodeproj 跑 `xcodebuild test` 为准"
                            "（测试 target 由应用托管）；要保留 swift test，就把 @main 入口拆成单独的 executable target。")
            except OSError:
                continue
    return ""


def inspect_build(workspace, cwd=""):
    report = workspace.command_environment(_PROGRAMS)
    report.update(cwd=cwd or ".", project_state="directory_unavailable", inputs=[], next=[], hints=[],
                  scan_complete=True)
    try:
        folder = workspace._abs(cwd).resolve()
        if not folder.is_dir():
            return report
        relative = folder.relative_to(workspace.root.resolve()).as_posix()
        markers = set()
        xcode = []
        with os.scandir(folder) as entries:
            for index, entry in enumerate(entries):
                if index >= 256:
                    report["scan_complete"] = False
                    break
                if entry.name in _MARKERS and entry.is_file(follow_symlinks=False):
                    markers.add(entry.name)
                for flag, (suffix, _marker) in XCODE_INPUTS.items():
                    if entry.name.endswith(suffix) and xcode_manifest(folder, flag, entry.name):
                        if len(xcode) < 8:
                            xcode.append((flag, entry.name))
                        else:
                            report["scan_complete"] = False
    except (OSError, ValueError, RuntimeError):
        return report

    report["cwd"] = relative
    report["project_state"] = "unrecognized" if report["scan_complete"] else "scan_incomplete"
    programs = report["programs"]

    def add_check(*argv):
        if report["runner"] != "unavailable" and programs.get(argv[0]) and len(report["next"]) < 7:
            report["next"].append({"argv": list(argv), "cwd": relative})

    if xcode:
        report["inputs"].extend({"kind": "xcode", "flag": flag, "path": name} for flag, name in sorted(xcode))
        add_check("xcodebuild", "-version")
        add_check("xcodebuild", "-showsdks")
        if len(xcode) == 1 and report["scan_complete"]:
            flag, name = xcode[0]
            add_check("xcodebuild", flag, name, "-list", "-disableAutomaticPackageResolution")
    if "Package.swift" in markers:
        report["inputs"].append({"kind": "swift-package", "path": "Package.swift"})
        add_check("swift", "build")
        add_check("swift", "test")
        if not xcode:
            # M82：Swift 包能编译不等于拿到 iPhone App；交付门要的是 .xcodeproj 的模拟器回执
            report["hints"].append("工位只有 Swift Package、没有 Xcode 工程：iOS 应用交付需要 .xcodeproj——"
                                   "read_skill ios-app-project 按说明生成")
        try:
            structure = _package_structure_hint(folder, (folder / "Package.swift").read_text(
                encoding="utf-8", errors="replace")[:65536])
        except OSError:
            structure = ""
        if structure:
            report["hints"].append(structure)
    if markers & _PYTHON:
        report["inputs"].append({"kind": "python", "paths": sorted(markers & _PYTHON)})
        interpreter = next((name for name in ("python3", "python") if programs[name]), None)
        if interpreter:
            add_check(interpreter, "-m", "pytest", "-q")
            if markers & {"pyproject.toml", "setup.py"}:
                add_check(interpreter, "-m", "build", "--no-isolation")
            else:
                # 无打包配置：最小构建回执就是真解释器过一遍全部源码
                add_check(interpreter, "-m", "compileall", ".")
        else:
            add_check("pytest", "-q")
    if "package.json" in markers:
        manager, scripts = _package_scripts(folder, markers)
        report["inputs"].append({"kind": "javascript", "path": "package.json", "manager": manager, "scripts": scripts})
        for script in scripts:
            add_check(manager, "run", script)
    if not report["inputs"] and report["scan_complete"]:
        # 无工程清单的纯源码工位：验收门会按源码事实要求回执（D22/M102），
        # 这里先给出最小可达命令，别让模型空手猜（TASTE-04：按语言独立收集；
        # 纯 .swift 工位给 swiftc -typecheck 列出具体文件；TS 测试走 vitest run）
        kinds = _scan_project_sources(folder)
        if "python" in kinds:
            interpreter = next((name for name in ("python3", "python") if programs[name]), "python3")
            add_check(interpreter, "-m", "compileall", ".")
            if "test" in kinds:
                add_check(interpreter, "-m", "pytest", "-q")
            report["inputs"].append({"kind": "python-sources", "paths": ["*.py"]})
        if "ts" in kinds:
            add_check("npx", "tsc")
            if "test" in kinds:
                add_check("npx", "vitest", "run")
            report["inputs"].append({"kind": "typescript-sources", "paths": ["*.ts", "*.tsx"]})
        if "swift" in kinds and "Package.swift" not in markers:
            files = []
            for path in sorted(folder.rglob("*.swift")):
                if len(files) >= 4:   # 上限计已收录数，不计被跳过的候选（复审 NEW-01）
                    break
                if any(part.startswith(".") or part in _SKIPPED_DIRS
                       for part in path.relative_to(folder).parts[:-1]):
                    continue
                files.append(path.relative_to(folder).as_posix())
            if files:
                add_check("swiftc", "-typecheck", *files)
            report["inputs"].append({"kind": "swift-sources", "paths": ["*.swift"]})
        if "test" in kinds and "python" not in kinds and "ts" not in kinds:
            add_check("node", "--test")
            report["inputs"].append({"kind": "javascript-tests", "paths": ["*.test.js", "*.spec.js"]})
    for name in sorted(markers & set(_OTHER)):
        report["inputs"].append({"kind": _OTHER[name], "path": name, "reason": "no_registered_recipe"})
    if report["inputs"]:
        report["project_state"] = "discovered"
    return report


def engineering_topic(text):
    """任务侧判定：先剥离系统注入段（work_on_goal 会在任务尾部追加「\n[可用
    方法]」菜单，菜单里的 write_tests_first 等措辞会让任何任务都恒真命中
    工程词——TASTE-02 实证）。验收契约文本没有系统注入，行首「[ ]/[1]」
    清单是主人的合法写法，不应剥离（复审 NEW-02）——用 engineering_words。"""
    return engineering_words(str(text).split("\n[", 1)[0])


def engineering_words(text):
    """验收契约侧的工程词判定：不做 \n[ 剥离。"""
    return _ENGINEERING.search(str(text)) is not None


def capability_question(text):
    return (re.search(r"[吗么？?]|为什么|能否|能不能|可不可以|是否", text) is not None
            and _CAPABILITY_QUESTION.fullmatch(text.strip()) is not None)


def capability_reply(workspace):
    facts = workspace.command_environment(_PROGRAMS)
    available = [name for name, found in facts["programs"].items() if found]
    programs = "、".join(available) or "未找到已登记的本机工具"
    runner = {"isolated": f"支持通过 {facts['backend']} 沙盒在项目工位尝试",
              "owner_approval": "仅启用了非隔离执行，必须先由主人审批",
              "unavailable": "当前没有可用的命令执行后端"}[facts["runner"]]
    return (f"{runner}。当前 PATH：{programs}。"
            "这次只查了执行器和工具是否在 PATH，没运行项目。"
            "是否有对应工程、SDK、依赖及能否编译/通过测试，要看工位和实际命令回执。")


def requested_checks(task_text, bare_terms=False):
    """任务/验收文本 → 回执要求。bare_terms=True 时额外接受裸「单元测试/
    XCTest/pytest」——只给验收契约文本用：验收写明测试就是要求，任务正文
    里提到这些词多半是在讲解或调研（QA-01）。\n[ 剥离只用于任务侧（系统
    注入菜单）；验收契约行首「[ ]/[1]」清单是合法写法，不剥（复审 NEW-02）。"""
    requirements = set()
    body = task_text if bare_terms else task_text.split("\n[", 1)[0]
    for phrase in re.split(r"[。！!？?；;，,\n]", body):
        if (capability_question(phrase) or re.search(r"不要|无需|不必|不用|不能|无法|不需要|为什么|能否|能不能|是否|"
                                                    r"\b(?:do not|don't|without|can you|why)\b", phrase, re.I)):
            continue
        if _BUILD.search(phrase) and not re.search(r"(?:编译|构建)(?:的)?(?:方案|设计|说明|教程)", phrase):
            requirements.add("build")
        if ((_TEST.search(phrase) or (bare_terms and _TEST_BARE.search(phrase)))
                and not re.search(r"(?:测试|单测|pytest|XCTest)(?:的)?(?:方案|设计|说明|教程|原理|介绍|对比|来历)", phrase)):
            requirements.add("test")
    return requirements


def command_check(argv):
    """识别真实构建/测试命令 → (kind, xcode_action, covers_build)。

    covers_build：测试回执能否顺带满足构建要求——只有 xcodebuild test
    成立：它构建全部 target 且输出守卫要求「Executed ≥1 tests + TEST
    SUCCEEDED」。pytest/swift test 只编译被测试 import 的模块，不 import
    实现的平凡测试 exit 0 洗白不了带语法错误的主代码（QA-02，M102 对抗
    评审实证），构建要求须 compileall/swift build/tsc 类回执单独满足。
    自写检查脚本（python verify.py / python -c / node verify.js）永不产生回执。"""
    if not argv or any(token.split("=", 1)[0] in _NO_CHECK for token in argv[1:]):
        return None
    command, *args = argv
    from proto.exec.contracts import program_name
    program = program_name(command)
    if program == "xcrun" and args[:1] == ["xcodebuild"]:
        program, args = "xcodebuild", args[1:]
    elif program == "xcrun" and args[:1] == ["swiftc"]:
        program, args = "swiftc", args[1:]
    if program == "npx":
        while args[:1] in (["-y"], ["--yes"]):   # npx -y tsc 与 npx tsc 同义（复审 NEW-03）
            args = args[1:]
    if (program in ("python3", "python") and args[:2] == ["-m", "pytest"]) or program == "pytest":
        return "test", "", False
    if program in ("python3", "python") and args[:2] == ["-m", "unittest"]:
        # 零依赖 Python 的标配测试运行器（TASTE-09）——无 pytest 的纯标准库项目也能拿回执
        return "test", "", False
    if program in ("python3", "python") and args[:2] == ["-m", "build"]:
        return "build", "", False
    if program in ("python3", "python") and args[:2] in (["-m", "py_compile"], ["-m", "compileall"]) and (
            args[:2] == ["-m", "compileall"] or len(args) > 2):
        return "build", "", False
    if (program == "swift" and args[:1] == ["test"]) or (
            program in ("npm", "pnpm", "yarn") and args in (["run", "test"], ["test"])):
        return "test", "", False
    if (program == "swift" and args[:1] == ["build"]) or (
            program in ("npm", "pnpm", "yarn") and args == ["run", "build"]):
        return "build", "", False
    if program == "swiftc" and any(arg.endswith(".swift") for arg in args) and (
            "-o" in args or "-typecheck" in args) and not any(
            arg in ("-parse", "-dump-ast", "-print-target-info") for arg in args):
        return "build", "", False
    if program == "node":
        if args[:1] == ["--test"]:
            return "test", "", False
        if args[:1] == ["--check"] and len(args) > 1:
            return "build", "", False
    if program in ("tsc",) or (program == "npx" and args[:1] == ["tsc"]):
        # -v 对 pytest 是 verbose、对 tsc 是 version——只在 tsc 分支拦（TASTE-03）
        if "-v" not in args:
            return "build", "", False
    if program == "jest" or (program == "npx" and args[:1] == ["jest"]):
        return "test", "", False
    if program == "npx" and args[:2] == ["vitest", "run"]:  # 裸 vitest 进 watch 模式只会换来超时回执
        return "test", "", False
    if program == "xcodebuild" and not any(arg in args for arg in ("-list", "-showsdks", "-showBuildSettings")):
        actions = set(args) & {"test", "build", "build-for-testing"}
        if actions == {"test"}:
            return "test", "TEST", True
        if actions in ({"build"}, {"build-for-testing"}):
            return "build", "BUILD" if "build" in actions else "TEST BUILD", False
    return None


# D22 泛化（M102）：按工位工程事实推导确定性回执要求，不依赖任务措辞。
_TEST_FILE = re.compile(r"(?:^|/)(?:test_[^/]+\.py|[^/]+_test\.(?:py|m?js|cjs|ts|tsx)|test\.py$"
                        r"|[^/]+\.(?:test|spec)\.(?:m?js|cjs|ts|tsx|jsx)|[^/]+Tests\.swift"
                        r"|Tests/[^/]+\.swift|__tests__/)")
# 编译型源码后缀 → 工程类别：存在即要求至少一次真实解释器/编译器回执；
# .js/.jsx 无编译步骤，不强求构建回执
_SOURCE_SUFFIX_KIND = {"swift": "swift", "py": "python", "pyw": "python",
                       "ts": "ts", "tsx": "ts", "mts": "ts", "cts": "ts"}
_SKIPPED_DIRS = {"node_modules", "__pycache__", "dist", "build", ".proto-build", ".venv", "venv"}
_WRITE_TOOLS = {"write_file", "edit_file"}


def _classify_source(relative: str) -> set:
    """相对路径 → 工程事实类别（swift/python/ts/test）。反斜杠归一（Windows
    模型常给反斜杠路径）；无点文件名不算源码（「docs/py」不是 .py）。"""
    relative = str(relative).replace("\\", "/")
    name = relative.rsplit("/", 1)[-1]
    kinds = set()
    if "." in name:
        kind = _SOURCE_SUFFIX_KIND.get(name.rsplit(".", 1)[-1].lower())
        if kind:
            kinds.add(kind)
    if _TEST_FILE.search(relative):
        kinds.add("test")
    return kinds


def _scan_project_sources(folder):
    """有界扫描工位现存源码/测试文件。os.walk 原地剪枝依赖目录（TASTE-07：
    rglob 会先遍历完 node_modules/.venv 再跳过，真实工程数万文件白扫），
    封顶 512 个文件。"""
    kinds = set()
    if folder is None:
        return kinds
    try:
        base = Path(folder).resolve()
        examined = 0
        for root, dirs, files in os.walk(base, topdown=True, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in _SKIPPED_DIRS)
            for name in files:
                if examined >= 512:
                    return kinds
                examined += 1
                kinds |= _classify_source(name if root == str(base)
                                          else f"{Path(root).relative_to(base).as_posix()}/{name}")
    except (OSError, ValueError, RuntimeError):
        pass
    return kinds


def _collect_source_kinds(workspace, directory, trace):
    """工程事实收集：磁盘现存、本轮轨迹写入、package.json 声明脚本与
    包管理器、工位目录本体。written 只统计落在当前工位内的写入（QA-09：
    会话在别处写过一个 .py 不该让纯文档工位永久欠构建回执）。"""
    root = getattr(workspace, "root", None)
    folder = None
    if root is not None:
        try:
            base = (Path(root) / str(directory)).resolve()
            base.relative_to(Path(root).resolve())
            folder = base
        except (OSError, ValueError, RuntimeError):
            folder = None
    disk = _scan_project_sources(folder)
    prefix = str(directory).replace("\\", "/").rstrip("/") + "/" if directory else ""
    written = set()
    for row in trace or []:
        # 只认真实写入：write_file/edit_file 落盘才有 written_path；旧 schema-1
        # 会话的写入行只有 args.path，按工具名回退（QA-08）。read_file 不算——
        # 只读分析会话不因此欠回执
        path = row.get("written_path")
        if not path and row.get("tool") in _WRITE_TOOLS:
            path = str((row.get("args") or {}).get("path") or "")
        if path and (not prefix or str(path).replace("\\", "/").startswith(prefix)):
            written |= _classify_source(path)
    manager, scripts = _package_scripts(folder, {"package.json"}) if folder is not None else ("", [])
    return disk, written, scripts, manager, folder


def _has_swift_sources(workspace, directory, trace) -> bool:
    """M81 的 Swift 工程事实判定；M102 起主判定统一走 source_requirements。"""
    disk, written, *_rest = _collect_source_kinds(workspace, directory, trace)
    return "swift" in (disk | written)


def source_requirements(workspace, directory, trace, task_text="", acceptance="",
                        force_disk=False) -> set:
    """D22 泛化（M102）：工位工程事实 → 确定性回执要求。

    本轮轨迹写入的 Swift/Python/TS 源码或测试文件**无条件**强制——自己
    写的实现必须真编译/真跑测试，自写静态检查脚本不能自证完成；磁盘
    现存源码与 package.json 声明的 build/test 脚本只在工程任务（任务或
    验收文本命中 engineering_topic）下强制——只读分析类会话不因工位里
    本来就有代码而欠编译回执。force_disk=True 时磁盘事实无条件计入：
    会话里跑过 run_python/run_command、或上一工作片因缺回执被拒（重试片
    不降级放行，TASTE-02）都不是纯阅读。"""
    disk, written, scripts, *_rest = _collect_source_kinds(workspace, directory, trace)
    engineering = force_disk or engineering_topic(task_text) or engineering_words(acceptance)
    kinds = written | (disk if engineering else set())
    checks = set(scripts) if engineering else set()
    if kinds & {"swift", "python", "ts"}:
        checks.add("build")
    if "test" in kinds:
        checks.add("test")
    return checks


def minimal_check_hint(workspace, directory, trace, required=None) -> str:
    """缺回执时的最小出路：按**实际缺失的项**与工位真实形态给出可直接
    复制的最小命令——有 Package.swift 才推 swift build（纯 .swift 推
    swiftc -typecheck）；有 package.json 声明才推 manager run；无声明
    的 JS 测试推 node --test；解释器按本机 PATH 选 python3/python。
    对齐「报错必须附带修复建议」的品德——不做不给出路的密码学式拒绝。"""
    disk, written, scripts, manager, folder = _collect_source_kinds(workspace, directory, trace)
    kinds = disk | written
    wanted = {"build", "test"} if required is None else set(required)
    interpreter = "python3"
    try:
        programs = workspace.command_environment(("python3", "python"))["programs"]
        interpreter = "python" if programs.get("python") and not programs.get("python3") else "python3"
    except (AttributeError, KeyError, OSError, RuntimeError):
        pass
    commands = []
    if "build" in wanted:
        if "python" in kinds:
            commands.append(f"`{interpreter} -m compileall .`（构建）")
        if "swift" in kinds:
            has_manifest = folder is not None and (folder / "Package.swift").is_file()
            commands.append("`swift build`（构建）" if has_manifest
                            else "`swiftc -typecheck <源文件…>`（构建，数组 argv 列出文件）")
        if "ts" in kinds:
            commands.append("`npx tsc`（构建）")
        if "build" in scripts:
            commands.append(f"`{manager} run build`（构建）")
    if "test" in wanted and ("test" in kinds or "test" in scripts):
        if "python" in kinds:
            commands.append(f"`{interpreter} -m pytest`（测试，无 pytest 可用 `-m unittest`）")
        elif "test" in scripts:
            commands.append(f"`{manager} run test`（测试）")
        else:
            commands.append("`node --test`（测试）")
    return "最小回执：" + "、".join(commands) + "。" if commands else ""


def verification_receipt(workspace, arguments, result):
    check = command_check(arguments.get("argv", []))
    if check is None or not isinstance(result, dict) or type(result.get("exit")) is not int:
        return None
    try:
        cwd = workspace._abs(arguments.get("cwd", "")).resolve().relative_to(workspace.root.resolve())
    except (OSError, ValueError, RuntimeError):
        return None
    kind, xcode_action, covers_build = check
    stdout = result.get("stdout", "")
    reason = result.get("reason", "")
    if result.get("timeout"):
        reason = "timeout"
    elif not reason and result["exit"] != 0:
        reason = "nonzero_exit"
    elif not reason and result.get("backend") not in ISOLATED:
        reason = "not_isolated"
    elif not reason and xcode_action and (
            f"** {xcode_action} SUCCEEDED **" not in stdout.splitlines() or (xcode_action == "TEST" and not re.search(
                r"Executed [1-9][0-9]* tests?[, ]|Test run with [1-9][0-9]* tests?", stdout))):
        reason = "xcode_confirmation_missing"
    checks = ["build", "test"] if kind == "test" and covers_build else [kind]
    return {"checks": checks, "cwd": cwd.as_posix(), "exit": result["exit"],
            "backend": result.get("backend", ""), "reason": reason}


def missing_checks(required, trace, directory):
    remaining = set(required)
    if not remaining:
        return []
    reasons = {}
    for row in reversed(trace):
        if row.get("written_path"):
            break
        receipt = row.get("verification")
        if (not isinstance(receipt, dict) or not isinstance(receipt.get("cwd"), str)
                or not isinstance(receipt.get("checks"), list) or not isinstance(receipt.get("reason"), str)):
            continue
        if not Path(receipt["cwd"]).is_relative_to(Path(directory or ".")):
            continue
        matching = {check for check in remaining if check in receipt["checks"] and check not in reasons}
        if receipt["reason"]:
            reasons.update({check: receipt["reason"] for check in matching})
        else:
            remaining.difference_update(matching)
        if not remaining:
            break
    labels = {"build": "本地构建", "test": "实际运行测试"}
    # 人话原因（TASTE-06）：原始码保留在尾部供既有断言与日志检索
    human = {"not_verified": "尚无有效回执", "nonzero_exit": "命令以非零退出码失败",
             "timeout": "命令超时", "xcode_confirmation_missing": "Xcode 成功标记缺失",
             "not_isolated": "回执来自未隔离后端——当前后端无法产生有效回执，"
                             "不要重跑同一命令；需要主人启用隔离执行后端，或在交付报告说明环境限制"}
    return [f"{labels[check]}缺少同工位的有效命令回执（{human.get(reasons.get(check, 'not_verified'), reasons.get(check, 'not_verified'))}：{reasons.get(check, 'not_verified')}）"
            for check in sorted(remaining)]
