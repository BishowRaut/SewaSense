from django.urls import path

from . import views


urlpatterns = [
    path(
        'payment/<int:booking_id>/',
        views.payment_page,
        name='payment_page'
    ),

    path(
        'payment/<int:booking_id>/process/',
        views.process_payment,
        name='process_payment'
    ),
]