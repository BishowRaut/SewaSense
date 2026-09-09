from django.urls import path
from . import views

from .views import (
    login_view,
    home,
    register_view,
    customer_dashboard,
    provider_dashboard,
    admin_dashboard,
    customer_profile,
    provider_profile,
    edit_customer_profile,
     admin_users,
    admin_user_detail,
    logout
     
)

urlpatterns = [

    # Public Home Page
    path('', home, name='home'),

    # Authentication
    path('login/', login_view, name='login'),
    path('register/', register_view, name='register'),

    # Customer Dashboard
    path(
        'customer/dashboard/',
        customer_dashboard,
        name='customer_dashboard'
    ),

    # Provider Dashboard
    path(
        'provider/dashboard/',
        provider_dashboard,
        name='provider_dashboard'
    ),
        # Accept Booking
    path(
    'provider/booking/<int:booking_id>/accept/',
    views.accept_booking,
    name='accept_booking'
),
# Decline_booking
path(
    'provider/booking/<int:booking_id>/decline/',
    views.decline_booking,
    name='decline_booking'
),

# start_booking
path(
    'provider/booking/<int:booking_id>/start/',
    views.start_booking,
    name='start_booking'
),

path(
    'provider/booking/<int:booking_id>/complete/',
    views.complete_booking,
    name='complete_booking'
),

    # Admin Dashboard
    path(
        'admin-dashboard/',
        admin_dashboard,
        name='admin_dashboard'
    ),

    # Customer Profile
    path(
        'customer/profile/',
          customer_profile,
        name='customer_profile'
),
# Edit Customer Profile
path(
    'customer/profile/edit/',
    edit_customer_profile,
    name='edit_customer_profile'
),

   # Provider Profile
    path(
        'provider/profile/',
          provider_profile,
        name='provider_profile'
),


path(
    'admin-dashboard/users/',
    admin_users,
    name='admin_users'
),

path(
    'admin-dashboard/users/<int:user_id>/',
    admin_user_detail,
    name='admin_user_detail'
),

path(
    'logout/',
    views.logout_view,
    name='logout'
),
]
