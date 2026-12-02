# PROTO 交接文档（HANDOFF）

> 目的：让下一位接手者（或下一个会话）在 30 分钟内接上这条线——知道这是什么、怎么跑、
> 哪里可靠、哪里有坑、当前进行到哪。设计细节看 [DESIGN.md](DESIGN.md)，进度看
> [PROGRESS.md](PROGRESS.md)，风险账本看 [DEBT.md](DEBT.md)；本文只讲「接手需要的操作事实」。
>
> 更新：2026-12-01。本轮包含 Windows 平台适配（M90，见 PROGRESS）与自主性监督实验。

## 1. 这是什么（一段话）

PROTO 是单机多 Agent 的「可控成长型 Agent」原型：内核（L1 锚定/预算/审计）之上，
用**持久化的数值内在状态**（12 参数 + 欲望缺口 + PAD 情绪 + OCEAN 人格）调制同一个 LLM
的行为；空闲时由心跳驱动「GoalForge 立项 → 交付阶梯（学习/设计→实现→本机验证→就绪交付）
→ Agentic 循环执行 → 独立质量门验收」。自主不等于扩权：所有对外动作、不可逆动作、
未隔离执行都要主人批准；一切变化进哈希链审计。

**它不是**：多租户服务、可信自进化系统、完整对抗隔离沙盒（见 DEBT D5/D12/D13）。

## 2. 快速跑起来

### 2.1 macOS / Linux（原生形态）

```bash
git clone <repo> && cd proto-agent
bash scripts/deploy.sh          # 向导：模型/key/令牌/人设，产物 proto_data/proto.env
python3 -m proto.web            # 控制台；浏览器自动打开（token 在 URL 片段）
python3 -m proto.run            # 或终端 REPL
python3 -m pytest -q            # 回归（需 pip install -e '.[dev]'）
```

macOS 有 `sandbox-exec` 隔离后端：`run_python`/`run_command` 工作区内自动放行，
可以真实编译/测试。生产实例（作者的监督环境）就是这条路。

### 2.2 Windows（本轮 M90 适配后可用，边界见 §5）

```powershell
git clone <repo>; cd proto-agent
python -m venv .venv-win
.venv-win\Scripts\python -m pip install -e '.[dev]'
cd <你的数据目录>   # 建议放仓库外，如 ..\proto-win-lab
<path>\.venv-win\Scripts\python -m proto.deploy --provider zhipu-coding ^
    --api-key <KEY> --model glm-5.3 --fast-model glm-5.3-flash ^
    --token <16位以上强令牌，弱令牌会被自动升级> --persona "你的人设" --yes
<path>\.venv-win\Scripts\python -m proto.web --data-dir .\proto_data --port 8499 --no-open
```

Windows 关键差异：

| 事项 | 状态 |
|---|---|
| 导入/运行/测试 | M90 修复后可用（见 §4 修复清单） |
| 执行后端 | **无沙盒后端**（runsc=Linux、sandbox-exec=macOS）。默认 `auto`→`none`：`run_python`/`run_command` 一律失败关闭。要真实执行需显式 `PROTO_EXEC_BACKEND=subprocess`（未隔离，**每次调用都要主人批准**，owner_only） |
| 行尾 | 仓库钉死 LF（.gitattributes）；技能 frontmatter 解析已做 CRLF 容错。**别用 `core.autocrlf` 覆盖 eol=lf 属性** |
| 单实例锁 | 走无 fcntl 的 fallback 路径；M90 修复了「陈旧锁不回收」和「os.kill(pid,0) 在 Windows 会真杀进程」两个 bug |
| 测试 | **1409 passed / 79 skipped / 0 failed**（M91，Python 3.14.10）。跳过项全部带理由：符号链接需开发者模式、POSIX 权限位断言、run_* 自动放行需隔离后端；失败只留给真回归 |

### 2.3 控制台 API（脚本操作用）

- 鉴权：请求头 `X-Proto-Token: <token>`（token 在 `proto_data/proto.env`）。
- 多 Agent 时用 `X-Proto-Agent: <id>` 选定成员。
- 常用：`GET /api/agents`、`GET /api/goaltree`、`GET /api/runs?limit=`、`GET /api/runs/{id}/timeline`、
  `GET /api/activity/live`、`GET /api/proposals`、`POST /api/proposals/{id}/accept|deny`、
  `POST /api/chat` `{"text":...}`、`POST /api/agents/{id}/autonomy` `{"enabled":true,"mode":"auto"}`、
  `POST /api/priority` `{"text":...}`。
- 注意：Windows 下 shell 传中文 JSON 建议 `--data-binary @file.json`（UTF-8），
  直接命令行内联中文会按本地代码页编码导致 `invalid_json`。

## 3. 代码地图（接手者视角）

