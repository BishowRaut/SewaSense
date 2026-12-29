import base64
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import uuid

from datetime import datetime
from decimal import Decimal, InvalidOperation
from decimal import ROUND_HALF_UP

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from bookings.models import Booking, Payment
from bookings.notifications import create_user_notification


logger = logging.getLogger(__name__)

ESEWA_PAYMENT_URL = settings.ESEWA_PAYMENT_URL
ESEWA_PRODUCT_CODE = settings.ESEWA_PRODUCT_CODE
ESEWA_SECRET_KEY = settings.ESEWA_SECRET_KEY

# eSewa ePay v2 sandbox transaction-status endpoint.
# Configure a different endpoint for production.
ESEWA_STATUS_URL = getattr(
    settings,
    "ESEWA_STATUS_URL",
    "https://rc.esewa.com.np/api/epay/transaction/status/",
)


def _require_esewa_configuration():
    missing_settings = [
        name
        for name, value in (
            ("ESEWA_PAYMENT_URL", ESEWA_PAYMENT_URL),
            ("ESEWA_PRODUCT_CODE", ESEWA_PRODUCT_CODE),
            ("ESEWA_SECRET_KEY", ESEWA_SECRET_KEY),
            ("ESEWA_STATUS_URL", ESEWA_STATUS_URL),
        )
        if not value
    ]
    if missing_settings:
        raise ImproperlyConfigured(
            "Configure eSewa environment variables before using payments: "
            + ", ".join(missing_settings)
            + "."
        )


def money(value):
    """Convert a value to a two-decimal-place Decimal."""
    return Decimal(str(value)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )


def generate_esewa_signature(total_amount, transaction_uuid):
    """Generate the HMAC-SHA256 signature for the ePay v2 form."""
    _require_esewa_configuration()
    message = (
        f"total_amount={total_amount},"
        f"transaction_uuid={transaction_uuid},"
        f"product_code={ESEWA_PRODUCT_CODE}"
    )

    signature = hmac.new(
        ESEWA_SECRET_KEY.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).digest()

    return base64.b64encode(signature).decode("utf-8")


def verify_esewa_response_signature(response_data):
    """
    Verify the signature returned by eSewa.

    signed_field_names defines the order of fields included in the
    signature. The signature itself is not included in that message.
    """
    _require_esewa_configuration()
    signature = response_data.get("signature")
    signed_field_names = response_data.get("signed_field_names")

    if not isinstance(signature, str) or not isinstance(
        signed_field_names,
        str,
    ):
        return False
    if not signature or not signed_field_names:
        return False

    field_names = [
        field.strip()
        for field in signed_field_names.split(",")
        if field.strip()
    ]

    if not field_names or "signature" in field_names:
        return False

    # These fields must be signed for the ePay v2 callback.
    required_fields = {
        "transaction_code",
        "status",
        "total_amount",
        "transaction_uuid",
        "product_code",
        "signed_field_names",
    }

    if not required_fields.issubset(set(field_names)):
        return False

    message_parts = []

    for field_name in field_names:
        if field_name not in response_data:
            return False

        message_parts.append(
            f"{field_name}={response_data[field_name]}"
        )

    message = ",".join(message_parts)

    expected_signature = base64.b64encode(
        hmac.new(
            ESEWA_SECRET_KEY.encode("utf-8"),
            message.encode("utf-8"),
            hashlib.sha256,
        ).digest()
    ).decode("utf-8")

    return hmac.compare_digest(
        expected_signature,
        str(signature),
    )


