"""Processing of monotonic snapshots and immutable diagnostics."""

from uuid import uuid4

import pytest
from django.db import DatabaseError
from pytest_djangoapp.fixtures.db import Queries
from sanelib.protocol import (
    ActivityBatch,
    ActivityLookup,
    Actor,
    ApplicationIdentity,
    ApplicationSnapshot,
    EnforcementFailure,
    EnforcementFailureReason,
    ObservationSource,
    RecoveryNotice,
    SessionSnapshot,
)

from sanea.core.models import Account, ActivityIssue, ActivitySession, ApplicationRun, Computer, SessionSegment
from sanea.core.services.client_activity import lookup_activity, store_activity_batch


@pytest.fixture
def monitored_account() -> Account:
    return Computer.objects.create(hostname="sandbox", status="allowed").accounts.create(uid=1001, mode="observe")

def test_revision_replacement_and_conflicts(monitored_account: Account, db_queries: Queries) -> None:
    records = tuple(
        SessionSnapshot(
            ident=uuid4(), revision=7, started=100, observed_at=120, segments=((100, 120),), sess_ident=f"{index}",
        )
        for index in range(10)
    )
    updates = tuple(
        run.model_copy(update={"revision": 8, "observed_at": 130, "segments": ((100, 130),)}) for run in records
    )

    with db_queries.scope(expect=9):
        store_activity_batch(monitored_account, ActivityBatch(records=records))

    with db_queries.scope(expect=11):
        store_activity_batch(monitored_account, ActivityBatch(records=updates))

    finished = updates[0].model_copy(update={"revision": 9, "actor": Actor.USER, "finished": 130})
    changes = (
        records[0], updates[0], records[0].model_copy(update={"revision": 8}),
        records[0].model_copy(update={"revision": 9}),
        finished, updates[0].model_copy(update={"revision": 10}),
    )
    statuses = [
        store_activity_batch(monitored_account, ActivityBatch(records=(record,))).results[0].status
        for record in changes
    ]

    assert statuses == ["stale", "duplicate", "conflict", "conflict", "stored", "conflict"]
    assert lookup_activity(monitored_account, ActivityLookup(ident=finished.ident)).record == finished
    assert SessionSegment.objects.count() == 10

def test_failed_replacement_rolls_back_deletion_and_revision(
    monitored_account: Account, monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = SessionSnapshot(
        ident=uuid4(), revision=1, started=100, observed_at=120, segments=((100, 120),), sess_ident="3",
    )
    store_activity_batch(monitored_account, ActivityBatch(records=(record,)))
    update = record.model_copy(update={"revision": 2, "segments": ((100, 121),)})

    def fail_insert(*args: object, **kwargs: object) -> None:
        raise DatabaseError("failed segment insert")

    monkeypatch.setattr(SessionSegment.objects, "bulk_create", fail_insert)

    with pytest.raises(DatabaseError, match="failed segment insert"):
        store_activity_batch(monitored_account, ActivityBatch(records=(update,)))

    assert lookup_activity(monitored_account, ActivityLookup(ident=record.ident)).record == record

def test_history_preserves_closed_pairs_and_relabelled_app(monitored_account: Account) -> None:
    session = SessionSnapshot(ident=uuid4(), revision=1, started=100, observed_at=150, segments=(), sess_ident="3")
    app = ApplicationSnapshot(
        ident=uuid4(), revision=1, started=100, observed_at=120, session_ident=session.ident, exe="/game",
        prc_name="game", observed_via=ObservationSource.PROCESS, segments=((100, 110), (100, 110), (115, 120)),
    )
    store_activity_batch(monitored_account, ActivityBatch(records=(app,)))
    shorter = app.model_copy(update={"revision": 2, "segments": ((100, 110), (115, 140))})
    renamed = app.model_copy(update={"revision": 2, "application": ApplicationIdentity(ident="game:1", name="Game")})

    conflict = store_activity_batch(monitored_account, ActivityBatch(records=(shorter,)))
    store_activity_batch(monitored_account, ActivityBatch(records=(renamed, session)))
    other = monitored_account.computer.accounts.create(uid=1002, mode="observe")

    assert conflict.results[0].status == "conflict"
    assert lookup_activity(monitored_account, ActivityLookup(ident=app.ident)).record == renamed
    assert lookup_activity(other, ActivityLookup(ident=app.ident)).record is None
    assert ApplicationRun.objects.count() == ActivitySession.objects.count() == 1

def test_issue_replay_and_kind_conflict(monitored_account: Account) -> None:
    failure = EnforcementFailure(
        ident=uuid4(), timestamp=100, application_ident=2, wnd_ident=3, reason=EnforcementFailureReason.CLOSE_FAILED,
    )
    notice = RecoveryNotice(ident=uuid4(), timestamp=110, reason="restored", last_observed_at=100)
    batch = ActivityBatch(records=(failure, notice))
    store_activity_batch(monitored_account, batch)

    replay = store_activity_batch(monitored_account, batch)
    collision = notice.model_copy(update={"ident": failure.ident})
    conflict = store_activity_batch(monitored_account, ActivityBatch(records=(collision,)))

    assert [item.status for item in replay.results] == ["duplicate", "duplicate"]
    assert conflict.results[0].status == "conflict"
    assert ActivityIssue.objects.count() == 2
