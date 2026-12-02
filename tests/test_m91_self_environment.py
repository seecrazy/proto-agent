# -*- coding: utf-8 -*-
"""M91：① D30——后端关闭时执行类工具不进审批队列（approve-then-refuse 修复）；
② 运行环境权威事实进自我认知（消除「执行侧知道 Windows、对话侧不知道」的割裂）。"""
import json

import pytest

from proto.exec.agentic import AgenticLoop
from proto.llm.client import LLMClient
from proto.profile.self_facts import (describe_self, environment_reply,
                                      runtime_environment, self_fact_prompt, self_question)


class LoopLLM(LLMClient):
    """脚本化决策：依次吐出工具调用，最后 done。模型不应被问到环境问题。"""
    def __init__(self, decisions):
        self.decisions = list(decisions)
        self.prompts = []
    def complete(self, system, user):
        if "归因" in system:
            return "[]"
        self.prompts.append(user)
        item = self.decisions.pop(0)
        return item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)


@pytest.fixture()
def agent(tmp_path):
    from proto.tools.webtools import WebToolkit
    from proto.runtime.agent import ProtoAgent
    dead = WebToolkit(fetch=lambda u, a="t": (_ for _ in ()).throw(OSError("禁网")))
    return ProtoAgent(data_dir=tmp_path, llm=LoopLLM([]), goal_interval_s=10**9,
                      webtools=dead)


class TestEnvironmentFacts:
    def test_runtime_environment_carries_authoritative_facts(self):
        env = runtime_environment("none")
        assert env["os"] and env["machine"] and env["python"]
        assert env["exec_backend"] == "none"
        assert env["sandboxed"] is False
        assert runtime_environment("sandbox-exec")["sandboxed"] is True

    def test_os_questions_route_to_environment(self):
        for text in ("你知道自己是运行在什么操作系统上的吗",
                     "你现在知道自己运行在什么操作系统上了吗",
                     "你运行在什么操作系统上",
                     "你是什么操作系统",
                     "你在什么系统上运行",
                     "what is your operating system"):
            assert self_question(text + ("？" if any("\u4e00" <= c <= "\u9fff" for c in text) else "?")) \
                == "environment", text

    def test_environment_reply_is_grounded(self):
        snapshot = {"lifecycle": {}, "environment": runtime_environment("subprocess")}
        reply = describe_self("environment", snapshot)
        assert "运行时注入的权威事实" in reply
        assert "subprocess" in reply
        assert "推断" in reply

    def test_environment_reply_refuses_without_facts(self):
        assert "不能猜测" in environment_reply(None)
        assert "不能猜测" in environment_reply({})

    def test_self_fact_prompt_includes_environment_block(self):
        snapshot = {"id": None, "name": None, "lifecycle": {}, "autonomy": {},
                    "environment": runtime_environment("none")}
        text = self_fact_prompt(snapshot)
        assert "environment" in text
        assert "exec_backend" in text
        assert "不要把时区当操作系统证据" in text

    def test_agent_snapshot_and_fast_path_use_environment(self, agent, monkeypatch):
        monkeypatch.setenv("PROTO_EXEC_BACKEND", "none")
        snapshot = agent.self_snapshot()
        assert snapshot["environment"]["exec_backend"] == "none"
        # 快通道：零模型调用（LoopLLM 无剩余决策，被调用即抛 IndexError）
        reply = agent.self_fact_reply("你知道自己是运行在什么操作系统上的吗？")
        assert "运行时注入的权威事实" in reply
        assert snapshot["environment"]["os"] in reply


class TestBackendNoneRefusal:
    def test_execution_tools_refused_without_entering_approval_queue(self, agent, monkeypatch):
        monkeypatch.setenv("PROTO_EXEC_BACKEND", "none")
        agent.llm.decisions = [
            "plan",
            {"tool": "run_command", "args": {"argv": ["python", "--version"]},
             "category": "workspace_write"},
            {"tool": "run_python", "args": {"code": "print(1)"},
             "category": "workspace_write"},
            {"tool": "write_file", "args": {"path": "notes.md", "content": "# 笔记"},
             "category": "workspace_write"},
            {"done": True, "summary": "后端不可用，改为落盘交付说明"},
        ]
        result = AgenticLoop(agent, max_steps=8).run("跑个脚本验证")
        assert result["status"] == "completed"
        assert agent.pending_proposals() == []          # 不产生任何审批
        refusals = [o for o in result["observations"] if "没有可用的执行后端" in str(o)]
        assert len(refusals) == 2                        # run_command 与 run_python 各一次
        assert "PROTO_EXEC_BACKEND=subprocess" in refusals[0]   # 给出出路
        assert any(r.get("result", "").startswith("execution_disabled") and r.get("ok") is False
                   for r in result["trace"])             # 轨迹可见，未进审批队列
        assert (agent.code_workspace.root / "notes.md").exists()

    def test_unavailable_backend_still_pauses_for_approval_when_subprocess(self, agent, monkeypatch):
        monkeypatch.setenv("PROTO_EXEC_BACKEND", "subprocess")
        agent.llm.decisions = [
            "plan",
            {"tool": "run_command", "args": {"argv": ["python", "--version"]},
             "category": "workspace_write"},
        ]
        result = AgenticLoop(agent, max_steps=4).run("跑版本检查")
        assert result["status"] == "paused"              # 有后端时维持原审批语义
        assert result.get("proposal_id")
        final = agent.resume_task(result["task_id"], approved=False)
        assert final["status"] == "denied"
