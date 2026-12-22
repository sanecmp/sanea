"""Integrity and scope of observed runs."""

from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction

from sanea.core.models import Account, ActivitySession, ApplicationRun, Computer, SessionSegment


def test_run_identity_and_segment_multiplicity_are_local_to_an_account() -> None:
    computer = Computer.objects.create(hostname="account-scope", status="allowed")
    first = Account.objects.create(computer=computer, uid=1001)
    second = Account.objects.create(computer=computer, uid=1002)
    values = {"ident": uuid4(), "revision": 1, "started": 100, "observed_at": 110, "sess_ident": "session"}
    run = ActivitySession.objects.create(account=first, **values)
    other = ActivitySession.objects.create(account=second, **values)

    with pytest.raises(IntegrityError, match="UNIQUE"), transaction.atomic():
        ActivitySession.objects.create(account=first, **values)

    for ended in (100, 99):

        with pytest.raises(IntegrityError, match="positive_length"), transaction.atomic():
            SessionSegment.objects.create(run=run, started=100, ended=ended)

    for current in (run, run, other):
        SessionSegment.objects.create(run=current, started=100, ended=110)

    assert run.segments.count() == 2

    first.delete()

    assert list(SessionSegment.objects.values_list("run_id", flat=True)) == [other.pk]

def test_application_can_precede_the_session_snapshot() -> None:
    computer = Computer.objects.create(hostname="early-app", status="allowed")
    account = Account.objects.create(computer=computer, uid=1001)
    session_ident = uuid4()

    run = ApplicationRun.objects.create(
        account=account, ident=uuid4(), revision=1, started=100, observed_at=110, session_ident=session_ident,
        prc_name="editor", exe="/editor", observed_via="process",
    )

    assert ApplicationRun.objects.get(pk=run.pk).session_ident == session_ident
    assert not ActivitySession.objects.exists()
