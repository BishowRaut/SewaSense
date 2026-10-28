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
        on_delete=models.CASCADE,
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

    is_available = models.BooleanField(
        default=True
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['provider', 'day_of_week'],
                name='unique_provider_day'
            )
        ]

    def __str__(self):
        return f"{self.provider.full_name} - {self.get_day_of_week_display()}"