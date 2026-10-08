from difflib import SequenceMatcher

from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render, redirect

from .models import Service, ProviderAvailability
from accounts.models import Profile
from bookings.models import Booking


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

    if request.method == 'POST':

        booking_type = request.POST.get('booking_type')
        booking_date = request.POST.get('booking_date')
        booking_time = request.POST.get('booking_time')
        service_address = request.POST.get('service_address')
        notes = request.POST.get('notes', '').strip()

        Booking.objects.create(
            customer=request.user.profile,
            provider=provider,
            service=service,
            booking_type=booking_type,
            booking_date=booking_date,
            booking_time=booking_time,
            service_address=service_address,
            notes=notes,
            status='pending',
        )

        return redirect('customer_dashboard')

    return render(
        request,
        'bookings/booking_form.html',
        {
            'service': service,
            'provider': provider,
        }
    )


@login_required
def provider_availability(request):

    # Only providers can access this page
    if request.user.profile.role != 'provider':
        return redirect('home')

    provider = request.user.profile

    if request.method == 'POST':

        for day in range(7):

            is_available = request.POST.get(
                f'is_available_{day}'
            ) == 'on'

            start_time = request.POST.get(
                f'start_time_{day}'
            )

            end_time = request.POST.get(
                f'end_time_{day}'
            )

            # Remove availability when the provider
            # disables that day.
            if not is_available:

                ProviderAvailability.objects.filter(
                    provider=provider,
                    day_of_week=day
                ).delete()

                continue

            # Do not save incomplete schedules.
            if not start_time or not end_time:
                continue

            # Create or update the day's schedule.
            ProviderAvailability.objects.update_or_create(
                provider=provider,
                day_of_week=day,
                defaults={
                    'start_time': start_time,
                    'end_time': end_time,
                    'is_available': True,
                }
            )

        return redirect('provider_availability')

    # Get existing availability for this provider.
    availability = ProviderAvailability.objects.filter(
        provider=provider
    ).order_by('day_of_week')

    availability_by_day = {
        item.day_of_week: item
        for item in availability
    }

    # Prepare all seven days for the template.
    schedule = []

    for day_number, day_name in ProviderAvailability.DAY_CHOICES:

        schedule.append({
            'day_number': day_number,
            'day_name': day_name,
            'availability': availability_by_day.get(day_number),
        })

    return render(
        request,
        'services/provider_availability.html',
        {
            'schedule': schedule,
        }
    )