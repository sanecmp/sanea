"""Tests for compiling and materializing sanex configurations."""

from typing import Any

import pytest
from sanelib.protocol import MAX_CONTROL_RESPONSE_SIZE

from sanea.core.models import Account, Application, Computer, ComputerConfig, PrcExclusion, Schedule
from sanea.core.models.prc_exclusion import DEFAULT_IGNORED_PRCS
from sanea.exceptions import ComputerConfigError


def test_builds_exact_sanex_payload(
    domain_graph: dict[str, Any],
    domain_payload: dict[str, Any],
) -> None:
    config = domain_graph["computer"].build_client_config(ident=1842)

    assert config.model_dump(mode="json") == domain_payload["expected_config"]

def test_includes_unmonitored_accounts_without_limits(
    domain_graph: dict[str, Any],
) -> None:
    computer = domain_graph["computer"]
    Account.objects.create(
        computer=computer,
        uid=1000,
        login="parent",
        name="Parent",
    )

    config = computer.build_client_config(ident=1)

    assert [account.uid for account in config.accounts] == [1000, 1001]
    assert config.accounts[0].model_dump(mode="json") == {
        "uid": 1000,
        "mode": "disabled",
        "schedule": None,
    }

def test_includes_ignored_process_names_in_stable_order(
    domain_graph: dict[str, Any],
) -> None:
    PrcExclusion.objects.create(prc_name="zeitgeist")
    PrcExclusion.objects.create(prc_name="baobab")

    config = domain_graph["computer"].build_client_config(ident=1)

    assert config.ignored_prcs == tuple(
        sorted((*DEFAULT_IGNORED_PRCS, "baobab", "zeitgeist"))
    )

def test_keeps_disabled_packaged_default_disabled() -> None:
    exclusion = PrcExclusion.objects.get(prc_name="nautilus")

    names = list(PrcExclusion.get_names())
    PrcExclusion.replace_names(names, [name for name in names if name != exclusion.prc_name])
    PrcExclusion.install_defaults()
    exclusion.refresh_from_db()

    assert exclusion.apply is False
    assert "nautilus" not in PrcExclusion.get_names()

def test_exclusion_changes_materialize_every_computer_config(
    domain_graph: dict[str, Any],
) -> None:
    first = domain_graph["computer"]
    second = Computer.objects.create(hostname="second")
    initial = (first.materialize_config(), second.materialize_config())

    initial_names = list(PrcExclusion.get_names())
    saved = PrcExclusion.replace_names(initial_names, [*initial_names, "xmessage"])
    first.refresh_from_db()
    second.refresh_from_db()

    assert first.current_config != initial[0]
    assert second.current_config != initial[1]
    assert first.current_config.decode().ignored_prcs == tuple(
        sorted((*DEFAULT_IGNORED_PRCS, "xmessage"))
    )
    assert second.current_config.decode().ignored_prcs == tuple(
        sorted((*DEFAULT_IGNORED_PRCS, "xmessage"))
    )

    PrcExclusion.replace_names(list(saved), initial_names)
    first.refresh_from_db()
    second.refresh_from_db()

    assert first.current_config.decode().ignored_prcs == tuple(DEFAULT_IGNORED_PRCS)
    assert second.current_config.decode().ignored_prcs == tuple(DEFAULT_IGNORED_PRCS)

def test_materialization_reuses_identical_ready_payload(
    domain_graph: dict[str, Any],
) -> None:
    computer = domain_graph["computer"]

    first = computer.materialize_config()
    second = computer.materialize_config()
    computer.refresh_from_db()

    assert second == first
    assert ComputerConfig.objects.count() == 1
    assert computer.current_config == first
    assert first.decode().ident == first.ident

