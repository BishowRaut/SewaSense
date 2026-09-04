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
    )

    list_filter = (
        'role',
        'city',
    )

    search_fields = (
        'user__username',
        'user__email',
        'full_name',
        'phone',
    )

    def username(self, obj):
        return obj.user.username

    username.short_description = 'Username'