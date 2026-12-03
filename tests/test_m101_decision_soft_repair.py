# -*- coding: utf-8 -*-
"""M101：决策内容偏差一律软纠偏——传输层只报传输故障。

2026-12-01 生产实证（proto-win-lab execution.jsonl）：14 次模型失败里 13 次是
model_invalid_response / detail=工具决策需要非空 tool，run 全部停在重试耗尽或
待核对，0 个任务闭环。根因是失败分类边界放错了层：同一份缺 tool 的决策，从
工具参数来走「决策格式错误，请修正」软纠偏（2026-11-24 修），从正文来却硬
失败成模型故障。ZCode 类 harness「反复多轮没问题」正是因为把这类偏差当观察
回喂、让模型当场改。本组测试锁死新边界：内容偏差返回原文交执行循环，仅传输
故障（截断/超时/供应方 error 对象/协议错乱）才 raise。
"""
import json

import pytest

from proto.exec.agentic import LOOP_SYSTEM
from proto.llm.client import AnthropicCompatClient, OpenAICompatClient
from proto.llm.decision import DECISION_NAME, parse_decision
from proto.llm.errors import ModelResponseError

from proto.exec.agentic import LOOP_SYSTEM, AgenticLoop
from proto.work.journal import GoalJournal
from tests.test_m71_continuity import (ACCEPTANCE, DONE, PASS, TASK, WRITE, member, record_writes,
                                       start_autonomous, step)
from tests.test_model_decision_transport import (anthropic_decision, openai_decision, openai_delta, plain,
                                                 sse, wire)


def decide(client, prompt="task"):
    return client.complete_decision(LOOP_SYSTEM, prompt, first_event=lambda _: None, cancelled=lambda: "")


