import base64
import hashlib
import hmac
import json
from datetime import time
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile
from bookings.models import Booking, Notification, Payment
from services.models import Service, ServiceCategory

from . import views


class EsewaPaymentTests(TestCase):
    secret = "local-test-signing-key"
    product_code = "EPAYTEST"
    transaction_uuid = "SEWA-1-testattempt"

    def setUp(self):
        self.customer_user = User.objects.create_user(
            username="payment-customer",
            password="test-password",
        )
        self.customer = Profile.objects.create(
            user=self.customer_user,
            role="customer",
            full_name="Payment Customer",
        )
        self.provider_user = User.objects.create_user(
            username="payment-provider",
            password="test-password",
        )
        self.provider = Profile.objects.create(
            user=self.provider_user,
            role="provider",
            full_name="Payment Provider",
        )
        category = ServiceCategory.objects.create(name="Repairs")
        service = Service.objects.create(
            category=category,
            name="Pipe repair",
            starting_price=Decimal("100.00"),
            minimum_charge=Decimal("50.00"),
        )
        self.booking = Booking.objects.create(
            customer=self.customer,
            provider=self.provider,
            service=service,
            booking_date=timezone.localdate(),
            booking_time=time(10, 0),
            service_address="Test address",
            status="completed",
            final_price=Decimal("125.00"),
        )
        self.payment = Payment.objects.create(
            booking=self.booking,
            amount=Decimal("125.00"),
            payment_method="esewa",
            payment_status="pending",
            transaction_reference=self.transaction_uuid,
        )
        self.client.force_login(self.customer_user)
        self.config_patcher = patch.multiple(
            "payments.views",
            ESEWA_PAYMENT_URL=(
                "https://rc-epay.esewa.com.np/api/epay/main/v2/form"
            ),
            ESEWA_PRODUCT_CODE=self.product_code,
            ESEWA_SECRET_KEY=self.secret,
            ESEWA_STATUS_URL=(
                "https://rc.esewa.com.np/api/epay/transaction/status/"
            ),
        )
        self.config_patcher.start()
        self.addCleanup(self.config_patcher.stop)

    def callback_data(self, status="COMPLETE"):
        signed_field_names = (
            "transaction_code,status,total_amount,transaction_uuid,"
            "product_code,signed_field_names"
        )
        data = {
            "transaction_code": "eSewa-transaction-reference",
            "status": status,
            "total_amount": "125.00",
            "transaction_uuid": self.transaction_uuid,
            "product_code": self.product_code,
            "signed_field_names": signed_field_names,
        }
        message = ",".join(
            f"{name}={data[name]}"
            for name in signed_field_names.split(",")
        )
        data["signature"] = base64.b64encode(
            hmac.new(
                self.secret.encode("utf-8"),
                message.encode("utf-8"),
                hashlib.sha256,
            ).digest()
        ).decode("utf-8")
        return data

    def callback_url(self, status="COMPLETE"):
        encoded = base64.b64encode(
            json.dumps(self.callback_data(status)).encode("utf-8")
        ).decode("ascii")
        return reverse("payments:payment_success", args=[self.booking.id]) + f"?data={encoded}"

    def api_result(self, status="COMPLETE"):
        return {
            "status": status,
            "product_code": self.product_code,
            "transaction_uuid": self.transaction_uuid,
            "total_amount": "125.00",
            "ref_id": "verified-reference",
        }

    def mock_status_api(self, result):
        patcher = patch("payments.views.urllib.request.urlopen")
        response = patcher.start()
        self.addCleanup(patcher.stop)
        response.return_value.__enter__.return_value.read.return_value = (
            json.dumps(result).encode("utf-8")
        )
        return response

    def test_signature_generation_uses_epay_v2_message(self):
        expected = base64.b64encode(
            hmac.new(
                self.secret.encode("utf-8"),
                (
                    "total_amount=125.00,"
                    f"transaction_uuid={self.transaction_uuid},"
                    f"product_code={self.product_code}"
                ).encode("utf-8"),
                hashlib.sha256,
            ).digest()
        ).decode("ascii")

        self.assertEqual(
            views.generate_esewa_signature(
                "125.00",
                self.transaction_uuid,
            ),
            expected,
        )

    def test_signature_generation_requires_configuration(self):
        with patch("payments.views.ESEWA_SECRET_KEY", ""):
            with self.assertRaisesMessage(
                ImproperlyConfigured,
                "Configure eSewa environment variables",
            ):
                views.generate_esewa_signature(
                    "125.00",
                    self.transaction_uuid,
                )

    def test_payment_initiation_posts_to_sandbox_with_signed_uuid(self):
        response = self.client.post(
            reverse("payments:process_payment", args=[self.booking.id]),
            {"payment_method": "esewa"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "payments/esewa_redirect.html")
        self.assertContains(
            response,
            "https://rc-epay.esewa.com.np/api/epay/main/v2/form",
        )
        self.payment.refresh_from_db()
        self.assertTrue(self.payment.transaction_reference.startswith("SEWA-"))
        self.assertEqual(self.payment.payment_status, "pending")
        self.assertEqual(
            response.context["signature"],
            views.generate_esewa_signature(
                response.context["total_amount"],
                response.context["transaction_uuid"],
            ),
        )

    def test_valid_signed_callback_and_server_confirmation_succeed(self):
        with patch(
            "payments.views.verify_esewa_transaction",
            return_value=self.api_result(),
        ) as verify:
            response = self.client.get(self.callback_url())

        self.payment.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "payments/payment_success.html")
        self.assertEqual(self.payment.payment_status, "successful")
        self.assertEqual(
            Notification.objects.filter(
                user=self.provider_user,
                booking=self.booking,
                notification_type="payment",
            ).count(),
            1,
        )
        verify.assert_called_once_with(
            transaction_uuid=self.transaction_uuid,
            total_amount=Decimal("125.00"),
        )

    def test_invalid_callback_signature_is_rejected_without_verification(self):
        data = self.callback_data()
        data["signature"] = "invalid-signature"
        encoded = base64.b64encode(json.dumps(data).encode()).decode("ascii")

        with patch("payments.views.verify_esewa_transaction") as verify:
            response = self.client.get(
                reverse("payments:payment_success", args=[self.booking.id]),
                {"data": encoded},
            )

        self.payment.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "payments/payment_failure.html")
        self.assertContains(response, "could not be authenticated")
        self.assertEqual(self.payment.payment_status, "pending")
        verify.assert_not_called()

    def test_successful_status_api_response_is_validated(self):
        urlopen = self.mock_status_api(self.api_result())

        result = views.verify_esewa_transaction(
            self.transaction_uuid,
            Decimal("125.00"),
        )

        self.assertEqual(result["status"], "COMPLETE")
        request = urlopen.call_args.args[0]
        self.assertIn("product_code=EPAYTEST", request.full_url)
        self.assertIn(
            f"transaction_uuid={self.transaction_uuid}",
            request.full_url,
        )

    def test_failed_status_api_response_does_not_confirm_payment(self):
        self.mock_status_api(self.api_result("FAILED"))

        result = views.verify_esewa_transaction(
            self.transaction_uuid,
            Decimal("125.00"),
        )

        self.assertEqual(result["status"], "FAILED")
        with patch(
            "payments.views.verify_esewa_transaction",
            return_value=result,
        ):
            response = self.client.get(self.callback_url("FAILED"))

        self.payment.refresh_from_db()
        self.assertTemplateUsed(response, "payments/payment_failure.html")
        self.assertEqual(self.payment.payment_status, "failed")

    def test_pending_status_stays_pending_and_duplicate_callback_is_idempotent(self):
        with patch(
            "payments.views.verify_esewa_transaction",
            return_value=self.api_result("PENDING"),
        ) as verify:
            first_response = self.client.get(self.callback_url())

        self.payment.refresh_from_db()
        self.assertTemplateUsed(first_response, "payments/payment_failure.html")
        self.assertContains(first_response, "remains pending")
        self.assertEqual(self.payment.payment_status, "pending")
        verify.assert_called_once()

        with patch(
            "payments.views.verify_esewa_transaction",
            return_value=self.api_result(),
        ) as verify:
            self.client.get(self.callback_url())
            duplicate_response = self.client.get(self.callback_url())

        self.payment.refresh_from_db()
        self.assertTemplateUsed(
            duplicate_response,
            "payments/payment_success.html",
        )
        self.assertEqual(self.payment.payment_status, "successful")
        verify.assert_called_once()
        self.assertEqual(
            Notification.objects.filter(
                user=self.provider_user,
                booking=self.booking,
                notification_type="payment",
            ).count(),
            1,
        )

    def test_failure_redirect_alone_does_not_change_pending_payment(self):
        response = self.client.get(
            reverse("payments:payment_failure", args=[self.booking.id])
        )

        self.payment.refresh_from_db()
        self.assertTemplateUsed(response, "payments/payment_failure.html")
        self.assertContains(response, "remains pending")
        self.assertEqual(self.payment.payment_status, "pending")

    def test_customer_cannot_view_or_process_another_customers_payment(self):
        other_user = User.objects.create_user(
            username="other-payment-customer",
            password="test-password",
        )
        Profile.objects.create(
            user=other_user,
            role="customer",
            full_name="Other Payment Customer",
        )
        self.client.force_login(other_user)

        page_response = self.client.get(
            reverse("payments:payment_page", args=[self.booking.id])
        )
        process_response = self.client.post(
            reverse("payments:process_payment", args=[self.booking.id]),
            {"payment_method": "cash"},
        )

        self.assertEqual(page_response.status_code, 404)
        self.assertEqual(process_response.status_code, 404)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.payment_status, "pending")
