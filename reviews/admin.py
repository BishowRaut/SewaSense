from django.contrib import admin
from .models import Review


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):

    list_display = (
        'customer',
        'provider',
        'booking',
        'rating',
        'created_at',
    )

    list_filter = (
        'rating',
        'created_at',
    )

    search_fields = (
        'customer__user__username',
        'provider__user__username',
        'comment',
    )

    ordering = (
        '-created_at',
    )

    def has_delete_permission(self, request, obj=None):
        return False