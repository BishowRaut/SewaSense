
import json
import logging
import threading
import time as time_module
import urllib.error
import urllib.parse
import urllib.request

from difflib import SequenceMatcher
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.utils import timezone
from django.views.decorators.http import require_GET

from accounts.models import Profile
from bookings.models import Booking, PriceOffer
from bookings.notifications import create_user_notification
from .models import (
    ProviderAvailability,
    ProviderService,
    ProviderUnavailableDate,
    Service,
)


logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org"
NOMINATIM_MIN_INTERVAL = 1.1
NEPAL_TIME_ZONE = ZoneInfo("Asia/Kathmandu")
BOOKING_SLOT_INTERVAL = timedelta(minutes=30)
BOOKING_BLOCKED_STATUSES = (
    "pending",
    "accepted",
    "confirmed",
    "in_progress",
)
DEFAULT_BOOKING_DURATION_MINUTES = 60
DEFAULT_PREPARATION_BUFFER_MINUTES = 0
_nominatim_lock = threading.Lock()
_nominatim_last_request = 0.0


def _nepal_now():
    return timezone.localtime(timezone.now(), NEPAL_TIME_ZONE)


def _booking_slot_options(provider, provider_service, selected_date, now=None):
    if ProviderUnavailableDate.objects.filter(
        provider=provider,
        date=selected_date,
    ).exists():
        return {
            "has_schedule": False,
            "available_slots": [],
            "unavailable_slots": [],
            "message": "Provider is unavailable on this date.",
        }

    availability = ProviderAvailability.objects.filter(
        provider=provider,
        day_of_week=selected_date.weekday(),
        is_available=True,
    ).first()

    if availability is None:
        return {
            "has_schedule": False,
            "available_slots": [],
            "unavailable_slots": [],
            "message": "Provider is not available on this day.",
        }

    local_now = _nepal_now() if now is None else timezone.localtime(
        now,
        NEPAL_TIME_ZONE,
    )
    opening = timezone.make_aware(
        datetime.combine(selected_date, availability.start_time),
        NEPAL_TIME_ZONE,
    )
    closing = timezone.make_aware(
        datetime.combine(selected_date, availability.end_time),
        NEPAL_TIME_ZONE,
    )
    break_start = (
        timezone.make_aware(
            datetime.combine(selected_date, availability.break_start_time),
            NEPAL_TIME_ZONE,
        )
        if availability.break_start_time is not None
        else None
    )
    break_end = (
        timezone.make_aware(
            datetime.combine(selected_date, availability.break_end_time),
            NEPAL_TIME_ZONE,
        )
        if availability.break_end_time is not None
        else None
    )
    candidate_duration = timedelta(
        minutes=provider_service.duration_minutes
        + provider_service.preparation_buffer_minutes
    )

    bookings = list(
        Booking.objects.filter(
            provider=provider,
            booking_date=selected_date,
            status__in=BOOKING_BLOCKED_STATUSES,
        ).select_related("service")
    )
    service_ids = {booking.service_id for booking in bookings}
    service_ids.add(provider_service.service_id)
    service_durations = {
        service_id: (duration, buffer)
        for service_id, duration, buffer in ProviderService.objects.filter(
            provider=provider,
            service_id__in=service_ids,
        ).values_list(
            "service_id",
            "duration_minutes",
            "preparation_buffer_minutes",
        )
    }

    occupied_periods = []
    for booking in bookings:
        duration, buffer = service_durations.get(
            booking.service_id,
            (
                DEFAULT_BOOKING_DURATION_MINUTES,
                DEFAULT_PREPARATION_BUFFER_MINUTES,
            ),
        )
        booking_start = timezone.make_aware(
            datetime.combine(selected_date, booking.booking_time),
            NEPAL_TIME_ZONE,
        )
        booking_end = booking_start + timedelta(minutes=duration + buffer)
        occupied_periods.append((booking_start, booking_end))

    available_slots = []
    unavailable_slots = []
    slot_start = opening
    while slot_start + candidate_duration <= closing:
        is_future = (
            selected_date != local_now.date()
            or slot_start > local_now
        )
        if is_future:
            slot_end = slot_start + candidate_duration
            overlaps_break = (
                break_start is not None
                and break_end is not None
                and slot_start < break_end
                and break_start < slot_end
            )
            overlaps_booking = any(
                slot_start < booking_end and booking_start < slot_end
                for booking_start, booking_end in occupied_periods
            )
            if not overlaps_break:
                target = (
                    unavailable_slots
                    if overlaps_booking
                    else available_slots
                )
                target.append(slot_start.time().strftime("%H:%M"))

        slot_start += BOOKING_SLOT_INTERVAL

    return {
        "has_schedule": True,
        "available_slots": available_slots,
        "unavailable_slots": unavailable_slots,
        "message": (
            "Available time slots."
            if available_slots
            else "No available time."
        ),
    }


