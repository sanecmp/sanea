"""Shared sanea data fixtures."""

import json
from collections.abc import Callable
from typing import Any

import pytest


@pytest.fixture
def settings_payload(datafix_read: Callable[[str], str]) -> dict[str, Any]:
    """Load representative testing settings defaults."""
    return json.loads(datafix_read("settings.json"))
