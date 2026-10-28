
from difflib import SequenceMatcher
from datetime import date, time
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404, render, redirect

from accounts.models import Profile
from bookings.models import Booking, PriceOffer
from .models import Service, ProviderService, ProviderAvailability


# =========================================================
# SERVICE SEARCH HELPERS
# =========================================================

def similarity(value1, value2):
    return SequenceMatcher(
        None,
        value1.lower(),
        value2.lower(),
    ).ratio()


def service_matches(service, query):
    return (
        similarity(service.name, query) >= 0.4
        or query.lower() in service.name.lower()
        or query.lower() in service.description.lower()
        or similarity(service.category.name, query) >= 0.4
    )


# =========================================================
# SERVICE LIST
# =========================================================

def service_list(request):
    query = request.GET.get("q", "").strip()

    services = Service.objects.filter(
        is_active=True,
        category__is_active=True,
    ).select_related("category")

    if query:
        matched_ids = [
            service.id
            for service in services
            if service_matches(service, query)
        ]

        services = services.filter(id__in=matched_ids)

    return render(
        request,
        "services/service_list.html",
        {
            "services": services,
            "query": query,
        },
    )


# =========================================================
# SERVICE DETAILS
# =========================================================

def service_detail(request, service_id):
    service = get_object_or_404(
        Service.objects.select_related("category"),
        id=service_id,
        is_active=True,
        category__is_active=True,
    )

    return render(
        request,
        "services/service_detail.html",
        {"service": service},
    )


# =========================================================
# PROVIDER LIST WITH SEARCH, RATINGS AND FILTERS
# =========================================================

def provider_list(request, service_id):
    service = get_object_or_404(
        Service.objects.select_related("category"),
        id=service_id,
        is_active=True,
        category__is_active=True,
    )

    query = request.GET.get("q", "").strip()
    city = request.GET.get("city", "").strip()
    minimum_rating = request.GET.get("rating", "").strip()
    sort = request.GET.get("sort", "recommended")
    urgent = request.GET.get("type", "normal") == "urgent"

    providers = (
        Profile.objects.filter(
            role="provider",
            provider_services__service=service,
            provider_services__is_active=True,
            user__is_active=True,
        )
        .annotate(
            average_rating=Avg("reviews_received__rating"),
            review_count=Count(
                "reviews_received",
                distinct=True,
            ),
        )
        .distinct()
    )

    # Search by provider name, city, address, or username.
    if query:
        providers = providers.filter(
            Q(full_name__icontains=query)
            | Q(city__icontains=query)
            | Q(address__icontains=query)
            | Q(user__username__icontains=query)
        )

    # Filter by city.
    if city:
        providers = providers.filter(city__icontains=city)

    # Filter by minimum rating.
    if minimum_rating:
        try:
            rating_value = float(minimum_rating)

            if 0 <= rating_value <= 5:
                providers = providers.filter(
                    average_rating__gte=rating_value
                )
            else:
                minimum_rating = ""

        except (ValueError, TypeError):
            minimum_rating = ""

    # Filter urgent-service providers.
    if urgent:
        providers = providers.filter(
            is_online=True,
            urgent_service_enabled=True,
            latitude__isnull=False,
            longitude__isnull=False,
        )

    # Sort results.
    if sort == "rating":
        providers = providers.order_by(
            "-average_rating",
            "-review_count",
            "full_name",
        )
    elif sort == "online":
        providers = providers.order_by(
            "-is_online",
            "full_name",
        )
    else:
        providers = providers.order_by(
            "-is_online",
            "-average_rating",
            "full_name",
        )

    return render(
        request,
        "services/provider_list.html",
        {
            "service": service,
            "providers": providers,
            "query": query,
            "city": city,
            "minimum_rating": minimum_rating,
            "sort": sort,
            "urgent": urgent,
        },
    )


# =========================================================
# BOOKING FORM
# =========================================================

