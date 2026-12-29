from django import forms
from django.contrib import admin

from .models import Booking, PriceOffer, Message, Notification, Payment


class BookingAdminForm(forms.ModelForm):

    class Meta:
        model = Booking
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['customer'].queryset = (
            self.fields['customer'].queryset.filter(
                role='customer'
            )
        )

        self.fields['provider'].queryset = (
            self.fields['provider'].queryset.filter(
                role='provider'
            )
        )


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):

    form = BookingAdminForm

    list_display = (
        'id',
        'customer',
        'provider',
        'service',
        'booking_type',
        'status',
        'final_price',
        'booking_date',
        'booking_time',
    )

    list_filter = (
        'booking_type',
        'status',
        'booking_date',
    )

    search_fields = (
        'customer__user__username',
        'provider__user__username',
        'service__name',
        'service_address',
    )

    ordering = (
        '-created_at',
    )

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PriceOffer)
class PriceOfferAdmin(admin.ModelAdmin):

    list_display = (
        'id',
        'booking',
        'offered_by',
        'offered_price',
        'offer_status',
        'created_at',
    )

    list_filter = (
        'offer_status',
        'created_at',
    )

    search_fields = (
        'offered_by__user__username',
    )

    ordering = (
        '-created_at',
    )


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):

    list_display = (
        'id',
        'booking',
        'sender',
        'receiver',
        'message',
        'is_read',
        'created_at',
    )

    search_fields = (
        'sender__user__username',
        'receiver__user__username',
        'message',
    )

    ordering = (
        '-created_at',
    )


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):

    list_display = (
        'id',
        'user',
        'booking',
        'notification_type',
        'is_read',
        'created_at',
    )

    list_filter = (
        'notification_type',
        'is_read',
        'created_at',
    )

    search_fields = (
        'user__username',
        'message',
    )

    ordering = (
        '-created_at',
    )


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):

    list_display = (
        'id',
        'booking',
        'amount',
        'payment_method',
        'payment_status',
        'transaction_reference',
        'payment_date',
    )

    list_filter = (
        'payment_method',
        'payment_status',
        'payment_date',
    )

    search_fields = (
        'transaction_reference',
    )

    ordering = (
        '-created_at',
    )

    def has_delete_permission(self, request, obj=None):
        return False