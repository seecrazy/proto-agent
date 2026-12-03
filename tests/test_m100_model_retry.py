# -*- coding: utf-8 -*-
"""M100：模型失败重试策略可配——次数、间隔、耗尽后等待并重置。

用户场景：最多重试 10 次、每次间隔 1 分钟、10 次都失败后等 30 分钟再重置
重试次数续跑。对应原硬编码 _MODEL_RETRY_DELAYS=(5,10,20) 与
AUTO_RECOVER_AFTER_S=600。
"""
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from proto.coordination.coordination import CoordinationDB
from proto.fleet import runs as dispatcher
from proto.runtime.model_retry import AUTO_RECOVER_MAX, ModelRetryPolicy

from tests.test_m66_fleet_runs import console, request
from tests.test_m71_continuity import DONE, PASS, WRITE, Model, member, start_autonomous, step


class TestPolicy:
    def test_defaults_match_legacy_scale(self, tmp_path):
        policy = ModelRetryPolicy(CoordinationDB(tmp_path))
        assert policy.snapshot() == {"max_retries": 3, "retry_interval_s": 10, "exhausted_wait_s": 600}
        assert policy.view()["auto_recover_rounds"] == AUTO_RECOVER_MAX == 24

    def test_configure_updates_and_persists(self, tmp_path):
        database = CoordinationDB(tmp_path)
        policy = ModelRetryPolicy(database)
        # 用户口述的例子：10 次、1 分钟、30 分钟
        view = policy.configure(max_retries=10, retry_interval_s=60, exhausted_wait_s=1800)
        assert view["max_retries"] == 10 and view["retry_interval_s"] == 60
        assert ModelRetryPolicy(CoordinationDB(tmp_path)).snapshot() == {
            "max_retries": 10, "retry_interval_s": 60, "exhausted_wait_s": 1800}
        # 部分更新不动其他字段
        policy.configure(retry_interval_s=5)
        assert policy.snapshot()["max_retries"] == 10 and policy.snapshot()["retry_interval_s"] == 5

    @pytest.mark.parametrize("fields, message", [
        ({"wat": 1}, "invalid_retry_fields"),
        ({}, "invalid_retry_fields"),
        ({"max_retries": "3"}, "max_retries_must_be_integer"),
        ({"max_retries": True}, "max_retries_must_be_integer"),
        ({"max_retries": 51}, "max_retries_out_of_range"),
        ({"retry_interval_s": -1}, "retry_interval_s_out_of_range"),
        ({"retry_interval_s": 3601}, "retry_interval_s_out_of_range"),
        ({"exhausted_wait_s": 9}, "exhausted_wait_s_out_of_range"),
        ({"exhausted_wait_s": 86401}, "exhausted_wait_s_out_of_range"),
    ])
    def test_invalid_values_rejected_without_partial_writes(self, tmp_path, fields, message):
        policy = ModelRetryPolicy(CoordinationDB(tmp_path))
        with pytest.raises(ValueError, match=message):
            policy.configure(**fields)
        assert policy.snapshot() == {"max_retries": 3, "retry_interval_s": 10, "exhausted_wait_s": 600}


