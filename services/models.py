from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


class ServiceCategory(models.Model):

    name = models.CharField(
        max_length=100
    )

    description = models.TextField(
        blank=True
    )

    image = models.ImageField(
        upload_to='service_categories/',
        blank=True,
        null=True
    )

    is_active = models.BooleanField(
        default=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return self.name


class Service(models.Model):

    category = models.ForeignKey(
        ServiceCategory,
        on_delete=models.PROTECT,
        related_name='services'
    )

    name = models.CharField(
        max_length=100
    )

    description = models.TextField(
        blank=True
    )

    starting_price = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    minimum_charge = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    is_active = models.BooleanField(
        default=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return self.name


class ProviderService(models.Model):

    provider = models.ForeignKey(
        'accounts.Profile',
        on_delete=models.CASCADE,
        related_name='provider_services'
    )

    service = models.ForeignKey(
        Service,
        on_delete=models.CASCADE,
        related_name='provider_services'
    )

    # Provider's pricing range for this service
    minimum_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Minimum price the provider will accept."
    )

    starting_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Typical starting price shown to customers."
    )

    maximum_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Maximum estimated price for this service."
    )

    duration_minutes = models.PositiveSmallIntegerField(
        default=60,
        validators=[MinValueValidator(1)],
        help_text="Service duration in minutes."
    )

    preparation_buffer_minutes = models.PositiveSmallIntegerField(
        default=0,
        help_text="Extra minutes to reserve after the service."
    )

    is_active = models.BooleanField(
        default=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['provider', 'service'],
                name='unique_provider_service'
            )
        ]

    def __str__(self):
        return f"{self.provider.full_name} - {self.service.name}"



class ProviderAvailability(models.Model):

    DAY_CHOICES = [
        (0, 'Monday'),
        (1, 'Tuesday'),
        (2, 'Wednesday'),
        (3, 'Thursday'),
        (4, 'Friday'),
        (5, 'Saturday'),
        (6, 'Sunday'),
    ]

    provider = models.ForeignKey(
        'accounts.Profile',
        on_delete=models.CASCADE,
        related_name='availability'
    )

    day_of_week = models.IntegerField(
        choices=DAY_CHOICES
    )

    start_time = models.TimeField()

    end_time = models.TimeField()

    break_start_time = models.TimeField(
        blank=True,
        null=True,
    )

    break_end_time = models.TimeField(
        blank=True,
        null=True,
    )

    is_available = models.BooleanField(
        default=True
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['provider', 'day_of_week'],
                name='unique_provider_day'
            ),
            models.CheckConstraint(
                condition=models.Q(start_time__lt=models.F("end_time")),
                name="valid_provider_availability_hours",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        break_start_time__isnull=True,
                        break_end_time__isnull=True,
                    )
                    | models.Q(
                        break_start_time__isnull=False,
                        break_end_time__isnull=False,
                        break_start_time__gte=models.F("start_time"),
                        break_start_time__lt=models.F("break_end_time"),
                        break_end_time__lte=models.F("end_time"),
                    )
                ),
                name="valid_provider_availability_break",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            errors["end_time"] = "Closing time must be later than start time."
        if (self.break_start_time is None) != (self.break_end_time is None):
            errors["break_end_time"] = "Enter both break start and end times."
        elif self.break_start_time and self.break_end_time:
            if self.break_start_time >= self.break_end_time:
                errors["break_end_time"] = "Break end must follow break start."
            elif (
                self.start_time
                and self.end_time
                and not (
                    self.start_time
                    <= self.break_start_time
                    < self.break_end_time
                    <= self.end_time
                )
            ):
                errors["break_start_time"] = (
                    "Break times must fall within working hours."
                )
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.provider.full_name} - {self.get_day_of_week_display()}"


class ProviderUnavailableDate(models.Model):
    provider = models.ForeignKey(
        'accounts.Profile',
        on_delete=models.CASCADE,
        related_name='unavailable_dates',
    )
    date = models.DateField()
    reason = models.CharField(
        max_length=120,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("date", "id")
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "date"),
                name="unique_provider_unavailable_date",
            ),
        ]

    def __str__(self):
        return f"{self.provider.full_name} unavailable on {self.date}"