def test_materialization_creates_new_config_only_for_transmitted_changes(
    domain_graph: dict[str, Any],
) -> None:
    computer = domain_graph["computer"]
    account = domain_graph["account"]
    first = computer.materialize_config()
    original_payload = bytes(first.payload)

    account.login = "renamed"
    account.save(update_fields=("login", "updated"))
    unchanged = computer.materialize_config()

    account.mode = "disabled"
    account.save(update_fields=("mode", "updated"))
    changed = computer.materialize_config()
    computer.refresh_from_db()

    assert unchanged == first
    assert changed.ident != first.ident
    assert changed.decode().accounts[0].mode == "disabled"
    assert not changed.decode().schedules
    assert not changed.decode().applications
    assert bytes(ComputerConfig.objects.get(pk=first.pk).payload) == original_payload
    assert computer.current_config == changed

def test_acknowledgement_keeps_only_current_and_applied_configs(
    domain_graph: dict[str, Any],
) -> None:
    computer = domain_graph["computer"]
    account = domain_graph["account"]
    first = computer.materialize_config()
    account.mode = "disabled"
    account.save(update_fields=("mode", "updated"))
    second = computer.materialize_config()
    account.mode = "restrict"
    account.save(update_fields=("mode", "updated"))
    third = computer.materialize_config()
    computer.refresh_from_db()

    computer.acknowledge_config(second.ident)

    assert set(computer.configs.values_list("ident", flat=True)) == {
        second.ident,
        third.ident,
    }
    computer.acknowledge_config(third.ident)
    assert list(computer.configs.values_list("ident", flat=True)) == [third.ident]
    assert not ComputerConfig.objects.filter(pk=first.ident).exists()

def test_shared_schedule_and_catalogue_are_scoped_to_each_computer(domain_graph: dict[str, Any]) -> None:
    shared = domain_graph["schedule"]
    first = domain_graph["computer"]
    first.accounts.create(uid=1002, mode="restrict", schedule=shared)
    second = Computer.objects.create(hostname="second")
    second.accounts.create(uid=1001, mode="restrict", schedule=shared)
    private = Schedule.objects.create(name="Local")
    interval = private.intervals.create(weekdays=127, since=0, till=1440)
    editor = Application.objects.create(name="Editor")
    editor.detections.create(app_id="desktop:editor")
    interval.apps.create(application=editor, max_time=900)
    second.accounts.create(uid=1002, mode="restrict", schedule=private)
    first.accounts.create(uid=1003, mode="observe", schedule=private)

    home, study = Computer.materialize_configs([first.pk, second.pk])
    home_config = home.decode()
    study_config = study.decode()

    assert [entry.schedule for entry in home_config.accounts] == [shared.pk, shared.pk, None]
    assert [entry.ident for entry in home_config.schedules] == [shared.pk]
    assert [entry.ident for entry in home_config.applications] == [domain_graph["application"].pk]
    assert {entry.ident for entry in study_config.schedules} == {shared.pk, private.pk}
    assert {entry.ident for entry in study_config.applications} == {domain_graph["application"].pk, editor.pk}

    editor.detections.create(prc_name="editor", prc_name_match="exact")
    same, changed = Computer.materialize_configs([second.pk, first.pk])
    assert same == home
    assert changed != study
    assert len(changed.decode().get_application(editor.pk).detections) == 2

def test_full_response_byte_limit_rolls_back_all_changed_snapshots(domain_graph: dict[str, Any]) -> None:
    first = domain_graph["computer"]
    second = Computer.objects.create(hostname="second")
    ids = (first.pk, second.pk)
    original = Computer.materialize_configs(ids)
    config = original[1].decode()
    command = second.commands.create(type="diagnostic", payload={"text": ""})
    room = MAX_CONTROL_RESPONSE_SIZE - len(second.encode_control_response(config))
    command.payload["text"] = "я" * (room // 2) + "x" * (room % 2)
    command.save()
    assert len(second.encode_control_response(config)) == MAX_CONTROL_RESPONSE_SIZE

    command.payload["text"] += "x"
    command.save()
    Computer.objects.filter(pk__in=ids).update(walk_interval=2)

    with pytest.raises(ComputerConfigError, match="control response exceeds the size limit"):
        Computer.materialize_configs(ids)

    assert tuple(ComputerConfig.objects.order_by("pk")) == original
    assert list(Computer.objects.order_by("pk").values_list("current_config_id", flat=True)) == [
        row.pk for row in original
    ]
