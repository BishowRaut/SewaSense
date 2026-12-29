from django.urls import path

from . import views


app_name = "public"

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.login_view, name="login"),
    path("register/", views.register_view, name="register"),
    path(
        "check-phone/",
        views.check_phone_availability,
        name="check_phone_availability",
    ),
    path("logout/", views.logout_view, name="logout"),
    path("verify-email/", views.verify_email, name="verify_email"),
    path(
        "resend-email-otp/",
        views.resend_email_otp,
        name="resend_email_otp",
    ),
]
