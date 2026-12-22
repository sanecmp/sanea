"""Tests for the initial browser interface routes."""

from collections.abc import Callable
from pathlib import Path

import pytest
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.test import Client
from django.urls import resolve, reverse
from pytest_djangoapp.fixtures.settings import SettingsProxy

from sanea import urls


@pytest.mark.parametrize("secure", [False, True], ids=["http", "https"])
@pytest.mark.parametrize(
    ("asset", "content_type"),
    [
        ("sanea/app.css", "text/css"),
        ("sanea/js/registration-window.js", "text/javascript"),
        ("sanea/js/computers.js", "text/javascript"),
        ("sanea/js/searchable-selects.js", "text/javascript"),
        ("sanea/js/activity-charts.js", "text/javascript"),
        ("sanea/js/schedule-editor.js", "text/javascript"),
        ("sanea/js/schedule.js", "text/javascript"),
        ("sanea/js/workspace.js", "text/javascript"),
        ("sanea/chevron.svg", "image/svg+xml"),
        ("sanea/js/period-picker.js", "text/javascript"),
        ("sanea/js/editor-dialog.js", "text/javascript"),
        ("sanea/htmx.min.js", "text/javascript"),
        ("vendor/tom-select/tom-select.complete.min.js", "text/javascript"),
        ("vendor/tom-select/tom-select.min.css", "text/css"),
        ("vendor/flatpickr/flatpickr.min.js", "text/javascript"),
        ("vendor/flatpickr/flatpickr.min.css", "text/css"),
        ("vendor/flatpickr/de.js", "text/javascript"),
        ("vendor/flatpickr/es.js", "text/javascript"),
        ("vendor/flatpickr/hi.js", "text/javascript"),
        ("vendor/flatpickr/ru.js", "text/javascript"),
        ("vendor/flatpickr/zh.js", "text/javascript"),
        ("sanea/favicon.svg", "image/svg+xml"),
        ("admin/css/base.css", "text/css"),
    ],
)
def test_collected_static_is_available_without_debug(
    request_client: Callable[..., Client],
    collected_static: Path,
    asset: str,
    content_type: str,
    secure: bool,
) -> None:
    response = request_client().get(static(asset), secure=secure)

    try:
        assert response.status_code == 200
        assert response.headers["Content-Type"].split(";")[0] == content_type
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert b"".join(response.streaming_content) == (collected_static / asset).read_bytes()

    finally:
        response.close()

@pytest.mark.parametrize("asset", ["missing.css", "../sanea.env", "%2e%2e/sanea.env"])
def test_static_does_not_expose_files_outside_collection(
    request_client: Callable[..., Client],
    collected_static: Path,
    asset: str,
) -> None:
    secret = "private-test-secret"
    (collected_static.parent / "sanea.env").write_text(secret, encoding="utf-8")

    response = request_client().get(f"{static("")}{asset}")

    assert response.status_code == 404
    assert secret.encode() not in response.content

def test_development_serves_static_without_collection(
    request_client: Callable[..., Client],
    settings: SettingsProxy,
    tmp_path: Path,
) -> None:
    settings.DEBUG = True
    settings.STATIC_ROOT = tmp_path / "not-collected"
    asset = "sanea/app.css"
    source = finders.find(asset)
    assert source is not None

    response = request_client().get(static(asset))

    try:
        assert response.status_code == 200
        assert b"".join(response.streaming_content) == Path(source).read_bytes()
        assert not settings.STATIC_ROOT.exists()

    finally:
        response.close()

def test_admin_login_is_available(request_client: Callable[..., Client], settings: SettingsProxy) -> None:

    with settings(ALLOWED_HOSTS=[*settings.ALLOWED_HOSTS, "testserver"]):
        response = request_client().get(reverse("admin:login"))

    assert response.status_code == 200

def test_sitetree_uses_dynamic_trees_only(settings: SettingsProxy) -> None:
    assert settings.SITETREE_DYNAMIC_ONLY is True

@pytest.mark.parametrize(
    ("view_name", "kwargs", "expected"),
    [
        ("core:dashboard", {}, "/"),
        ("core:people", {}, "/people/"),
        ("core:computers", {}, "/computers/"),
        ("core:computer_commands", {}, "/computers/commands/"),
        ("core:account_limits", {"account_pk": 17}, "/accounts/17/limits/"),
        ("core:assign_user", {}, "/people/assign/"),
        ("core:save_exclusions", {}, "/exclusions/"),
        ("core:sign_in", {}, "/signin/"),
        ("core:sign_out", {}, "/signout/"),
        ("core:client_log", {}, "/client/log"),
        ("core:client_sync", {}, "/client/sync"),
        ("core:client_activity", {"uid": 1001}, "/client/activity/1001"),
        ("core:client_register", {}, "/client/register"),
        ("core:client_register_confirm", {}, "/client/register/confirm"),
        ("admin:login", {}, "/admin/login/"),
    ],
)
def test_named_routes_keep_paths_and_captured_parameters(
    view_name: str,
    kwargs: dict[str, int | str],
    expected: str,
) -> None:
    path = reverse(view_name, kwargs=kwargs)
    match = resolve(path)

    assert urls.app_name == "sanea"
    assert path == expected
    assert match.view_name == view_name
    assert match.kwargs == kwargs
