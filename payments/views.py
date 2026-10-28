import base64
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import uuid

from decimal import Decimal, InvalidOperation
from datetime import datetime
from decimal import ROUND_HALF_UP

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from bookings.models import Booking, Payment
from bookings.models import Booking, Payment, Notification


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


def money(value):
    """Convert a value to a two-decimal-place Decimal."""
    return Decimal(str(value)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )


def generate_esewa_signature(total_amount, transaction_uuid):
    """Generate the HMAC-SHA256 signature for the ePay v2 form."""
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
    signature = response_data.get("signature")
    signed_field_names = response_data.get("signed_field_names")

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

    Returns the verified response dictionary, or None if verification
    fails or the transaction is not confirmed as COMPLETE.
    """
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

    if result.get("status") != "COMPLETE":
        logger.warning(
            "eSewa transaction %s is not COMPLETE: %s",
            transaction_uuid,
            result.get("status"),
        )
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

    # A successful status should include eSewa's transaction reference.
    if not result.get("ref_id") and not result.get(
        "transaction_code"
    ):
        logger.warning(
            "eSewa returned COMPLETE without a transaction reference."
        )
        return None

    return result


@login_required
def payment_page(request, booking_id):
    profile = getattr(request.user, "profile", None)

    if profile is None or profile.role != "customer":
        return redirect("home")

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
        return redirect("home")

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=profile,
        status="completed",
    )

    if request.method != "POST":
        return redirect(
            "payment_page",
            booking_id=booking.id,
        )

    payment_method = request.POST.get("payment_method")

    if payment_method not in ("esewa", "cash"):
        return redirect(
            "payment_page",
            booking_id=booking.id,
        )

    if booking.final_price is None or money(
        booking.final_price
    ) <= Decimal("0.00"):
        return redirect(
            "payment_page",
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
            f"SEWA-{booking.id}-{uuid.uuid4().hex[:12]}"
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
            "payment_success",
            kwargs={"booking_id": booking.id},
        )
    )

    failure_url = request.build_absolute_uri(
        reverse(
            "payment_failure",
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


@login_required
def payment_success(request, booking_id):
    profile = getattr(request.user, "profile", None)

    if profile is None or profile.role != "customer":
        return redirect("home")

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=profile,
        status="completed",
    )

    encoded_data = request.GET.get("data")

    if not encoded_data:
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    try:
        decoded_data = base64.b64decode(
            encoded_data,
            validate=True,
        ).decode("utf-8")

        response_data = json.loads(decoded_data)

        if not isinstance(response_data, dict):
            raise ValueError("Invalid eSewa response format.")

    except (
        ValueError,
        UnicodeDecodeError,
        json.JSONDecodeError,
    ):
        logger.warning(
            "Invalid eSewa callback data for booking %s",
            booking.id,
        )
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    # First validate the signed callback data.
    if not verify_esewa_response_signature(response_data):
        logger.warning(
            "Invalid eSewa callback signature for booking %s",
            booking.id,
        )
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    if response_data.get("status") != "COMPLETE":
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    transaction_uuid = response_data.get("transaction_uuid")
    product_code = response_data.get("product_code")

    if (
        not transaction_uuid
        or product_code != ESEWA_PRODUCT_CODE
    ):
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    try:
        received_amount = money(
            response_data.get("total_amount")
        )
    except (InvalidOperation, TypeError, ValueError):
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    # Lock and match the existing payment to the exact initiated UUID.
    with transaction.atomic():
        payment = (
            Payment.objects.select_for_update()
            .filter(booking=booking)
            .first()
        )

        if payment is None:
            logger.warning(
                "Payment record missing for booking %s",
                booking.id,
            )
            return redirect(
                "payment_failure",
                booking_id=booking.id,
            )

        if payment.payment_method != "esewa":
            return redirect(
                "payment_failure",
                booking_id=booking.id,
            )

        if str(payment.transaction_reference) != str(
            transaction_uuid
        ):
            logger.warning(
                "Transaction UUID mismatch for booking %s",
                booking.id,
            )
            return redirect(
                "payment_failure",
                booking_id=booking.id,
            )

        expected_amount = money(payment.amount)

        if received_amount != expected_amount:
            logger.warning(
                "Amount mismatch for booking %s",
                booking.id,
            )
            return redirect(
                "payment_failure",
                booking_id=booking.id,
            )

        # If this exact payment has already been verified, make the
        # callback idempotent: do not overwrite its saved reference.
        if payment.payment_status == "successful":
            return render(
                request,
                "payments/payment_success.html",
                {
                    "booking": booking,
                    "payment": payment,
                },
            )

        # Do not trust browser callback data alone. Verify with eSewa.
        verified_result = verify_esewa_transaction(
            transaction_uuid=transaction_uuid,
            total_amount=expected_amount,
        )

        if verified_result is None:
            logger.warning(
                "Server-side verification failed for booking %s",
                booking.id,
            )
            return redirect(
                "payment_failure",
                booking_id=booking.id,
            )

        # Persist only after successful server-side verification.
        # Keep transaction_reference as the UUID, because that is the
        # identifier used to match future callbacks for this attempt.
        payment.payment_method = "esewa"
        payment.payment_status = "successful"
        payment.payment_date = datetime.now().astimezone()
        payment.save(
            update_fields=[
                "payment_method",
                "payment_status",
                "payment_date",
            ]
        )
# Notify the service provider after verified payment.
    Notification.objects.get_or_create(
    user=booking.provider.user,
    booking=booking,
    notification_type="payment",
    message=(
        f"Payment received: NPR {payment.amount:.2f} "
        f"for {booking.service.name}, "
        f"Booking #{booking.id}."
    ),
)
    logger.info(
            "Verified eSewa payment for booking %s; reference %s",
            booking.id,
            (
                verified_result.get("ref_id")
                or verified_result.get("transaction_code")
            ),
        )

    return render(
        request,
        "payments/payment_success.html",
        {
            "booking": booking,
            "payment": payment,
        },
    )


@login_required
def payment_failure(request, booking_id):
    profile = getattr(request.user, "profile", None)

    if profile is None or profile.role != "customer":
        return redirect("home")

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=profile,
        status="completed",
    )

    payment = Payment.objects.filter(
        booking=booking
    ).first()

    if payment is None:
        return render(
            request,
            "payments/payment_failure.html",
            {
                "booking": booking,
                "payment": None,
            },
        )

    # A failure redirect must never reverse a payment already verified
    # as successful.
    if payment.payment_status != "successful":
        if payment.payment_method == "esewa":
            payment.payment_status = "failed"
            payment.save(update_fields=["payment_status"])

    return render(
        request,
        "payments/payment_failure.html",
        {
            "booking": booking,
            "payment": payment,
        },
    )
