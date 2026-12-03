# -*- coding: utf-8 -*-
"""M98: 审批策略（按安全等级）——visible_write 可配自动通过。

分级红线：不可逆动作与 owner_only 工具永远人工批准；只读/工作区内写不在此策略内。
"""
from pathlib import Path

import pytest

from proto.exec.approval import ActionProposal
from proto.kernel.kernel import ActionCategory
from proto.runtime.agent import ProtoAgent
from proto.runtime.autonomy import AutonomyConflict

from tests.test_m25_fleet import dead_web
from tests.test_m66_fleet_runs import console, request


def make_agent(tmp_path, **kwargs):
    return ProtoAgent(data_dir=tmp_path / "ag", goal_interval_s=10 ** 9,
                      webtools=dead_web(), **kwargs)


def visible(self_initiated=True, owner_only=False, description="发布周报"):
    return ActionProposal(ActionCategory.VISIBLE_WRITE, description,
                          {"goal": "g"}, task_id="t1", self_initiated=self_initiated,
                          owner_only=owner_only, desire_dim="curiosity_gap")


@pytest.fixture(autouse=True)
def _no_env_quota(monkeypatch):
    monkeypatch.delenv("PROTO_AUTO_APPROVE_N", raising=False)


class TestQueuePolicy:
    def test_default_ask_queues_visible_write(self, tmp_path):
        agent = make_agent(tmp_path)
        assert agent.approval_policy_view()["policy"]["visible_write"] == "ask"
        submission = agent.queue.submit(visible())
        assert submission.auto_approved is False and submission.proposal_id
        assert len(agent.queue.pending()) == 1

    def test_auto_mode_approves_assigned_and_self_initiated(self, tmp_path):
        agent = make_agent(tmp_path)
        view = agent.configure_approval_policy(visible_write="auto", daily_limit=5)
        assert view["policy"]["visible_write"] == "auto" and view["quota"]["remaining"] == 5

        assigned = agent.queue.submit(visible(self_initiated=False))
        assert assigned.auto_approved is True and assigned.approval.reason == "approval_policy"
        assert agent.auto_quota.remaining() == 4

        self_started = agent.queue.submit(visible(self_initiated=True))
        assert self_started.auto_approved is True
        assert agent.queue.pending() == []
        assert any(e["event_type"] == "approval" and e["payload"].get("path") == "approval_policy"
                   for e in agent.spine.find(lambda _d: True))

    def test_owner_only_and_irreversible_never_auto(self, tmp_path):
        agent = make_agent(tmp_path)
        agent.configure_approval_policy(visible_write="auto", daily_limit=5)
        elevated = agent.queue.submit(visible(owner_only=True))
        assert elevated.auto_approved is False and agent.auto_quota.remaining() == 5
        irreversible = agent.queue.submit(ActionProposal(
            ActionCategory.IRREVERSIBLE, "删除数据库", {}, task_id="t2",
            self_initiated=True, desire_dim="curiosity_gap"))
        assert irreversible.auto_approved is False and agent.auto_quota.remaining() == 5
        assert {p.category for p in agent.queue.pending()} == {
            ActionCategory.VISIBLE_WRITE, ActionCategory.IRREVERSIBLE}

    def test_quota_exhausted_falls_back_to_queue(self, tmp_path):
        agent = make_agent(tmp_path)
        agent.configure_approval_policy(visible_write="auto", daily_limit=1)
        assert agent.queue.submit(visible()).auto_approved is True
        second = agent.queue.submit(visible())
        assert second.auto_approved is False and second.proposal_id
        assert agent.auto_quota.remaining() == 0

    def test_validation_and_revision_conflict(self, tmp_path):
        agent = make_agent(tmp_path)
        with pytest.raises(ValueError):
            agent.configure_approval_policy(visible_write="yolo")
        with pytest.raises(ValueError):
            agent.configure_approval_policy(daily_limit=-1)
        with pytest.raises(ValueError):
            agent.configure_approval_policy(daily_limit="3")
        revision = agent.approval_policy_view()["policy"]["revision"]
        with pytest.raises(AutonomyConflict):
            agent.configure_approval_policy(visible_write="auto", expected_revision=revision + 5)
        updated = agent.configure_approval_policy(visible_write="auto", expected_revision=revision)
        assert updated["policy"]["revision"] == revision + 1

    def test_policy_and_quota_persist_across_restart(self, tmp_path):
        agent = make_agent(tmp_path)
        agent.configure_approval_policy(visible_write="auto", daily_limit=3)
        assert agent.queue.submit(visible()).auto_approved is True
        reborn = make_agent(tmp_path)
        view = reborn.approval_policy_view()
        assert view["policy"]["visible_write"] == "auto" and view["quota"]["remaining"] == 2
        assert reborn.queue.submit(visible()).auto_approved is True


class TestApprovalsApi:
    def test_get_post_conflict_and_legacy_quota(self, tmp_path):
        from proto.fleet.manager import AgentManager
        fleet = AgentManager(tmp_path, llm=None, webtools=dead_web())
        fleet.create("策略成员")
        with console(fleet) as server:
            agent_id = fleet.current_id()
            status, view = request(server, f"/api/agents/{agent_id}/approvals")
            assert status == 200
            assert [t["id"] for t in view["tiers"]] == ["read_draft", "workspace_write",
                                                        "visible_write", "irreversible"]
            assert [t["configurable"] for t in view["tiers"]] == [False, False, True, False]
            assert view["policy"]["visible_write"] == "ask"

            status, _ = request(server, f"/api/agents/{agent_id}/approvals",
                                {"visible_write": "hack"}, token="invalid")
            assert status == 401

            status, updated = request(server, f"/api/agents/{agent_id}/approvals",
                                      {"visible_write": "auto", "daily_limit": 2,
                                       "expected_revision": view["policy"]["revision"]})
            assert status == 200 and updated["policy"]["visible_write"] == "auto"
            assert updated["policy"]["daily_limit"] == 2

            status, err = request(server, f"/api/agents/{agent_id}/approvals",
                                  {"visible_write": "ask", "expected_revision": 1})
            assert status == 409 and err["error"] == "approval_revision_conflict"

            status, err = request(server, f"/api/agents/{agent_id}/approvals",
                                  {"visible_write": "nope"})
            assert status == 400 and err["error"] == "invalid_approval_mode"

            # 遗留 /api/quota：现在必须持久化并立即对队列生效
            status, legacy = request(server, "/api/quota", {"n": 1})
            assert status == 200
            agent = fleet.get(agent_id)
            assert agent.auto_quota.max_actions == 1
            assert agent.queue.submit(visible()).auto_approved is True
            assert agent.auto_quota.remaining() == 0

    def test_console_approval_policy_panel_contract(self):
        html = (Path(__file__).resolve().parents[1] / "proto/web/index.html").read_text(encoding="utf-8")
        assert 'id="approval-visible-write"' in html
        assert 'id="approval-daily-limit"' in html
        assert 'id="approval-tiers"' in html
        assert "function saveApprovalPolicy()" in html
        assert "/approvals" in html
        assert "永远人工批准" in html
        assert "approval_revision_conflict" in html
