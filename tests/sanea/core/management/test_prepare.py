"""Installation, updates and restored administrator accounts."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from pytest_djangoapp.fixtures.settings import SettingsProxy

from sanea.core.management import prepare
from sanea.core.models import User


def test_bootstrap_only_prompts_when_no_active_administrator_exists(
    tmp_path: Path, settings: SettingsProxy, monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings.AUTO_ALLOWED_HOSTS = True
    settings.STATE_DIR = tmp_path
    monkeypatch.setattr(prepare.socket, "gethostname", lambda: "parent")
    monkeypatch.setattr(
        prepare.subprocess, "check_output", lambda *args, **kwargs: "192.168.1.2 fe80::1 fd12::1 0.0.0.0",
    )
    commands = Mock()
    monkeypatch.setattr(prepare, "call_command", commands)

    with pytest.raises(CommandError, match="interactive terminal"):
        call_command("bootstrap")

    User.objects.create(username="parent", is_superuser=True)
    call_command("bootstrap")

    assert (tmp_path / "hosts").read_text().splitlines() == ["sanea", "parent", "192.168.1.2", "[fd12::1]"]
    assert [call.args[0] for call in commands.call_args_list] == [
        "migrate", "collectstatic", "createsuperuser", "migrate", "collectstatic",
    ]

def test_update_never_prompts_even_without_an_administrator(
    settings: SettingsProxy, monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings.AUTO_ALLOWED_HOSTS = False
    commands = Mock()
    monkeypatch.setattr(prepare, "call_command", commands)

    call_command("update-after")

    assert [call.args[0] for call in commands.call_args_list] == ["migrate", "collectstatic"]

def test_prepare_refuses_invalid_address_before_migration(
    settings: SettingsProxy, monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings.AUTO_ALLOWED_HOSTS = True
    monkeypatch.setattr(prepare.subprocess, "check_output", lambda *args, **kwargs: "*")
    commands = Mock()
    monkeypatch.setattr(prepare, "call_command", commands)

    with pytest.raises(CommandError, match="local host list"):
        call_command("update-after")

    commands.assert_not_called()
