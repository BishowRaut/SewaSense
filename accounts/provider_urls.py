from django.urls import path

from services.views import provider_availability

from . import views


app_name = "provider"

urlpatterns = [
    path("provider/dashboard/", views.provider_dashboard, name="dashboard"),
    path("provider/bookings/", views.provider_bookings, name="bookings"),
    path(
        "provider/bookings/<int:booking_id>/",
        views.provider_booking_details,
        name="booking_details",
    ),
    path(
        "provider/select-services/",
        views.provider_select_services,
        name="select_services",
    ),
    path("provider/services/", views.provider_services, name="services"),
    path("provider/availability/", provider_availability, name="availability"),
    path("provider/profile/", views.provider_profile, name="profile"),
    path("provider/settings/", views.provider_settings, name="settings"),
    path(
        "provider/settings/email/",
        views.provider_email_update,
        name="email_update",
    ),
    path(
        "provider/settings/email/verify/",
        views.provider_verify_email_change,
        name="verify_email_change",
    ),
    path(
        "provider/settings/password/",
        views.provider_change_password,
        name="change_password",
    ),
    path("provider/messages/", views.provider_messages, name="messages"),
    path("provider/earnings/", views.provider_earnings, name="earnings"),
    path("provider/reviews/", views.provider_reviews, name="reviews"),
    path(
        "provider/notifications/",
        views.provider_notifications,
        name="notifications",
    ),
    path(
        "provider/profile/edit/",
        views.edit_provider_profile,
        name="edit_profile",
    ),
    path(
        "provider/booking/<int:booking_id>/accept/",
        views.accept_booking,
        name="accept_booking",
    ),
    path(
        "provider/booking/<int:booking_id>/decline/",
        views.decline_booking,
        name="decline_booking",
    ),
    path(
        "provider/booking/<int:booking_id>/start/",
        views.start_booking,
        name="start_booking",
    ),
    path(
        "provider/booking/<int:booking_id>/complete/",
        views.complete_booking,
        name="complete_booking",
    ),
]
