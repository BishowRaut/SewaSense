from django.urls import path

from . import views


app_name = "admin_dashboard"

urlpatterns = [
    path("admin-dashboard/", views.admin_dashboard, name="dashboard"),
    path("admin-dashboard/users/", views.admin_users, name="users"),
    path(
        "admin-dashboard/users/<int:user_id>/",
        views.admin_user_detail,
        name="user_detail",
    ),
    path(
        "admin-dashboard/providers/",
        views.admin_providers,
        name="providers",
    ),
    path(
        "admin-dashboard/booking-history/",
        views.admin_booking_history,
        name="booking_history",
    ),
]
