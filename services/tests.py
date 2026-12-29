import json
from datetime import datetime, time, timedelta
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile
from bookings.models import Booking, Notification, Payment, PriceOffer
from reviews.models import Review

from .models import (
    ProviderAvailability,
    ProviderService,
    ProviderUnavailableDate,
    Service,
    ServiceCategory,
)


class BookingLocationTests(TestCase):
    def setUp(self):
        customer_user = User.objects.create_user(
            username="location-customer",
            password="test-password",
        )
        self.customer = Profile.objects.create(
            user=customer_user,
            role="customer",
            full_name="Location Customer",
        )
        provider_user = User.objects.create_user(
            username="location-provider",
            password="test-password",
        )
        self.provider = Profile.objects.create(
            user=provider_user,
            role="provider",
            full_name="Location Provider",
        )
        category = ServiceCategory.objects.create(name="Home Services")
        self.service = Service.objects.create(
            category=category,
            name="Plumbing",
            starting_price=Decimal("100.00"),
            minimum_charge=Decimal("50.00"),
        )
        self.provider_service = ProviderService.objects.create(
            provider=self.provider,
            service=self.service,
            minimum_price=Decimal("70.00"),
            starting_price=Decimal("100.00"),
            maximum_price=Decimal("130.00"),
        )
        self.booking_date = timezone.localdate() + timedelta(days=1)
        ProviderAvailability.objects.create(
            provider=self.provider,
            day_of_week=self.booking_date.weekday(),
            start_time=time(9, 0),
            end_time=time(17, 0),
        )
        self.client.force_login(customer_user)
        self.booking_url = reverse(
            "services:booking_form",
            args=[self.service.id, self.provider.id],
        )
        self.available_slots_url = reverse(
            "services:available_time_slots",
            args=[self.provider.id],
        )

    def booking_data(self, **overrides):
        data = {
            "booking_type": "normal",
            "booking_date": self.booking_date.isoformat(),
            "booking_time": "10:00",
            "address": "123 Sample Street, Kathmandu",
            "service_latitude": "27.717200",
            "service_longitude": "85.324000",
            "offered_price": "100.00",
        }
        data.update(overrides)
        return data

    def test_booking_saves_confirmed_address_and_coordinates(self):
        response = self.client.post(
            self.booking_url,
            self.booking_data(),
        )

        self.assertRedirects(response, reverse("accounts:customer:dashboard"))
        booking = Booking.objects.get(customer=self.customer)
        self.assertEqual(
            booking.service_address,
            "123 Sample Street, Kathmandu",
        )
        self.assertEqual(
            booking.service_latitude,
            Decimal("27.717200"),
        )
        self.assertEqual(
            booking.service_longitude,
            Decimal("85.324000"),
        )
        self.assertTrue(
            PriceOffer.objects.filter(booking=booking).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                user=self.provider.user,
                booking=booking,
                notification_type="booking",
            ).exists()
        )

    def test_legacy_customer_bookings_url_redirects_to_customer_area(self):
        response = self.client.get(
            reverse("services:legacy_customer_bookings"),
            follow=False,
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"],
            reverse("accounts:customer:bookings"),
        )

    def test_booking_without_map_coordinates_shows_validation_message(self):
        response = self.client.post(
            self.booking_url,
            self.booking_data(
                service_latitude="",
                service_longitude="",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Please choose and confirm a service location on the map.",
        )
        self.assertFalse(Booking.objects.filter(customer=self.customer).exists())

    def test_out_of_range_coordinates_are_rejected(self):
        response = self.client.post(
            self.booking_url,
            self.booking_data(service_latitude="91"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "The selected location has invalid coordinates.",
        )
        self.assertFalse(Booking.objects.filter(customer=self.customer).exists())

    def test_booking_form_renders_location_controls(self):
        response = self.client.get(self.booking_url)

        self.assertContains(response, "Search Address")
        self.assertContains(response, "Choose on Map")
        self.assertContains(response, "Use My Current Location")
        self.assertContains(response, "Confirm Location")
        self.assertContains(response, "location/search/")
        self.assertContains(response, "location/reverse/")

    def test_booking_page_allows_cross_origin_tile_referrer(self):
        response = self.client.get(self.booking_url)

        self.assertEqual(
            response["Referrer-Policy"],
            "strict-origin-when-cross-origin",
        )

    def test_future_slots_respect_service_duration_and_buffer(self):
        self.provider_service.duration_minutes = 90
        self.provider_service.preparation_buffer_minutes = 15
        self.provider_service.save(
            update_fields=(
                "duration_minutes",
                "preparation_buffer_minutes",
            )
        )

        response = self.client.get(
            self.available_slots_url,
            {
                "date": self.booking_date.isoformat(),
                "service_id": self.service.id,
            },
        )

        self.assertEqual(response.status_code, 200)
        slots = response.json()["slots"]
        self.assertEqual(slots[0], "09:00")
        self.assertEqual(slots[-1], "15:00")
        self.assertNotIn("15:30", slots)
        self.assertNotIn("16:00", slots)

    def test_existing_booking_disables_overlapping_slots(self):
        Booking.objects.create(
            customer=self.customer,
            provider=self.provider,
            service=self.service,
            booking_date=self.booking_date,
            booking_time=time(10, 0),
            service_address="Existing booking",
            status="pending",
        )

        response = self.client.get(
            self.available_slots_url,
            {
                "date": self.booking_date.isoformat(),
                "service_id": self.service.id,
            },
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        for slot in ("09:30", "10:00", "10:30"):
            self.assertIn(slot, data["unavailable_slots"])
            self.assertNotIn(slot, data["slots"])
        self.assertIn("11:00", data["slots"])

    def test_today_only_returns_future_slots_in_nepal_time(self):
        today = timezone.localdate()
        ProviderAvailability.objects.create(
            provider=self.provider,
            day_of_week=today.weekday(),
            start_time=time(9, 0),
            end_time=time(17, 0),
        )
        nepal_now = timezone.make_aware(
            datetime.combine(today, time(10, 15)),
            ZoneInfo("Asia/Kathmandu"),
        )

        with patch("services.views._nepal_now", return_value=nepal_now):
            response = self.client.get(
                self.available_slots_url,
                {
                    "date": today.isoformat(),
                    "service_id": self.service.id,
                },
            )

        self.assertEqual(response.status_code, 200)
        slots = response.json()["slots"]
        self.assertNotIn("09:00", slots)
        self.assertNotIn("10:00", slots)
        self.assertIn("10:30", slots)

    def test_today_after_closing_returns_no_available_time(self):
        today = timezone.localdate()
        ProviderAvailability.objects.create(
            provider=self.provider,
            day_of_week=today.weekday(),
            start_time=time(9, 0),
            end_time=time(17, 0),
        )
        nepal_now = timezone.make_aware(
            datetime.combine(today, time(17, 1)),
            ZoneInfo("Asia/Kathmandu"),
        )

        with patch("services.views._nepal_now", return_value=nepal_now):
            response = self.client.get(
                self.available_slots_url,
                {
                    "date": today.isoformat(),
                    "service_id": self.service.id,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["slots"], [])
        self.assertEqual(response.json()["message"], "No available time.")

    def test_backend_rejects_a_conflicting_booking_time(self):
        Booking.objects.create(
            customer=self.customer,
            provider=self.provider,
            service=self.service,
            booking_date=self.booking_date,
            booking_time=time(10, 0),
            service_address="Existing booking",
            status="confirmed",
        )

        response = self.client.post(
            self.booking_url,
            self.booking_data(booking_time="10:30"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "This time conflicts with an existing booking.",
        )
        self.assertEqual(
            Booking.objects.filter(provider=self.provider).count(),
            1,
        )

    def test_backend_rejects_a_service_that_would_exceed_closing(self):
        self.provider_service.duration_minutes = 120
        self.provider_service.preparation_buffer_minutes = 15
        self.provider_service.save(
            update_fields=(
                "duration_minutes",
                "preparation_buffer_minutes",
            )
        )

        response = self.client.post(
            self.booking_url,
            self.booking_data(booking_time="15:00"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "fits the service duration and preparation buffer",
        )
        self.assertFalse(Booking.objects.filter(provider=self.provider).exists())

    def test_backend_rejects_a_past_time_today(self):
        today = timezone.localdate()
        ProviderAvailability.objects.create(
            provider=self.provider,
            day_of_week=today.weekday(),
            start_time=time(9, 0),
            end_time=time(17, 0),
        )
        nepal_now = timezone.make_aware(
            datetime.combine(today, time(10, 15)),
            ZoneInfo("Asia/Kathmandu"),
        )

        with patch("services.views._nepal_now", return_value=nepal_now):
            response = self.client.post(
                self.booking_url,
                self.booking_data(
                    booking_date=today.isoformat(),
                    booking_time="10:00",
                ),
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Please select a future time for today.")
        self.assertFalse(Booking.objects.filter(provider=self.provider).exists())

    def test_booking_is_rejected_on_provider_blocked_date(self):
        ProviderUnavailableDate.objects.create(
            provider=self.provider,
            date=self.booking_date,
            reason="Holiday",
        )

        response = self.client.post(
            self.booking_url,
            self.booking_data(),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Provider is unavailable on this date.")
        self.assertFalse(Booking.objects.filter(provider=self.provider).exists())

    def test_address_search_uses_nominatim_with_identifying_user_agent(self):
        patcher = patch("services.views.urllib.request.urlopen")
        mock_response = patcher.start()
        self.addCleanup(patcher.stop)
        mock_response.return_value.__enter__.return_value.read.return_value = (
            json.dumps(
                [
                    {
                        "display_name": "Kathmandu, Nepal",
                        "lat": "27.7172",
                        "lon": "85.3240",
                    }
                ]
            ).encode("utf-8")
        )

        with patch("services.views.time_module.sleep"):
            response = self.client.get(
                reverse("services:location_search"),
                {"q": "Kathmandu"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["results"][0]["address"],
            "Kathmandu, Nepal",
        )
        request = mock_response.call_args.args[0]
        self.assertIn("/search?", request.full_url)
        self.assertIn(
            "SewaSense/1.0",
            request.get_header("User-agent"),
        )

    def test_reverse_geocoding_returns_address_for_valid_coordinates(self):
        patcher = patch("services.views.urllib.request.urlopen")
        mock_response = patcher.start()
        self.addCleanup(patcher.stop)
        mock_response.return_value.__enter__.return_value.read.return_value = (
            json.dumps({"display_name": "Kathmandu, Nepal"}).encode("utf-8")
        )

        with patch("services.views.time_module.sleep"):
            response = self.client.get(
                reverse("services:location_reverse"),
                {"lat": "27.7172", "lon": "85.3240"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["address"], "Kathmandu, Nepal")
        request = mock_response.call_args.args[0]
        self.assertIn("/reverse?", request.full_url)

    def test_reverse_geocoding_rejects_invalid_coordinates(self):
        with patch("services.views.urllib.request.urlopen") as urlopen:
            response = self.client.get(
                reverse("services:location_reverse"),
                {"lat": "91", "lon": "85"},
            )

        self.assertEqual(response.status_code, 400)
        urlopen.assert_not_called()


class ProviderAvailabilityTests(TestCase):
    def setUp(self):
        provider_user = User.objects.create_user(
            username="availability-provider",
            password="test-password",
        )
        self.provider = Profile.objects.create(
            user=provider_user,
            role="provider",
            full_name="Availability Provider",
        )
        category = ServiceCategory.objects.create(name="Availability Services")
        self.service = Service.objects.create(
            category=category,
            name="Availability Test Service",
            starting_price=Decimal("100.00"),
            minimum_charge=Decimal("50.00"),
        )
        ProviderService.objects.create(
            provider=self.provider,
            service=self.service,
            minimum_price=Decimal("70.00"),
            starting_price=Decimal("100.00"),
            maximum_price=Decimal("130.00"),
        )
        self.client.force_login(provider_user)
        self.availability_url = reverse("accounts:provider:availability")

        today = timezone.localdate()
        days_until_monday = (0 - today.weekday()) % 7 or 7
        self.monday = today + timedelta(days=days_until_monday)

    def weekly_form_data(self, **overrides):
        data = {
            "is_available_0": "on",
            "start_time_0": "09:00",
            "end_time_0": "12:00",
        }
        data.update(overrides)
        return data

    def test_provider_can_create_weekly_availability(self):
        response = self.client.post(
            self.availability_url,
            self.weekly_form_data(),
        )

        self.assertRedirects(response, self.availability_url)
        availability = ProviderAvailability.objects.get(
            provider=self.provider,
            day_of_week=0,
        )
        self.assertEqual(availability.start_time, time(9, 0))
        self.assertEqual(availability.end_time, time(12, 0))
        self.assertTrue(availability.is_available)

    def test_provider_can_update_hours_and_booking_slots_use_updated_schedule(self):
        availability = ProviderAvailability.objects.create(
            provider=self.provider,
            day_of_week=0,
            start_time=time(9, 0),
            end_time=time(12, 0),
        )

        response = self.client.post(
            self.availability_url,
            self.weekly_form_data(
                start_time_0="13:00",
                end_time_0="16:00",
            ),
        )

        self.assertRedirects(response, self.availability_url)
        availability.refresh_from_db()
        self.assertEqual(availability.start_time, time(13, 0))
        self.assertEqual(availability.end_time, time(16, 0))
        self.assertEqual(
            ProviderAvailability.objects.filter(
                provider=self.provider,
                day_of_week=0,
            ).count(),
            1,
        )

        response = self.client.get(
            reverse("services:available_time_slots", args=[self.provider.id]),
            {
                "date": self.monday.isoformat(),
                "service_id": self.service.id,
            },
        )

        self.assertEqual(response.status_code, 200)
        slots = response.json()["slots"]
        self.assertIn("13:00", slots)
        self.assertNotIn("09:00", slots)

    def test_provider_can_save_break_and_slot_generation_excludes_break_overlap(self):
        response = self.client.post(
            self.availability_url,
            self.weekly_form_data(
                end_time_0="17:00",
                break_start_time_0="12:00",
                break_end_time_0="13:00",
            ),
        )

        self.assertRedirects(response, self.availability_url)
        availability = ProviderAvailability.objects.get(
            provider=self.provider,
            day_of_week=0,
        )
        self.assertEqual(availability.break_start_time, time(12, 0))
        self.assertEqual(availability.break_end_time, time(13, 0))

        response = self.client.get(
            reverse("services:available_time_slots", args=[self.provider.id]),
            {
                "date": self.monday.isoformat(),
                "service_id": self.service.id,
            },
        )

        self.assertEqual(response.status_code, 200)
        slots = response.json()["slots"]
        self.assertIn("11:00", slots)
        self.assertNotIn("11:30", slots)
        self.assertNotIn("12:00", slots)
        self.assertNotIn("12:30", slots)
        self.assertIn("13:00", slots)

    def test_invalid_break_preserves_submitted_values_without_saving(self):
        response = self.client.post(
            self.availability_url,
            self.weekly_form_data(
                break_start_time_0="11:00",
                break_end_time_0="",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Monday: Enter both break start and end times",
        )
        self.assertContains(response, 'name="break_start_time_0"')
        self.assertContains(response, 'name="break_end_time_0"')
        self.assertContains(response, 'value="11:00"')
        self.assertFalse(
            ProviderAvailability.objects.filter(provider=self.provider).exists()
        )


class ServiceArchivalIntegrityTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            username="archive-admin",
            email="archive-admin@example.com",
            password="test-password",
        )
        customer_user = User.objects.create_user(
            username="archive-customer",
            password="test-password",
        )
        self.customer = Profile.objects.create(
            user=customer_user,
            role="customer",
            full_name="Archive Customer",
        )
        provider_user = User.objects.create_user(
            username="archive-provider",
            password="test-password",
        )
        self.provider = Profile.objects.create(
            user=provider_user,
            role="provider",
            full_name="Archive Provider",
        )
        self.category = ServiceCategory.objects.create(
            name="Archivable Services",
        )
        self.service = Service.objects.create(
            category=self.category,
            name="Archivable Service",
            starting_price=Decimal("100.00"),
            minimum_charge=Decimal("50.00"),
        )
        self.provider_service = ProviderService.objects.create(
            provider=self.provider,
            service=self.service,
            minimum_price=Decimal("70.00"),
            starting_price=Decimal("100.00"),
            maximum_price=Decimal("130.00"),
        )
        self.booking = Booking.objects.create(
            customer=self.customer,
            provider=self.provider,
            service=self.service,
            booking_date=timezone.localdate(),
            booking_time=time(10, 0),
            service_address="Historical service address",
            status="completed",
            final_price=Decimal("100.00"),
        )
        self.payment = Payment.objects.create(
            booking=self.booking,
            amount=Decimal("100.00"),
            payment_method="esewa",
            payment_status="successful",
            transaction_reference="ARCHIVE-TEST",
        )
        self.review = Review.objects.create(
            customer=self.customer,
            provider=self.provider,
            booking=self.booking,
            rating=5,
            comment="Historical review",
        )
        self.service_admin_url = reverse("admin:services_service_changelist")
        self.category_admin_url = reverse(
            "admin:services_servicecategory_changelist"
        )
        self.client.force_login(self.admin_user)

    def test_service_archive_preserves_history_and_blocks_new_bookings(self):
        response = self.client.post(
            self.service_admin_url,
            {
                "action": "archive_services",
                "_selected_action": [str(self.service.pk)],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.service.refresh_from_db()
        self.assertFalse(self.service.is_active)
        self.provider_service.refresh_from_db()
        self.assertTrue(self.provider_service.is_active)
        self.assertTrue(Booking.objects.filter(pk=self.booking.pk).exists())
        self.assertTrue(Payment.objects.filter(pk=self.payment.pk).exists())
        self.assertTrue(Review.objects.filter(pk=self.review.pk).exists())

        self.client.force_login(self.customer.user)
        history_response = self.client.get(
            reverse(
                "accounts:customer:booking_details",
                args=[self.booking.pk],
            )
        )
        self.assertEqual(history_response.status_code, 200)
        self.assertContains(history_response, "Archivable Service")
        payment_response = self.client.get(
            reverse("payments:payment_page", args=[self.booking.pk])
        )
        self.assertEqual(payment_response.status_code, 200)
        self.assertContains(payment_response, "ARCHIVE-TEST")
        reviews_response = self.client.get(
            reverse("accounts:customer:reviews:my_reviews")
        )
        self.assertEqual(reviews_response.status_code, 200)
        self.assertContains(reviews_response, "Historical review")

        new_booking_response = self.client.get(
            reverse(
                "services:booking_form",
                args=[self.service.pk, self.provider.pk],
            )
        )
        self.assertEqual(new_booking_response.status_code, 404)
        booking_date = timezone.localdate() + timedelta(days=1)
        new_booking_response = self.client.post(
            reverse(
                "services:booking_form",
                args=[self.service.pk, self.provider.pk],
            ),
            {
                "booking_type": "normal",
                "booking_date": booking_date.isoformat(),
                "booking_time": "10:00",
                "address": "New booking address",
                "service_latitude": "27.7172",
                "service_longitude": "85.3240",
                "offered_price": "100.00",
            },
        )
        self.assertEqual(new_booking_response.status_code, 404)
        self.assertEqual(Booking.objects.count(), 1)

    def test_category_archive_preserves_services_and_provider_activation(self):
        response = self.client.post(
            self.category_admin_url,
            {
                "action": "archive_categories",
                "_selected_action": [str(self.category.pk)],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.category.refresh_from_db()
        self.service.refresh_from_db()
        self.provider_service.refresh_from_db()
        self.assertFalse(self.category.is_active)
        self.assertTrue(self.service.is_active)
        self.assertTrue(self.provider_service.is_active)
        self.assertTrue(Booking.objects.filter(pk=self.booking.pk).exists())
        self.assertTrue(Payment.objects.filter(pk=self.payment.pk).exists())
        self.assertTrue(Review.objects.filter(pk=self.review.pk).exists())

        self.client.force_login(self.customer.user)
        response = self.client.get(
            reverse(
                "services:booking_form",
                args=[self.service.pk, self.provider.pk],
            )
        )
        self.assertEqual(response.status_code, 404)

    def test_admin_delete_actions_cannot_remove_catalog_or_history(self):
        records = (
            (self.category_admin_url, self.category.pk, self.category),
            (self.service_admin_url, self.service.pk, self.service),
            (
                reverse("admin:bookings_booking_changelist"),
                self.booking.pk,
                self.booking,
            ),
            (
                reverse("admin:bookings_payment_changelist"),
                self.payment.pk,
                self.payment,
            ),
            (
                reverse("admin:reviews_review_changelist"),
                self.review.pk,
                self.review,
            ),
        )

        for changelist_url, record_id, record in records:
            with self.subTest(model=record._meta.label):
                self.client.post(
                    changelist_url,
                    {
                        "action": "delete_selected",
                        "_selected_action": [str(record_id)],
                    },
                )
                self.assertTrue(
                    record.__class__.objects.filter(pk=record_id).exists()
                )

    def test_foreign_keys_protect_historical_service_and_booking_graph(self):
        with self.assertRaises(ProtectedError):
            self.category.delete()
        with self.assertRaises(ProtectedError):
            self.service.delete()
        with self.assertRaises(ProtectedError):
            self.booking.delete()
        with self.assertRaises(ProtectedError):
            self.customer.delete()
        with self.assertRaises(ProtectedError):
            self.provider.delete()

        self.assertTrue(Booking.objects.filter(pk=self.booking.pk).exists())
        self.assertTrue(Payment.objects.filter(pk=self.payment.pk).exists())
        self.assertTrue(Review.objects.filter(pk=self.review.pk).exists())

    def test_provider_cannot_access_admin_archive_actions(self):
        self.client.force_login(self.provider.user)
        response = self.client.post(
            self.service_admin_url,
            {
                "action": "archive_services",
                "_selected_action": [str(self.service.pk)],
            },
        )

        self.assertNotEqual(response.status_code, 200)
        self.service.refresh_from_db()
        self.assertTrue(self.service.is_active)
        self.provider_service.refresh_from_db()
        self.assertTrue(self.provider_service.is_active)


class ProviderAvailabilityDateBlockTests(TestCase):
    def setUp(self):
        provider_user = User.objects.create_user(
            username="availability-date-provider",
            password="test-password",
        )
        self.provider = Profile.objects.create(
            user=provider_user,
            role="provider",
            full_name="Availability Date Provider",
        )
        category = ServiceCategory.objects.create(name="Date Block Services")
        self.service = Service.objects.create(
            category=category,
            name="Date Block Test Service",
            starting_price=Decimal("100.00"),
            minimum_charge=Decimal("50.00"),
        )
        ProviderService.objects.create(
            provider=self.provider,
            service=self.service,
            minimum_price=Decimal("70.00"),
            starting_price=Decimal("100.00"),
            maximum_price=Decimal("130.00"),
        )
        self.client.force_login(provider_user)
        self.availability_url = reverse("accounts:provider:availability")

        today = timezone.localdate()
        days_until_monday = (0 - today.weekday()) % 7 or 7
        self.monday = today + timedelta(days=days_until_monday)

    def weekly_form_data(self, **overrides):
        data = {
            "is_available_0": "on",
            "start_time_0": "09:00",
            "end_time_0": "12:00",
        }
        data.update(overrides)
        return data

    def test_provider_can_add_and_remove_a_date_block(self):
        response = self.client.post(
            self.availability_url,
            {
                "action": "add_block",
                "blocked_date": self.monday.isoformat(),
                "reason": "Holiday",
            },
        )

        self.assertRedirects(response, self.availability_url)
        blocked_date = ProviderUnavailableDate.objects.get(
            provider=self.provider,
            date=self.monday,
        )
        self.assertEqual(blocked_date.reason, "Holiday")

        response = self.client.post(
            self.availability_url,
            {
                "action": "remove_block",
                "blocked_date_id": blocked_date.id,
            },
        )

        self.assertRedirects(response, self.availability_url)
        self.assertFalse(ProviderUnavailableDate.objects.exists())

    def test_provider_cannot_remove_another_providers_date_block(self):
        other_user = User.objects.create_user(
            username="other-availability-provider",
            password="test-password",
        )
        other_provider = Profile.objects.create(
            user=other_user,
            role="provider",
            full_name="Other Availability Provider",
        )
        blocked_date = ProviderUnavailableDate.objects.create(
            provider=other_provider,
            date=self.monday,
            reason="Private",
        )

        response = self.client.post(
            self.availability_url,
            {
                "action": "remove_block",
                "blocked_date_id": blocked_date.id,
            },
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(
            ProviderUnavailableDate.objects.filter(pk=blocked_date.pk).exists()
        )

    def test_blocked_date_returns_no_customer_booking_slots(self):
        ProviderUnavailableDate.objects.create(
            provider=self.provider,
            date=self.monday,
            reason="Holiday",
        )

        response = self.client.get(
            reverse("services:available_time_slots", args=[self.provider.id]),
            {
                "date": self.monday.isoformat(),
                "service_id": self.service.id,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["slots"], [])
        self.assertEqual(
            response.json()["message"],
            "Provider is unavailable on this date.",
        )

    def test_availability_page_renders_schedule_copy_controls(self):
        ProviderUnavailableDate.objects.create(
            provider=self.provider,
            date=self.monday,
            reason="Holiday",
        )
        response = self.client.get(self.availability_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Apply to weekdays")
        self.assertContains(response, "Copy schedule")
        self.assertContains(response, "break_start_time_0")
        self.assertContains(response, "Holidays and unavailable dates")
        self.assertContains(response, "Remove block")

    def test_invalid_day_shows_error_and_preserves_submitted_values(self):
        response = self.client.post(
            self.availability_url,
            self.weekly_form_data(
                is_available_1="on",
                start_time_1="",
                end_time_1="14:00",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Tuesday: Please enter both start and end times.",
        )
        self.assertContains(response, 'value="09:00"')
        self.assertFalse(
            ProviderAvailability.objects.filter(provider=self.provider).exists()
        )
