"""Tests for catalogue identities and shared recognition rules."""

import pytest
from django.core.exceptions import ValidationError

from sanea.core.models import Application, DetectionRule, MatchType


def test_catalogue_identity_survives_renaming_and_editing_alternatives() -> None:
    application = Application.objects.create(name="Browser")
    application.detections.create(app_id="desktop:browser")
    rule = application.detections.create(
        prc_name="browser", prc_name_match=MatchType.EXACT,
        exe="/opt/", exe_match=MatchType.CONTAINS,
        wnd_title="^Study", wnd_title_match=MatchType.REGEX,
    )
    initial = application.build_client_config()
    other = Application.objects.create(name="Browser")
    other.detections.create(app_id="desktop:other")

    application.name = "Study"
    application.save()
    rule.exe = "/study/"
    rule.full_clean()
    rule.save()
    saved = Application.objects.prefetch_related("detections").get(pk=initial.ident)
    saved.full_clean()
    config = saved.build_client_config()

    assert config.ident == initial.ident != other.pk
    assert config.name == "Study"
    assert config.model_dump(mode="json", exclude_none=True)["detections"] == [
        {"app_id": "desktop:browser"},
        {
            "prc_name": "browser", "prc_name_match": "exact",
            "exe": "/study/", "exe_match": "contains",
            "wnd_title": "^Study", "wnd_title_match": "regex",
        },
    ]

def test_saved_application_requires_distinct_alternatives() -> None:
    application = Application.objects.create(name="Editor")

    with pytest.raises(ValidationError, match="at least one valid detection rule"):
        application.full_clean()

    application.detections.create(app_id="desktop:editor")
    application.detections.create(app_id="desktop:editor")

    with pytest.raises(ValidationError, match="duplicate rules"):
        application.full_clean()

@pytest.mark.parametrize("method", [None, MatchType.REGEX], ids=["unpaired", "invalid-regex"])
def test_invalid_condition_does_not_expose_title(method: MatchType | None) -> None:
    application = Application.objects.create(name="Browser")
    rule = DetectionRule(application=application, wnd_title="Private[", wnd_title_match=method)

    with pytest.raises(ValidationError, match="recognition conditions") as error:
        rule.full_clean()

    assert rule.wnd_title not in f"{error.value}"
