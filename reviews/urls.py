from django.urls import path

from . import views


app_name = "reviews"

urlpatterns = [
    path("", views.customer_reviews, name="my_reviews"),
    path(
        "booking/<int:booking_id>/",
        views.booking_review,
        name="booking_review",
    ),
]
