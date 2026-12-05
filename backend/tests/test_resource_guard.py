from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app import config as app_config
from app.main import app
from app.services import resource_guard
from app.services.llm.router import _build_provider_request


class _DummySchema(BaseModel):
    ok: bool


def test_get_cpu_budget_respects_cap_ratio() -> None:
    with patch("app.services.resource_guard.os.cpu_count", return_value=16):
        assert resource_guard.get_cpu_budget(0.90) == 14
        assert resource_guard.get_cpu_budget(0.75) == 12
    with patch("app.services.resource_guard.os.cpu_count", return_value=1):
        assert resource_guard.get_cpu_budget(0.90) == 1


def test_check_ram_budget_raises_at_or_above_cap_and_respects_enforce_flag() -> None:
    over_cap = {"total_mb": 16000.0, "available_mb": 3200.0, "used_mb": 12800.0, "used_percent": 80.0}
    under_cap = {"total_mb": 16000.0, "available_mb": 8000.0, "used_mb": 8000.0, "used_percent": 50.0}

    with patch("app.services.resource_guard.get_ram_stats", return_value=under_cap):
        assert resource_guard.check_ram_budget(0.75)["used_percent"] == 50.0

    with (
        patch("app.services.resource_guard.get_ram_stats", return_value=over_cap),
        patch("app.services.resource_guard.gc.collect") as mock_gc,
        patch.object(app_config.settings, "enforce_resource_caps", True),
    ):
        with pytest.raises(resource_guard.ResourceBudgetExceeded, match="RAM"):
            resource_guard.check_ram_budget(0.75)
        mock_gc.assert_called_once()

    with (
        patch("app.services.resource_guard.get_ram_stats", return_value=over_cap),
        patch.object(app_config.settings, "enforce_resource_caps", False),
    ):
        assert resource_guard.check_ram_budget(0.75)["used_percent"] == 80.0


def test_check_vram_budget_raises_at_or_above_cap() -> None:
    over_cap = {"total_mb": 8192.0, "used_mb": 7000.0, "free_mb": 1192.0, "used_percent": 85.45}
    under_cap = {"total_mb": 8192.0, "used_mb": 4096.0, "free_mb": 4096.0, "used_percent": 50.0}

    with patch("app.services.resource_guard.get_vram_stats", return_value=None):
        assert resource_guard.check_vram_budget(0.75) is None

    with patch("app.services.resource_guard.get_vram_stats", return_value=under_cap):
        assert resource_guard.check_vram_budget(0.75)["used_percent"] == 50.0

    with (
        patch("app.services.resource_guard.get_vram_stats", return_value=over_cap),
        patch.object(app_config.settings, "enforce_resource_caps", True),
    ):
        with pytest.raises(resource_guard.ResourceBudgetExceeded, match="VRAM"):
            resource_guard.check_vram_budget(0.75)


def test_check_disk_budget_raises_below_min_free_gb() -> None:
    low_disk = {"path": "C:\\", "total_gb": 500.0, "used_gb": 495.0, "free_gb": 5.0, "used_percent": 99.0}
    ok_disk = {"path": "C:\\", "total_gb": 951.65, "used_gb": 896.5, "free_gb": 55.14, "used_percent": 94.21}

    with patch("app.services.resource_guard.get_disk_stats", return_value=ok_disk):
        assert resource_guard.check_disk_budget(min_free_gb=10.0)["free_gb"] == 55.14

    with (
        patch("app.services.resource_guard.get_disk_stats", return_value=low_disk),
        patch.object(app_config.settings, "enforce_resource_caps", True),
    ):
        with pytest.raises(resource_guard.ResourceBudgetExceeded, match="Free disk space"):
            resource_guard.check_disk_budget(min_free_gb=10.0)


def test_router_injects_num_thread_and_keep_alive_for_ollama() -> None:
    with patch("app.services.llm.router.get_cpu_budget", return_value=9):
        url, _headers, body = _build_provider_request(
            "ollama",
            "qwen3.5:4b",
            "http://127.0.0.1:11434",
            "",
            "hello",
            _DummySchema,
            system_prompt=None,
            temperature=0.2,
            num_predict=256,
            num_ctx=4096,
        )
    assert url == "http://127.0.0.1:11434/api/generate"
    assert body["keep_alive"] == app_config.RADONC_OLLAMA_KEEP_ALIVE
    assert body["options"]["num_thread"] == 9


def test_runtime_endpoint_exposes_resources_snapshot() -> None:
    fake_snapshot = {
        "cap_percent": 75.0,
        "enforce_caps": True,
        "within_budget": True,
        "cpu": {"total_cores": 16, "max_threads": 12, "cap_percent": 75.0},
        "ram": {"total_mb": 16000.0, "available_mb": 8000.0, "used_mb": 8000.0, "used_percent": 50.0},
        "vram": None,
        "disk": {"path": "C:\\", "total_gb": 500.0, "used_gb": 250.0, "free_gb": 250.0, "used_percent": 50.0},
    }
    with (
        patch("app.main.get_ollama_status", new=AsyncMock(return_value={"reachable": False})),
        patch("app.main.get_resource_snapshot", return_value=fake_snapshot),
    ):
        client = TestClient(app)
        resp = client.get("/api/runtime")
    assert resp.status_code == 200
    data = resp.json()
    assert data["resources"]["cap_percent"] == 75.0
    assert data["resources"]["cpu"]["max_threads"] == 12
    assert data["resources"]["within_budget"] is True


def test_simulation_and_round_endpoints_return_503_when_budget_exceeded() -> None:
    with (
        patch("app.main.batch_is_running", return_value=False),
        patch("app.main.round_is_running", return_value=False),
        patch(
            "app.main.enforce_preflight_resource_budgets",
            side_effect=resource_guard.ResourceBudgetExceeded("System RAM usage is 82.0% (cap: 75%)."),
        ),
    ):
        client = TestClient(app)
        sim_resp = client.post(
            "/api/patients/PAT-1/runs",
            json={"case_version_id": "00000000-0000-4000-8000-000000000001"},
        )
        round_resp = client.post("/api/runs/RUN-1/rounds/2")

    assert sim_resp.status_code == 503
    assert "75%" in sim_resp.json()["detail"]
    assert round_resp.status_code == 503
    assert "75%" in round_resp.json()["detail"]
