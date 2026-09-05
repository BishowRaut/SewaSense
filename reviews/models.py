from django.db import models

# Create your models here.
class Review(models.Model):

    customer = models.ForeignKey(
        'accounts.Profile',
        on_delete=models.CASCADE,
        related_name='reviews_given'
    )

    provider = models.ForeignKey(
        'accounts.Profile',
        on_delete=models.CASCADE,
        related_name='reviews_received'
    )

    booking = models.OneToOneField(
        'bookings.Booking',
        on_delete=models.CASCADE,
        related_name='review'
    )

    rating = models.PositiveIntegerField()

    comment = models.TextField(
        blank=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"Review - Booking #{self.booking.id} - {self.rating}/5"