def _booking_slot_error(
    provider,
    provider_service,
    selected_date,
    selected_time,
    now=None,
):
    local_now = _nepal_now() if now is None else timezone.localtime(
        now,
        NEPAL_TIME_ZONE,
    )
    slot_options = _booking_slot_options(
        provider,
        provider_service,
        selected_date,
        local_now,
    )

    if not slot_options["has_schedule"]:
        return slot_options["message"]

    slot_start = timezone.make_aware(
        datetime.combine(selected_date, selected_time),
        NEPAL_TIME_ZONE,
    )
    if selected_date == local_now.date() and slot_start <= local_now:
        return "Please select a future time for today."

    if selected_time.strftime("%H:%M") in slot_options["unavailable_slots"]:
        return (
            "This time conflicts with an existing booking. "
            "Please select another time."
        )

    if selected_time.strftime("%H:%M") not in slot_options["available_slots"]:
        return (
            "Please select a time that fits the service duration and "
            "preparation buffer within the provider's working hours."
        )

    return None


def _parse_service_coordinates(latitude_raw, longitude_raw):
    try:
        latitude = Decimal(str(latitude_raw))
        longitude = Decimal(str(longitude_raw))
        if not latitude.is_finite() or not longitude.is_finite():
            return None
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            return None
        return (
            latitude.quantize(
                Decimal("0.000001"),
                rounding=ROUND_HALF_UP,
            ),
            longitude.quantize(
                Decimal("0.000001"),
                rounding=ROUND_HALF_UP,
            ),
        )
    except (InvalidOperation, TypeError, ValueError):
        return None


def _nominatim_json(request, endpoint, params):
    global _nominatim_last_request

    url = (
        f"{NOMINATIM_URL}/{endpoint}?"
        f"{urllib.parse.urlencode(params)}"
    )
    geocoding_request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Referer": request.build_absolute_uri("/"),
            "User-Agent": "SewaSense/1.0 (service location picker)",
        },
        method="GET",
    )

    with _nominatim_lock:
        wait_seconds = NOMINATIM_MIN_INTERVAL - (
            time_module.monotonic() - _nominatim_last_request
        )
        if wait_seconds > 0:
            time_module.sleep(wait_seconds)
        _nominatim_last_request = time_module.monotonic()

        try:
            with urllib.request.urlopen(
                geocoding_request,
                timeout=8,
            ) as response:
                return json.loads(response.read().decode("utf-8"))
        except (
            urllib.error.URLError,
            urllib.error.HTTPError,
            TimeoutError,
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ):
            logger.warning("Nominatim location lookup failed.")
            return None


def _is_location_picker_user(request):
    return Profile.objects.filter(
        user=request.user,
        role__in=("customer", "provider"),
    ).exists()


