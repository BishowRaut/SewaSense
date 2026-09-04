from django.urls import path

from .views import (
    login_view,
    home,
    register_view,
    customer_dashboard,
    provider_dashboard,
    admin_dashboard,
    profile_view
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
         profile_view,
        name='profile'
),

   # Provider Profile
    path(
        'provider/profile/',
         profile_view,
        name='profile'
),
]
