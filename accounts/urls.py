from django.urls import path
from .views import login_view, home, register_view


urlpatterns = [
    path('login/', login_view, name='login'),
    path('home/', home, name='home'),
    path('register/', register_view, name='register'),
]