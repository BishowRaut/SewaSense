from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render

from .models import Service
from accounts.models import Profile

@login_required
def service_list(request):

    services = Service.objects.filter(
        is_active=True
    ).select_related(
        'category'
    )

    return render(
        request,
        'services/service_list.html',
        {
            'services': services
        }
    )

@login_required
def service_detail(request, service_id):

    service = get_object_or_404(
        Service,
        id=service_id,
        is_active=True
    )

    return render(
        request,
        'services/service_detail.html',
        {
            'service': service
        }
    )

@login_required
def provider_list(request, service_id):

    service = get_object_or_404(
        Service,
        id=service_id,
        is_active=True
    )

    providers = Profile.objects.filter(
        role='provider',
        provider_services__service=service,
        provider_services__is_active=True
    ).distinct()

    return render(
        request,
        'services/provider_list.html',
        {
            'service': service,
            'providers': providers
        }
    )