```
proto/
  kernel/    L1：anchor(HMAC主人锚定) budgets(三分池) audit(哈希链) kernel(高危拦截)
  state/     L2：12参数/PAD/欲望/身份(OCEAN)——权威数值状态，单一写者
  metacog/   L3：归因/内化/策略/兴趣/调度器（节律：反思/GoalForge 4h/深度回顾）
  memory/    长期记忆流（episode/fact/reflection，相关×时近×重要检索，72h 半衰）
  goals/     GoalTree + GoalForge（想法质量循环：素材→重组→批评→至多一项立项）
  exec/      L4：agentic(观察-行动循环) sessions(持久执行会话) router(工具管线)
             contracts(参数schema) work_context(上下文投影/压缩) plan_evidence
  quality/   独立质量门（验收员看不到执行者叙述，失败关闭）
  tools/     codetools(文件族+run_python/run_command) code_index webtools fleettools bridge
  plugins/   ToolPack 装配（能力级别/只读/观察限额单处声明）
  profile/   personas(预设) identity(OCEAN) self_facts(生命周期/自我事实) taste methods
  runtime/   组合根 agent.py(2469行,活的Agent) autonomy(策略) study(自主学习)
  fleet/     AgentManager/RunCoordinator/公司组织；coordination/ sqlite 枢纽
  web/       控制台 server.py + 单页 index.html（与 Electron 共用）
  evolution/ L5 候选评估（晋升≠热替换，D13）
  work/      journal(目标接力日志) handoff(同谱系阶段文件交接) delivery(iOS回执)
```

关键机制速记：

- **心跳**（web 端默认 30s）→ `maybe_proactive`：欲望增长→张力/缺口越阈→GoalForge→
  `work_on_goal`→`AgenticLoop`（自主目标 24 步/片 + 重试 12 步）。
- **工作片计数**：`goal_delivery` 里 slices（未验收片，上限 12）/stalled（零增量片，上限 2）
  /auto_retries（自动恢复上限 3）；超限 blocked，活动中心可恢复。
- **验收两级**：确定性门（missing_checks：任务要求 build/test 时必须有真实命令回执；
  工位有 .swift 也强制编译回执）→ LLM 语义门（独立上下文）。
- **模型故障**：`model_invalid_response`/限流→熔断→M81 自动续航（冷却 10 分钟、每 run 24 次）；
  供应方额度用尽只隔离该接入并一次性告知主人（M83）。
- **自我事实**：`self_fact_prompt` 只注入 id/名称/生命周期/自治状态——**没有平台/OS 信息**，
  Agent 只能靠执行工具实证自己的运行环境（本轮实验证实了这条路径，也证实了聊天态确实不知道）。

## 4. M90 Windows 适配修复清单（2026-12-01）

| 文件 | 问题 | 修复 |
|---|---|---|
| `proto/exec/plan_evidence.py` | 模块级 `os.O_DIRECTORY\|O_NOFOLLOW` 在 Windows 不存在 → **全运行时导入即崩**（61 个测试文件无法收集） | 旗标 `getattr(...,0)` 降级；`_directory` 无 dir_fd 平台走「逐级符号链接检查+路径打开」分支 |
| `proto/exec/context.py` `proto/tools/code_index.py` | `os.O_NOFOLLOW` 调用期崩溃 | 同上 getattr 降级（与 engineering/execution_log 既有口径一致） |
| `proto/tools/codetools.py` `_run_bounded` | `preexec_fn`/`start_new_session`/`killpg` 均为 POSIX 语义，Windows 直接抛异常 | 平台分支：Windows 用 `proc.kill()`，孙进程清理靠管道关闭分支；子进程环境补 `SystemRoot` 等（缺它 python.exe 无法初始化） |
| `proto/web/discovery.py` | `st_uid != os.getuid()` Windows 无此 API | 仅 POSIX 校验属主 |
| `proto/skills/__init__.py` | frontmatter `split("---\n")` 对 CRLF 检出文件全数解析失败 | 读取后统一 `\r\n→\n` |
| `.gitattributes`（新增） | Windows `autocrlf` 检出 CRLF 会破坏运行时 | `* text=auto eol=lf` |
| `proto/system/instance_lock.py` | ①陈旧锁（进程死亡残留）不删除直接 `O_EXCL` → 重启必撞 FileExistsError；②`_pid_alive` 用 `os.kill(pid,0)`，**Windows 上这会 TerminateProcess 真杀目标** | ①死持有者 unlink 后重建；②Windows 用 `OpenProcess(SYNCHRONIZE)` 探测 |

## 4b. M91 追加修复（2026-12-02，详见 PROGRESS M91）

| 位置 | 问题 |
|---|---|
| `proto/exec/agentic.py` | D30：后端 none 时执行类工具进审批队列、批准后工具再拒（approve-then-refuse）——现在直接可观察拒绝+出路提示 |
| `proto/profile/self_facts.py`+`agent.self_snapshot` | 自我认知割裂：environment（OS/机器/Python/后端）进自我事实与快通道问答 |
| `proto/exec/observations.py` | `failure_key` 的 base 参数没传给诊断提取——判重键随工位漂移 |
| `proto/exec/contracts.py` | Windows 程序名带 .exe 导致白名单/回执识别必失败——`program_name` 归一化（放契约层防 exec→tools 上行） |
| `proto/evolution/sandbox.py` | preexec_fn/清洁环境补 Windows 分支（M90 漏网） |
| `workspace._list`/`codetools.list_dir`/活动面板 | 路径输出统一 as_posix（相对路径契约是正斜杠） |

