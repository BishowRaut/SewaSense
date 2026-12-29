
from django.urls import path
from django.views.generic import RedirectView

from . import views
from .views import (
    service_list,
    service_detail,
    provider_list,
    booking_form,
    available_time_slots,
)


app_name = "services"

urlpatterns = [

    # Service location geocoding
    path(
        'location/search/',
        views.location_search,
        name='location_search'
    ),
    path(
        'location/reverse/',
        views.location_reverse,
        name='location_reverse'
    ),

    # Service list
    path(
        '',
        service_list,
        name='list'
    ),

    # Service details
    path(
        '<int:service_id>/',
        service_detail,
        name='detail'
    ),

    # Providers offering a service
    path(
        '<int:service_id>/providers/',
        provider_list,
        name='providers'
    ),

    # Customer booking form
    path(
        '<int:service_id>/providers/<int:provider_id>/book/',
        booking_form,
        name='booking_form'
    ),

    # Keep existing bookmarks working as bookings move to the customer area.
    path(
        'customer/bookings/',
        RedirectView.as_view(
            pattern_name='accounts:customer:bookings',
            permanent=False,
            query_string=True,
        ),
        name='legacy_customer_bookings',
    ),

    # Keep existing provider availability bookmarks working.
    path(
        'provider/availability/',
        RedirectView.as_view(
            pattern_name='accounts:provider:availability',
            permanent=False,
            query_string=True,
        ),
        name='legacy_provider_availability',
    ),

    # Available booking time slots
    path(
        'provider/<int:provider_id>/available-slots/',
        available_time_slots,
        name='available_time_slots'
    ),

]