def verify_esewa_transaction(
    transaction_uuid,
    total_amount,
):
    """
    Ask eSewa's server to verify the transaction.

    Returns the matching eSewa status response, or None when the response
    cannot be trusted or does not match the requested transaction.
    """
    _require_esewa_configuration()
    query_params = urllib.parse.urlencode(
        {
            "product_code": ESEWA_PRODUCT_CODE,
            "total_amount": str(total_amount),
            "transaction_uuid": transaction_uuid,
        }
    )

    separator = "&" if "?" in ESEWA_STATUS_URL else "?"
    verification_url = (
        f"{ESEWA_STATUS_URL}{separator}{query_params}"
    )

    request = urllib.request.Request(
        verification_url,
        headers={
            "Accept": "application/json",
            "User-Agent": "SewaSense/1.0",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=15,
        ) as response:
            response_body = response.read().decode("utf-8")

        result = json.loads(response_body)

    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        OSError,
        UnicodeDecodeError,
        json.JSONDecodeError,
    ):
        logger.exception(
            "Could not verify eSewa transaction %s",
            transaction_uuid,
        )
        return None

    if not isinstance(result, dict):
        return None

    if result.get("product_code") != ESEWA_PRODUCT_CODE:
        return None

    if str(result.get("transaction_uuid")) != str(
        transaction_uuid
    ):
        return None

    try:
        verified_amount = money(result.get("total_amount"))
        expected_amount = money(total_amount)
    except (InvalidOperation, TypeError, ValueError):
        return None

    if verified_amount != expected_amount:
        return None

    status = str(result.get("status", "")).upper()
    if status not in {
        "COMPLETE",
        "PENDING",
        "FAILED",
        "CANCELED",
        "CANCELLED",
    }:
        logger.warning(
            "eSewa transaction %s has an unrecognized status: %s",
            transaction_uuid,
            status or "missing",
        )
        return None

    if status != "COMPLETE":
        logger.info(
            "eSewa transaction %s is not complete: %s",
            transaction_uuid,
            status,
        )
        return result

    # A successful status should include eSewa's transaction reference.
    if not result.get("ref_id") and not result.get("transaction_code"):
        logger.warning(
            "eSewa returned COMPLETE without a transaction reference."
        )
        return None

    return result


@login_required
def payment_page(request, booking_id):
    profile = getattr(request.user, "profile", None)

    if profile is None or profile.role != "customer":
        return redirect("accounts:public:home")

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=profile,
        status="completed",
    )

    payment = Payment.objects.filter(
        booking=booking
    ).first()

    if payment and payment.payment_status == "successful":
        return render(
            request,
            "payments/payment_success.html",
            {
                "booking": booking,
                "payment": payment,
            },
        )

    return render(
        request,
        "payments/payment_page.html",
        {
            "booking": booking,
        },
    )


