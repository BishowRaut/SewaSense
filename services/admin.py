
from django.contrib import admin
from .models import (
    ServiceCategory,
    Service,
    ProviderService,
    ProviderAvailability,
    ProviderUnavailableDate,
)


@admin.register(ServiceCategory)
class ServiceCategoryAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name", "description")
    actions = ("archive_categories", "restore_categories")

    @admin.action(description="Archive selected service categories")
    def archive_categories(self, request, queryset):
        count = queryset.update(is_active=False)
        self.message_user(
            request,
            f"{count} service categor{'y' if count == 1 else 'ies'} archived. "
            "Their services are unavailable for new bookings.",
        )

    @admin.action(description="Restore selected service categories")
    def restore_categories(self, request, queryset):
        count = queryset.update(is_active=True)
        self.message_user(
            request,
            f"{count} service categor{'y' if count == 1 else 'ies'} restored.",
        )

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "name",
        "category",
        "starting_price",
        "minimum_charge",
        "is_active",
        "created_at",
    )
    list_filter = ("category", "is_active")
    search_fields = ("name", "description")
    actions = ("archive_services", "restore_services")

    @admin.action(description="Archive selected services")
    def archive_services(self, request, queryset):
        count = queryset.update(is_active=False)
        self.message_user(
            request,
            f"{count} service{'s' if count != 1 else ''} archived. "
            "Existing bookings and provider assignments were preserved.",
        )

    @admin.action(description="Restore selected services")
    def restore_services(self, request, queryset):
        count = queryset.update(is_active=True)
        self.message_user(
            request,
            f"{count} service{'s' if count != 1 else ''} restored.",
        )

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ProviderService)
class ProviderServiceAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "provider",
        "service",
        "minimum_price",
        "starting_price",
        "maximum_price",
        "duration_minutes",
        "preparation_buffer_minutes",
        "is_active",
        "created_at",
    )
    list_filter = ("is_active", "service__category")
    search_fields = (
        "provider__user__username",
        "provider__full_name",
        "service__name",
    )
    list_editable = (
        "minimum_price",
        "starting_price",
        "maximum_price",
        "duration_minutes",
        "preparation_buffer_minutes",
        "is_active",
    )


@admin.register(ProviderAvailability)
class ProviderAvailabilityAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "provider",
        "day_of_week",
        "start_time",
        "break_start_time",
        "break_end_time",
        "end_time",
        "is_available",
    )
    list_filter = ("day_of_week", "is_available")
    search_fields = (
        "provider__user__username",
        "provider__full_name",
    )


@admin.register(ProviderUnavailableDate)
class ProviderUnavailableDateAdmin(admin.ModelAdmin):
    list_display = ("provider", "date", "reason", "created_at")
    list_filter = ("date",)
    search_fields = ("provider__user__username", "provider__full_name", "reason")
