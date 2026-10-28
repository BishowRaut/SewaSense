from django.contrib import admin
from .models import Profile


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):

    list_display = (
        'username',
        'role',
        'full_name',
        'phone',
        'city',
        'is_online',
        'urgent_service_enabled',
        'created_at',
    )

    list_filter = (
        'role',
        'city',
        'is_online',
        'urgent_service_enabled',
    )

    search_fields = (
        'user__username',
        'user__email',
        'full_name',
        'phone',
    )

    ordering = (
        '-created_at',
    )

    def username(self, obj):
        return obj.user.username

    username.short_description = 'Username'