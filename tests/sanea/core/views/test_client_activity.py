"""Authenticated activity uploads and recovery reads."""

from collections.abc import Callable
from uuid import uuid4

import pytest
from django.test import Client
from sanelib.protocol import (
    MAX_ACTIVITY_PACKET_SIZE,
    ActivityBatch,
    ActivityLookup,
    SessionSnapshot,
    encode_activity_batch,
    encode_activity_lookup,
    parse_activity_lookup_result,
    parse_activity_receipt,
)

from sanea.core.client import VERIFIED_CERTIFICATE_FINGERPRINT_META
from sanea.core.models import ActivitySession, Computer


def test_upload_repeat_and_lookup(
    request_client: Callable[..., Client], computer_record: Computer, url_client_activity: str,
) -> None:
    client = request_client()
    request = {
        "content_type": "application/json",
        VERIFIED_CERTIFICATE_FINGERPRINT_META: computer_record.certificate_fingerprint,
        "REMOTE_ADDR": "192.168.1.79",
    }
    run = SessionSnapshot(
        ident=uuid4(), revision=7, started=100, observed_at=200, segments=((100, 200),), sess_ident="3",
    )
    batch = ActivityBatch(records=(run,))
    lookup = ActivityLookup(ident=run.ident)

    absent = client.post(url_client_activity, encode_activity_lookup(lookup), **request)
    upload = client.post(url_client_activity, encode_activity_batch(batch), **request)
    repeated = client.post(url_client_activity, encode_activity_batch(batch), **request)
    stored = client.post(url_client_activity, encode_activity_lookup(lookup), **request)
    computer_record.refresh_from_db()

    assert parse_activity_lookup_result(absent.content, lookup).record is None
    assert parse_activity_receipt(upload.content, batch).results[0].status == "stored"
    assert parse_activity_receipt(repeated.content, batch).results[0].status == "duplicate"
    assert parse_activity_lookup_result(stored.content, lookup).record == run
    assert ActivitySession.objects.get().segments.count() == 1
    assert computer_record.last_ip == "192.168.1.79"

    # Existing rows may predate the stricter bound on individual snapshots.
    ActivitySession.objects.update(sess_ident="x" * MAX_ACTIVITY_PACKET_SIZE)
    assert client.post(url_client_activity, encode_activity_lookup(lookup), **request).status_code == 413

@pytest.mark.parametrize(
    ("change", "expected_status"),
    [
        ("missing_certificate", 403), ("forged", 403), ("missing_account", 404), ("blocked", 403),
        ("disabled", 403), ("malformed", 422), ("content_type", 422), ("too_large", 413),
    ],
)
def test_reject_invalid_or_disallowed_uploads(
    request_client: Callable[..., Client], computer_record: Computer, url_client_activity: str,
    change: str, expected_status: int,
) -> None:
    run = SessionSnapshot(
        ident=uuid4(), revision=1, started=100, observed_at=120, segments=((100, 120),), sess_ident="3",
    )
    content = encode_activity_batch(ActivityBatch(records=(run,)))
    fingerprint = computer_record.certificate_fingerprint
    headers = {VERIFIED_CERTIFICATE_FINGERPRINT_META: fingerprint}

    if change == "missing_certificate":
        headers.clear()

    elif change == "forged":
        headers = {"HTTP_X_CLIENT_CERTIFICATE_FINGERPRINT": fingerprint}

    elif change == "missing_account":
        computer_record.accounts.update(uid=2000)

    elif change == "blocked":
        computer_record.status = "blocked"
        computer_record.save(update_fields=("status", "updated"))

    elif change == "disabled":
        computer_record.accounts.update(mode="disabled")

    elif change == "malformed":
        content = content.replace(b"[[100,120]]", b"[[100,100]]")

    elif change == "too_large":
        content = b"x" * (MAX_ACTIVITY_PACKET_SIZE + 1)

    response = request_client().post(
        url_client_activity, content,
        content_type="text/plain" if change == "content_type" else "application/json", **headers,
    )

    assert response.status_code == expected_status
    assert not ActivitySession.objects.exists()
