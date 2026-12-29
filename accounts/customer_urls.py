from django.urls import include, path

from . import views


app_name = "customer"

urlpatterns = [
    path("customer/dashboard/", views.customer_dashboard, name="dashboard"),
    path("customer/profile/", views.customer_profile, name="profile"),
    path(
        "customer/profile/edit/",
        views.edit_customer_profile,
        name="edit_profile",
    ),
    path(
        "customer/booking/<int:booking_id>/",
        views.customer_booking_details,
        name="booking_details",
    ),
    path("customer/messages/", views.customer_messages, name="messages"),
    path("customer/bookings/", views.customer_my_bookings, name="bookings"),
    path(
        "customer/reviews/",
        include(("reviews.urls", "reviews"), namespace="reviews"),
    ),
]
