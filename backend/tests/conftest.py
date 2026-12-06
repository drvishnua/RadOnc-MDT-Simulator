from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _disable_host_resource_cap_for_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent host machine disk/RAM/VRAM state from failing unrelated API tests."""
    try:
        from app import config as app_config
    except ModuleNotFoundError:
        return
    monkeypatch.setattr(app_config.settings, "enforce_resource_caps", False)
