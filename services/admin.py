
from django.contrib import admin
from .models import (
    ServiceCategory,
    Service,
    ProviderService,
    ProviderAvailability,
)


@admin.register(ServiceCategory)
class ServiceCategoryAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("name", "description")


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


@admin.register(ProviderService)
class ProviderServiceAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "provider",
        "service",
        "minimum_price",
        "starting_price",
        "maximum_price",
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
        "is_active",
    )


@admin.register(ProviderAvailability)
class ProviderAvailabilityAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "provider",
        "day_of_week",
        "start_time",
        "end_time",
        "is_available",
    )
    list_filter = ("day_of_week", "is_available")
    search_fields = (
        "provider__user__username",
        "provider__full_name",
    )
