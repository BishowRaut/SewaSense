from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


class Profile(models.Model):

    ROLE_CHOICES = [
        ('customer', 'Customer'),
        ('provider', 'Provider'),
    ]

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE
    )

    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES
    )

    full_name = models.CharField(
        max_length=100,
        blank=True
    )

    business_name = models.CharField(max_length=120, blank=True)

    professional_description = models.TextField(blank=True)

    experience_years = models.PositiveSmallIntegerField(default=0)

    skills = models.TextField(blank=True)

    profile_photo = models.ImageField(
        upload_to='profile_photos/',
        blank=True,
        null=True
    )

    phone = models.CharField(
        max_length=15,
        blank=True
    )

    address = models.CharField(
        max_length=255,
        blank=True
    )

    city = models.CharField(
        max_length=100,
        blank=True
    )

    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        blank=True,
        null=True
    )

    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        blank=True,
        null=True
    )

    is_online = models.BooleanField(
        default=False
    )

    urgent_service_enabled = models.BooleanField(
        default=False
    )

    notify_bookings = models.BooleanField(default=True)

    notify_messages = models.BooleanField(default=True)

    notify_reviews = models.BooleanField(default=True)

    notify_payments = models.BooleanField(default=True)

    notify_account = models.BooleanField(default=True)

    created_at = models.DateTimeField(
        default=timezone.now
    )

    def __str__(self):
        return self.user.username


class EmailVerification(models.Model):

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE
    )

    otp_hash = models.CharField(
        max_length=128
    )

    expires_at = models.DateTimeField()

    attempts = models.PositiveIntegerField(
        default=0
    )

    created_at = models.DateTimeField(
        default=timezone.now
    )

    def __str__(self):
        return f"Email verification - {self.user.username}"


class EmailChangeVerification(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="email_change_verification",
    )
    pending_email = models.EmailField()
    otp_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"Email change verification - {self.user.username}"