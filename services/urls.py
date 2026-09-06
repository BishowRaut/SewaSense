from django.urls import path

from .views import service_list, service_detail,provider_list


urlpatterns = [
    path('', service_list, name='service_list'),
     path('<int:service_id>/', service_detail, name='service_detail'),
        path(
        '<int:service_id>/providers/',
        provider_list,
        name='provider_list'
    ),
] 