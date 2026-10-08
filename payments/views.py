import base64
import hashlib
import hmac
import json
import uuid
from decimal import Decimal


from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from bookings.models import Booking, Payment


ESEWA_TEST_URL = "https://rc-epay.esewa.com.np/api/epay/main/v2/form"
ESEWA_PRODUCT_CODE = "EPAYTEST"
ESEWA_SECRET_KEY = "8gBm/:&EnhH.1/q"


def generate_esewa_signature(total_amount, transaction_uuid):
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


@login_required
def payment_page(request, booking_id):
    if request.user.profile.role != "customer":
        return redirect("home")

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=request.user.profile,
        status="completed",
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
    if request.user.profile.role != "customer":
        return redirect("home")

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=request.user.profile,
        status="completed",
    )

    if request.method != "POST":
        return redirect(
            "payment_page",
            booking_id=booking.id,
        )

    payment_method = request.POST.get("payment_method")

    if payment_method not in ["esewa", "cash"]:
        return redirect(
            "payment_page",
            booking_id=booking.id,
        )

    payment, created = Payment.objects.get_or_create(
        booking=booking,
        defaults={
            "amount": booking.final_price or 0,
            "payment_method": payment_method,
            "payment_status": "pending",
        },
    )

    if not created:
        payment.payment_method = payment_method
        payment.amount = booking.final_price or 0

    # --------------------------------------------------
    # CASH PAYMENT
    # --------------------------------------------------

    if payment_method == "cash":
        payment.payment_status = "pending"
        payment.transaction_reference = f"CASH-{booking.id}"
        payment.save()

        return render(
            request,
            "payments/payment_success.html",
            {
                "booking": booking,
                "payment": payment,
            },
        )

    # --------------------------------------------------
    # ESEWA TEST PAYMENT
    # --------------------------------------------------

    transaction_uuid = f"SEWA-{booking.id}-{uuid.uuid4().hex[:12]}"

    amount = Decimal(payment.amount or 0)

    total_amount = f"{amount:.2f}"

    signature = generate_esewa_signature(
        total_amount=total_amount,
        transaction_uuid=transaction_uuid,
    )

    payment.payment_status = "pending"
    payment.transaction_reference = transaction_uuid
    payment.save()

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
        "esewa_url": ESEWA_TEST_URL,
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
    if request.user.profile.role != "customer":
        return redirect("home")

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=request.user.profile,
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
            encoded_data
        ).decode("utf-8")

        response_data = json.loads(decoded_data)

    except (
        ValueError,
        UnicodeDecodeError,
        json.JSONDecodeError,
    ):
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    status = response_data.get("status")
    transaction_uuid = response_data.get(
        "transaction_uuid"
    )
    total_amount = response_data.get(
        "total_amount"
    )
    product_code = response_data.get(
        "product_code"
    )

    if status != "COMPLETE":
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    if product_code != ESEWA_PRODUCT_CODE:
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    payment = get_object_or_404(
        Payment,
        booking=booking,
    )

    if str(transaction_uuid) != str(
        payment.transaction_reference
    ):
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    expected_amount = Decimal(
        payment.amount or 0
    )

    try:
        received_amount = Decimal(
            str(total_amount)
        )
    except Exception:
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    if received_amount != expected_amount:
        return redirect(
            "payment_failure",
            booking_id=booking.id,
        )

    payment.payment_method = "esewa"
    payment.payment_status = "successful"
    payment.transaction_reference = (
        response_data.get("transaction_code")
        or transaction_uuid
    )
    payment.save()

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
    if request.user.profile.role != "customer":
        return redirect("home")

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=request.user.profile,
        status="completed",
    )

    payment = get_object_or_404(
        Payment,
        booking=booking,
    )

    payment.payment_status = "failed"
    payment.save()

    return render(
        request,
        "payments/payment_failure.html",
        {
            "booking": booking,
            "payment": payment,
        },
    )