@login_required
def process_payment(request, booking_id):
    profile = getattr(request.user, "profile", None)

    if profile is None or profile.role != "customer":
        return redirect("accounts:public:home")

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=profile,
        status="completed",
    )

    if request.method != "POST":
        return redirect(
            "payments:payment_page",
            booking_id=booking.id,
        )

    payment_method = request.POST.get("payment_method")

    if payment_method not in ("esewa", "cash"):
        return redirect(
            "payments:payment_page",
            booking_id=booking.id,
        )

    if booking.final_price is None or money(
        booking.final_price
    ) <= Decimal("0.00"):
        return redirect(
            "payments:payment_page",
            booking_id=booking.id,
        )

    # Keep the one-to-one Payment record for this booking.
    with transaction.atomic():
        payment, created = Payment.objects.get_or_create(
            booking=booking,
            defaults={
                "amount": money(booking.final_price),
                "payment_method": payment_method,
                "payment_status": "pending",
            },
        )

        payment = Payment.objects.select_for_update().get(
            pk=payment.pk
        )

        # Never initiate another payment for an already-paid booking.
        if payment.payment_status == "successful":
            return render(
                request,
                "payments/payment_success.html",
                {
                    "booking": booking,
                    "payment": payment,
                },
            )

        payment.amount = money(booking.final_price)
        payment.payment_method = payment_method

        # --------------------------------------------------
        # CASH PAYMENT
        # --------------------------------------------------
        if payment_method == "cash":
            payment.payment_status = "pending"
            payment.transaction_reference = f"CASH-{booking.id}"
            payment.save(
                update_fields=[
                    "amount",
                    "payment_method",
                    "payment_status",
                    "transaction_reference",
                ]
            )

            return render(
                request,
                "payments/payment_success.html",
                {
                    "booking": booking,
                    "payment": payment,
                },
            )

        # --------------------------------------------------
        # ESEWA PAYMENT
        # --------------------------------------------------

        # Generate a fresh UUID for each payment attempt.
        transaction_uuid = (
            f"SEWA-{booking.id}-{uuid.uuid4().hex}"
        )

        total_amount = f"{money(payment.amount):.2f}"

        signature = generate_esewa_signature(
            total_amount=total_amount,
            transaction_uuid=transaction_uuid,
        )

        # Keep the UUID in transaction_reference so that the callback
        # can be matched to the exact transaction that was initiated.
        payment.payment_status = "pending"
        payment.transaction_reference = transaction_uuid
        payment.save(
            update_fields=[
                "amount",
                "payment_method",
                "payment_status",
                "transaction_reference",
            ]
        )

    success_url = request.build_absolute_uri(
        reverse(
            "payments:payment_success",
            kwargs={"booking_id": booking.id},
        )
    )

    failure_url = request.build_absolute_uri(
        reverse(
            "payments:payment_failure",
            kwargs={"booking_id": booking.id},
        )
    )

    context = {
        "esewa_url": ESEWA_PAYMENT_URL,
        "amount": total_amount,
        "tax_amount": "0",
        "total_amount": total_amount,
        "transaction_uuid": transaction_uuid,
        "product_code": ESEWA_PRODUCT_CODE,
        "product_service_charge": "0",
        "product_delivery_charge": "0",
        "success_url": success_url,
        "failure_url": failure_url,
        "signed_field_names": (
            "total_amount,transaction_uuid,product_code"
        ),
        "signature": signature,
        "booking": booking,
    }

    return render(
        request,
        "payments/esewa_redirect.html",
        context,
    )


def _decode_esewa_callback(request):
    encoded_data = request.GET.get("data")
    if not encoded_data:
        return None
    try:
        decoded_data = base64.b64decode(
            encoded_data,
            validate=True,
        ).decode("utf-8")

        response_data = json.loads(decoded_data)
        if not isinstance(response_data, dict):
            return None
        return response_data
    except (
        ValueError,
        UnicodeDecodeError,
        json.JSONDecodeError,
    ):
        return None


def _render_payment_result(request, booking, payment, message):
    if payment and payment.payment_status == "successful":
        return render(
            request,
            "payments/payment_success.html",
            {"booking": booking, "payment": payment},
        )
    return render(
        request,
        "payments/payment_failure.html",
        {
            "booking": booking,
            "payment": payment,
            "payment_message": message,
        },
    )


