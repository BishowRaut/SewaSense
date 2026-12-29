from datetime import datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
import re
import tempfile

from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from bookings.models import Booking, Message, Notification, Payment, PriceOffer
from bookings.notifications import create_user_notification
from reviews.models import Review
from services.models import ProviderService, Service, ServiceCategory

from .models import Profile


class ProviderMessagingTests(TestCase):
    def setUp(self):
        self.provider_user = User.objects.create_user(
            username="message-provider",
            password="test-password",
        )
        self.provider = Profile.objects.create(
            user=self.provider_user,
            role="provider",
            full_name="Message Provider",
        )
        self.customer_user = User.objects.create_user(
            username="message-customer",
            password="test-password",
        )
        self.customer = Profile.objects.create(
            user=self.customer_user,
            role="customer",
            full_name="Message Customer",
        )
        category = ServiceCategory.objects.create(name="Messaging Services")
        service = Service.objects.create(
            category=category,
            name="Message Test Service",
            starting_price=Decimal("50.00"),
            minimum_charge=Decimal("25.00"),
        )
        self.booking = Booking.objects.create(
            customer=self.customer,
            provider=self.provider,
            service=service,
            booking_date=timezone.localdate() + timedelta(days=1),
            booking_time=time(10, 0),
            service_address="Test address",
        )
        self.provider_url = reverse("accounts:provider:messages")
        self.customer_url = reverse("accounts:customer:messages")
        self.client.force_login(self.provider_user)

    def test_provider_conversation_list_shows_latest_message_and_unread_count(self):
        Message.objects.create(
            booking=self.booking,
            sender=self.customer,
            receiver=self.provider,
            message="First question",
        )
        Message.objects.create(
            booking=self.booking,
            sender=self.customer,
            receiver=self.provider,
            message="Latest question",
        )

        response = self.client.get(self.provider_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Message Customer")
        self.assertContains(response, "Latest question")
        self.assertContains(response, "2 unread messages")
        self.assertEqual(response.context["conversations"][0].unread_count, 2)

    def test_provider_and_customer_can_send_with_validation_and_notifications(self):
        provider_response = self.client.post(
            self.provider_url,
            {"booking_id": self.booking.id, "message": "Hello from provider"},
        )

        self.assertEqual(provider_response.status_code, 201)
        provider_message = Message.objects.get()
        self.assertEqual(provider_message.sender, self.provider)
        self.assertEqual(provider_message.receiver, self.customer)
        self.assertFalse(provider_message.is_read)
        self.assertTrue(
            Notification.objects.filter(
                user=self.customer_user,
                booking=self.booking,
                notification_type="message",
                is_read=False,
            ).exists()
        )

        self.client.force_login(self.customer_user)
        customer_thread = self.client.get(
            self.customer_url,
            {"booking_id": self.booking.id},
        )
        self.assertEqual(customer_thread.status_code, 200)
        self.assertContains(customer_thread, "Hello from provider")
        provider_message.refresh_from_db()
        self.assertFalse(provider_message.is_read)
        customer_notification = Notification.objects.get(
            user=self.customer_user,
            notification_type="message",
        )
        self.assertFalse(customer_notification.is_read)

        mark_read_response = self.client.post(
            self.customer_url,
            {"action": "mark_read", "booking_id": self.booking.id},
        )
        self.assertEqual(mark_read_response.status_code, 200)
        provider_message.refresh_from_db()
        self.assertTrue(provider_message.is_read)
        customer_notification.refresh_from_db()
        self.assertTrue(customer_notification.is_read)

        customer_response = self.client.post(
            self.customer_url,
            {"booking_id": self.booking.id, "message": "Hello from customer"},
        )
        self.assertEqual(customer_response.status_code, 201)
        self.assertEqual(
            Message.objects.order_by("-id").first().sender,
            self.customer,
        )
        self.assertTrue(
            Notification.objects.filter(
                user=self.provider_user,
                booking=self.booking,
                notification_type="message",
                is_read=False,
            ).exists()
        )

        empty_response = self.client.post(
            self.customer_url,
            {"booking_id": self.booking.id, "message": "   "},
        )
        too_long_response = self.client.post(
            self.customer_url,
            {"booking_id": self.booking.id, "message": "x" * 2001},
        )
        self.assertEqual(empty_response.status_code, 400)
        self.assertEqual(too_long_response.status_code, 400)
        self.assertEqual(Message.objects.count(), 2)

    def test_polling_returns_new_messages_without_changing_read_state(self):
        first = Message.objects.create(
            booking=self.booking,
            sender=self.customer,
            receiver=self.provider,
            message="First message",
        )

        response = self.client.get(
            self.provider_url,
            {
                "booking_id": self.booking.id,
                "format": "json",
                "after_id": first.id,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["messages"], [])
        first.refresh_from_db()
        self.assertFalse(first.is_read)

        second = Message.objects.create(
            booking=self.booking,
            sender=self.customer,
            receiver=self.provider,
            message="Message after cursor",
        )
        response = self.client.get(
            self.provider_url,
            {
                "booking_id": self.booking.id,
                "format": "json",
                "after_id": first.id,
            },
        )
        self.assertEqual(
            [item["id"] for item in response.json()["messages"]],
            [second.id],
        )
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertFalse(first.is_read)
        self.assertFalse(second.is_read)

    def test_mark_read_requires_csrf_and_is_scoped_to_conversation_participant(self):
        incoming = Message.objects.create(
            booking=self.booking,
            sender=self.customer,
            receiver=self.provider,
            message="Unread provider message",
        )
        notification = create_user_notification(
            user=self.provider_user,
            booking=self.booking,
            notification_type="message",
            message="Unread message notification",
        )
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.provider_user)
        csrf_response = csrf_client.get(
            self.provider_url,
            {"booking_id": self.booking.id},
        )
        csrf_token = csrf_response.cookies["csrftoken"].value
        response = csrf_client.post(
            self.provider_url,
            {"action": "mark_read", "booking_id": self.booking.id},
        )
        self.assertEqual(response.status_code, 403)
        incoming.refresh_from_db()
        notification.refresh_from_db()
        self.assertFalse(incoming.is_read)
        self.assertFalse(notification.is_read)

        other_provider_user = User.objects.create_user(
            username="other-message-provider",
            password="test-password",
        )
        other_provider = Profile.objects.create(
            user=other_provider_user,
            role="provider",
            full_name="Other Provider",
        )
        csrf_client.force_login(other_provider_user)
        response = csrf_client.post(
            self.provider_url,
            {"action": "mark_read", "booking_id": self.booking.id},
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(response.status_code, 404)
        incoming.refresh_from_db()
        notification.refresh_from_db()
        self.assertFalse(incoming.is_read)
        self.assertFalse(notification.is_read)

    def test_customer_inbox_and_booking_details_link_to_conversation(self):
        Message.objects.create(
            booking=self.booking,
            sender=self.provider,
            receiver=self.customer,
            message="Your provider sent a reply",
        )
        self.client.force_login(self.customer_user)

        inbox_response = self.client.get(self.customer_url)
        self.assertEqual(inbox_response.status_code, 200)
        self.assertContains(inbox_response, "Message Provider")
        self.assertContains(inbox_response, "Your provider sent a reply")
        self.assertContains(inbox_response, "1 unread messages")

        details_response = self.client.get(
            reverse(
                "accounts:customer:booking_details",
                args=[self.booking.id],
            )
        )
        self.assertContains(
            details_response,
            f"{self.customer_url}?booking_id={self.booking.id}",
        )

    def test_message_content_is_escaped_in_the_conversation_page(self):
        Message.objects.create(
            booking=self.booking,
            sender=self.customer,
            receiver=self.provider,
            message='<img src=x onerror="alert(1)">',
        )

        response = self.client.get(
            self.provider_url,
            {"booking_id": self.booking.id},
        )

        self.assertContains(response, "&lt;img")
        self.assertNotContains(response, '<img src=x')

    def test_conversation_access_is_limited_to_booking_participants(self):
        other_provider_user = User.objects.create_user(
            username="other-message-provider",
            password="test-password",
        )
        other_provider = Profile.objects.create(
            user=other_provider_user,
            role="provider",
            full_name="Other Message Provider",
        )
        other_customer_user = User.objects.create_user(
            username="other-message-customer",
            password="test-password",
        )
        other_customer = Profile.objects.create(
            user=other_customer_user,
            role="customer",
            full_name="Other Message Customer",
        )
        other_booking = Booking.objects.create(
            customer=other_customer,
            provider=other_provider,
            service=self.booking.service,
            booking_date=timezone.localdate() + timedelta(days=2),
            booking_time=time(11, 0),
            service_address="Other address",
        )
        Message.objects.create(
            booking=other_booking,
            sender=other_customer,
            receiver=other_provider,
            message="Private conversation",
        )

        provider_response = self.client.get(
            self.provider_url,
            {"booking_id": other_booking.id},
        )
        self.assertEqual(provider_response.status_code, 404)

        self.client.force_login(self.customer_user)
        customer_response = self.client.get(
            self.customer_url,
            {"booking_id": other_booking.id},
        )
        post_response = self.client.post(
            self.customer_url,
            {
                "booking_id": other_booking.id,
                "message": "Unauthorized message",
            },
        )
        self.assertEqual(customer_response.status_code, 404)
        self.assertEqual(post_response.status_code, 404)
        self.assertEqual(
            Message.objects.filter(booking=other_booking).count(),
            1,
        )

    def test_conversation_inbox_is_paginated(self):
        for index in range(21):
            booking = Booking.objects.create(
                customer=self.customer,
                provider=self.provider,
                service=self.booking.service,
                booking_date=timezone.localdate() + timedelta(days=index + 2),
                booking_time=time(10, 0),
                service_address=f"Conversation {index}",
            )
            Message.objects.create(
                booking=booking,
                sender=self.customer,
                receiver=self.provider,
                message=f"Conversation message {index}",
            )

        first_page = self.client.get(self.provider_url)
        second_page = self.client.get(self.provider_url, {"page": 2})

        self.assertEqual(first_page.context["conversation_page"].paginator.count, 21)
        self.assertEqual(len(first_page.context["conversations"]), 20)
        self.assertEqual(len(second_page.context["conversations"]), 1)


class ProviderEarningsReviewsTests(TestCase):
    def setUp(self):
        self.provider_user = User.objects.create_user(
            username="earnings-provider",
            password="test-password",
        )
        self.provider = Profile.objects.create(
            user=self.provider_user,
            role="provider",
            full_name="Earnings Provider",
        )
        self.customer_user = User.objects.create_user(
            username="earnings-customer",
            password="test-password",
        )
        self.customer = Profile.objects.create(
            user=self.customer_user,
            role="customer",
            full_name="Earnings Customer",
        )
        other_provider_user = User.objects.create_user(
            username="other-earnings-provider",
            password="test-password",
        )
        self.other_provider = Profile.objects.create(
            user=other_provider_user,
            role="provider",
            full_name="Other Earnings Provider",
        )
        category = ServiceCategory.objects.create(name="Earnings Services")
        self.service = Service.objects.create(
            category=category,
            name="Earnings Test Service",
            starting_price=Decimal("100.00"),
            minimum_charge=Decimal("50.00"),
        )
        self.booking = self.make_booking(self.provider)
        self.client.force_login(self.provider_user)
        self.earnings_url = reverse("accounts:provider:earnings")
        self.reviews_url = reverse("accounts:provider:reviews")

    def make_booking(self, provider, customer=None, time_slot=time(10, 0)):
        return Booking.objects.create(
            customer=customer or self.customer,
            provider=provider,
            service=self.service,
            booking_date=timezone.localdate(),
            booking_time=time_slot,
            service_address="Earnings address",
        )

    def make_payment(
        self,
        booking,
        amount,
        status,
        payment_day=None,
        transaction_reference="",
    ):
        payment_date = None
        if payment_day:
            payment_date = timezone.make_aware(
                datetime.combine(payment_day, time(12, 0)),
                timezone.get_current_timezone(),
            )
        return Payment.objects.create(
            booking=booking,
            amount=Decimal(amount),
            payment_method="cash",
            payment_status=status,
            payment_date=payment_date,
            transaction_reference=transaction_reference,
        )

    def test_earnings_use_successful_provider_payments_and_local_periods(self):
        today = timezone.localdate()
        week_start = today - timedelta(days=today.weekday())
        previous_month = (today.replace(day=1) - timedelta(days=1)).replace(
            day=15
        )
        self.make_payment(
            self.booking,
            "100.00",
            "successful",
            transaction_reference="TXN-EARNINGS-100",
        )
        self.make_payment(
            self.make_booking(self.provider, time_slot=time(11, 0)),
            "40.00",
            "successful",
            week_start,
        )
        self.make_payment(
            self.make_booking(self.provider, time_slot=time(12, 0)),
            "60.00",
            "successful",
            previous_month,
        )
        self.make_payment(
            self.make_booking(self.provider, time_slot=time(13, 0)),
            "25.00",
            "pending",
        )
        self.make_payment(
            self.make_booking(self.provider, time_slot=time(14, 0)),
            "700.00",
            "failed",
        )
        other_booking = self.make_booking(self.other_provider)
        self.make_payment(other_booking, "900.00", "successful")

        response = self.client.get(self.earnings_url)

        self.assertEqual(response.status_code, 200)
        context = response.context
        self.assertEqual(context["total_earnings"], Decimal("200.00"))
        self.assertEqual(
            context["weekly_earnings"],
            Decimal("140.00"),
        )
        expected_today = Decimal("140.00") if week_start == today else Decimal("100.00")
        self.assertEqual(context["today_earnings"], expected_today)
        expected_month = (
            Decimal("140.00")
            if week_start.month == today.month
            else Decimal("100.00")
        )
        self.assertEqual(context["monthly_earnings_total"], expected_month)
        self.assertEqual(context["pending_earnings"], Decimal("25.00"))
        self.assertEqual(context["pending_payment_count"], 1)
        self.assertEqual(len(context["monthly_earnings"]), 6)
        self.assertContains(response, "No platform commission is configured")
        self.assertContains(response, "Available balance")
        self.assertContains(response, "Not available")
        self.assertContains(response, "Gross amount")
        self.assertContains(response, "Provider net")
        self.assertContains(response, "TXN-EARNINGS-100")
        self.assertNotContains(response, "900.00")

    def test_earnings_filters_date_and_payment_status_without_mutation(self):
        today = timezone.localdate()
        successful = self.make_payment(self.booking, "100.00", "successful")
        pending_booking = self.make_booking(self.provider, time_slot=time(11, 0))
        pending = self.make_payment(
            pending_booking,
            "30.00",
            "pending",
        )

        response = self.client.get(
            self.earnings_url,
            {
                "from_date": today.isoformat(),
                "to_date": today.isoformat(),
                "status": "pending",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [payment.id for payment in response.context["payments"]],
            [pending.id],
        )
        successful.refresh_from_db()
        pending.refresh_from_db()
        self.assertEqual(successful.payment_status, "successful")
        self.assertEqual(pending.payment_status, "pending")

        invalid_filter = self.client.get(
            self.earnings_url,
            {"status": "unrecognized"},
        )
        self.assertContains(invalid_filter, "Choose a valid payment status.")

    def test_reviews_show_provider_owned_stats_distribution_and_filters(self):
        older_booking = self.booking
        newer_booking = self.make_booking(self.provider, time_slot=time(11, 0))
        older_review = Review.objects.create(
            customer=self.customer,
            provider=self.provider,
            booking=older_booking,
            rating=5,
            comment="Excellent service",
        )
        newer_review = Review.objects.create(
            customer=self.customer,
            provider=self.provider,
            booking=newer_booking,
            rating=3,
            comment="Good service",
        )
        older_review.created_at = timezone.now() - timedelta(days=2)
        older_review.save(update_fields=["created_at"])
        newer_review.created_at = timezone.now() - timedelta(days=1)
        newer_review.save(update_fields=["created_at"])

        other_booking = self.make_booking(
            self.other_provider,
            time_slot=time(12, 0),
        )
        Review.objects.create(
            customer=self.customer,
            provider=self.other_provider,
            booking=other_booking,
            rating=1,
            comment="Private other-provider review",
        )

        response = self.client.get(
            self.reviews_url,
            {"rating": "5", "sort": "oldest"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["average_rating"], 4)
        self.assertEqual(response.context["total_reviews"], 2)
        self.assertEqual(
            [review.id for review in response.context["reviews"]],
            [older_review.id],
        )
        five_star_distribution = next(
            row
            for row in response.context["rating_distribution"]
            if row["rating"] == 5
        )
        self.assertEqual(five_star_distribution["count"], 1)
        self.assertContains(response, "Excellent service")
        self.assertNotContains(response, "Private other-provider review")
        self.assertContains(response, "Review details")

        no_filter = self.client.get(self.reviews_url)
        self.assertContains(no_filter, "Good service")

    def test_providers_cannot_post_to_earnings_or_review_pages(self):
        Review.objects.create(
            customer=self.customer,
            provider=self.provider,
            booking=self.booking,
            rating=5,
            comment="Read-only review",
        )

        earnings_response = self.client.post(
            self.earnings_url,
            {"payment_status": "successful"},
        )
        reviews_response = self.client.post(
            self.reviews_url,
            {"comment": "Attempted edit", "rating": "1"},
        )

        self.assertEqual(earnings_response.status_code, 405)
        self.assertEqual(reviews_response.status_code, 405)
        review = Review.objects.get(booking=self.booking)
        self.assertEqual(review.rating, 5)
        self.assertEqual(review.comment, "Read-only review")


class ProviderSettingsNotificationsTests(TestCase):
    def setUp(self):
        self.provider_user = User.objects.create_user(
            username="settings-provider",
            password="test-password",
            email="provider@example.com",
        )
        self.provider = Profile.objects.create(
            user=self.provider_user,
            role="provider",
            full_name="Settings Provider",
        )
        self.customer_user = User.objects.create_user(
            username="settings-customer",
            password="test-password",
        )
        self.customer = Profile.objects.create(
            user=self.customer_user,
            role="customer",
            full_name="Settings Customer",
        )
        other_user = User.objects.create_user(
            username="other-settings-provider",
            password="test-password",
        )
        self.other_provider = Profile.objects.create(
            user=other_user,
            role="provider",
            full_name="Other Settings Provider",
        )
        category = ServiceCategory.objects.create(name="Provider Settings")
        self.service = Service.objects.create(
            category=category,
            name="Settings Service",
            starting_price=Decimal("100.00"),
            minimum_charge=Decimal("50.00"),
        )
        self.booking = Booking.objects.create(
            customer=self.customer,
            provider=self.provider,
            service=self.service,
            booking_date=timezone.localdate() + timedelta(days=1),
            booking_time=time(10, 0),
            service_address="Profile address",
        )
        self.client.force_login(self.provider_user)
        self.profile_url = reverse("accounts:provider:edit_profile")
        self.settings_url = reverse("accounts:provider:settings")
        self.notifications_url = reverse("accounts:provider:notifications")

    def profile_data(self, **overrides):
        data = {
            "full_name": "Settings Provider Updated",
            "business_name": "Reliable Repairs",
            "professional_description": "Licensed home repair provider.",
            "experience_years": "7",
            "skills": "Plumbing, fixture installation",
            "phone": "9841234567",
            "address": "New service address",
            "city": "Kathmandu",
            "latitude": "27.717200",
            "longitude": "85.324000",
            "is_online": "on",
            "urgent_service_enabled": "on",
        }
        data.update(overrides)
        return data

    def test_provider_can_update_business_profile_contact_and_coordinates(self):
        ProviderService.objects.create(
            provider=self.provider,
            service=self.service,
        )
        response = self.client.post(
            self.profile_url,
            self.profile_data(),
        )

        self.assertRedirects(
            response,
            reverse("accounts:provider:profile"),
        )
        self.provider.refresh_from_db()
        self.assertEqual(self.provider.full_name, "Settings Provider Updated")
        self.assertEqual(self.provider.business_name, "Reliable Repairs")
        self.assertEqual(
            self.provider.professional_description,
            "Licensed home repair provider.",
        )
        self.assertEqual(self.provider.experience_years, 7)
        self.assertEqual(self.provider.skills, "Plumbing, fixture installation")
        self.assertEqual(self.provider.phone, "9841234567")
        self.assertEqual(self.provider.latitude, Decimal("27.717200"))
        self.assertEqual(self.provider.longitude, Decimal("85.324000"))
        self.assertTrue(self.provider.is_online)
        self.assertTrue(self.provider.urgent_service_enabled)

        profile_response = self.client.get(
            reverse("accounts:provider:profile")
        )
        self.assertContains(profile_response, "Reliable Repairs")
        self.assertContains(profile_response, "Plumbing, fixture installation")
        self.assertContains(profile_response, "Provider Settings")

    def test_provider_profile_rejects_invalid_phone_and_incomplete_coordinates(self):
        invalid_phone = self.client.post(
            self.profile_url,
            self.profile_data(phone="123"),
        )
        self.assertEqual(invalid_phone.status_code, 200)
        self.assertContains(
            invalid_phone,
            "Phone number must contain exactly 10 digits.",
        )
        self.assertFalse(self.provider.phone)

        invalid_coordinates = self.client.post(
            self.profile_url,
            self.profile_data(longitude=""),
        )
        self.assertEqual(invalid_coordinates.status_code, 200)
        self.assertContains(
            invalid_coordinates,
            "Choose a location with both latitude and longitude.",
        )
        self.provider.refresh_from_db()
        self.assertIsNone(self.provider.latitude)
        self.assertIsNone(self.provider.longitude)

    def test_provider_can_upload_profile_image(self):
        image_buffer = BytesIO()
        Image.new("RGB", (1, 1), color="white").save(
            image_buffer,
            format="PNG",
        )
        image = SimpleUploadedFile(
            "provider.png",
            image_buffer.getvalue(),
            content_type="image/png",
        )

        data = self.profile_data()
        data["profile_photo"] = image
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                response = self.client.post(self.profile_url, data)
                self.assertRedirects(
                    response,
                    reverse("accounts:provider:profile"),
                )
                self.provider.refresh_from_db()
                self.assertTrue(
                    self.provider.profile_photo.name.endswith(".png")
                )


    def test_email_change_requires_one_time_code_to_new_address(self):
        with override_settings(
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"
        ):
            request_response = self.client.post(
                reverse("accounts:provider:email_update"),
                {"email": "new-provider@example.com"},
            )
            self.assertRedirects(
                request_response,
                reverse("accounts:provider:verify_email_change"),
            )
            self.assertEqual(len(mail.outbox), 1)
            self.assertEqual(
                mail.outbox[0].to,
                ["new-provider@example.com"],
            )
            code = re.search(r"\b\d{6}\b", mail.outbox[0].body).group()

            verify_response = self.client.post(
                reverse("accounts:provider:verify_email_change"),
                {"otp": code},
            )

        self.assertRedirects(verify_response, self.settings_url)
        self.provider_user.refresh_from_db()
        self.assertEqual(self.provider_user.email, "new-provider@example.com")
        self.assertFalse(
            hasattr(self.provider_user, "email_change_verification")
        )
        self.assertTrue(
            Notification.objects.filter(
                user=self.provider_user,
                notification_type="account",
                message="Your account email address was updated.",
            ).exists()
        )

    def test_email_change_does_not_replace_current_email_before_verification(self):
        with override_settings(
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"
        ):
            response = self.client.post(
                reverse("accounts:provider:email_update"),
                {"email": "not-yet-verified@example.com"},
            )

        self.assertEqual(response.status_code, 302)
        self.provider_user.refresh_from_db()
        self.assertEqual(self.provider_user.email, "provider@example.com")

    def test_provider_can_change_password_and_keep_authenticated_session(self):
        response = self.client.post(
            reverse("accounts:provider:change_password"),
            {
                "old_password": "test-password",
                "new_password1": "A-strong-new-password-938!",
                "new_password2": "A-strong-new-password-938!",
            },
        )

        self.assertRedirects(response, self.settings_url)
        self.provider_user.refresh_from_db()
        self.assertTrue(
            self.provider_user.check_password("A-strong-new-password-938!")
        )
        self.assertEqual(
            self.client.get(reverse("accounts:provider:dashboard")).status_code,
            200,
        )

    def test_notification_preferences_persist_and_gate_in_app_events(self):
        response = self.client.post(
            self.settings_url,
            {
                "notify_messages": "on",
                "notify_account": "on",
            },
        )

        self.assertRedirects(response, self.settings_url)
        self.provider.refresh_from_db()
        self.assertFalse(self.provider.notify_bookings)
        self.assertTrue(self.provider.notify_messages)
        self.assertFalse(self.provider.notify_reviews)
        self.assertFalse(self.provider.notify_payments)
        self.assertTrue(self.provider.notify_account)

        for notification_type in ("booking", "status", "review", "payment"):
            with self.subTest(notification_type=notification_type):
                suppressed = create_user_notification(
                    user=self.provider_user,
                    booking=self.booking,
                    notification_type=notification_type,
                    message=f"A {notification_type} notification",
                )
                self.assertIsNone(suppressed)

        delivered_types = ("message", "account")
        for notification_type in delivered_types:
            with self.subTest(notification_type=notification_type):
                delivered = create_user_notification(
                    user=self.provider_user,
                    booking=self.booking,
                    notification_type=notification_type,
                    message=f"A {notification_type} notification",
                )
                self.assertEqual(
                    delivered.notification_type,
                    notification_type,
                )
        self.assertEqual(
            Notification.objects.filter(user=self.provider_user).count(),
            len(delivered_types),
        )

    def test_notifications_are_provider_scoped_and_can_be_marked_read(self):
        own_notification = Notification.objects.create(
            user=self.provider_user,
            booking=self.booking,
            notification_type="booking",
            message="Your new booking request",
        )
        other_notification = Notification.objects.create(
            user=self.other_provider.user,
            notification_type="account",
            message="Private other account notification",
        )

        response = self.client.get(self.notifications_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your new booking request")
        self.assertContains(response, "1 unread notification")
        self.assertNotContains(response, "Private other account notification")
        self.assertContains(response, "Open booking")

        mark_read_response = self.client.post(
            self.notifications_url,
            {
                "action": "mark_read",
                "notification_id": own_notification.id,
            },
        )
        self.assertRedirects(mark_read_response, self.notifications_url)
        own_notification.refresh_from_db()
        self.assertTrue(own_notification.is_read)

        # A provider cannot alter a notification owned by another user.
        self.client.post(
            self.notifications_url,
            {
                "action": "mark_read",
                "notification_id": other_notification.id,
            },
        )
        other_notification.refresh_from_db()
        self.assertFalse(other_notification.is_read)

        second = Notification.objects.create(
            user=self.provider_user,
            notification_type="payment",
            message="Payment update",
        )
        self.client.post(
            self.notifications_url,
            {"action": "mark_all"},
        )
        second.refresh_from_db()
        self.assertTrue(second.is_read)

    def test_provider_notifications_are_paginated(self):
        for index in range(26):
            Notification.objects.create(
                user=self.provider_user,
                notification_type="account",
                message=f"Account notice {index}",
            )

        first_page = self.client.get(self.notifications_url)
        second_page = self.client.get(
            self.notifications_url,
            {"page": 2},
        )

        self.assertEqual(first_page.context["notification_page"].paginator.count, 26)
        self.assertEqual(len(first_page.context["notifications"]), 25)
        self.assertEqual(len(second_page.context["notifications"]), 1)


class ProviderDashboardTests(TestCase):
    def setUp(self):
        self.provider_user = User.objects.create_user(
            username="provider",
            password="test-password",
        )
        self.provider = Profile.objects.create(
            user=self.provider_user,
            role="provider",
            full_name="Service Provider",
            is_online=True,
        )
        self.customer_user = User.objects.create_user(
            username="customer",
            password="test-password",
        )
        self.customer = Profile.objects.create(
            user=self.customer_user,
            role="customer",
            full_name="Test Customer",
        )
        category = ServiceCategory.objects.create(name="Home Repair")
        self.service = Service.objects.create(
            category=category,
            name="Pipe Repair",
            starting_price=Decimal("50.00"),
            minimum_charge=Decimal("25.00"),
        )
        self.client.force_login(self.provider_user)

    def make_booking(self, status, booking_date=None):
        return Booking.objects.create(
            customer=self.customer,
            provider=self.provider,
            service=self.service,
            booking_date=booking_date or timezone.localdate(),
            booking_time=time(10, 0),
            service_address="123 Sample Street",
            notes="Please call on arrival.",
            status=status,
        )

    def test_dashboard_counts_today_schedule_and_successful_payment_earnings(self):
        pending = self.make_booking("pending")
        today_active = self.make_booking("accepted")
        self.make_booking(
            "in_progress",
            booking_date=timezone.localdate() + timedelta(days=1),
        )
        completed = self.make_booking("completed")
        Payment.objects.create(
            booking=completed,
            amount=Decimal("125.50"),
            payment_method="cash",
            payment_status="successful",
        )
        Payment.objects.create(
            booking=pending,
            amount=Decimal("99.00"),
            payment_method="cash",
            payment_status="failed",
        )

        response = self.client.get(reverse("accounts:provider:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_bookings"], 4)
        self.assertEqual(response.context["pending_requests"].count(), 1)
        self.assertEqual(response.context["active_jobs"].count(), 2)
        self.assertEqual(response.context["completed_jobs"].count(), 1)
        self.assertEqual(
            list(response.context["today_bookings"].values_list("id", flat=True)),
            [today_active.id],
        )
        self.assertEqual(
            response.context["total_earnings"],
            Decimal("125.50"),
        )
        self.assertContains(response, "Test Customer")
        self.assertContains(response, "Pipe Repair")
        self.assertContains(response, "123 Sample Street")
        self.assertContains(response, "Online")

    def test_dashboard_statistics_and_recent_activity_are_provider_scoped(self):
        inactive_service = Service.objects.create(
            category=self.service.category,
            name="Drain Clearing",
            starting_price=Decimal("75.00"),
            minimum_charge=Decimal("40.00"),
        )
        ProviderService.objects.create(
            provider=self.provider,
            service=self.service,
            is_active=True,
        )
        ProviderService.objects.create(
            provider=self.provider,
            service=inactive_service,
            is_active=False,
        )

        pending = self.make_booking("pending")
        accepted = self.make_booking("accepted")
        completed = self.make_booking("completed")
        another_completed = self.make_booking("completed")
        cancelled = self.make_booking("cancelled")
        Payment.objects.create(
            booking=completed,
            amount=Decimal("125.50"),
            payment_method="cash",
            payment_status="successful",
            payment_date=timezone.now(),
        )
        previous_month = (
            timezone.now().replace(day=1) - timedelta(days=1)
        ).replace(day=15)
        Payment.objects.create(
            booking=accepted,
            amount=Decimal("50.00"),
            payment_method="esewa",
            payment_status="successful",
            payment_date=previous_month,
        )
        Payment.objects.create(
            booking=pending,
            amount=Decimal("27.25"),
            payment_method="cash",
            payment_status="pending",
        )
        Review.objects.create(
            customer=self.customer,
            provider=self.provider,
            booking=completed,
            rating=5,
            comment="Excellent service",
        )
        Review.objects.create(
            customer=self.customer,
            provider=self.provider,
            booking=another_completed,
            rating=4,
            comment="Very good",
        )
        Message.objects.create(
            booking=accepted,
            sender=self.customer,
            receiver=self.provider,
            message="Customer message for this provider",
        )

        other_user = User.objects.create_user(
            username="other-provider",
            password="test-password",
        )
        other_provider = Profile.objects.create(
            user=other_user,
            role="provider",
            full_name="Other Provider",
        )
        ProviderService.objects.create(
            provider=other_provider,
            service=self.service,
        )
        other_booking = Booking.objects.create(
            customer=self.customer,
            provider=other_provider,
            service=self.service,
            booking_date=timezone.localdate(),
            booking_time=time(11, 0),
            service_address="Other provider address",
            status="completed",
        )
        Payment.objects.create(
            booking=other_booking,
            amount=Decimal("900.00"),
            payment_method="cash",
            payment_status="successful",
        )
        Review.objects.create(
            customer=self.customer,
            provider=other_provider,
            booking=other_booking,
            rating=1,
            comment="Other provider private review",
        )
        Message.objects.create(
            booking=other_booking,
            sender=self.customer,
            receiver=other_provider,
            message="Other provider private message",
        )

        response = self.client.get(reverse("accounts:provider:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_services"], 2)
        self.assertEqual(response.context["active_services"], 1)
        self.assertEqual(response.context["total_bookings"], 5)
        self.assertEqual(response.context["pending_booking_count"], 1)
        self.assertEqual(response.context["accepted_booking_count"], 1)
        self.assertEqual(response.context["completed_booking_count"], 2)
        self.assertEqual(response.context["cancelled_booking_count"], 1)
        self.assertEqual(response.context["total_earnings"], Decimal("175.50"))
        self.assertEqual(response.context["pending_payment_count"], 1)
        self.assertEqual(
            response.context["pending_payment_total"],
            Decimal("27.25"),
        )
        self.assertEqual(response.context["total_reviews"], 2)
        self.assertEqual(float(response.context["average_rating"]), 4.5)
        self.assertEqual(len(response.context["recent_bookings"]), 5)
        self.assertEqual(len(response.context["recent_messages"]), 1)
        self.assertEqual(len(response.context["recent_reviews"]), 2)

        current_month_earnings = next(
            month
            for month in response.context["monthly_earnings"]
            if month["label"] == timezone.localdate().strftime("%b")
        )
        self.assertEqual(current_month_earnings["total"], Decimal("125.50"))
        self.assertTrue(response.context["has_monthly_earnings"])
        self.assertContains(response, "Customer message for this provider")
        self.assertContains(response, "Excellent service")
        self.assertContains(response, "4.5")
        self.assertNotContains(response, "Other provider private message")
        self.assertNotContains(response, "Other provider private review")

        messages_response = self.client.get(
            reverse("accounts:provider:messages")
        )
        self.assertContains(
            messages_response,
            "Customer message for this provider",
        )
        self.assertNotContains(
            messages_response,
            "Other provider private message",
        )

    def test_dashboard_shows_empty_states_for_missing_activity(self):
        response = self.client.get(reverse("accounts:provider:dashboard"))

        self.assertEqual(response.context["total_services"], 0)
        self.assertEqual(response.context["active_services"], 0)
        self.assertIsNone(response.context["average_rating"])
        self.assertFalse(response.context["has_monthly_earnings"])
        self.assertContains(response, "No recent bookings")
        self.assertContains(response, "No recent messages")
        self.assertContains(response, "No reviews yet")
        self.assertContains(response, "No earnings yet")

    def test_dashboard_shows_empty_schedule_when_no_booking_is_today(self):
        self.make_booking(
            "accepted",
            booking_date=timezone.localdate() + timedelta(days=1),
        )

        response = self.client.get(reverse("accounts:provider:dashboard"))

        self.assertContains(response, "No bookings scheduled for today")

    def test_dashboard_displays_provider_offline_status(self):
        self.provider.is_online = False
        self.provider.save(update_fields=["is_online"])

        response = self.client.get(reverse("accounts:provider:dashboard"))

        self.assertContains(response, "Offline")

    def test_provider_workspace_destinations_render_with_shared_navigation(self):
        destinations = (
            ("dashboard", "Dashboard"),
            ("bookings", "My Bookings"),
            ("services", "My Services"),
            ("select_services", "Select Your Services"),
            ("availability", "Availability"),
            ("messages", "Messages"),
            ("earnings", "Earnings"),
            ("reviews", "Reviews"),
            ("notifications", "Notifications"),
            ("profile", "Provider Profile"),
            ("edit_profile", "Edit Provider Profile"),
            ("settings", "Account settings"),
        )
        for route_name, page_title in destinations:
            with self.subTest(route=route_name):
                response = self.client.get(
                    reverse(f"accounts:provider:{route_name}")
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Sewa")
                self.assertContains(response, "My Bookings")
                self.assertContains(response, "Availability")
                self.assertContains(response, "Messages")
                self.assertContains(response, "Earnings")
                self.assertContains(response, "Reviews")
                self.assertContains(response, "My Profile")
                self.assertContains(response, "Settings")
                self.assertContains(response, page_title)

    def test_provider_dashboard_navigation_uses_named_route_destinations(self):
        response = self.client.get(reverse("accounts:provider:dashboard"))
        self.assertEqual(response.status_code, 200)
        for label in (
            "Add service",
            "View bookings",
            "Update availability",
            "Open messages",
            "Edit profile",
        ):
            self.assertContains(response, label)
        for route_name in (
            "dashboard",
            "bookings",
            "services",
            "availability",
            "messages",
            "earnings",
            "reviews",
            "notifications",
            "profile",
            "edit_profile",
            "settings",
        ):
            self.assertContains(
                response,
                reverse(f"accounts:provider:{route_name}"),
            )
        self.assertContains(response, reverse("accounts:provider:earnings"))

    def test_provider_notifications_show_only_the_authenticated_users_records(self):
        Notification.objects.create(
            user=self.provider_user,
            notification_type="payment",
            message="Provider payment update",
        )
        Notification.objects.create(
            user=self.customer_user,
            notification_type="payment",
            message="Private customer update",
        )

        response = self.client.get(
            reverse("accounts:provider:notifications")
        )

        self.assertContains(response, "Provider payment update")
        self.assertNotContains(response, "Private customer update")

    def test_my_bookings_filters_model_statuses_and_booking_history(self):
        statuses = (
            "pending",
            "accepted",
            "confirmed",
            "in_progress",
            "completed",
            "cancelled",
            "declined",
            "expired",
        )
        for status in statuses:
            self.make_booking(status)

        response = self.client.get(reverse("accounts:provider:bookings"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_booking_count"], len(statuses))
        self.assertEqual(response.context["booking_count"], len(statuses))
        self.assertEqual(
            {item["value"] for item in response.context["status_filters"]},
            set(statuses),
        )
        rejected_filter = next(
            item
            for item in response.context["status_filters"]
            if item["value"] == "declined"
        )
        self.assertEqual(rejected_filter["label"], "Rejected")

        for status in statuses:
            with self.subTest(status=status):
                filtered = self.client.get(
                    reverse("accounts:provider:bookings"),
                    {"status": status},
                )
                self.assertEqual(filtered.context["booking_count"], 1)
                self.assertEqual(
                    filtered.context["bookings"][0].status,
                    status,
                )

        history = self.client.get(
            reverse("accounts:provider:bookings"),
            {"status": "history"},
        )
        self.assertTrue(history.context["is_history"])
        self.assertEqual(history.context["history_count"], 4)
        self.assertEqual(
            {booking.status for booking in history.context["bookings"]},
            {"completed", "cancelled", "declined", "expired"},
        )

    def test_provider_booking_list_and_details_show_payment_and_duration(self):
        booking = self.make_booking("pending")
        ProviderService.objects.create(
            provider=self.provider,
            service=self.service,
            duration_minutes=95,
        )
        PriceOffer.objects.create(
            booking=booking,
            offered_by=self.customer,
            offered_price=Decimal("150.00"),
        )
        Payment.objects.create(
            booking=booking,
            amount=Decimal("150.00"),
            payment_method="cash",
            payment_status="pending",
        )
        Message.objects.create(
            booking=booking,
            sender=self.customer,
            receiver=self.provider,
            message="Could I arrive at noon?",
        )
        Message.objects.create(
            booking=booking,
            sender=self.provider,
            receiver=self.customer,
            message="That time works for me.",
        )

        list_response = self.client.get(
            reverse("accounts:provider:bookings")
        )
        self.assertContains(list_response, "95 min")
        self.assertContains(list_response, "Rs. 150.00")
        self.assertContains(list_response, "Pending")
        self.assertContains(
            list_response,
            f"?booking_id={booking.id}",
        )

        details_response = self.client.get(
            reverse(
                "accounts:provider:booking_details",
                args=[booking.id],
            )
        )
        self.assertEqual(details_response.status_code, 200)
        self.assertContains(details_response, "95 minutes")
        self.assertContains(details_response, "150.00")
        self.assertContains(details_response, "Payment status")
        self.assertContains(details_response, "Customer notes")
        conversation_response = self.client.get(
            reverse("accounts:provider:messages"),
            {"booking_id": booking.id},
        )
        self.assertContains(conversation_response, "Could I arrive at noon?")
        self.assertContains(conversation_response, "That time works for me.")
        self.assertContains(conversation_response, "You")

    def test_provider_booking_list_and_details_are_scoped_to_owner(self):
        other_user = User.objects.create_user(
            username="booking-owner-provider",
            password="test-password",
        )
        other_provider = Profile.objects.create(
            user=other_user,
            role="provider",
            full_name="Another Provider",
        )
        other_booking = Booking.objects.create(
            customer=self.customer,
            provider=other_provider,
            service=self.service,
            booking_date=timezone.localdate(),
            booking_time=time(11, 0),
            service_address="Private provider address",
            notes="Private provider booking",
            status="pending",
        )

        list_response = self.client.get(
            reverse("accounts:provider:bookings")
        )
        self.assertEqual(list_response.context["total_booking_count"], 0)
        self.assertNotContains(list_response, "Private provider booking")
        details_response = self.client.get(
            reverse(
                "accounts:provider:booking_details",
                args=[other_booking.id],
            )
        )
        self.assertEqual(details_response.status_code, 404)

    def test_provider_can_reject_only_pending_bookings_and_rejects_offer(self):
        booking = self.make_booking("pending")
        offer = PriceOffer.objects.create(
            booking=booking,
            offered_by=self.customer,
            offered_price=Decimal("120.00"),
        )

        response = self.client.post(
            reverse("accounts:provider:decline_booking", args=[booking.id]),
            {"return_to": "bookings"},
        )

        booking.refresh_from_db()
        offer.refresh_from_db()
        self.assertRedirects(response, reverse("accounts:provider:bookings"))
        self.assertEqual(booking.status, "declined")
        self.assertEqual(offer.offer_status, "rejected")

        self.client.post(
            reverse("accounts:provider:decline_booking", args=[booking.id]),
            {"return_to": "bookings"},
        )
        booking.refresh_from_db()
        self.assertEqual(booking.status, "declined")

    def test_confirmed_booking_can_start_and_only_in_progress_can_complete(self):
        booking = self.make_booking("confirmed")

        response = self.client.post(
            reverse("accounts:provider:start_booking", args=[booking.id]),
            {"return_to": "bookings"},
        )
        self.assertRedirects(response, reverse("accounts:provider:bookings"))
        booking.refresh_from_db()
        self.assertEqual(booking.status, "in_progress")

        response = self.client.post(
            reverse("accounts:provider:complete_booking", args=[booking.id]),
            {"return_to": "bookings"},
        )
        self.assertRedirects(response, reverse("accounts:provider:bookings"))
        booking.refresh_from_db()
        self.assertEqual(booking.status, "completed")

        response = self.client.post(
            reverse("accounts:provider:complete_booking", args=[booking.id]),
            {"return_to": "https://example.invalid/"},
        )
        self.assertRedirects(response, reverse("accounts:provider:dashboard"))
        booking.refresh_from_db()
        self.assertEqual(booking.status, "completed")

    def test_booking_action_status_transition_matrix(self):
        allowed_transitions = {
            "accept_booking": {"pending": "accepted"},
            "decline_booking": {"pending": "declined"},
            "start_booking": {
                "accepted": "in_progress",
                "confirmed": "in_progress",
            },
            "complete_booking": {"in_progress": "completed"},
        }
        for action_name, transitions in allowed_transitions.items():
            for status, expected_status in transitions.items():
                with self.subTest(action=action_name, status=status):
                    booking = self.make_booking(status)
                    if action_name in {"accept_booking", "decline_booking"}:
                        PriceOffer.objects.create(
                            booking=booking,
                            offered_by=self.customer,
                            offered_price=Decimal("120.00"),
                        )
                    response = self.client.post(
                        reverse(
                            f"accounts:provider:{action_name}",
                            args=[booking.id],
                        )
                    )
                    self.assertEqual(response.status_code, 302)
                    booking.refresh_from_db()
                    self.assertEqual(booking.status, expected_status)

            for status, _ in Booking.STATUS_CHOICES:
                if status in transitions:
                    continue
                with self.subTest(action=action_name, invalid_status=status):
                    booking = self.make_booking(status)
                    response = self.client.post(
                        reverse(
                            f"accounts:provider:{action_name}",
                            args=[booking.id],
                        )
                    )
                    self.assertEqual(response.status_code, 302)
                    booking.refresh_from_db()
                    self.assertEqual(booking.status, status)

    def test_provider_cannot_modify_another_providers_bookings(self):
        other_user = User.objects.create_user(
            username="booking-action-provider",
            password="test-password",
        )
        other_provider = Profile.objects.create(
            user=other_user,
            role="provider",
        )
        actions = (
            ("accept_booking", "pending"),
            ("decline_booking", "pending"),
            ("start_booking", "accepted"),
            ("complete_booking", "in_progress"),
        )
        for action_name, status in actions:
            booking = Booking.objects.create(
                customer=self.customer,
                provider=other_provider,
                service=self.service,
                booking_date=timezone.localdate(),
                booking_time=time(12, 0),
                service_address="Other provider address",
                status=status,
            )
            with self.subTest(action=action_name):
                response = self.client.post(
                    reverse(
                        f"accounts:provider:{action_name}",
                        args=[booking.id],
                    )
                )
                self.assertEqual(response.status_code, 404)
                booking.refresh_from_db()
                self.assertEqual(booking.status, status)

    def test_customer_cannot_use_provider_booking_actions(self):
        booking = self.make_booking("pending")
        PriceOffer.objects.create(
            booking=booking,
            offered_by=self.customer,
            offered_price=Decimal("120.00"),
        )
        self.client.force_login(self.customer_user)

        response = self.client.post(
            reverse("accounts:provider:accept_booking", args=[booking.id])
        )

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("accounts:public:home"))
        booking.refresh_from_db()
        self.assertEqual(booking.status, "pending")

    def test_booking_actions_require_post(self):
        booking = self.make_booking("pending")
        for action_name in (
            "accept_booking",
            "decline_booking",
            "start_booking",
            "complete_booking",
        ):
            with self.subTest(action=action_name):
                response = self.client.get(
                    reverse(
                        f"accounts:provider:{action_name}",
                        args=[booking.id],
                    )
                )
                self.assertEqual(response.status_code, 405)

    def test_provider_booking_workflow_and_invalid_transition(self):
        booking = self.make_booking("pending")
        offer = PriceOffer.objects.create(
            booking=booking,
            offered_by=self.customer,
            offered_price=Decimal("120.00"),
        )

        response = self.client.post(
            reverse("accounts:provider:accept_booking", args=[booking.id])
        )
        booking.refresh_from_db()
        offer.refresh_from_db()
        self.assertRedirects(response, reverse("accounts:provider:dashboard"))
        self.assertEqual(booking.status, "accepted")
        self.assertEqual(booking.final_price, Decimal("120.00"))
        self.assertEqual(offer.offer_status, "accepted")
        self.assertEqual(
            Notification.objects.filter(
                user=self.customer_user,
                booking=booking,
                notification_type="status",
            ).count(),
            1,
        )

        self.client.post(reverse("accounts:provider:start_booking", args=[booking.id]))
        booking.refresh_from_db()
        self.assertEqual(booking.status, "in_progress")

        self.client.post(reverse("accounts:provider:complete_booking", args=[booking.id]))
        booking.refresh_from_db()
        self.assertEqual(booking.status, "completed")

        self.client.post(reverse("accounts:provider:start_booking", args=[booking.id]))
        booking.refresh_from_db()
        self.assertEqual(booking.status, "completed")

    def test_customer_cannot_view_another_customers_booking_details(self):
        booking = self.make_booking("completed")
        other_user = User.objects.create_user(
            username="other-booking-customer",
            password="test-password",
        )
        Profile.objects.create(user=other_user, role="customer")
        self.client.force_login(other_user)

        response = self.client.get(
            reverse(
                "accounts:customer:booking_details",
                args=[booking.id],
            )
        )

        self.assertEqual(response.status_code, 404)


class AuthenticationRoutingTests(TestCase):
    def setUp(self):
        self.customer_user = User.objects.create_user(
            username="auth-customer",
            password="test-password",
        )
        Profile.objects.create(
            user=self.customer_user,
            role="customer",
            full_name="Auth Customer",
        )
        self.provider_user = User.objects.create_user(
            username="auth-provider",
            password="test-password",
        )
        Profile.objects.create(
            user=self.provider_user,
            role="provider",
            full_name="Auth Provider",
        )
        self.admin_user = User.objects.create_superuser(
            username="auth-admin",
            email="auth-admin@example.com",
            password="test-password",
        )

    def login_refresh_logout(self, user, dashboard_url):
        response = self.client.post(
            reverse("accounts:public:login"),
            {
                "username": user.username,
                "password": "test-password",
            },
        )
        self.assertRedirects(response, dashboard_url)

        for _ in range(2):
            response = self.client.get(dashboard_url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.wsgi_request.user, user)

        response = self.client.get(reverse("accounts:public:logout"))
        self.assertRedirects(response, reverse("accounts:public:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_customer_login_refresh_and_logout(self):
        self.login_refresh_logout(
            self.customer_user,
            reverse("accounts:customer:dashboard"),
        )

    def test_provider_login_refresh_and_logout_without_selected_services(self):
        self.login_refresh_logout(
            self.provider_user,
            reverse("accounts:provider:dashboard"),
        )

    def test_admin_login_refresh_and_logout_uses_django_admin(self):
        self.login_refresh_logout(
            self.admin_user,
            reverse("admin:index"),
        )

    def test_authenticated_login_page_redirects_to_the_users_dashboard(self):
        cases = (
            (self.customer_user, reverse("accounts:customer:dashboard")),
            (self.provider_user, reverse("accounts:provider:dashboard")),
            (self.admin_user, reverse("admin:index")),
        )
        for user, expected_url in cases:
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(reverse("accounts:public:login"))
                self.assertRedirects(response, expected_url)
                self.client.logout()

    def test_customer_and_provider_routes_reject_the_other_role(self):
        customer_only_urls = (
            reverse("accounts:customer:dashboard"),
            reverse("accounts:customer:profile"),
            reverse("accounts:customer:bookings"),
            reverse("accounts:customer:messages"),
        )
        provider_only_urls = (
            reverse("accounts:provider:dashboard"),
            reverse("accounts:provider:bookings"),
            reverse("accounts:provider:profile"),
            reverse("accounts:provider:edit_profile"),
            reverse("accounts:provider:settings"),
            reverse("accounts:provider:email_update"),
            reverse("accounts:provider:verify_email_change"),
            reverse("accounts:provider:change_password"),
            reverse("accounts:provider:services"),
            reverse("accounts:provider:select_services"),
            reverse("accounts:provider:availability"),
            reverse("accounts:provider:messages"),
            reverse("accounts:provider:earnings"),
            reverse("accounts:provider:reviews"),
            reverse("accounts:provider:notifications"),
        )

        self.client.force_login(self.customer_user)
        for url in provider_only_urls:
            with self.subTest(user="customer", url=url):
                self.assertNotEqual(self.client.get(url).status_code, 200)

        self.client.force_login(self.provider_user)
        for url in customer_only_urls:
            with self.subTest(user="provider", url=url):
                self.assertNotEqual(self.client.get(url).status_code, 200)

    def test_provider_profile_templates_render_and_unchecked_options_clear(self):
        provider = self.provider_user.profile
        provider.is_online = True
        provider.urgent_service_enabled = True
        provider.save(update_fields=["is_online", "urgent_service_enabled"])
        self.client.force_login(self.provider_user)

        self.assertEqual(
            self.client.get(reverse("accounts:provider:profile")).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("accounts:provider:edit_profile")).status_code,
            200,
        )

        response = self.client.post(
            reverse("accounts:provider:edit_profile"),
            {
                "full_name": "Auth Provider",
                "phone": "",
                "address": "",
                "city": "",
            },
        )

        self.assertRedirects(
            response,
            reverse("accounts:provider:profile"),
        )
        provider.refresh_from_db()
        self.assertFalse(provider.is_online)
        self.assertFalse(provider.urgent_service_enabled)

    def test_admin_user_detail_requires_staff_and_renders(self):
        detail_url = reverse(
            "accounts:admin_dashboard:user_detail",
            args=[self.customer_user.id],
        )
        self.client.force_login(self.customer_user)
        self.assertNotEqual(self.client.get(detail_url).status_code, 200)

        self.client.force_login(self.admin_user)
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.customer_user.username)


class ProviderServicesManagementTests(TestCase):
    def setUp(self):
        self.provider_user = User.objects.create_user(
            username="services-provider",
            password="test-password",
        )
        self.provider = Profile.objects.create(
            user=self.provider_user,
            role="provider",
            full_name="Services Provider",
            city="Kathmandu",
        )
        other_user = User.objects.create_user(
            username="other-services-provider",
            password="test-password",
        )
        self.other_provider = Profile.objects.create(
            user=other_user,
            role="provider",
            full_name="Other Provider",
        )
        customer_user = User.objects.create_user(
            username="services-customer",
            password="test-password",
        )
        self.customer = Profile.objects.create(
            user=customer_user,
            role="customer",
            full_name="Services Customer",
        )

        self.category = ServiceCategory.objects.create(name="Home Services")
        self.other_category = ServiceCategory.objects.create(name="Other Services")
        self.service = Service.objects.create(
            category=self.category,
            name="Pipe Repair",
            description="Repair leaking pipes.",
            starting_price=Decimal("100.00"),
            minimum_charge=Decimal("50.00"),
        )
        self.other_service = Service.objects.create(
            category=self.other_category,
            name="Window Cleaning",
            description="Clean residential windows.",
            starting_price=Decimal("80.00"),
            minimum_charge=Decimal("40.00"),
        )
        self.provider_service = ProviderService.objects.create(
            provider=self.provider,
            service=self.service,
            minimum_price=Decimal("60.00"),
            starting_price=Decimal("110.00"),
            maximum_price=Decimal("180.00"),
            duration_minutes=75,
            preparation_buffer_minutes=10,
        )
        self.other_provider_service = ProviderService.objects.create(
            provider=self.other_provider,
            service=self.other_service,
            minimum_price=Decimal("900.00"),
            starting_price=Decimal("950.00"),
            maximum_price=Decimal("1000.00"),
        )

        self.client.force_login(self.provider_user)
        self.url = reverse("accounts:provider:services")

    def pricing_data(self, prefix, **overrides):
        data = {
            f"{prefix}-minimum_price": "70.00",
            f"{prefix}-starting_price": "100.00",
            f"{prefix}-maximum_price": "150.00",
            f"{prefix}-duration_minutes": "60",
            f"{prefix}-preparation_buffer_minutes": "5",
        }
        data.update(overrides)
        return data

    def test_page_loads_with_provider_profile_services_and_navigation(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "My Services")
        self.assertContains(response, "Services Provider")
        self.assertContains(response, "Pipe Repair")
        self.assertContains(response, "Repair leaking pipes.")
        self.assertContains(response, "Bookings")
        self.assertContains(response, "Availability")
        self.assertContains(response, "Earnings")
        self.assertContains(response, "Profile")
        self.assertContains(response, "Logout")
        self.assertContains(response, 'href="/provider/bookings/"')
        self.assertContains(response, 'href="/provider/earnings/"')
        self.assertContains(response, 'aria-current="page"')
        self.assertEqual(
            list(
                response.context["provider_services"].values_list(
                    "id",
                    flat=True,
                )
            ),
            [self.provider_service.id],
        )

    def test_provider_can_add_a_platform_service(self):
        data = self.pricing_data(f"add-{self.other_service.id}")
        data.update(
            {
                "action": "add",
                "service_id": str(self.other_service.id),
            }
        )

        response = self.client.post(self.url, data)

        self.assertRedirects(response, self.url)
        added = ProviderService.objects.get(
            provider=self.provider,
            service=self.other_service,
        )
        self.assertTrue(added.is_active)
        self.assertEqual(added.minimum_price, Decimal("70.00"))
        self.assertEqual(added.starting_price, Decimal("100.00"))
        self.assertEqual(added.duration_minutes, 60)
        self.assertEqual(
            ProviderService.objects.filter(
                provider=self.provider,
                service=self.other_service,
            ).count(),
            1,
        )

    def test_provider_cannot_add_an_active_service_twice(self):
        data = self.pricing_data(f"add-{self.service.id}")
        data.update(
            {
                "action": "add",
                "service_id": str(self.service.id),
            }
        )

        response = self.client.post(self.url, data, follow=True)

        self.assertContains(response, "You already offer this service.")
        self.assertEqual(
            ProviderService.objects.filter(
                provider=self.provider,
                service=self.service,
            ).count(),
            1,
        )

    def test_provider_can_edit_pricing_duration_and_buffer(self):
        data = self.pricing_data(
            f"edit-{self.provider_service.id}",
            **{
                f"edit-{self.provider_service.id}-minimum_price": "85.00",
                f"edit-{self.provider_service.id}-starting_price": "125.00",
                f"edit-{self.provider_service.id}-maximum_price": "210.00",
                f"edit-{self.provider_service.id}-duration_minutes": "90",
                f"edit-{self.provider_service.id}-preparation_buffer_minutes": "15",
            },
        )
        data.update(
            {
                "action": "update",
                "provider_service_id": str(self.provider_service.id),
            }
        )

        response = self.client.post(self.url, data)

        self.assertRedirects(response, self.url)
        self.provider_service.refresh_from_db()
        self.assertEqual(self.provider_service.minimum_price, Decimal("85.00"))
        self.assertEqual(self.provider_service.starting_price, Decimal("125.00"))
        self.assertEqual(self.provider_service.maximum_price, Decimal("210.00"))
        self.assertEqual(self.provider_service.duration_minutes, 90)
        self.assertEqual(self.provider_service.preparation_buffer_minutes, 15)

    def test_deactivate_activate_and_remove_preserve_booking_history(self):
        booking = Booking.objects.create(
            customer=self.customer,
            provider=self.provider,
            service=self.service,
            booking_date=timezone.localdate() + timedelta(days=1),
            booking_time=time(10, 0),
            service_address="Test address",
        )

        for action, expected_active in (("deactivate", False), ("activate", True)):
            response = self.client.post(
                self.url,
                {
                    "action": action,
                    "provider_service_id": self.provider_service.id,
                },
            )
            self.assertRedirects(response, self.url)
            self.provider_service.refresh_from_db()
            self.assertEqual(self.provider_service.is_active, expected_active)

        response = self.client.post(
            self.url,
            {
                "action": "remove",
                "provider_service_id": self.provider_service.id,
            },
        )

        self.assertRedirects(response, self.url)
        self.assertFalse(
            ProviderService.objects.filter(pk=self.provider_service.id).exists()
        )
        self.assertTrue(Booking.objects.filter(pk=booking.pk).exists())
        self.assertTrue(Service.objects.filter(pk=self.service.pk).exists())

    def test_provider_cannot_edit_or_remove_another_providers_service(self):
        for action in ("update", "remove"):
            with self.subTest(action=action):
                response = self.client.post(
                    self.url,
                    {
                        "action": action,
                        "provider_service_id": self.other_provider_service.id,
                    },
                )
                self.assertEqual(response.status_code, 404)

        self.other_provider_service.refresh_from_db()
        self.assertEqual(
            self.other_provider_service.starting_price,
            Decimal("950.00"),
        )
        self.assertTrue(self.other_provider_service.is_active)

    def test_invalid_prices_and_duration_are_rejected(self):
        data = self.pricing_data(
            f"edit-{self.provider_service.id}",
            **{
                f"edit-{self.provider_service.id}-minimum_price": "200.00",
                f"edit-{self.provider_service.id}-starting_price": "100.00",
                f"edit-{self.provider_service.id}-maximum_price": "90.00",
                f"edit-{self.provider_service.id}-duration_minutes": "0",
            },
        )
        data.update(
            {
                "action": "update",
                "provider_service_id": str(self.provider_service.id),
            }
        )

        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Starting price must be at least")
        self.assertContains(response, "duration_minutes")
        self.provider_service.refresh_from_db()
        self.assertEqual(self.provider_service.starting_price, Decimal("110.00"))
        self.assertEqual(self.provider_service.duration_minutes, 75)

    def test_search_and_category_filter_show_matching_service(self):
        response = self.client.get(
            self.url,
            {
                "q": "pipe",
                "category": self.category.id,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(
                response.context["provider_services"].values_list(
                    "id",
                    flat=True,
                )
            ),
            [self.provider_service.id],
        )
        self.assertContains(response, "Pipe Repair")
        self.assertNotContains(response, "Window Cleaning")
