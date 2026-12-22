"""Transactional ingestion and recovery reads of account-scoped activity."""

from hashlib import sha256
from uuid import UUID

from django.db import transaction
from django.db.models import prefetch_related_objects
from sanelib.protocol import (
    ActivityBatch,
    ActivityLookup,
    ActivityLookupResult,
    ActivityReceipt,
    ActivityRecord,
    ActivityResult,
    Actor,
    ApplicationIdentity,
    ApplicationSnapshot,
    EnforcementFailure,
    ObservationSource,
    RecoveryNotice,
    RunSnapshot,
    SessionSnapshot,
    can_extend_history,
)

from ...exceptions import ClientAccessError
from ..models import (
    Account,
    AccountMode,
    ActivityIssue,
    ActivitySession,
    ApplicationRun,
    ApplicationSegment,
    SessionSegment,
)

type StoredRun = ActivitySession | ApplicationRun
type StoredRecord = StoredRun | ActivityIssue

def _get_account(account: Account) -> Account:
    current = Account.objects.select_for_update().select_related("computer").filter(pk=account.pk).first()

    if current is None:
        raise ClientAccessError("Account is no longer available")

    current.computer.ensure_synchronization_allowed()

    if current.mode == AccountMode.DISABLED or current.computer_id != account.computer_id or current.uid != account.uid:
        raise ClientAccessError("Activity collection is disabled for this account")

    return current

def _digest(record: RunSnapshot) -> str:
    # Preserve multiplicity, but only the last open segment can be extended.
    split = -1 if record.finished is None and record.segments else len(record.segments)
    pairs = (*sorted(record.segments[:split]), *record.segments[split:])
    normalized = record.model_copy(update={"segments": pairs})
    return sha256(normalized.model_dump_json().encode()).hexdigest()

def _can_replace(run: StoredRun, record: RunSnapshot) -> bool:

    if run.started != record.started:
        return False

    if run.finished is not None and (run.finished != record.finished or run.actor != record.actor):
        return False

    if isinstance(run, ActivitySession):

        if not isinstance(record, SessionSnapshot) or run.sess_ident != record.sess_ident:
            return False

    elif (
        not isinstance(record, ApplicationSnapshot)
        or run.session_ident != record.session_ident
        or run.prc_name != record.prc_name
        or run.exe != record.exe
        or run.observed_via != record.observed_via
        or (run.app_id is not None and (not record.application or run.app_id != record.application.ident))
    ):
        return False

    history = sorted(run.segments.all(), key=lambda segment: segment.extendable)
    return can_extend_history(
        tuple((segment.started, segment.ended) for segment in history),
        record.segments, finished=run.finished is not None,
    )

def _build_run(account: Account, record: RunSnapshot, digest: str) -> StoredRun:
    fields = {
        "account": account, "ident": record.ident, "revision": record.revision, "started": record.started,
        "observed_at": record.observed_at, "finished": record.finished, "actor": record.actor, "digest": digest,
    }

    if isinstance(record, SessionSnapshot):
        return ActivitySession(**fields, sess_ident=record.sess_ident)

    return ApplicationRun(
        **fields, session_ident=record.session_ident, observed_via=record.observed_via,
        prc_name=record.prc_name, exe=record.exe,
        app_id=record.application.ident if record.application else None,
        app_name=record.application.name if record.application else None,
    )

def _build_issue(account: Account, record: EnforcementFailure | RecoveryNotice) -> ActivityIssue:
    issue = ActivityIssue(
        account=account, ident=record.ident, kind=record.kind, timestamp=record.timestamp, reason=record.reason,
    )

    if isinstance(record, EnforcementFailure):
        issue.application_ident = record.application_ident
        issue.wnd_ident = record.wnd_ident

    else:
        issue.last_observed_at = record.last_observed_at

    return issue