@login_required
@require_GET
def location_search(request):
    if not _is_location_picker_user(request):
        return JsonResponse(
            {"error": "A customer or provider account is required."},
            status=403,
        )

    query = request.GET.get("q", "").strip()
    if len(query) < 3 or len(query) > 200:
        return JsonResponse(
            {"error": "Enter an address between 3 and 200 characters."},
            status=400,
        )

    results = _nominatim_json(
        request,
        "search",
        {
            "format": "jsonv2",
            "addressdetails": 1,
            "limit": 5,
            "q": query,
        },
    )
    if not isinstance(results, list):
        return JsonResponse(
            {"error": "Address search is temporarily unavailable."},
            status=503,
        )

    locations = []
    for result in results:
        if not isinstance(result, dict):
            continue
        coordinates = _parse_service_coordinates(
            result.get("lat"),
            result.get("lon"),
        )
        address = result.get("display_name")
        if coordinates is None or not isinstance(address, str):
            continue
        locations.append(
            {
                "latitude": str(coordinates[0]),
                "longitude": str(coordinates[1]),
                "address": address,
            }
        )
    return JsonResponse({"results": locations})


@login_required
@require_GET
def location_reverse(request):
    if not _is_location_picker_user(request):
        return JsonResponse(
            {"error": "A customer or provider account is required."},
            status=403,
        )

    coordinates = _parse_service_coordinates(
        request.GET.get("lat"),
        request.GET.get("lon"),
    )
    if coordinates is None:
        return JsonResponse(
            {"error": "Valid latitude and longitude are required."},
            status=400,
        )

    result = _nominatim_json(
        request,
        "reverse",
        {
            "format": "jsonv2",
            "lat": str(coordinates[0]),
            "lon": str(coordinates[1]),
        },
    )
    if not isinstance(result, dict) or not isinstance(
        result.get("display_name"),
        str,
    ):
        return JsonResponse(
            {"error": "No readable address was found for this location."},
            status=404,
        )
    return JsonResponse({"address": result["display_name"]})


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
# PROVIDER LIST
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

    if query:
        providers = providers.filter(
            Q(full_name__icontains=query)
            | Q(city__icontains=query)
            | Q(address__icontains=query)
            | Q(user__username__icontains=query)
        )

    if city:
        providers = providers.filter(city__icontains=city)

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

    if urgent:
        providers = providers.filter(
            is_online=True,
            urgent_service_enabled=True,
            latitude__isnull=False,
            longitude__isnull=False,
        )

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
        return redirect("accounts:public:login")

    base_price = service.starting_price

    min_allowed_price = base_price * Decimal("0.70")
    max_allowed_price = base_price * Decimal("1.30")

    service_coordinates = None
    if request.method == "POST":

        booking_type = request.POST.get("booking_type", "normal")
        booking_date_raw = request.POST.get("booking_date", "")
        booking_time_raw = request.POST.get("booking_time", "")
        address = request.POST.get("address", "").strip()
        latitude_raw = request.POST.get("service_latitude", "").strip()
        longitude_raw = request.POST.get("service_longitude", "").strip()
        if latitude_raw and longitude_raw:
            service_coordinates = _parse_service_coordinates(
                latitude_raw,
                longitude_raw,
            )
        notes = request.POST.get("notes", "").strip()
        offered_price_raw = request.POST.get(
            "offered_price", ""
        ).strip()

        if booking_type not in ("normal", "urgent"):
            messages.error(request, "Invalid booking type.")

        elif not booking_date_raw or not booking_time_raw or not address:
            messages.error(
                request,
                "Please provide the booking date, time, and address.",
            )

        elif len(address) > 255:
            messages.error(
                request,
                "The service address must be 255 characters or fewer.",
            )

        elif not latitude_raw or not longitude_raw:
            messages.error(
                request,
                "Please choose and confirm a service location on the map.",
            )

        elif service_coordinates is None:
            messages.error(
                request,
                "The selected location has invalid coordinates. "
                "Please choose the location again.",
            )

        elif booking_type == "urgent" and (
            not provider.is_online
            or not provider.urgent_service_enabled
        ):
            messages.error(
                request,
                "This provider is not available for urgent bookings.",
            )

        else:
            try:
                selected_date = date.fromisoformat(
                    booking_date_raw
                )
                selected_time = time.fromisoformat(
                    booking_time_raw
                )
            except ValueError:
                selected_date = None
                selected_time = None

            if selected_date is None or selected_time is None:
                messages.error(
                    request,
                    "Please select a valid booking date and time.",
                )

            elif (
                selected_time.tzinfo is not None
                or selected_time.second
                or selected_time.microsecond
            ):
                messages.error(
                    request,
                    "Please select a valid booking date and time.",
                )

            elif selected_date < _nepal_now().date():
                messages.error(
                    request,
                    "You cannot book a date in the past.",
                )

            else:
                slot_error = _booking_slot_error(
                    provider,
                    provider_service,
                    selected_date,
                    selected_time,
                )
                if slot_error:
                    messages.error(request, slot_error)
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
                        min_allowed_price
                        <= offered_price
                        <= max_allowed_price
                    ):
                        messages.error(
                            request,
                            f"Your price must be between NPR "
                            f"{min_allowed_price:.2f} and "
                            f"{max_allowed_price:.2f}.",
                        )

                    else:
                        booking = None
                        with transaction.atomic():
                            Profile.objects.select_for_update().get(
                                pk=provider.pk,
                            )
                            slot_error = _booking_slot_error(
                                provider,
                                provider_service,
                                selected_date,
                                selected_time,
                                _nepal_now(),
                            )
                            if slot_error:
                                messages.error(request, slot_error)
                            else:
                                booking = Booking.objects.create(
                                    customer=customer,
                                    provider=provider,
                                    service=service,
                                    booking_type=booking_type,
                                    booking_date=selected_date,
                                    booking_time=selected_time,
                                    service_address=address,
                                    service_latitude=service_coordinates[0],
                                    service_longitude=service_coordinates[1],
                                    notes=notes,
                                    status="pending",
                                    final_price=None,
                                )
                                create_user_notification(
                                    user=provider.user,
                                    booking=booking,
                                    notification_type="booking",
                                    message=(
                                        f"New booking request for {service.name} "
                                        f"from {customer.full_name or customer.user.username}."
                                    ),
                                )

                                PriceOffer.objects.create(
                                    booking=booking,
                                    offered_by=customer,
                                    offered_price=offered_price,
                                    offer_status="pending",
                                )

                        if booking is not None:
                            messages.success(
                                request,
                                "Your booking request and price offer have been submitted.",
                            )
                            return redirect("accounts:customer:dashboard")

    return render(
        request,
        "services/booking_form.html",
        {
            "service": service,
            "provider": provider,
            "provider_service": provider_service,
            "base_price": base_price,
            "min_allowed_price": min_allowed_price,
            "max_allowed_price": max_allowed_price,
            "submitted_address": (
                request.POST.get("address", "")
                if request.method == "POST"
                else ""
            ),
            "submitted_latitude": (
                str(service_coordinates[0])
                if service_coordinates is not None
                else ""
            ),
            "submitted_longitude": (
                str(service_coordinates[1])
                if service_coordinates is not None
                else ""
            ),
        },
    )


