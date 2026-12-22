"""Tests for saving and restoring exact ignored process names."""

from collections.abc import Iterable

import pytest
from django.core.exceptions import ValidationError

from sanea.core.models import Computer, ComputerConfig, PrcExclusion


def test_ignored_process_rename_refreshes_every_computer() -> None:
    computers = [Computer.objects.create(hostname=name) for name in ("synthetic-first", "synthetic-second")]
    PrcExclusion.objects.create(prc_name="demo-before")
    names = list(PrcExclusion.get_names())
    renamed = [name if name != "demo-before" else "demo-after" for name in names]

    saved = PrcExclusion.replace_names(names, renamed)

    assert saved == tuple(sorted(renamed))

    for computer in computers:
        computer.refresh_from_db()
        names = computer.current_config.decode().ignored_prcs
        assert "demo-after" in names
        assert "demo-before" not in names

def test_adding_a_removed_process_restores_the_same_row() -> None:
    removed = PrcExclusion.objects.create(prc_name="demo-removed", apply=False)

    names = list(PrcExclusion.get_names())

    saved = PrcExclusion.replace_names(names, [*names, removed.prc_name])

    removed.refresh_from_db()
    assert removed.prc_name in saved
    assert removed.apply is True
    assert PrcExclusion.objects.filter(prc_name=removed.prc_name).count() == 1

def test_renamed_packaged_process_is_not_reinstalled_under_its_old_name() -> None:
    names = list(PrcExclusion.get_names())
    renamed = [name if name != "nautilus" else "demo-renamed" for name in names]

    PrcExclusion.replace_names(names, renamed)
    PrcExclusion.install_defaults()

    assert "demo-renamed" in PrcExclusion.get_names()
    assert "nautilus" not in PrcExclusion.get_names()
    assert PrcExclusion.objects.get(prc_name="nautilus").apply is False

@pytest.mark.parametrize(
    ("invalid_name", "error"),
    [
        ("", "This field cannot be blank"),
        ("x" * 16, "Ensure this value has at most 15 characters"),
        ("nautilus", "Check the process names and remove duplicates"),
    ],
)
def test_ignored_process_rename_rejects_invalid_names(invalid_name: str, error: str) -> None:
    exclusion = PrcExclusion.objects.create(prc_name="demo-original")
    names = list(PrcExclusion.get_names())
    renamed = [name if name != exclusion.prc_name else invalid_name for name in names]

    with pytest.raises(ValidationError, match=error):
        PrcExclusion.replace_names(names, renamed)

    exclusion.refresh_from_db()
    assert exclusion.prc_name == "demo-original"
    assert PrcExclusion.get_names() == tuple(names)

@pytest.mark.parametrize("existing", [False, True], ids=["add", "rename"])
def test_ignored_process_save_rolls_back_if_config_materialization_fails(
    monkeypatch: pytest.MonkeyPatch, existing: bool,
) -> None:
    computer = Computer.objects.create(hostname="synthetic-rollback")

    if existing:
        PrcExclusion.objects.create(prc_name="demo-original")

    previous = computer.materialize_config()
    names = list(PrcExclusion.get_names())
    changed = [name for name in names if name != "demo-original"] + ["demo-changed"]
    config_count = ComputerConfig.objects.count()
    materialize = Computer.materialize_configs

    def fail_after_materializing(computer_ids: Iterable[int]) -> None:
        materialize(computer_ids)
        raise RuntimeError("synthetic materialization failure")

    monkeypatch.setattr(Computer, "materialize_configs", fail_after_materializing)

    with pytest.raises(RuntimeError, match="synthetic materialization failure"):
        PrcExclusion.replace_names(names, changed)

    computer.refresh_from_db()
    assert computer.current_config == previous
    assert ComputerConfig.objects.count() == config_count
    assert not PrcExclusion.objects.filter(prc_name="demo-changed").exists()
    assert PrcExclusion.objects.filter(prc_name="demo-original", apply=True).exists() is existing
    assert PrcExclusion.get_names() == tuple(names)
