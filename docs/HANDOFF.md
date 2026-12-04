# PROTO 交接文档（HANDOFF）

> 目的：让下一位接手者（或下一个会话）在 30 分钟内接上这条线——知道这是什么、怎么跑、
> 哪里可靠、哪里有坑、当前进行到哪。设计细节看 [DESIGN.md](DESIGN.md)，进度看
> [PROGRESS.md](PROGRESS.md)，风险账本看 [DEBT.md](DEBT.md)；本文只讲「接手需要的操作事实」。
>
> 更新：2026-12-04（M102：确定性验收推广到 Python/TS 工具链，done 时点重估工程事实——D22 主体偿还；M101：决策内容偏差软纠偏；M98–M100 见修复清单）。
>
> **维护约定**：改了行为就同步改本文——修复清单补一行、边界变化改说法、完成的事项从
> 「下一步」划掉；与 PROGRESS/DEBT 同一提交内更新，不留「下一轮再补文档」的欠账。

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

### 2.2 Windows（M90 适配、M92 起有一键脚本，边界见 §5）

**一键（推荐）**：

```powershell
git clone <repo>; cd proto-agent
scripts\deploy.bat        # venv(.venv-win) → 安装 → 部署向导；实际逻辑在 deploy.ps1
scripts\start-console.bat # 日常启动；端口 8431，防双开，PROTO_PYTHON 可覆盖解释器
```

**手动（等价）**：

