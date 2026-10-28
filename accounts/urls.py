
from django.urls import path
from . import views

urlpatterns = [
    # Home page
    path("", views.home, name="home"),

    # Login and registration
    path("login/", views.login_view, name="login"),
    path("register/", views.register_view, name="register"),
    path(
        "check-phone/",
        views.check_phone_availability,
        name="check_phone_availability",
    ),
    path("logout/", views.logout_view, name="logout"),

    # Email verification
    path("verify-email/", views.verify_email, name="verify_email"),
    path(
        "resend-email-otp/",
        views.resend_email_otp,
        name="resend_email_otp",
    ),

    # Customer dashboard
    path(
        "customer/dashboard/",
        views.customer_dashboard,
        name="customer_dashboard",
    ),

    # Customer profile
    path(
        "customer/profile/",
        views.customer_profile,
        name="customer_profile",
    ),
    path(
        "customer/profile/edit/",
        views.edit_customer_profile,
        name="edit_customer_profile",
    ),

    # Customer booking details
    path(
        "customer/booking/<int:booking_id>/",
        views.customer_booking_details,
        name="customer_booking_details",
    ),

    # Provider dashboard
    path(
        "provider/dashboard/",
        views.provider_dashboard,
        name="provider_dashboard",
    ),

    # Provider services
    path(
        "provider/select-services/",
        views.provider_select_services,
        name="provider_select_services",
    ),
    path(
        "provider/services/",
        views.provider_services,
        name="provider_services",
    ),

    # Provider profile
    path(
        "provider/profile/",
        views.provider_profile,
        name="provider_profile",
    ),
    path(
        "provider/profile/edit/",
        views.edit_provider_profile,
        name="edit_provider_profile",
    ),

    # Provider booking actions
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

    # Admin dashboard
    path(
        "admin-dashboard/",
        views.admin_dashboard,
        name="admin_dashboard",
    ),
    path(
        "admin-dashboard/users/",
        views.admin_users,
        name="admin_users",
    ),
    path(
        "admin-dashboard/users/<int:user_id>/",
        views.admin_user_detail,
        name="admin_user_detail",
    ),

# Admin providers
path(
    "admin-dashboard/providers/",
    views.admin_providers,
    name="admin_providers",
),


path(
    "admin-dashboard/booking-history/",
    views.admin_booking_history,
    name="admin_booking_history",
),


]