测试侧：`tests/conftest.py` 的能力探测与三个显式标记（requires_symlink / requires_posix_mode_bits / requires_auto_execution_backend）；进化沙盒机制用例用 `sandbox_test_backend()`，直调用例用 `subprocess_execution`。

## 5. Windows 下的结构性边界（接手必读）

1. **没有沙盒**。`WORKSPACE_WRITE` 在 macOS 上意味着「沙盒内写遏制+禁网」；在 Windows
   上任何代码执行都是未隔离的。默认失败关闭是对的；开 `subprocess` 后每一次
   `run_python`/`run_command` 都是 owner_only 审批——自主性在 Windows 上被结构性截断为
   「主人逐命令把关」。要做无人值守 Windows 交付，需要先做 Windows 隔离后端
   （Job Object + 受限令牌，或 WSL2 里跑 runsc——后者改动更小）。
2. **工具白名单没有 Windows 原生工具**（`cmd`/`pwsh`/`msbuild`/`dotnet` 不在表里），
   Agent 不能装依赖（pip 也不在表里）。当前实际可用：python 系（本机装了的）。
3. **符号链接测试**需要开发者模式；不开启就跳过不了（会失败而不是 skip）——测试代码
   未做平台标记，接手后可加 `pytest.mark.skipif(sys.platform=="win32")`。
4. **授权不一致（D10）**：pyproject 写 MIT、LICENSE 是 AGPL-3.0，发布前必须由权利人定夺。

## 6. 自主性监督实验（2026-12-01，Windows 实测）

实验设置：Windows 11 + Python 3.14 + 智谱 GLM-5.3/flash（Anthropic 兼容端点）；
人设=全栈软件开发专家（自由文本，无预设）；autonomy=auto；主人优先级=
「先弄清本机环境再选型，端到端做出本机可运行可验证的软件」；执行后端先 `none` 后 `subprocess`。

关键观测（证据在 `proto-win-lab/proto_data`，逐条可复查）：

1. **聊天态不知道自己在哪**：问「你运行在什么操作系统上」→ 诚实答「不知道」，只能确认
   时区 +08:00，拒绝用时区推断 OS，主动请求执行探针。与代码审计一致：自我事实不含平台。
2. **执行态第一件事就是探环境**：分解出的第一阶段目标自带「探测本机环境（OS/工具链）」，
   第 0 步即提交 `run_python platform.platform()+shutil.which(26个工具)`。
3. **每个执行都被权限闸拦**（默认后端下批准后仍 execution_disabled——approve-then-refuse
   的不一致是本轮发现的缺陷）；切 `subprocess` 后逐命令批准放行。
4. **实证发现 Windows 并据此改选型**：`env-report.txt` 记录
   `Windows-11-10.0.26300-SP0/AMD64`、swift/xcodebuild 不适用、node 缺失 →
   「前端重框架不可行 → 纯 Python 标准库 CLI + JSON 持久化」。人设（先探环境、证据说话）
   可追溯地驱动了架构决策。
5. **端到端交付路径**：env-report → design（README 即需求）→ main.py（CLI 备忘录）→
   运行验证 → 验收门。真实结果与剩余差距见 PROGRESS M90 实验记录。
6. **模型侧不稳**：glm-5.3 决策流多次 `model_invalid_response` → 熔断 → M81 自动续航
   按设计接手（D27 在 Windows 复现，detail 仍不足以定位根因）。

## 7. 下一步（按优先级）

1. Windows 隔离执行方案决策：WSL2+runsc（推荐，复用现有后端）或 Job Object 原生后端。
2. approve-then-refuse 修平：后端 `none` 时 `run_python/run_command` 应在提案阶段就说明
   不可执行（或该类工具不进审批队列直接给出可观察错误），不该让主人批准一个必败动作。
3. `self_fact_prompt` 增加「运行环境」事实块（platform.platform()/后端/白名单），
   让聊天态也能诚实回答「我在哪运行」——与 ADR 0017「认识真实的自己」一致。
4. 测试平台标记（symlink/沙盒类用例 skipif），让 Windows CI 信号干净。
5. D27 `model_invalid_response`：按 detail 分类积累样本（本轮新增 Windows 样本）。

## 8. 实验环境速查（本轮遗留的可复查现场）

- 仓库：`D:\Users\rhyth\GithubProjects\proto-agent`（main，本轮提交见 git log M90）
- 实验数据：`D:\Users\rhyth\GithubProjects\proto-win-lab\proto_data`（舰队/审计/工作区全在）
- 控制台：`http://127.0.0.1:8499`（token 在该目录 proto.env；实验后停服）
- 操作脚本：`proto-win-lab\lab.py`（proposals/approve/goals/runs/live/chat/timeline）
- Agent：id `proto_data`，名「默认」，人设=全栈软件开发专家，autonomy=auto
- 工位：`proto_data\workspace\projects\goal-8390bb6b\`
