from __future__ import annotations

import pytest

from app import config as app_config


@pytest.fixture(autouse=True)
def _disable_host_resource_cap_for_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent host machine disk/RAM/VRAM state from failing unrelated API tests."""
    monkeypatch.setattr(app_config.settings, "enforce_resource_caps", False)
