from django.db import models


class Booking(models.Model):

    BOOKING_TYPE_CHOICES = [
        ('normal', 'Normal'),
        ('urgent', 'Urgent'),
    ]

    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('declined', 'Declined'),
        ('confirmed', 'Confirmed'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
        ('expired', 'Expired'),
    ]

    customer = models.ForeignKey(
        'accounts.Profile',
        on_delete=models.PROTECT,
        related_name='customer_bookings'
    )

    provider = models.ForeignKey(
        'accounts.Profile',
        on_delete=models.PROTECT,
        related_name='provider_bookings'
    )

    service = models.ForeignKey(
        'services.Service',
        on_delete=models.PROTECT,
        related_name='bookings'
    )

    booking_type = models.CharField(
        max_length=20,
        choices=BOOKING_TYPE_CHOICES,
        default='normal'
    )

    booking_date = models.DateField()

    booking_time = models.TimeField()

    service_address = models.CharField(
        max_length=255
    )

    service_latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        blank=True,
        null=True
    )

    service_longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        blank=True,
        null=True
    )

    notes = models.TextField(
        blank=True
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending'
    )

    final_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        blank=True,
        null=True
    )

    estimated_arrival_time = models.TimeField(
        blank=True,
        null=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    def __str__(self):
        return f"Booking #{self.id} - {self.service.name}"


class PriceOffer(models.Model):

    OFFER_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
    ]

    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name='price_offers'
    )

    offered_by = models.ForeignKey(
        'accounts.Profile',
        on_delete=models.CASCADE,
        related_name='price_offers_made'
    )

    offered_price = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    offer_status = models.CharField(
        max_length=20,
        choices=OFFER_STATUS_CHOICES,
        default='pending'
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"Offer - Booking #{self.booking.id} - Rs. {self.offered_price}"


class Message(models.Model):

    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name='messages'
    )

    sender = models.ForeignKey(
        'accounts.Profile',
        on_delete=models.CASCADE,
        related_name='messages_sent'
    )

    receiver = models.ForeignKey(
        'accounts.Profile',
        on_delete=models.CASCADE,
        related_name='messages_received'
    )

    message = models.TextField()

    is_read = models.BooleanField(default=False)

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"Message - Booking #{self.booking.id}"
class Notification(models.Model):

    NOTIFICATION_TYPE_CHOICES = [
        ('booking', 'Booking'),
        ('urgent', 'Urgent Service'),
        ('payment', 'Payment'),
        ('review', 'Review'),
        ('account', 'Account'),
        ('offer', 'Price Offer'),
        ('message', 'Message'),
        ('status', 'Booking Status'),
        ('system', 'System'),
    ]

    user = models.ForeignKey(
        'auth.User',
        on_delete=models.CASCADE,
        related_name='notifications'
    )

    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name='notifications',
        blank=True,
        null=True
    )

    notification_type = models.CharField(
        max_length=20,
        choices=NOTIFICATION_TYPE_CHOICES
    )

    message = models.TextField()

    is_read = models.BooleanField(
        default=False
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"{self.user.username} - {self.message[:30]}"
class Payment(models.Model):

    PAYMENT_METHOD_CHOICES = [
        ('esewa', 'eSewa'),
        ('cash', 'Cash'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('successful', 'Successful'),
        ('failed', 'Failed'),
        ('refunded', 'Refunded'),
    ]

    booking = models.OneToOneField(
        Booking,
        on_delete=models.PROTECT,
        related_name='payment'
    )

    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    payment_method = models.CharField(
        max_length=20,
        choices=PAYMENT_METHOD_CHOICES
    )

    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS_CHOICES,
        default='pending'
    )

    transaction_reference = models.CharField(
        max_length=100,
        blank=True
    )

    payment_date = models.DateTimeField(
        blank=True,
        null=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"Payment - Booking #{self.booking.id} - Rs. {self.amount}"