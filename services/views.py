from difflib import SequenceMatcher

from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render

from .models import Service
from accounts.models import Profile


def similarity(value1, value2):
    return SequenceMatcher(
        None,
        value1.lower(),
        value2.lower()
    ).ratio()


def service_matches(service, query):

    query_words = query.lower().split()

    searchable_words = []

    # Service name
    searchable_words.extend(
        service.name.lower().split()
    )

    # Service description
    if service.description:
        searchable_words.extend(
            service.description.lower().split()
        )

    # Category name
    if service.category:
        searchable_words.extend(
            service.category.name.lower().split()
        )

    for query_word in query_words:

        matched = False

        for searchable_word in searchable_words:

            # Exact match
            if query_word == searchable_word:
                matched = True
                break

            # Prefix match
            if searchable_word.startswith(query_word):
                matched = True
                break

            # Small spelling mistake
            if similarity(query_word, searchable_word) >= 0.60:
                matched = True
                break

        if not matched:
            return False

    return True


@login_required
def service_list(request):

    query = request.GET.get('q', '').strip()

    all_services = Service.objects.filter(
        is_active=True
    ).select_related('category')

    if query:

        services = [
            service
            for service in all_services
            if service_matches(service, query)
        ]

    else:

        services = all_services

    return render(
        request,
        'services/service_list.html',
        {
            'services': services,
            'query': query,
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


@login_required
def booking_form(request, service_id, provider_id):

    service = get_object_or_404(
        Service,
        id=service_id,
        is_active=True
    )

    provider = get_object_or_404(
        Profile,
        id=provider_id,
        role='provider',
        provider_services__service=service,
        provider_services__is_active=True
    )

    return render(
        request,
        'bookings/booking_form.html',
        {
            'service': service,
            'provider': provider,
        }
    )