# =========================================================
# PROVIDER WEEKLY AVAILABILITY
# =========================================================

def _provider_availability_context(
    provider,
    schedule=None,
    errors=None,
    blocked_date_value="",
    blocked_reason_value="",
):
    if schedule is None:
        records = {
            item.day_of_week: item
            for item in ProviderAvailability.objects.filter(provider=provider)
        }
        schedule = [
            {
                "day_number": day_number,
                "day_name": day_name,
                "start_time": (
                    records[day_number].start_time.strftime("%H:%M")
                    if day_number in records
                    else ""
                ),
                "end_time": (
                    records[day_number].end_time.strftime("%H:%M")
                    if day_number in records
                    else ""
                ),
                "break_start_time": (
                    records[day_number].break_start_time.strftime("%H:%M")
                    if day_number in records
                    and records[day_number].break_start_time is not None
                    else ""
                ),
                "break_end_time": (
                    records[day_number].break_end_time.strftime("%H:%M")
                    if day_number in records
                    and records[day_number].break_end_time is not None
                    else ""
                ),
                "is_available": (
                    records[day_number].is_available
                    if day_number in records
                    else False
                ),
            }
            for day_number, day_name in ProviderAvailability.DAY_CHOICES
        ]

    return {
        "provider": provider,
        "schedule": schedule,
        "days": ProviderAvailability.DAY_CHOICES,
        "errors": errors or [],
        "blocked_dates": ProviderUnavailableDate.objects.filter(
            provider=provider
        ).order_by("date"),
        "blocked_date_value": blocked_date_value,
        "blocked_reason_value": blocked_reason_value,
        "today": _nepal_now().date().isoformat(),
        "page_title": "Availability",
        "active_nav": "availability",
    }


