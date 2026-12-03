# -*- coding: utf-8 -*-
"""M99: 同密钥按 Agent 并行——只放宽在途单飞，冷却表仍按凭据共享。"""
from pathlib import Path

import pytest

from proto.coordination.coordination import CoordinationDB
from proto.llm.errors import ModelPressureWait
from proto.runtime.model_pressure import ModelPressure

from tests.test_m66_fleet_runs import console, request


def http_error(code, body, headers=None):
    import urllib.error
    return urllib.error.HTTPError("url", code, "reason", None,
                                  __import__("io").BytesIO(body if isinstance(body, bytes) else body.encode()))


def busy_error():
    import json
    return http_error(429, json.dumps({"error": {"code": 1302, "message": "busy"}}))


class TestParallelLanes:
    def test_default_single_flight_across_agents(self, tmp_path):
        pressure = ModelPressure(CoordinationDB(tmp_path))
        assert pressure.parallel_per_agent() is False
        with pressure.admit("route", scope="agent-a"):
            with pytest.raises(ModelPressureWait) as raised:
                with pressure.admit("route", scope="agent-b"):
                    pass
        assert raised.value.reason == "model_route_busy"
        assert pressure.snapshot("route", scope="agent-b") is None      # 释放后不再忙

    def test_parallel_mode_gives_each_agent_a_lane(self, tmp_path):
        pressure = ModelPressure(CoordinationDB(tmp_path))
        pressure.set_parallel_per_agent(True)
        with pressure.admit("route", scope="agent-a"):
            with pressure.admit("route", scope="agent-b"):              # 不同 Agent 并行
                with pytest.raises(ModelPressureWait):                  # 同一 Agent 仍单飞
                    with pressure.admit("route", scope="agent-a"):
                        pass

    def test_parallel_mode_without_scope_keeps_single_flight(self, tmp_path):
        pressure = ModelPressure(CoordinationDB(tmp_path))
        pressure.set_parallel_per_agent(True)
        with pressure.admit("route"):
            with pytest.raises(ModelPressureWait):
                with pressure.admit("route"):
                    pass

    def test_cooldown_stays_shared_per_credential(self, tmp_path):
        pressure = ModelPressure(CoordinationDB(tmp_path))
        pressure.set_parallel_per_agent(True)
        pressure.limited("route", busy_error(), origin="origin-shared")
        with pytest.raises(ModelPressureWait) as raised:
            with pressure.admit("route", scope="agent-a", origin="origin-shared"):
                pass
        assert raised.value.reason == "model_rate_limited"
        snap = pressure.snapshot("route", scope="agent-b", origin="origin-shared")
        assert snap["state"] == "cooldown"                              # 并行不绕开限流冷却

    def test_config_persists_across_restart(self, tmp_path):
        pressure = ModelPressure(CoordinationDB(tmp_path))
        pressure.set_parallel_per_agent(True)
        assert ModelPressure(CoordinationDB(tmp_path)).parallel_per_agent() is True
        pressure.set_parallel_per_agent(False)
        assert ModelPressure(CoordinationDB(tmp_path)).parallel_per_agent() is False

    def test_invalid_flag_rejected(self, tmp_path):
        pressure = ModelPressure(CoordinationDB(tmp_path))
        with pytest.raises(ValueError):
            pressure.set_parallel_per_agent("yes")


class TestParallelApi:
    def test_models_view_and_toggle(self, tmp_path):
        from proto.fleet.manager import AgentManager
        from tests.test_m25_fleet import dead_web
        fleet = AgentManager(tmp_path, llm=None, webtools=dead_web())
        fleet.create("并行成员")
        with console(fleet) as server:
            status, view = request(server, "/api/models")
            assert status == 200 and view["pressure"]["parallel_per_agent"] is False

            status, _ = request(server, "/api/models/pressure", {"enabled": True}, token="invalid")
            assert status == 401

            status, updated = request(server, "/api/models/pressure", {"enabled": True})
            assert status == 200 and updated["pressure"]["parallel_per_agent"] is True
            assert fleet.runs.model_pressure.parallel_per_agent() is True

            status, err = request(server, "/api/models/pressure", {"enabled": "yes"})
            assert status == 400 and err["error"] == "invalid_parallel_fields"

            # 重启（同一数据目录新协调器）后保持
            reborn = AgentManager(tmp_path, llm=None, webtools=dead_web())
            assert reborn.runs.model_pressure.parallel_per_agent() is True

    def test_console_parallel_toggle_contract(self):
        html = (Path(__file__).resolve().parents[1] / "proto/web/index.html").read_text(encoding="utf-8")
        assert 'id="model-parallel"' in html
        assert "function saveModelPressure()" in html
        assert '"/api/models/pressure"' in html
        assert "风险提示" in html and "限流" in html
        assert "parallelBox.checked = !!(state.pressure" in html
