"""Tests for sanea domain translations."""

from django.utils.translation import override

from sanea.core.models.account import Account
from sanea.core.models.choices import ComputerStatus, ConfigDeliveryStatus, ConnectionStatus
from sanea.core.models.computer import Computer


def test_domain_model_text_has_russian_translation() -> None:

    with override("ru"):
        assert f"{Account._meta.verbose_name}" == "Учётная запись"
        assert f"{Account._meta.get_field("mode").verbose_name}" == "Режим"
        assert (
            f"{Computer._meta.get_field("timezone").help_text}"
            == "Часовой пояс IANA для расчёта недельных расписаний."
        )
        assert f"{ComputerStatus.PENDING.label}" == "Ожидание"
        assert f"{ConfigDeliveryStatus.WAITING.label}" == "Заданы"
        assert f"{ConfigDeliveryStatus.APPLIED.label}" == "Подтверждены"
        assert f"{ConnectionStatus.ONLINE.label}" == "На связи"
        assert f"{ConnectionStatus.OVERDUE.label}" == "Задержка"
        assert f"{ConnectionStatus.OFFLINE.label}" == "Не в сети"