```powershell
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
| 导入/运行/测试 | M90 修复后可用（见 §4 修复清单）；M91 起测试全绿（见下） |
| 执行后端 | **无沙盒后端**（runsc=Linux、sandbox-exec=macOS）。默认 `auto`→`none`：`run_python`/`run_command` **不进审批队列，直接可观察拒绝**（D30/M91——批准救不了没有后端的机器，提示模型转文件产出或请主人开后端）。要真实执行需显式 `PROTO_EXEC_BACKEND=subprocess`（未隔离，**每次调用都要主人批准**，owner_only） |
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
- **验收两级**：确定性门（missing_checks：任务/验收契约要求 build/test 时必须有真实命令回执；
  工位写入的 Swift/Python/TS 源码或测试文件强制真实回执——done 时点重估，磁盘现存源码
  在工程任务/跑过命令/重试片时强制，只读分析豁免；测试回执不洗白构建——只有带输出守卫的
  xcodebuild test 顺带算构建）→ LLM 语义门（独立上下文）。
- **模型故障**：`model_invalid_response`/限流→熔断→M81 自动续航（冷却 10 分钟、每 run 24 次）；
  供应方额度用尽只隔离该接入并一次性告知主人（M83）。
- **自我事实**：`self_fact_prompt` 注入 id/名称/生命周期/自治状态/**运行环境**（M91 起：
  OS/机器/Python/执行后端/是否沙盒，运行时权威提供不靠模型推断）。问「你运行在什么操作系统上」
  走零模型快通道；执行循环实证的环境信息以文件/轨迹为准，两侧共享同一后端真值。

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

| M93（2026-12-02） | 模型与模型组面板：组编辑器卡片化（拖拽排序+序号徽章+计数）、
 保存后自动回新增态防静默覆盖（含常驻编辑/新增提示）、接入区与组区同构折叠（.model-fold，术语统一「模型接入」）、当前选择摘要行、
 全部下拉自绘箭头/分组/徽章。CSS 层级注意：`background` 简写会清 background-image，
 箭头由「同特异性更靠后」的带图简写提供 |
| M94（2026-12-02） | Agent 创建与舰队卡片：`proto/web/index.html` 与 CLI 去掉误导性「保存草稿」改为「创建 Agent」（仍保留先预览边界与默认不启用后台自治）；`proto/fleet/manager.py` 的 `activity_of` 取消未知事件兜底「交互中」改「待命」并补齐熔断/受阻/协作等标签、`_stored_view` 给默认「待命」消除 `?`；卡片明确前缀「自治：…」「动态：…」按语义着色（待命灰、仅受阻红），待启用卡片直给高亮「启用自治」按钮、当前选中卡加蓝框标记 |
| M95（2026-12-02） | 交叉检查打磨 8 项修复：伙伴视角刷新前恢复并隐藏 `.tech` 提示；参数名点击锁定/解锁生效；额度行内编辑防 8 秒轮询销毁、开放 `global_calls` 可改、支持 `0` 上限并去 repr；`force_act`/审批拒绝（防 `undefined`）/指派任务/交付项错误全量中文化与 `window.__EVT` 审计链中文化；空舰队态自动切舰队级页签、执行链不卡「同步中…」、模型面板不误报顶栏刷新失败；聊天超长前置拦截与失败还原输入框；表单回车 `event.submitter` 判空；`_stored_view` 补 `muted: False` |
| M96（2026-12-03） | 模型接入防呆与可诊断性：Web 模型面板新增「供应商预设」快捷填充（复用 `client.PRESETS`，含智谱 Coding Plan Anthropic/OpenAI、智谱按量 PaaS、OpenAI、DeepSeek、Ollama）与「测试连通」按钮（`POST /api/models/test`，只读最小探针不写盘不触熔断不清空输入框密钥，给出 HTTP 状态/`provider_code`/目标 URL/针对性排查建议）；`CircuitBreaker` 与 `activity_reply` 对 403/401/404 透出 `provider_code` 并引导到模型面板测试连通 |
| M97（2026-12-03） | 预置人设扩到 9 个（新增测试工程师/数据分析师/技术写作/可靠性工程师）并在 `personas.PERSONA_PRESETS` 单一来源化（id/name/description/text/seed_goal/params）；`GET /api/persona-presets` 供前端启动拉取，新建面板下拉带描述、选中显示人设全文+预设目标提示，右侧 chips tooltip 升级；CLI 向导同源并打印「描述｜预设目标」，自由填写改动态末项 |
| M98（2026-12-03） | 审批策略按安全等级：`config/approval_policy`（visible_write=ask/auto + daily_limit，修订锁+审计），自治弹窗新增四级表（只读自动/工作区写跟后端/可见写可配/不可逆永远人工）；自动通过同时覆盖自主与指派任务、消耗 24h 配额、owner_only 与不可逆永不放行；`GET/POST /api/agents/{id}/approvals`；修复遗留 `/api/quota` 重赋对象导致不持久化且队列不生效的 bug |
| M99（2026-12-03） | 同密钥按 Agent 并行：`ModelPressure` 增加 `parallel_per_agent` 开关（sqlite `model_pressure_config` 持久，默认关）；开启后在途单飞 lane 键加 agent scope——各 Agent 同 Key 可并行、同 Agent 内仍串行，`admit/snapshot` 带 `scope=fleet_id`；**限流/额度冷却表仍按凭据全舰队共享**（并行不绕开 429/额度隔离）；`GET /api/models` 附 `pressure` 状态、`POST /api/models/pressure {enabled}` 切换；模型面板新增开关与风险提示（并发上升易触发限流、额度消耗更快） |
| UI 补（2026-12-03） | 关闭交互统一：所有弹窗改为右上角 ×（共享 `.panel-close` 绝对定位，hover 反馈，标题右留白防重叠），移除自治弹窗底部行、模型接入折叠区内与各弹窗行内的「关闭」按钮（`form[method=dialog]` 改回常规文档流）；`agent-create-panel` 的 × 沿用 `id=agent-create-cancel` 兼作保存期间防误关守卫（主人指出按钮放哪都别扭） |
| M100（2026-12-03） | 失败重试策略可配（主人要求「次数/间隔/耗尽后等待再重置」页面上可配）：`proto/runtime/model_retry.py` 新增 `ModelRetryPolicy`（协调库单例表 `model_retry_config` 持久，全舰队共享），`max_retries`(0–50,默认3)/`retry_interval_s`(0–3600,默认10)/`exhausted_wait_s`(10–86400,默认600)；`runs._wait_for_model` 与 `auto_recover` 改用配置，供应方 Retry-After/额度重置/熔断冷却仍优先（配置只是下限）；硬顶不开放：自动续接总轮数 24、`model_request_failed` 最多重试 1 次（但受 `min(1, max_retries)` 约束——主人设 0 即全不重试）；`GET /api/models` 附 `retry_policy`、`POST /api/models/retry-policy` 部分更新（`{"self":1}` 等撞名 400 不 500；configure 持锁落盘防并发丢写）；模型面板「失败重试策略」折叠区（三输入+人话摘要+空/非法输入就地中文提示不静默存 0，轮询不覆盖正在编辑的输入）；auto_recover 不唤醒熔断冷却中的 Agent、轮询间隔跟随配置（5–30s）。审查登记 **D34**：熔断器(3 次/600s)会把高次数短间隔配置的实际节奏拉长，需专项设计对齐。测试桂点：原 `_MODEL_RETRY_DELAYS` monkeypatch 改为 `retry_policy.configure(...)`（m71×2、decision transport×2），m64 Node 桩扩断言 |
| M101（2026-12-03） | 决策内容偏差软纠偏（主人质询「为何从未闭环」→ 日志归因 13/14 同 detail、0 succeeded → 根治）：`decision_stream` 失败分类边界归位——内容偏差（决策写成正文/缺 tool/参数非 JSON/坏 JSON 体/空回复/多余决策合并失败/NaN 参数）一律原文交回执行循环走「决策格式错误，请修正」，不再升级 `model_invalid_response`；仅传输层故障（截断/超时/error 对象/事件序列错乱）保留 raise；连续 3 拒升级 `_model_stalled` 恢复熔断/组 failover（防系统性坏接入烧满步骤）；空回复纠偏文案改「回复为空或不可解析」。旧边界测试两处按新契约改写（安全性质「无效决策构造不出动作」测试锁死）；`test_m101_decision_soft_repair.py` 12 例含端到端复现生产形状 → succeeded。真机实测被 key 失效挡住（四组合全 401 type 1000；智谱网关把路由缺失包成 200+`404 NOT_FOUND` 体，探活必须读体不能只看状态码；路径维持 `/v1/messages`），待换 key 复测 |
| M102（2026-12-04） | 确定性验收推广到 Python/TS 工具链（D22 主体偿还，服务 G2/G3；含双独立评审返工）：回执要求迁到 **done 判定点重估**（修掉 M81 入口冻结漏洞——空工位起步边写边完成整段绕过回执门，m81 的 typecheck 测试实为平凡通过）；本轮**写入**的 Swift/Python/TS 源码或测试文件**无条件**强制真实回执，磁盘现存源码与 package.json 声明脚本在工程任务（`engineering_topic` 已剥离 `\n[` 菜单污染）**或**会话跑过执行类工具/上一片因缺回执被拒时强制（只读分析豁免，`read_file` 不算写入）；回执命令补 `py_compile/compileall`、`swiftc -typecheck`、`npx tsc`、`node --check/--test`、`npx vitest run`/`npx jest`、`python -m unittest`；**测试回执不洗白构建**——只有带输出守卫的 xcodebuild test 顺带算 build，pytest/swift test/npm test 只算 test（平凡测试骗不过主代码语法错误）；`tsc --showConfig/--init/-v` 等假旗标不算回执；自写脚本（`python verify.py`/`python -c`）永不构成回执；裸词「单元测试/XCTest/pytest」只认验收契约（任务正文提这些多半是讲解）；缺回执观察附**按实际缺失项与工位形态**的最小命令（有 Package.swift 才 swift build、纯 .swift 推 swiftc -typecheck、解释器按 PATH），拒绝原因人话化（not_isolated 明确不重跑同一命令）；`inspect_build` 纯源码工位（含纯 TS/Swift）给可达命令。源码强制只作用于绑定工位的会话。改动面：`proto/exec/engineering.py`、`proto/exec/agentic.py`、`proto/skills/local-verification`。测试：`tests/test_m102_deterministic_acceptance.py` 76 例 + 旧断言按新契约改写 + m30/m70 套桩适配（m30 fixture 先设 sandbox-exec 再建 agent——run_command 能力等级在注册时固化） |

测试侧：`tests/conftest.py` 的能力探测与三个显式标记（requires_symlink / requires_posix_mode_bits / requires_auto_execution_backend）；进化沙盒机制用例用 `sandbox_test_backend()`，直调用例用 `subprocess_execution`。

## 5. Windows 下的结构性边界（接手必读）

1. **没有沙盒**。`WORKSPACE_WRITE` 在 macOS 上意味着「沙盒内写遏制+禁网」；在 Windows
   上任何代码执行都是未隔离的。默认失败关闭是对的；开 `subprocess` 后每一次
   `run_python`/`run_command` 都是 owner_only 审批——自主性在 Windows 上被结构性截断为
   「主人逐命令把关」。要做无人值守 Windows 交付，需要先做 Windows 隔离后端
   （Job Object + 受限令牌，或 WSL2 里跑 runsc——后者改动更小）。
2. **工具白名单没有 Windows 原生工具**（`cmd`/`pwsh`/`msbuild`/`dotnet` 不在表里），
   Agent 不能装依赖（pip 也不在表里）。当前实际可用：python 系（本机装了的）。
3. **符号链接测试**需要开发者模式；M91 起 conftest 运行时探测链接能力，不可达的用例
   **带理由跳过**而不是失败（见 §9 测试编写约定）。
4. **授权不一致（D10）**：pyproject 写 MIT、LICENSE 是 AGPL-3.0，发布前必须由权利人定夺。

## 6. 自主性监督实验（2026-12-01，Windows 实测）

实验设置：Windows 11 + Python 3.14 + 智谱 GLM-5.3/flash（Anthropic 兼容端点）；
人设=全栈软件开发专家（自由文本，无预设）；autonomy=auto；主人优先级=
「先弄清本机环境再选型，端到端做出本机可运行可验证的软件」；执行后端先 `none` 后 `subprocess`。

关键观测（证据在 `proto-win-lab/proto_data`，逐条可复查）：

1. **聊天态不知道自己在哪**：问「你运行在什么操作系统上」→ 诚实答「不知道」，只能确认
   时区 +08:00，拒绝用时区推断 OS，主动请求执行探针。与代码审计一致：自我事实不含平台。
   **（M91 已修复该割裂：environment 事实进自我认知与快通道，同样的问题现在会直接答
   Windows-11/AMD64 并注明是运行时注入的权威事实。）**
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

## 7. 下一步（按优先级，2026-12-04 刷新）

1. **macOS 复跑全量**：M90/M91/M102 生产改动全部平台分支或契约修复（POSIX 路径为恒等变换），
   但按仓库纪律应在 macOS 实测基线未回归后才算真正关闭；m81 的 typecheck 用例在 M102 后
   才真正检验回执门（此前是入口冻结漏洞下的平凡通过）。
2. **D32 Windows 隔离执行方案决策**：WSL2+runsc（推荐，复用现有后端；本机 2026-12-04 探测
   WSL 未安装）或 Job Object 原生后端——无人值守交付（G1/G4）在 Windows 上的结构性前提；
   M102 后 Windows 无后端时回执门诚实 awaiting_retry，不放行也不误导。
3. D27 `model_invalid_response`：按 detail 分类积累样本（M90 实验新增 Windows 样本：
   glm-5.3 Anthropic 端点决策流多次触发熔断）。
4. ~~D11/D22 通用确定性验收推广到 Python/JS 工具链~~（M102 偿还主体，2026-12-04）；
   剩余窄尾（语义质量 LLM 判定 + 三条件交集漏网）并入 D11 专项。
5. D10 授权不一致：pyproject(MIT) vs LICENSE(AGPL-3.0)，权利人定夺后统一。
6. D33 per-agent 模型覆盖：选择当前是舰队级（面板语境易误解）；舰队分工明确后按「舰队默认+成员覆盖」模式实施。

~~已完成~~：approve-then-refuse（D30，M91）、自我事实环境块（M91）、测试平台标记（D31，M91）。

## 8. 测试编写约定（M91 起，跨平台信号干净的前提）

新用例按能力需求选工具，**环境不可达用带理由的 skip 表达，失败只留给真回归**：

| 场景 | 用法 |
|---|---|
| 用例要创建符号链接 | `@requires_symlink`（conftest 启动时探测；Windows 无开发者模式时跳过并注明 WinError 1314） |
| 断言 0600 等 POSIX 权限位 | `@requires_posix_mode_bits`（Windows chmod 只映射只读标志，断言必假） |
| 循环里 run_* 需按 WORKSPACE_WRITE 自动放行 | `@requires_auto_execution_backend`（需要 sandbox-exec/runsc；Windows 无隔离后端按设计失败关闭） |
| 直调 `run_python`/`run_command` 的机制用例 | 测试参数加 `subprocess_execution` fixture（Windows 显式未隔离后端；POSIX 恒等） |
| 进化沙盒机制（评分/归档/超时） | `Sandbox(timeout_s=…, backend=sandbox_test_backend())`（机制不需要真隔离） |
| Windows 上的 CLI 桩 | 写 `.cmd`（`@echo` 出标记串；Popen 可执行），POSIX 分支保留 sh 桩 |
| 回环 HTTP 测试的请求助手 | 头里带 `Connection: close`——Windows keep-alive 拆除会丢响应，且**非幂等 POST 不可重试** |
| 在 ZCode 宿主内跑全量 | conftest 的 `pytest_configure` 会把 Electron fallback 垫片目录（`node-fallback`）从 PATH 剥离——`node.CMD` 过不了内联 `-e` harness 的 cmd 引号重排（stdout/stderr 丢失，2026-12-04 两次宿主全量实证）；被剥后 Node UI 用例走既有「Node is not installed」skip，PATH 里真实 node.exe 不受影响 |

踩过的坑（别再踩）：反斜杠别进锚点字符串（工具链传输会吃掉一层）；装饰类方法时锚点要带
缩进；`str(relative_to(...))` 在 Windows 出反斜杠——契约路径一律 `as_posix()`。

## 9. 实验环境速查（本轮遗留的可复查现场）

- 仓库：`D:\Users\rhyth\GithubProjects\proto-agent`（main，提交见 git log M90/M91）
- 实验数据：`D:\Users\rhyth\GithubProjects\proto-win-lab\proto_data`（舰队/审计/工作区全在）
- 控制台：`http://127.0.0.1:8499`（token 在该目录 proto.env；实验后停服，重启命令见 §2.2）
- 操作脚本：`proto-win-lab\lab.py`（proposals/approve/goals/runs/live/chat/timeline）
- Agent：id `proto_data`，名「默认」，人设=全栈软件开发专家，autonomy=auto
- 工位：`proto_data\workspace\projects\goal-8390bb6b\`
- 提醒：proto.env 里仍有实验用的智谱 key（0600），不用时删除该文件
