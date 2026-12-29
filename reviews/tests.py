from datetime import time
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Profile
from bookings.models import Booking, Notification
from services.models import Service, ServiceCategory

from .models import Review


class CustomerReviewTests(TestCase):
    def setUp(self):
        self.customer_user = User.objects.create_user(
            username="review-customer",
            password="test-password",
        )
        self.customer = Profile.objects.create(
            user=self.customer_user,
            role="customer",
            full_name="Review Customer",
        )
        self.provider_user = User.objects.create_user(
            username="review-provider",
            password="test-password",
        )
        self.provider = Profile.objects.create(
            user=self.provider_user,
            role="provider",
            full_name="Review Provider",
        )
        category = ServiceCategory.objects.create(name="Review Services")
        self.service = Service.objects.create(
            category=category,
            name="Review Service",
            starting_price=Decimal("100.00"),
            minimum_charge=Decimal("50.00"),
        )
        self.completed_booking = self.make_booking(self.customer, "completed")
        self.review_url = reverse(
            "accounts:customer:reviews:booking_review",
            args=[self.completed_booking.id],
        )
        self.reviews_url = reverse(
            "accounts:customer:reviews:my_reviews"
        )

    def make_booking(self, customer, status):
        return Booking.objects.create(
            customer=customer,
            provider=self.provider,
            service=self.service,
            booking_date=timezone.localdate(),
            booking_time=time(10, 0),
            service_address="123 Sample Street",
            status=status,
        )

    def test_customer_can_create_and_update_review_for_completed_booking(self):
        self.client.force_login(self.customer_user)

        response = self.client.post(
            self.review_url,
            {"rating": "5", "comment": "Excellent service."},
        )

        self.assertRedirects(response, self.reviews_url)
        review = Review.objects.get(booking=self.completed_booking)
        self.assertEqual(review.customer, self.customer)
        self.assertEqual(review.provider, self.provider)
        self.assertEqual(review.rating, 5)
        self.assertEqual(review.comment, "Excellent service.")
        self.assertEqual(
            Notification.objects.filter(
                user=self.provider_user,
                booking=self.completed_booking,
                notification_type="review",
            ).count(),
            1,
        )

        response = self.client.post(
            self.review_url,
            {"rating": "4", "comment": "Updated feedback."},
        )

        self.assertRedirects(response, self.reviews_url)
        self.assertEqual(Review.objects.filter(booking=self.completed_booking).count(), 1)
        review.refresh_from_db()
        self.assertEqual(review.rating, 4)
        self.assertEqual(review.comment, "Updated feedback.")
        self.assertEqual(
            Notification.objects.filter(
                user=self.provider_user,
                booking=self.completed_booking,
                notification_type="review",
            ).count(),
            1,
        )

    def test_customer_cannot_review_another_customers_booking(self):
        other_user = User.objects.create_user(
            username="other-review-customer",
            password="test-password",
        )
        other_customer = Profile.objects.create(
            user=other_user,
            role="customer",
            full_name="Other Customer",
        )
        other_booking = self.make_booking(other_customer, "completed")
        self.client.force_login(self.customer_user)

        response = self.client.post(
            reverse(
                "accounts:customer:reviews:booking_review",
                args=[other_booking.id],
            ),
            {"rating": "5", "comment": "Not mine."},
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(Review.objects.filter(booking=other_booking).exists())

    def test_only_completed_bookings_can_be_reviewed(self):
        pending_booking = self.make_booking(self.customer, "pending")
        self.client.force_login(self.customer_user)

        response = self.client.get(
            reverse(
                "accounts:customer:reviews:booking_review",
                args=[pending_booking.id],
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_rating_outside_one_to_five_is_rejected(self):
        self.client.force_login(self.customer_user)

        response = self.client.post(
            self.review_url,
            {"rating": "6", "comment": "Invalid rating."},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Review.objects.filter(booking=self.completed_booking).exists())

    def test_provider_cannot_access_customer_reviews(self):
        self.client.force_login(self.provider_user)

        response = self.client.get(self.reviews_url)

        self.assertEqual(response.status_code, 404)