def _save_runs(
    model: type[StoredRun],
    segment_model: type[SessionSegment | ApplicationSegment],
    changes: list[tuple[StoredRun, RunSnapshot]],
) -> None:

    if not changes:
        return

    fields = ["revision", "digest", "observed_at", "finished", "actor", "updated"]

    if model is ApplicationRun:
        fields.extend(("app_id", "app_name"))

    updated_ids = [run.pk for run, _ in changes if run.pk is not None]

    if updated_ids:
        segment_model.objects.filter(run_id__in=updated_ids).delete()

    model.objects.bulk_create(
        [run for run, _ in changes], update_conflicts=True, unique_fields=("account", "ident"), update_fields=fields,
    )
    segment_model.objects.bulk_create(
        segment_model(
            run_id=run.pk, started=start, ended=end,
            extendable=record.finished is None and index == len(record.segments),
        )
        for run, record in changes
        for index, (start, end) in enumerate(record.segments, 1)
    )

def _load_existing(account: Account, updates: dict[UUID, ActivityRecord]) -> dict[UUID, StoredRecord]:
    existing: dict[UUID, StoredRecord] = {}

    for model in (ActivitySession, ApplicationRun, ActivityIssue):

        changed = []

        for run in model.objects.filter(account=account, ident__in=updates):
            existing[run.ident] = run

            if not isinstance(run, ActivityIssue) and updates[run.ident].revision > run.revision:
                changed.append(run)

        prefetch_related_objects(changed, "segments")

    return existing

@transaction.atomic
def store_activity_batch(
    account: Account, batch: ActivityBatch, remote_ip: str | None = None,
) -> ActivityReceipt:
    """Replace only newer complete runs; acknowledge exactly the revisions received."""
    account = _get_account(account)
    updates = {item.ident: item for item in batch.records}
    existing = _load_existing(account, updates)
    runs = {ActivitySession: [], ApplicationRun: []}
    issues = []
    results = []

    for record in batch.records:
        previous = existing.get(record.ident)
        status = "conflict"

        if isinstance(record, EnforcementFailure | RecoveryNotice):
            issue = _build_issue(account, record)

            if previous is None:
                issues.append(issue)
                status = "stored"

            elif isinstance(previous, ActivityIssue) and all(
                getattr(previous, field) == getattr(issue, field)
                for field in ("kind", "timestamp", "reason", "application_ident", "wnd_ident", "last_observed_at")
            ):
                status = "duplicate"

        else:
            digest = _digest(record)
            run = _build_run(account, record, digest)

            if previous is None:
                runs[type(run)].append((run, record))
                status = "stored"

            elif isinstance(previous, type(run)):

                if record.revision < previous.revision:
                    status = "stale"

                elif record.revision == previous.revision:
                    status = "duplicate" if previous.digest == digest else "conflict"

                elif _can_replace(previous, record):
                    run.pk = previous.pk
                    runs[type(run)].append((run, record))
                    status = "stored"

        results.append(ActivityResult(ident=record.ident, revision=record.revision, status=status))

    _save_runs(ActivitySession, SessionSegment, runs[ActivitySession])
    _save_runs(ApplicationRun, ApplicationSegment, runs[ApplicationRun])
    ActivityIssue.objects.bulk_create(issues)
    account.computer.record_contact(remote_ip)
    return ActivityReceipt(results=tuple(results))

@transaction.atomic
def lookup_activity(account: Account, request: ActivityLookup) -> ActivityLookupResult:
    """Return one authenticated run for reconciliation, never another account's activity."""
    account = _get_account(account)
    run = ActivitySession.objects.filter(account=account, ident=request.ident).first()

    if run is None:
        run = ApplicationRun.objects.filter(account=account, ident=request.ident).first()

    if run is None:
        return ActivityLookupResult(ident=request.ident, record=None)

    fields = {
        "ident": run.ident, "revision": run.revision, "started": run.started, "finished": run.finished,
        "observed_at": run.observed_at, "actor": Actor(run.actor) if run.actor else None,
        "segments": tuple(run.segments.order_by("pk").values_list("started", "ended")),
    }

    if isinstance(run, ActivitySession):
        record = SessionSnapshot(**fields, sess_ident=run.sess_ident)

    else:
        record = ApplicationSnapshot(
            **fields, session_ident=run.session_ident, prc_name=run.prc_name, exe=run.exe,
            observed_via=ObservationSource(run.observed_via),
            application=ApplicationIdentity(ident=run.app_id, name=run.app_name) if run.app_id else None,
        )

    return ActivityLookupResult(ident=request.ident, record=record)