class TestDispatchUsesPolicy:
    def test_configured_count_and_interval_drive_waiting_model(self, tmp_path, monkeypatch):
        clock = [time.time()]
        monkeypatch.setattr(dispatcher, "time",
                            SimpleNamespace(time=lambda: clock[0], monotonic=time.monotonic))
        offline = TimeoutError("offline fixture")
        fleet, agent = member(tmp_path, Model([WRITE, offline, offline, offline], [PASS]))
        fleet.runs.retry_policy.configure(max_retries=2, retry_interval_s=7)
        start_autonomous(fleet, agent)
        first = step(fleet)
        assert first["status"] == "queued" and first["reason"] == "model_retry_wait"
        assert first["result"]["retry_at"] == clock[0] + 7                 # 用配置的 7s，不是旧 5/10/20
        clock[0] += 7
        second = step(fleet)
        assert second["result"]["model_retries"] == 2 and second["reason"] == "model_retry_wait"
        clock[0] += 7
        parked = step(fleet)                                               # 第 3 次失败 → 超过 2 次上限
        assert parked["status"] == "needs_reconciliation" and parked["reason"] == "model_retry_exhausted"

    def test_provider_deadline_still_dominates_interval(self, tmp_path, monkeypatch):
        clock = [time.time()]
        monkeypatch.setattr(dispatcher, "time",
                            SimpleNamespace(time=lambda: clock[0], monotonic=time.monotonic))
        model = Model([WRITE, HTTPError("https://example.invalid", 429, "private", {"Retry-After": "90"}, None),
                       DONE], [PASS])
        model.pressure_key = "m100-route"
        fleet, agent = member(tmp_path, model)
        fleet.runs.model_pressure.now = lambda: clock[0]
        fleet.runs.retry_policy.configure(retry_interval_s=1)
        start_autonomous(fleet, agent)
        parked = step(fleet)
        assert parked["status"] == "queued" and parked["reason"] == "model_retry_wait"
        assert parked["result"]["retry_at"] == clock[0] + 90               # Retry-After 90s 优先于 1s 间隔

    def test_exhausted_wait_gates_auto_recover_and_resets_retries(self, tmp_path):
        fleet, agent = member(tmp_path, Model([WRITE, TimeoutError("offline fixture"), DONE], [PASS]))
        fleet.runs.retry_policy.configure(max_retries=0, retry_interval_s=0, exhausted_wait_s=1200)
        original, _ = start_autonomous(fleet, agent)
        parked = step(fleet)                                               # max_retries=0：一次失败即耗尽
        assert parked["status"] == "needs_reconciliation" and parked["reason"] == "model_retry_exhausted"
        assert fleet.runs.auto_recover() == []                             # 20 分钟内不自动续接
        with fleet.runs.database.connect(write=True) as connection:        # 把停摆时刻拨回 20 分钟前
            connection.execute("UPDATE runs SET updated_at = ? WHERE id = ?", (time.time() - 1201, original["id"]))
        assert fleet.runs.auto_recover() == [original["id"]]
        recovered = fleet.runs.get(original["id"])
        assert recovered["status"] == "queued" and recovered["result"]["model_retries"] == 0
        assert recovered["result"]["auto_recovers"] == 1

    def test_zero_max_retries_applies_to_unknown_failures_too(self, tmp_path):
        """M100 审查：主人设 0 = 不自动重试；原因不明的失败不能反而多试 1 次。"""
        from proto.llm.client import LLMError
        fleet, agent = member(tmp_path, Model([WRITE, LLMError("private fixture")], [PASS]))
        fleet.runs.retry_policy.configure(max_retries=0, retry_interval_s=0)
        start_autonomous(fleet, agent)
        parked = step(fleet)                       # 先执行 WRITE 产生 trace，再遇未知失败 → 走等待通道
        assert parked["status"] == "needs_reconciliation"
        assert parked["reason"] == "model_retry_exhausted"                 # 一次失败即停，不重试
        assert parked["result"]["model_retries"] == 0

    def test_auto_recover_waits_out_hot_breaker(self, tmp_path):
        """M100 审查：熔断冷却期内不唤醒续接，不空烧 24 轮配额；冷却解除才续。"""
        fleet, agent = member(tmp_path, Model([WRITE, TimeoutError("offline fixture"), DONE], [PASS]))
        fleet.runs.retry_policy.configure(max_retries=0, retry_interval_s=0, exhausted_wait_s=10)
        original, _ = start_autonomous(fleet, agent)
        assert step(fleet)["status"] == "needs_reconciliation"
        with fleet.runs.database.connect(write=True) as connection:        # 等待期早已过
            connection.execute("UPDATE runs SET updated_at = ? WHERE id = ?", (time.time() - 60, original["id"]))
        agent._breaker.record_failure("model_server_error", immediate=True)   # 熔断打开，冷却 600s
        assert agent.model_status()["waiting"] is True
        assert fleet.runs.auto_recover() == []                             # 热熔断：不烧轮数
        agent._breaker.record_success()                                    # 冷却解除
        assert fleet.runs.auto_recover() == [original["id"]]


class TestPolicyApi:
    def test_models_view_and_configure(self, tmp_path):
        from proto.fleet.manager import AgentManager
        from tests.test_m25_fleet import dead_web
        fleet = AgentManager(tmp_path, llm=None, webtools=dead_web())
        fleet.create("重试成员")
        with console(fleet) as server:
            status, view = request(server, "/api/models")
            assert status == 200
            assert view["retry_policy"] == {"max_retries": 3, "retry_interval_s": 10,
                                            "exhausted_wait_s": 600, "auto_recover_rounds": 24}

            status, _ = request(server, "/api/models/retry-policy",
                                {"max_retries": 10, "retry_interval_s": 60, "exhausted_wait_s": 1800}, token="invalid")
            assert status == 401

            status, updated = request(server, "/api/models/retry-policy",
                                      {"max_retries": 10, "retry_interval_s": 60, "exhausted_wait_s": 1800})
            assert status == 200
            assert updated["retry_policy"]["max_retries"] == 10
            assert updated["pressure"]["parallel_per_agent"] is False       # 同一视图两段都在
            assert fleet.runs.retry_policy.snapshot()["exhausted_wait_s"] == 1800

            status, err = request(server, "/api/models/retry-policy", {"max_retries": "10"})
            assert status == 400 and err["error"] == "max_retries_must_be_integer"
            status, err = request(server, "/api/models/retry-policy", {"nope": 1})
            assert status == 400 and err["error"] == "invalid_retry_fields"
            status, err = request(server, "/api/models/retry-policy", {"self": 1})   # M100 审查：撞形参名不再 500
            assert status == 400 and err["error"] == "invalid_retry_fields"

            # 重启（同一数据目录新协调器）后保持
            reborn = AgentManager(tmp_path, llm=None, webtools=dead_web())
            assert reborn.runs.retry_policy.snapshot()["max_retries"] == 10

    def test_console_retry_policy_contract(self):
        html = (Path(__file__).resolve().parents[1] / "proto/web/index.html").read_text(encoding="utf-8")
        for identity in ("model-retry-max", "model-retry-interval", "model-retry-wait", "model-retry-hint"):
            assert f'id="{identity}"' in html
        assert "function saveModelRetry()" in html
        assert '"/api/models/retry-policy"' in html
        assert "重置次数并自动续跑原任务" in html
        assert "document.activeElement !== input" in html                 # 轮询不覆盖正在编辑的输入
