"""HTTP endpoints used by sanex clients."""

import logging
from collections.abc import Callable
from functools import wraps
from typing import ParamSpec

from django.core.exceptions import RequestDataTooBig
from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST
from pydantic import ValidationError as PydanticValidationError
from sanelib.exceptions import PayloadTooLargeError
from sanelib.protocol import (
    ActivityLookup,
    RegistrationConfirmResponse,
    RegistrationIssueResponse,
    encode_activity_lookup_result,
    encode_activity_receipt,
    encode_registration_message,
)

from ...exceptions import (
    ClientAccessError,
    ClientPayloadTooLargeError,
    ClientRequestError,
    ComputerConfigError,
    PkiError,
)
from ..client import (
    parse_activity_request,
    parse_log_tail,
    parse_registration_confirm_request,
    parse_registration_request,
    parse_sync_request,
)
from ..client.authentication import computer_from_verified_certificate
from ..models import AccountMode
from ..services.client_activity import lookup_activity, store_activity_batch
from ..services.client_registration import (
    ClientRegistrationConfirmResult,
    ClientRegistrationResult,
    confirm_client_registration,
    register_client,
)
from ..services.client_sync import synchronize_client
from ..services.registration_window import registration_window

logger = logging.getLogger(__name__)
Params = ParamSpec("Params")

def _error_response(status: int) -> HttpResponse:
    return HttpResponse(status=status)

def handle_client_errors(
    operation: str,
) -> Callable[[Callable[Params, HttpResponse]], Callable[Params, HttpResponse]]:
    """Map expected client failures without hiding implementation errors."""

    def decorate(
        view: Callable[Params, HttpResponse],
    ) -> Callable[Params, HttpResponse]:
        @wraps(view)
        def wrapped(*args: Params.args, **kwargs: Params.kwargs) -> HttpResponse:
            try:
                return view(*args, **kwargs)

            except ClientAccessError:
                return _error_response(403)

            except (ClientPayloadTooLargeError, PayloadTooLargeError, RequestDataTooBig):
                return _error_response(413)

            except ClientRequestError:
                return _error_response(422)

            except (
                ComputerConfigError,
                PkiError,
                PydanticValidationError,
                DatabaseError,
            ):
                logger.exception("Unable to %s", operation)
                return _error_response(503)

        return wrapped

    return decorate

def _registration_response(result: ClientRegistrationResult) -> HttpResponse:
    response = RegistrationIssueResponse(
        ca=result.ca,
        certificate=result.certificate,
    )
    return HttpResponse(
        encode_registration_message(response),
        status=201,
        content_type="application/json",
    )

def _registration_confirm_response(
    result: ClientRegistrationConfirmResult,
) -> HttpResponse:
    response = RegistrationConfirmResponse(config=result.config.decode())
    return HttpResponse(
        encode_registration_message(response),
        content_type="application/json",
    )

@csrf_exempt
@require_POST
@handle_client_errors("register sanex client")
def client_register(request: HttpRequest) -> HttpResponse:
    """Issue a certificate to the first valid CSR in an open window."""

    if not request.is_secure():
        return _error_response(403)

    if request.content_type != "application/json":
        return _error_response(422)

    registration_request = parse_registration_request(request.body)
    result = register_client(registration_request, registration_window)
    return _registration_response(result)

@csrf_exempt
@require_POST
@handle_client_errors("confirm sanex client registration")
def client_register_confirm(request: HttpRequest) -> HttpResponse:
    """Apply initial sanex state and complete an mTLS registration."""
    computer = computer_from_verified_certificate(request)

    if computer is None:
        return _error_response(403)

    if request.content_type != "application/json":
        return _error_response(422)

    confirmation = parse_registration_confirm_request(request.body)
    result = confirm_client_registration(
        computer,
        confirmation,
        request.META.get("REMOTE_ADDR"),
    )
    return _registration_confirm_response(result)

@csrf_exempt
@require_POST
@handle_client_errors("synchronize sanex client")
def client_sync(request: HttpRequest) -> HttpResponse:
    """Apply one authenticated sanex state snapshot and return control data."""
    computer = computer_from_verified_certificate(request)

    if computer is None:
        return _error_response(403)

    if request.content_type != "application/json":
        return _error_response(422)

    sync_request = parse_sync_request(request.body)
    result = synchronize_client(
        computer,
        sync_request,
        request.META.get("REMOTE_ADDR"),
    )
    return HttpResponse(result, content_type="application/json")

@csrf_exempt
@require_POST
@handle_client_errors("synchronize sanex activity")
def client_activity(request: HttpRequest, uid: int) -> HttpResponse:
    """Commit activity snapshots or return one run to its authenticated sender."""
    computer = computer_from_verified_certificate(request)

    if computer is None:
        return _error_response(403)

    computer.ensure_synchronization_allowed()

    if request.content_type != "application/json":
        return _error_response(422)

    account = computer.accounts.filter(uid=uid).first()

    if account is None:
        return _error_response(404)

    if account.mode == AccountMode.DISABLED:
        return _error_response(403)

    message = parse_activity_request(request.body)

    if isinstance(message, ActivityLookup):
        data = encode_activity_lookup_result(lookup_activity(account, message))

    else:
        data = encode_activity_receipt(store_activity_batch(account, message, request.META.get("REMOTE_ADDR")))

    return HttpResponse(data, content_type="application/json")

@csrf_exempt
@require_http_methods(["PUT"])
@handle_client_errors("save sanex technical log")
def client_log(request: HttpRequest) -> HttpResponse:
    """Replace the latest technical-log snapshot from an authenticated sanex."""
    computer = computer_from_verified_certificate(request)

    if computer is None:
        return _error_response(403)

    if request.content_type != "text/plain":
        return _error_response(422)

    content = parse_log_tail(request.body)
    computer.replace_log_tail(content, request.META.get("REMOTE_ADDR"))

    return HttpResponse(status=204)