def _handle_esewa_callback(request, booking):
    response_data = _decode_esewa_callback(request)
    if response_data is None:
        logger.warning(
            "Missing or invalid eSewa callback for booking %s",
            booking.id,
        )
        payment = Payment.objects.filter(booking=booking).first()
        return _render_payment_result(
            request,
            booking,
            payment,
            "We could not verify the payment response. Its status has not changed.",
        )

    if not verify_esewa_response_signature(response_data):
        logger.warning(
            "Invalid eSewa callback signature for booking %s",
            booking.id,
        )
        payment = Payment.objects.filter(booking=booking).first()
        return _render_payment_result(
            request,
            booking,
            payment,
            "The payment response could not be authenticated. "
            "Its status has not changed.",
        )

    transaction_uuid = response_data.get("transaction_uuid")
    product_code = response_data.get("product_code")
    if not transaction_uuid or product_code != ESEWA_PRODUCT_CODE:
        payment = Payment.objects.filter(booking=booking).first()
        return _render_payment_result(
            request,
            booking,
            payment,
            "The payment response does not match this transaction.",
        )

    try:
        received_amount = money(
            response_data.get("total_amount")
        )
    except (InvalidOperation, TypeError, ValueError):
        payment = Payment.objects.filter(booking=booking).first()
        return _render_payment_result(
            request,
            booking,
            payment,
            "The payment response contains an invalid amount.",
        )

    payment = Payment.objects.filter(booking=booking).first()
    if (
        payment is None
        or payment.payment_method != "esewa"
        or str(payment.transaction_reference) != str(transaction_uuid)
    ):
        logger.warning("Transaction mismatch for booking %s", booking.id)
        return _render_payment_result(
            request,
            booking,
            payment,
            "This response does not match the current eSewa payment attempt.",
        )

    expected_amount = money(payment.amount)
    if received_amount != expected_amount:
        logger.warning("Amount mismatch for booking %s", booking.id)
        return _render_payment_result(
            request,
            booking,
            payment,
            "The payment amount does not match the booking.",
        )

    if payment.payment_status == "successful":
        return _render_payment_result(request, booking, payment, "")

    verified_result = verify_esewa_transaction(
        transaction_uuid=transaction_uuid,
        total_amount=expected_amount,
    )
    if verified_result is None:
        logger.warning(
            "Server-side verification is unavailable for booking %s",
            booking.id,
        )
        return _render_payment_result(
            request,
            booking,
            payment,
            "eSewa has not confirmed this payment yet. It remains pending; check again shortly.",
        )

    verified_status = str(verified_result.get("status", "")).upper()
    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment.pk)
        if (
            payment.payment_method != "esewa"
            or str(payment.transaction_reference) != str(transaction_uuid)
            or money(payment.amount) != expected_amount
        ):
            return _render_payment_result(
                request,
                booking,
                payment,
                "This response no longer matches the current payment attempt.",
            )
        if payment.payment_status == "successful":
            return _render_payment_result(request, booking, payment, "")

        if verified_status == "COMPLETE":
            payment.payment_status = "successful"
            payment.payment_date = datetime.now().astimezone()
            payment.save(
                update_fields=["payment_status", "payment_date"]
            )
            create_user_notification(
                user=booking.provider.user,
                booking=booking,
                notification_type="payment",
                message=(
                    f"Payment received: NPR {payment.amount:.2f} "
                    f"for {booking.service.name}, "
                    f"Booking #{booking.id}."
                ),
            )
        elif verified_status in {"FAILED", "CANCELED", "CANCELLED"}:
            payment.payment_status = "failed"
            payment.save(update_fields=["payment_status"])

    if verified_status == "COMPLETE":
        logger.info(
            "Verified eSewa payment for booking %s; reference %s",
            booking.id,
            verified_result.get("ref_id")
            or verified_result.get("transaction_code"),
        )
        return _render_payment_result(request, booking, payment, "")
    if verified_status in {"FAILED", "CANCELED", "CANCELLED"}:
        return _render_payment_result(
            request,
            booking,
            payment,
            "eSewa confirmed that this payment failed or was cancelled.",
        )
    return _render_payment_result(
        request,
        booking,
        payment,
        "eSewa has not completed this payment yet. Its status remains pending.",
    )


@login_required
def payment_success(request, booking_id):
    profile = getattr(request.user, "profile", None)
    if profile is None or profile.role != "customer":
        return redirect("accounts:public:home")
    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=profile,
        status="completed",
    )
    return _handle_esewa_callback(request, booking)


@login_required
def payment_failure(request, booking_id):
    profile = getattr(request.user, "profile", None)

    if profile is None or profile.role != "customer":
        return redirect("accounts:public:home")

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=profile,
        status="completed",
    )

    if request.GET.get("data"):
        return _handle_esewa_callback(request, booking)

    payment = Payment.objects.filter(booking=booking).first()
    if payment and payment.payment_status == "successful":
        return _render_payment_result(request, booking, payment, "")
    return _render_payment_result(
        request,
        booking,
        payment,
        "eSewa did not complete the payment redirect. The payment remains pending until verified.",
    )
