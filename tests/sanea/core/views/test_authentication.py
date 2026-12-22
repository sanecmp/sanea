"""Tests for browser authentication."""

from collections.abc import Callable

import pytest
from django.test import Client
from django.urls import reverse
from etc.templatetags.etc_misc import staticv

from sanea.core.models import Computer, User


def test_sign_in_uses_sitegate_form(
    request_client: Callable[..., Client], url_sign_in: str, url_admin_index: str,
) -> None:
    response = request_client().get(url_sign_in)
    content = response.content.decode()

    assert response.status_code == 200
    assert "name=\"signin_flow\"" in content
    assert "value=\"ModernSignin\"" in content
    assert "name=\"username\"" in content
    assert "name=\"password\"" in content
    icon = staticv("sanea/favicon.svg")
    assert f"href=\"{icon}\"" in content
    assert f"src=\"{icon}\"" in content
    assert url_admin_index not in content

@pytest.mark.parametrize(("browser", "language", "title", "username"), [
    ("en-US", "en", "Sign in", "Username"),
    ("ru-RU", "ru", "Войти", "Имя пользователя"),
    ("de-DE", "de", "Anmelden", "Benutzername"),
    ("es-MX", "es", "Iniciar sesión", "Nombre de usuario"),
    ("zh-CN", "zh-hans", "登录", "用户名"),
    ("hi-IN", "hi", "साइन इन करें", "उपयोगकर्ता नाम"),
    ("fr-FR", "en", "Sign in", "Username"),
])
def test_sign_in_uses_browser_language(
    request_client: Callable[..., Client], url_sign_in: str, browser: str, language: str, title: str, username: str,
) -> None:
    response = request_client().get(url_sign_in, HTTP_ACCEPT_LANGUAGE=browser)
    content = response.content.decode()

    assert f"<html lang=\"{language}\">" in content
    assert f">{title}</h1>" in content
    assert f"{username} / " in content

@pytest.mark.parametrize(("destination", "route"), [
    ("", "core:dashboard"),
    (reverse("core:people"), "core:people"),
    ("https://example.org/", "core:dashboard"),
])
def test_sitegate_signs_management_user_in(
    request_client: Callable[..., Client], user_create: Callable[..., User], computer_record: Computer,
    destination: str, route: str, url_dashboard: str, url_account_limits: Callable[[int], str],
) -> None:
    user = user_create(attributes={"is_staff": True})
    client = request_client()

    response = client.post(
        reverse("core:sign_in", query={"next": destination}),
        {
            "username": user.username,
            "password": user.password_plain,
            "signin_flow": "ModernSignin",
        },
    )

    assert response.status_code == 302
    assert response.url == reverse(route)
    assert client.get(url_dashboard).status_code == 200

    limits_response = client.get(url_account_limits(computer_record.accounts.get().pk))

    assert limits_response.status_code == 200
    assert "id=\"schedule-card\"" in limits_response.content.decode()

def test_sign_out_requires_post(
    request_client: Callable[..., Client], user_create: Callable[..., User], url_sign_in: str, url_sign_out: str,
    url_dashboard: str,
) -> None:
    user = user_create(attributes={"is_staff": True})
    client = request_client(user=user)

    assert client.get(url_sign_out).status_code == 405

    response = client.post(url_sign_out)

    assert response.status_code == 302
    assert response.url == url_sign_in
    assert client.get(url_dashboard).url.startswith(url_sign_in)
