"""Shared synthetic activity for reports and browser views."""

from collections.abc import Callable
from typing import Literal
from uuid import uuid4

import pytest
from sanelib.protocol import (
    ActivityBatch,
    Actor,
    ApplicationIdentity,
    ApplicationSnapshot,
    EnforcementFailure,
    EnforcementFailureReason,
    ObservationSource,
    RunSnapshot,
    SessionSnapshot,
)

from sanea.core.models import Account
from sanea.core.services.client_activity import store_activity_batch


@pytest.fixture
def client_activity() -> ActivityBatch:
    """A session, an application and an independent issue on October 1."""
    session = SessionSnapshot(
        ident=uuid4(), revision=2, started=1_790_842_334, observed_at=1_790_845_351, sess_ident="3",
        finished=1_790_845_351, actor=Actor.USER, segments=((1_790_842_334, 1_790_845_351),),
    )
    application = ApplicationSnapshot(
        ident=uuid4(), revision=2, started=1_790_842_381, observed_at=1_790_845_518, session_ident=session.ident,
        finished=1_790_845_518, actor=Actor.USER, segments=((1_790_842_381, 1_790_845_518),),
        prc_name="yandex_browser", exe="/opt/yandex/browser/yandex_browser", observed_via=ObservationSource.ATSPI,
    )
    failure = EnforcementFailure(
        ident=uuid4(), timestamp=1_790_845_519, application_ident=701, wnd_ident=42,
        reason=EnforcementFailureReason.CLOSE_UNSUPPORTED,
    )
    return ActivityBatch(records=(session, application, failure))

@pytest.fixture
def activity_run_create() -> Callable[..., RunSnapshot]:
    """Store a synthetic session or application through the snapshot API."""

    def create(
        account: Account,
        *,
        started: int,
        finished: int | None,
        duration: int = 0,
        kind: str = "session",
        prc_name: str = "synthetic-app",
        exe: str = "/demo/synthetic-app",
        application: dict[str, str] | None = None,
        intervals: list[dict[str, int]] | Literal["continuous"] = "continuous",
    ) -> RunSnapshot:
        observed = finished if finished is not None else started + duration

        if intervals == "continuous":
            segments = ((observed - duration, observed),) if duration else ()

        else:
            segments = tuple((item["timestamp"] - item["duration"], item["timestamp"]) for item in intervals)

        attrs = {
            "ident": uuid4(), "revision": 2, "started": started, "observed_at": observed, "finished": finished,
            "actor": Actor.USER if finished is not None else None, "segments": segments,
        }

        if kind == "session":
            run = SessionSnapshot(sess_ident="synthetic", **attrs)

        else:
            run = ApplicationSnapshot(
                prc_name=prc_name, exe=exe, observed_via=ObservationSource.ATSPI,
                application=ApplicationIdentity(**application) if application else None, **attrs,
            )

        store_activity_batch(account, ActivityBatch(records=(run,)))
        return run

    return create
