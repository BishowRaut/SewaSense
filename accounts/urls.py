from django.urls import path

from .views import (
    login_view,
    home,
    register_view,
    customer_dashboard,
    provider_dashboard,
    admin_dashboard,
    customer_profile,
    provider_profile,
    edit_customer_profile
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
]
