from django.urls import path

from . import views


app_name = 'payments'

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

    path(
        'payment/<int:booking_id>/success/',
        views.payment_success,
        name='payment_success'
    ),

    path(
        'payment/<int:booking_id>/failure/',
        views.payment_failure,
        name='payment_failure'
    ),
]