@login_required
def provider_availability(request):
    provider = get_object_or_404(
        Profile,
        user=request.user,
        role="provider",
    )

    if request.method == "POST":
        action = request.POST.get("action", "save_weekly")
        if action == "add_block":
            date_raw = request.POST.get("blocked_date", "").strip()
            reason = request.POST.get("reason", "").strip()
            errors = []
            try:
                blocked_date = date.fromisoformat(date_raw)
            except ValueError:
                blocked_date = None
                errors.append("Enter a valid date to block.")

            if blocked_date and blocked_date < _nepal_now().date():
                errors.append("Past dates cannot be blocked.")
            if len(reason) > 120:
                errors.append("The reason must be 120 characters or fewer.")

            if errors:
                return render(
                    request,
                    "services/provider_availability.html",
                    _provider_availability_context(
                        provider,
                        errors=errors,
                        blocked_date_value=date_raw,
                        blocked_reason_value=reason,
                    ),
                )

            _, created = ProviderUnavailableDate.objects.get_or_create(
                provider=provider,
                date=blocked_date,
                defaults={"reason": reason},
            )
            if created:
                messages.success(
                    request,
                    f"{blocked_date.isoformat()} is blocked for new bookings.",
                )
            else:
                messages.error(request, "That date is already blocked.")
            return redirect("accounts:provider:availability")

        if action == "remove_block":
            try:
                blocked_date_id = int(request.POST.get("blocked_date_id", ""))
            except (TypeError, ValueError):
                raise Http404
            blocked_date = get_object_or_404(
                ProviderUnavailableDate,
                pk=blocked_date_id,
                provider=provider,
            )
            blocked_date.delete()
            messages.success(
                request,
                "The date block was removed. Weekly availability applies again.",
            )
            return redirect("accounts:provider:availability")

        if action != "save_weekly":
            messages.error(request, "Choose a valid availability action.")
            return redirect("accounts:provider:availability")

        valid_schedules = {}
        errors = []
        schedule = []

        for day_number, day_name in ProviderAvailability.DAY_CHOICES:
            is_available = (
                request.POST.get(f"is_available_{day_number}") == "on"
            )
            start_time_raw = request.POST.get(
                f"start_time_{day_number}",
                "",
            ).strip()
            end_time_raw = request.POST.get(
                f"end_time_{day_number}",
                "",
            ).strip()
            break_start_raw = request.POST.get(
                f"break_start_time_{day_number}",
                "",
            ).strip()
            break_end_raw = request.POST.get(
                f"break_end_time_{day_number}",
                "",
            ).strip()
            schedule.append(
                {
                    "day_number": day_number,
                    "day_name": day_name,
                    "start_time": start_time_raw,
                    "end_time": end_time_raw,
                    "break_start_time": break_start_raw,
                    "break_end_time": break_end_raw,
                    "is_available": is_available,
                }
            )
            if not is_available:
                valid_schedules[day_number] = None
                continue

            if not start_time_raw or not end_time_raw:
                errors.append(
                    f"{day_name}: Please enter both start and end times."
                )
                continue

            try:
                start_time = time.fromisoformat(start_time_raw)
                end_time = time.fromisoformat(end_time_raw)
            except ValueError:
                errors.append(
                    f"{day_name}: Invalid time format."
                )
                continue

            if (
                start_time.tzinfo is not None
                or end_time.tzinfo is not None
                or start_time.second
                or start_time.microsecond
                or end_time.second
                or end_time.microsecond
            ):
                errors.append(
                    f"{day_name}: Enter times using hours and minutes only."
                )
                continue

            if start_time >= end_time:
                errors.append(
                    f"{day_name}: End time must be later than start time."
                )
                continue

            if bool(break_start_raw) != bool(break_end_raw):
                errors.append(
                    f"{day_name}: Enter both break start and end times, or leave both blank."
                )
                continue

            break_start = None
            break_end = None
            if break_start_raw:
                try:
                    break_start = time.fromisoformat(break_start_raw)
                    break_end = time.fromisoformat(break_end_raw)
                except ValueError:
                    errors.append(
                        f"{day_name}: Invalid break time format."
                    )
                    continue

                if (
                    break_start.tzinfo is not None
                    or break_end.tzinfo is not None
                    or break_start.second
                    or break_start.microsecond
                    or break_end.second
                    or break_end.microsecond
                ):
                    errors.append(
                        f"{day_name}: Enter break times using hours and minutes only."
                    )
                    continue
                if not start_time <= break_start < break_end <= end_time:
                    errors.append(
                        f"{day_name}: Break times must be within working hours and end after they start."
                    )
                    continue

            valid_schedules[day_number] = {
                "start_time": start_time,
                "end_time": end_time,
                "break_start_time": break_start,
                "break_end_time": break_end,
                "is_available": True,
            }

        if errors:
            return render(
                request,
                "services/provider_availability.html",
                _provider_availability_context(
                    provider,
                    schedule=schedule,
                    errors=errors,
                ),
            )

        with transaction.atomic():
            for day_number, _day_name in ProviderAvailability.DAY_CHOICES:
                schedule = valid_schedules[day_number]

                if schedule is None:
                    ProviderAvailability.objects.filter(
                        provider=provider,
                        day_of_week=day_number,
                    ).delete()
                else:
                    ProviderAvailability.objects.update_or_create(
                        provider=provider,
                        day_of_week=day_number,
                        defaults=schedule,
                    )

        messages.success(
            request,
            "Your weekly availability has been saved successfully."
        )

        return redirect("accounts:provider:availability")

    return render(
        request,
        "services/provider_availability.html",
        _provider_availability_context(provider),
    )


