from django.urls import path
from .views import login_view, home, register_view,provider_dashboard, customer_dashboard,admin_dashboard


urlpatterns = [
    path('login/', login_view, name='login'),
    path('home/', home, name='home'),
    path('register/', register_view, name='register'),
    path('customerdashboard/', customer_dashboard, name='customer_dashboard'),
    path('providerdashboard/', provider_dashboard, name='provider_dashboard'),
    path('admindashboard/',admin_dashboard,name='admin_dashboard'),
]