from django.urls import path
from . import views
from .views import (
    service_list,
    service_detail,
    provider_list,
    booking_form,
    provider_availability,
)


urlpatterns = [

    path(
        '',
        service_list,
        name='service_list'
    ),

    path(
        '<int:service_id>/',
        service_detail,
        name='service_detail'
    ),

    path(
        '<int:service_id>/providers/',
        provider_list,
        name='provider_list'
    ),

    path(
        '<int:service_id>/providers/<int:provider_id>/book/',
        booking_form,
        name='booking_form'
    ),
    path(
    "customer/bookings/",
    views.customer_my_bookings,
    name="customer_my_bookings",
),

    path(
        'provider/availability/',
        provider_availability,
        name='provider_availability'
    ),

]