# =========================================================
# AVAILABLE BOOKING TIME SLOTS
# =========================================================

@login_required
def available_time_slots(request, provider_id):
    provider = get_object_or_404(
        Profile,
        id=provider_id,
        role="provider",
        user__is_active=True,
    )

    try:
        service_id = int(request.GET.get("service_id", ""))
    except (TypeError, ValueError):
        return JsonResponse(
            {
                "slots": [],
                "unavailable_slots": [],
                "error": "Select a valid service.",
            },
            status=400,
        )

    provider_service = get_object_or_404(
        ProviderService.objects.select_related("service"),
        provider=provider,
        service_id=service_id,
        is_active=True,
        service__is_active=True,
        service__category__is_active=True,
    )

    selected_date_raw = request.GET.get("date", "")

    try:
        selected_date = date.fromisoformat(selected_date_raw)
    except ValueError:
        return JsonResponse(
            {
                "slots": [],
                "unavailable_slots": [],
                "error": "Invalid date.",
            },
            status=400,
        )

    if selected_date < _nepal_now().date():
        return JsonResponse(
            {
                "slots": [],
                "unavailable_slots": [],
                "error": "Past dates are not available.",
            },
            status=400,
        )

    slot_options = _booking_slot_options(
        provider,
        provider_service,
        selected_date,
    )

    return JsonResponse(
        {
            "slots": slot_options["available_slots"],
            "unavailable_slots": slot_options["unavailable_slots"],
            "message": slot_options["message"],
        }
    )