def anthropic_text(text, *, stop="end_turn"):
    return [sse({"type": "message_start", "message": {"usage": {"input_tokens": 20, "output_tokens": 1}}}),
            sse({"type": "content_block_start", "index": 0, "content_block": {"type": "text"}}),
            sse({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}}),
            sse({"type": "content_block_stop", "index": 0}),
            sse({"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 11}}),
            sse({"type": "message_stop"})]


class TestContentDeviationsReturnRaw:
    """生产 12-01 的实锤形状：决策写在正文里、缺 tool 字段——原文交回，不 raise。"""

    def test_text_decision_missing_tool_returns_raw(self, wire):
        wire.replies.append(anthropic_text(json.dumps({"args": WRITE["args"]}, ensure_ascii=False)))
        client = AnthropicCompatClient(wire.url, "test-key", execution_mode="native")
        raw = decide(client)
        assert json.loads(raw)["args"] == WRITE["args"]                # 原文完好交回
        with pytest.raises(ValueError, match="工具决策需要非空 tool"):
            parse_decision(raw)                                        # 循环层校验照常拒绝 → 软纠偏

    def test_declared_tool_without_block_returns_text(self, wire):
        wire.replies.append([openai_delta({"content": '{"tool": ""}'}), openai_delta({}, "tool_calls"),
                             sse({"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}),
                             sse("[DONE]")])
        client = OpenAICompatClient(wire.url, execution_mode="native")
        assert decide(client) == '{"tool": ""}'                        # 此前：硬失败 model_invalid_response

    def test_prose_instead_of_decision_returns_raw(self, wire):
        wire.replies.append([openai_delta({"content": "我先把文件写好再说。"}), openai_delta({}, "stop"),
                             sse("[DONE]")])
        client = OpenAICompatClient(wire.url, execution_mode="native")
        assert decide(client) == "我先把文件写好再说。"                # 模型闲聊不决策：同样软纠偏

    def test_non_json_arguments_returned_as_raw(self, wire):
        fragments = ('{"tool": "write_file", "args": {', '"path": "Report.md"')
        wire.replies.append([sse({"type": "message_start", "message": {"usage": {"input_tokens": 20,
                                                                                "output_tokens": 1}}}),
                             sse({"type": "content_block_start", "index": 1, "content_block": {
                                 "type": "tool_use", "id": "first", "name": DECISION_NAME, "input": {}}}),
                             *[sse({"type": "content_block_delta", "index": 1, "delta": {
                                 "type": "input_json_delta", "partial_json": fragment}}) for fragment in fragments],
                             sse({"type": "content_block_stop", "index": 1}),
                             sse({"type": "message_delta", "delta": {"stop_reason": "tool_use"},
                                  "usage": {"output_tokens": 11}}),
                             sse({"type": "message_stop"})])
        client = AnthropicCompatClient(wire.url, "test-key", execution_mode="native")
        raw = decide(client)
        assert raw == "".join(fragments)                               # 半截 JSON 交回，模型能看到自己错在哪

    def test_json_body_invalid_event_returns_raw(self, wire):
        body = json.dumps({"content": "not-a-list", "stop_reason": "end_turn"}).encode()
        wire.replies.append(("application/json", [body]))
        client = AnthropicCompatClient(wire.url, "test-key", execution_mode="native")
        assert decide(client) == body.decode()                         # 200-JSON 体不是决策事件：软纠偏

    def test_empty_reply_returns_empty_for_soft_repair(self, wire):
        wire.replies.append([openai_delta({}, "stop"), sse("[DONE]")])
        client = OpenAICompatClient(wire.url, execution_mode="native")
        assert decide(client) == ""                                    # 空回复不再硬失败


class TestTransportFailuresStillRaise:
    """边界另一半：真正的传输/供应方故障照旧 raise，进重试与熔断。"""

    def test_provider_error_object_still_hard_fails(self, wire):
        wire.replies.append(("application/json", [json.dumps({"error": {"type": "overloaded_error"}}).encode()]))
        client = AnthropicCompatClient(wire.url, "test-key", execution_mode="native")
        with pytest.raises(ModelResponseError):
            decide(client)

    def test_stream_cut_without_terminator_still_hard_fails(self, wire):
        wire.replies.append(anthropic_text("{}")[:-1])                # 掐掉 message_stop
        client = AnthropicCompatClient(wire.url, "test-key", execution_mode="native")
        with pytest.raises(ModelResponseError, match="model_stream_interrupted"):
            decide(client)

    def test_nan_arguments_fall_back_to_soft_not_double_raise(self, wire):
        # M101 审查：参数含 NaN 字面量——decision_json 抛错后，回退 dumps 若仍带
        # allow_nan=False 会在 except 里二次抛出漏成硬失败。必须软交回。
        from proto.llm.decision import parse_decision
        fragments = ('{"tool": "write_file", "args": {"n": NaN', '}')
        wire.replies.append([sse({"type": "message_start", "message": {"usage": {"input_tokens": 20,
                                                                                "output_tokens": 1}}}),
                             sse({"type": "content_block_start", "index": 1, "content_block": {
                                 "type": "tool_use", "id": "first", "name": DECISION_NAME, "input": {}}}),
                             *[sse({"type": "content_block_delta", "index": 1, "delta": {
                                 "type": "input_json_delta", "partial_json": fragment}}) for fragment in fragments],
                             sse({"type": "content_block_stop", "index": 1}),
                             sse({"type": "message_delta", "delta": {"stop_reason": "tool_use"},
                                  "usage": {"output_tokens": 11}}),
                             sse({"type": "message_stop"})])
        client = AnthropicCompatClient(wire.url, "test-key", execution_mode="native")
        raw = decide(client)                                          # 不 raise
        with pytest.raises(ValueError):
            parse_decision(raw)                                       # 循环层 _reject_constant 拒掉 → 软纠偏


class TestSystematicBreakageEscalates:
    """M101 审查：偶发偏差软纠偏；连续 3 轮无效说明接入系统性出不了决策——升级回
    模型故障通道（熔断/重试/组 failover），不烧满 max_steps 全价调用。"""

    def test_three_consecutive_rejections_escalate_to_model_stalled(self, wire, tmp_path):
        client = OpenAICompatClient(wire.url, execution_mode="native")
        bad = [openai_delta({"content": '{"args": {}}'}), openai_delta({}, "stop"), sse("[DONE]")]
        for _ in range(3):
            wire.replies.append(list(bad))
        fleet, agent = member(tmp_path, client)
        fleet.runs.retry_policy.configure(max_retries=0)   # 耗尽即停——观察升级而非 max_steps
        goal = agent.goal_tree.add(TASK, "mid", acceptance=ACCEPTANCE)
        journal = GoalJournal(agent.data_dir / "work" / goal.id / "JOURNAL.md")
        agent.maybe_proactive = lambda: AgenticLoop(agent, max_steps=8, pool="self_initiated").run(
            TASK, acceptance=ACCEPTANCE, goal_id=goal.id, journal=journal)
        fleet.runs.enqueue(agent.fleet_id, "tick")
        parked = step(fleet)                                # 3 连拒升级，远未到 8 步上限
        assert parked["status"] == "needs_reconciliation"
        assert parked["reason"] == "model_retry_exhausted"
        assert parked["result"]["model_reason"] == "model_invalid_response"

    def test_counter_resets_after_a_valid_decision(self, wire, tmp_path):
        client = OpenAICompatClient(wire.url, execution_mode="native")
        bad = [openai_delta({"content": '{"args": {}}'}), openai_delta({}, "stop"), sse("[DONE]")]
        replies = [list(bad), list(bad), openai_decision(WRITE), list(bad), list(bad),
                   openai_decision(DONE)]
        for reply in replies:
            wire.replies.append(reply)
        wire.replies.append(plain(json.dumps(PASS)))
        fleet, agent = member(tmp_path, client)
        fleet.runs.retry_policy.configure(max_retries=0)
        goal = agent.goal_tree.add(TASK, "mid", acceptance=ACCEPTANCE)
        journal = GoalJournal(agent.data_dir / "work" / goal.id / "JOURNAL.md")
        agent.maybe_proactive = lambda: AgenticLoop(agent, max_steps=8, pool="self_initiated").run(
            TASK, acceptance=ACCEPTANCE, goal_id=goal.id, journal=journal)
        fleet.runs.enqueue(agent.fleet_id, "tick")
        counter = tmp_path / "effects.txt"
        record_writes(agent, counter)
        final = step(fleet)                                 # 两拒一好两拒一好：连续数从未到 3
        assert final["status"] == "succeeded", final
        assert counter.read_text(encoding="utf-8") == "写入\n"


def test_logged_production_shape_completes_run_instead_of_parking(wire, tmp_path):
    """端到端：复现 12-01 的正文缺 tool 形状 → 软纠偏 → 任务闭环，不再停车。"""
    client = OpenAICompatClient(wire.url, execution_mode="native")
    wire.replies.append([openai_delta({"content": json.dumps({"args": WRITE["args"]}, ensure_ascii=False)}),
                         openai_delta({}, "stop"), sse("[DONE]")])    # 第一步：决策写成正文且缺 tool
    wire.replies.append(openai_decision(WRITE))                       # 第二步：纠偏后正常决策
    wire.replies.append(openai_decision(DONE))
    wire.replies.append(plain(json.dumps(PASS)))                      # 验收通过
    fleet, agent = member(tmp_path, client)
    fleet.runs.retry_policy.configure(max_retries=0)   # M100：任何硬失败都会当场停车——用它证明零硬失败
    start_autonomous(fleet, agent)
    counter = tmp_path / "effects.txt"
    record_writes(agent, counter)
    final = step(fleet)
    assert final["status"] == "succeeded", final
    assert counter.read_text(encoding="utf-8") == "写入\n"
    observations = agent.sessions.lookup(final["session_id"])["observations"]
    assert any("决策格式错误" in text and "工具决策需要非空 tool" in text for text in observations)
    assert any("决策格式错误" in (message.get("content") or "")          # 纠偏观察确实喂回了模型
               for message in wire.requests[1][1]["messages"] if isinstance(message.get("content"), str))