@login_required
def booking_form(request, service_id, provider_id):
    service = get_object_or_404(
        Service,
        id=service_id,
        is_active=True,
        category__is_active=True,
    )

    provider = get_object_or_404(
        Profile.objects.select_related("user"),
        id=provider_id,
        role="provider",
        user__is_active=True,
        provider_services__service=service,
        provider_services__is_active=True,
    )

    provider_service = get_object_or_404(
        ProviderService,
        provider=provider,
        service=service,
        is_active=True,
    )

    customer = Profile.objects.filter(
        user=request.user,
        role="customer",
    ).first()

    if customer is None:
        messages.error(
            request,
            "Please use a customer account to book a service.",
        )
        return redirect("login")

    if request.method == "POST":
        booking_type = request.POST.get("booking_type", "normal")
        booking_date = request.POST.get("booking_date")
        booking_time = request.POST.get("booking_time")
        address = request.POST.get("address", "").strip()
        notes = request.POST.get("notes", "").strip()
        offered_price_raw = request.POST.get("offered_price", "").strip()

        if booking_type not in ("normal", "urgent"):
            messages.error(request, "Invalid booking type.")
            return redirect(
                "booking_form",
                service_id=service.id,
                provider_id=provider.id,
            )

        if not booking_date or not booking_time or not address:
            messages.error(
                request,
                "Please provide the booking date, time, and address.",
            )

        elif booking_type == "urgent" and (
            not provider.is_online
            or not provider.urgent_service_enabled
        ):
            messages.error(
                request,
                "This provider is not available for urgent bookings.",
            )

        elif (
            provider_service.minimum_price is None
            or provider_service.starting_price is None
            or provider_service.maximum_price is None
        ):
            messages.error(
                request,
                "This provider has not configured a complete price range yet.",
            )

        else:
            try:
                offered_price = Decimal(offered_price_raw)
            except (InvalidOperation, ValueError):
                offered_price = None

            if (
                offered_price is None
                or not offered_price.is_finite()
                or offered_price <= 0
            ):
                messages.error(
                    request,
                    "Please enter a valid price offer.",
                )

            elif not (
                provider_service.minimum_price
                <= offered_price
                <= provider_service.maximum_price
            ):
                messages.error(
                    request,
                    f"Your offer must be between NPR "
                    f"{provider_service.minimum_price} and "
                    f"NPR {provider_service.maximum_price}.",
                )

            else:
                booking = Booking.objects.create(
                    customer=customer,
                    provider=provider,
                    service=service,
                    booking_type=booking_type,
                    booking_date=booking_date,
                    booking_time=booking_time,
                    service_address=address,
                    notes=notes,
                    status="pending",
                    final_price=None,
                )

                PriceOffer.objects.create(
                    booking=booking,
                    offered_by=customer,
                    offered_price=offered_price,
                    offer_status="pending",
                )

                messages.success(
                    request,
                    "Your booking request and price offer have been submitted.",
                )
                return redirect("customer_dashboard")

    return render(
        request,
        "services/booking_form.html",
        {
            "service": service,
            "provider": provider,
            "provider_service": provider_service,
        },
    )



@login_required
def customer_my_bookings(request):
    try:
        customer = Profile.objects.get(user=request.user)
    except Profile.DoesNotExist:
        return redirect("home")

    if customer.role != "customer":
        return redirect("home")

    bookings = (
        Booking.objects
        .filter(customer=customer)
        .select_related("service", "provider__user")
        .order_by("-created_at")
    )

    return render(
        request,
        "accounts/customer/my_bookings.html",
        {
            "customer": customer,
            "bookings": bookings,
        },
    )
# =========================================================
# PROVIDER AVAILABILITY
# =========================================================

@login_required
def provider_availability(request):
    provider = get_object_or_404(
        Profile,
        user=request.user,
        role="provider",
    )

    if request.method == "POST":
        day_of_week = request.POST.get("day_of_week", "")

        if day_of_week not in ("0", "1", "2", "3", "4", "5", "6"):
            messages.error(
                request,
                "Please select a valid day.",
            )
        elif request.POST.get("delete") == "1":
            ProviderAvailability.objects.filter(
                provider=provider,
                day_of_week=int(day_of_week),
            ).delete()

            messages.success(
                request,
                "Availability removed successfully.",
            )
        else:
            start_time = request.POST.get("start_time", "")
            end_time = request.POST.get("end_time", "")
            is_available = (
                request.POST.get("is_available") == "on"
            )

            if not start_time or not end_time:
                messages.error(
                    request,
                    "Please enter both start and end times.",
                )
            elif start_time >= end_time:
                messages.error(
                    request,
                    "End time must be later than start time.",
                )
            else:
                ProviderAvailability.objects.update_or_create(
                    provider=provider,
                    day_of_week=int(day_of_week),
                    defaults={
                        "start_time": start_time,
                        "end_time": end_time,
                        "is_available": is_available,
                    },
                )

                messages.success(
                    request,
                    "Availability saved successfully.",
                )

    availability = ProviderAvailability.objects.filter(
        provider=provider,
    ).order_by("day_of_week")

    return render(
        request,
        "services/provider_availability.html",
        {
            "provider": provider,
            "availability": availability,
        },
    )
