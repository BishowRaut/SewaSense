from datetime import date, datetime, timedelta

from decimal import Decimal

import hashlib

import json
import secrets
import smtplib

from django.contrib import messages

from django.contrib.auth import (
    authenticate,
    login,
    logout,
    update_session_auth_hash,
)
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from django.core.paginator import Paginator
from django.core.mail import send_mail

from django.db import transaction

from django.db.models import (
    Avg,
    Count,
    DateTimeField,
    DecimalField,
    F,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Sum,
)
from django.db.models.functions import Coalesce, TruncMonth

from django.http import Http404, JsonResponse
from django.urls import reverse

from django.shortcuts import get_object_or_404, redirect, render

from django.utils import timezone

from django.views.decorators.http import (
    require_GET,
    require_http_methods,
    require_POST,
)

from bookings.models import Booking, Message, Notification, Payment, PriceOffer
from bookings.notifications import create_user_notification
from reviews.models import Review

from services.models import ProviderService, Service, ServiceCategory

from .forms import (
    ProviderNotificationPreferencesForm,
    ProviderProfileForm,
    ProviderServicePricingForm,
    RegistrationForm,
)

from .models import EmailChangeVerification, EmailVerification, Profile

def _is_staff(user):
    return user.is_authenticated and user.is_staff

# HELPERS

# =========================================================

def generate_email_otp():
    """Generate a cryptographically secure six-digit OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"

def hash_otp(otp):
    """Hash the OTP before storing it in the database."""
    return hashlib.sha256(otp.encode("utf-8")).hexdigest()

def send_verification_otp(user, otp):
    """Send an email verification OTP to the user."""
    send_mail(
        subject="SewaSense Email Verification",
        message=(
            f"Hello {user.username},\n\n"
            f"Your SewaSense email verification OTP is: {otp}\n\n"
            "This OTP is valid for 10 minutes.\n\n"
            "If you did not create this account, you can ignore this email.\n\n"
            "Thank you,\nSewaSense Team"
        ),
        from_email=None,
        recipient_list=[user.email],
        fail_silently=False,
    )

def _profile_for_user(user):
    """Return the user's Profile, or None if it does not exist."""
    try:
        return user.profile
    except Profile.DoesNotExist:
        return None

def _role_redirect(profile):
    """Return the correct dashboard for a user's profile role."""
    if profile.role == "customer":
        return redirect("accounts:customer:dashboard")
    if profile.role == "provider":
        return redirect("accounts:provider:dashboard")
    return redirect("accounts:public:home")

# =========================================================

# HOME

# =========================================================

def home(request):
    return render(request, "accounts/home.html")

# =========================================================

# LOGIN

# =========================================================

def login_view(request):
    if request.method != "POST":
        if request.user.is_authenticated:
            if request.user.is_staff:
                return redirect("admin:index")
            profile = _profile_for_user(request.user)
            if profile and profile.role in ("customer", "provider"):
                return _role_redirect(profile)
        return render(request, "accounts/login.html")
    username = request.POST.get("username", "").strip()
    password = request.POST.get("password", "")
    user = authenticate(request, username=username, password=password)
    if user is None:
        return render(
            request,
            "accounts/login.html",
            {"error": "Invalid username or password."},
        )
    if not user.is_active:
        return render(
            request,
            "accounts/login.html",
            {"error": "Please verify your email before logging in."},
        )
    profile = _profile_for_user(user)
    # Staff users may not have a customer/provider Profile.
    if not user.is_staff and profile is None:
        return render(
            request,
            "accounts/login.html",
            {"error": "Your account profile could not be found."},
        )
    if not user.is_staff and profile.role not in ("customer", "provider"):
        return render(
            request,
            "accounts/login.html",
            {"error": "Your account role is invalid. Please contact support."},
        )
    login(request, user)
    if user.is_staff:
        return redirect("admin:index")
    return _role_redirect(profile)

# =========================================================

# PHONE AVAILABILITY

# =========================================================

def check_phone_availability(request):
    """AJAX endpoint for checking a 10-digit phone number."""
    phone = request.GET.get("phone", "").strip()
    if not phone.isdigit() or len(phone) != 10:
        return JsonResponse({
            "valid": False,
            "available": False,
            "message": "Phone number must contain exactly 10 digits.",
        })
    if Profile.objects.filter(phone=phone).exists():
        return JsonResponse({
            "valid": True,
            "available": False,
            "message": "This phone number is already registered.",
        })
    return JsonResponse({
        "valid": True,
        "available": True,
        "message": "Phone number is available.",
    })

# =========================================================

# REGISTER

# =========================================================

def register_view(request):
    if request.method != "POST":
        return render(
            request,
            "accounts/register.html",
            {"form": RegistrationForm()},
        )
    form = RegistrationForm(request.POST)
    if not form.is_valid():
        return render(request, "accounts/register.html", {"form": form})
    full_name = form.cleaned_data["full_name"]
    username = form.cleaned_data["username"]
    email = form.cleaned_data["email"]
    password = form.cleaned_data["password"]
    role = form.cleaned_data["role"]
    phone = form.cleaned_data["phone"]
    address = form.cleaned_data["address"]
    # The form should validate unique username/email/phone and allowed roles.
    try:
        with transaction.atomic():
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                is_active=False,
            )
            Profile.objects.create(
                user=user,
                role=role,
                full_name=full_name,
                phone=phone,
                address=address,
            )
            otp = generate_email_otp()
            EmailVerification.objects.update_or_create(
                user=user,
                defaults={
                    "otp_hash": hash_otp(otp),
                    "expires_at": timezone.now() + timedelta(minutes=10),
                    "attempts": 0,
                    "created_at": timezone.now(),
                },
            )
    except Exception:
        # Do not expose database exception details to the user.
        return render(
            request,
            "accounts/register.html",
            {
                "form": form,
                "error": (
                    "We could not create your account. "
                    "Check your details and try again."
                ),
            },
        )
    try:
        send_verification_otp(user, otp)
    except Exception:
        # Account remains inactive. Allow the user to retry registration
        # after the email configuration has been corrected.
        return render(
            request,
            "accounts/register.html",
            {
                "form": form,
                "error": (
                    "Unable to send the verification email. "
                    "Please check your email configuration and try again."
                ),
            },
        )
    request.session["email_verification_user_id"] = user.id
    return redirect("accounts:public:verify_email")

# =========================================================

# VERIFY EMAIL

# =========================================================

def verify_email(request):
    user_id = request.session.get("email_verification_user_id")
    if not user_id:
        return redirect("accounts:public:register")
    user = get_object_or_404(User, id=user_id)
    if user.is_active:
        request.session.pop("email_verification_user_id", None)
        return redirect("accounts:public:login")
    verification = get_object_or_404(EmailVerification, user=user)
    if request.method != "POST":
        return render(
            request,
            "accounts/verify_email.html",
            {"email": user.email},
        )
    otp = request.POST.get("otp", "").strip()
    if not otp.isdigit() or len(otp) != 6:
        return render(
            request,
            "accounts/verify_email.html",
            {
                "email": user.email,
                "error": "Enter a valid six-digit OTP.",
            },
        )
    if verification.attempts >= 5:
        return render(
            request,
            "accounts/verify_email.html",
            {
                "email": user.email,
                "error": "Too many incorrect attempts. Please request a new OTP.",
            },
        )
    if timezone.now() > verification.expires_at:
        return render(
            request,
            "accounts/verify_email.html",
            {
                "email": user.email,
                "error": "Your OTP has expired. Please request a new OTP.",
            },
        )
    if hash_otp(otp) != verification.otp_hash:
        verification.attempts += 1
        verification.save(update_fields=["attempts"])
        remaining = max(0, 5 - verification.attempts)
        return render(
            request,
            "accounts/verify_email.html",
            {
                "email": user.email,
                "error": f"Incorrect OTP. {remaining} attempts remaining.",
            },
        )
    with transaction.atomic():
        user.is_active = True
        user.save(update_fields=["is_active"])
        verification.delete()
    request.session.pop("email_verification_user_id", None)
    messages.success(request, "Email verified successfully. You can now log in.")
    return redirect("accounts:public:login")

# =========================================================

# RESEND EMAIL OTP

# =========================================================

@require_POST

def resend_email_otp(request):
    user_id = request.session.get("email_verification_user_id")
    if not user_id:
        return redirect("accounts:public:register")
    user = get_object_or_404(User, id=user_id)
    if user.is_active:
        request.session.pop("email_verification_user_id", None)
        return redirect("accounts:public:login")
    otp = generate_email_otp()
    EmailVerification.objects.update_or_create(
        user=user,
        defaults={
            "otp_hash": hash_otp(otp),
            "expires_at": timezone.now() + timedelta(minutes=10),
            "attempts": 0,
            "created_at": timezone.now(),
        },
    )
    try:
        send_verification_otp(user, otp)
    except Exception:
        return render(
            request,
            "accounts/verify_email.html",
            {
                "email": user.email,
                "error": "Unable to send a new OTP. Please try again.",
            },
        )
    return render(
        request,
        "accounts/verify_email.html",
        {
            "email": user.email,
            "success": "A new verification OTP has been sent.",
        },
    )

# =========================================================

# LOGOUT

# =========================================================

@login_required

def logout_view(request):
    logout(request)
    return redirect("accounts:public:login")

# =========================================================

# CUSTOMER DASHBOARD

# =========================================================

@login_required

def customer_dashboard(request):
    customer = _profile_for_user(request.user)
    if not customer or customer.role != "customer":
        return redirect("accounts:public:home")
    bookings = (
        Booking.objects.filter(customer=customer)
        .select_related("service", "provider__user")
        .order_by("-created_at")
    )
    providers = (
        ProviderService.objects.filter(
            provider__role="provider",
            provider__user__is_active=True,
            is_active=True,
            service__is_active=True,
            service__category__is_active=True,
        )
        .select_related("provider__user", "service", "service__category")
        .order_by("-created_at")
    )
    return render(
        request,
        "accounts/customer/dashboard.html",
        {
            "customer": customer,
            "bookings": bookings,
            "providers": providers,
        },
    )

# =========================================================

# CUSTOMER PROFILE

# =========================================================

@login_required

def customer_profile(request):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != "customer":
        return redirect("accounts:public:home")
    return render(
        request,
        "accounts/customer/profile.html",
        {"profile": profile},
    )

# =========================================================

# CUSTOMER BOOKING DETAILS

# =========================================================

@login_required

def customer_booking_details(request, booking_id):
    customer = _profile_for_user(request.user)
    if not customer or customer.role != "customer":
        return redirect("accounts:public:home")
    booking = get_object_or_404(
        Booking.objects.select_related(
            "service",
            "provider__user",
            "customer__user",
        ),
        id=booking_id,
        customer=customer,
    )
    return render(
        request,
        "accounts/customer/booking_details.html",
        {"customer": customer, "booking": booking},
    )

# =========================================================

# EDIT CUSTOMER PROFILE

# =========================================================

@login_required

def edit_customer_profile(request):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != "customer":
        return redirect("accounts:public:home")
    if request.method != "POST":
        return render(
            request,
            "accounts/customer/edit_profile.html",
            {"profile": profile},
        )
    full_name = request.POST.get("full_name", "").strip()
    phone = request.POST.get("phone", "").strip()
    address = request.POST.get("address", "").strip()
    city = request.POST.get("city", "").strip()
    if phone and (not phone.isdigit() or len(phone) != 10):
        return render(
            request,
            "accounts/customer/edit_profile.html",
            {
                "profile": profile,
                "error": "Phone number must contain exactly 10 digits.",
            },
        )
    if phone and Profile.objects.filter(phone=phone).exclude(pk=profile.pk).exists():
        return render(
            request,
            "accounts/customer/edit_profile.html",
            {
                "profile": profile,
                "error": "This phone number is already registered.",
            },
        )
    profile.full_name = full_name
    profile.phone = phone
    profile.address = address
    profile.city = city
    if request.FILES.get("profile_photo"):
        profile.profile_photo = request.FILES["profile_photo"]
    profile.save()
    messages.success(request, "Your profile has been updated.")
    return redirect("accounts:customer:profile")

# =========================================================

# CUSTOMER BOOKINGS

# =========================================================

@login_required

def customer_my_bookings(request):
    customer = _profile_for_user(request.user)
    if not customer or customer.role != "customer":
        return redirect("accounts:public:home")
    bookings = (
        Booking.objects.filter(customer=customer)
        .select_related("service", "provider__user")
        .order_by("-created_at")
    )
    return render(
        request,
        "accounts/customer/my_bookings.html",
        {"customer": customer, "bookings": bookings},
    )

# =========================================================

# PROVIDER DASHBOARD

# =========================================================

@login_required

def provider_dashboard(request):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("accounts:public:home")

    provider_bookings = Booking.objects.filter(provider=provider)
    booking_stats = provider_bookings.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status="pending")),
        accepted=Count("id", filter=Q(status="accepted")),
        completed=Count("id", filter=Q(status="completed")),
        cancelled=Count("id", filter=Q(status="cancelled")),
    )
    service_stats = ProviderService.objects.filter(
        provider=provider,
    ).aggregate(
        total=Count("id"),
        active=Count(
            "id",
            filter=Q(
                is_active=True,
                service__is_active=True,
                service__category__is_active=True,
            ),
        ),
    )
    payment_stats = Payment.objects.filter(
        booking__provider=provider,
    ).aggregate(
        earned=Sum("amount", filter=Q(payment_status="successful")),
        pending_amount=Sum("amount", filter=Q(payment_status="pending")),
        pending_count=Count("id", filter=Q(payment_status="pending")),
    )
    review_stats = Review.objects.filter(provider=provider).aggregate(
        average=Avg("rating"),
        total=Count("id"),
    )

    pending_requests = (
        provider_bookings.filter(status="pending")
        .select_related("customer__user", "service")
        .order_by("-created_at")
    )
    active_jobs = (
        provider_bookings.filter(status__in=["accepted", "confirmed", "in_progress"])
        .select_related("customer__user", "service")
        .order_by("-created_at")
    )
    completed_jobs = (
        provider_bookings.filter(status="completed")
        .select_related("customer__user", "service")
        .order_by("-updated_at")
    )
    today_bookings = (
        provider_bookings.filter(
            booking_date=timezone.localdate(),
            status__in=["accepted", "confirmed", "in_progress"],
        )
        .select_related("customer__user", "service")
        .order_by("booking_time", "id")
    )

    recent_bookings = (
        provider_bookings.select_related(
            "customer__user",
            "service",
        )
        .order_by("-created_at")[:5]
    )
    provider_messages = Message.objects.filter(
        booking__provider=provider,
        receiver=provider,
        sender__role="customer",
    ).select_related(
        "sender__user",
        "booking__service",
    ).order_by("-created_at")
    recent_messages = provider_messages[:5]
    recent_reviews = (
        Review.objects.filter(provider=provider)
        .select_related("customer__user", "booking__service")
        .order_by("-created_at")[:5]
    )

    today = timezone.localdate()
    month_keys = []
    year, month = today.year, today.month
    for _ in range(6):
        month_keys.append((year, month))
        month -= 1
        if month == 0:
            year -= 1
            month = 12
    month_keys.reverse()

    first_month = date(*month_keys[0], 1)
    last_year, last_month = month_keys[-1]
    next_month = (
        date(last_year + 1, 1, 1)
        if last_month == 12
        else date(last_year, last_month + 1, 1)
    )
    current_timezone = timezone.get_current_timezone()
    month_start = timezone.make_aware(
        datetime.combine(first_month, datetime.min.time()),
        current_timezone,
    )
    month_end = timezone.make_aware(
        datetime.combine(next_month, datetime.min.time()),
        current_timezone,
    )
    monthly_totals = {
        (row["month"].year, row["month"].month): row["total"]
        for row in (
            Payment.objects.filter(
                booking__provider=provider,
                payment_status="successful",
            )
            .annotate(
                effective_date=Coalesce(
                    "payment_date",
                    "created_at",
                    output_field=DateTimeField(),
                )
            )
            .filter(
                effective_date__gte=month_start,
                effective_date__lt=month_end,
            )
            .annotate(month=TruncMonth("effective_date"))
            .values("month")
            .annotate(total=Sum("amount"))
            .order_by("month")
        )
    }
    monthly_max = max(monthly_totals.values(), default=Decimal("0.00"))
    monthly_earnings = []
    for chart_year, chart_month in month_keys:
        amount = monthly_totals.get(
            (chart_year, chart_month),
            Decimal("0.00"),
        )
        height = (
            max(4, int(amount * 100 / monthly_max))
            if monthly_max
            else 0
        )
        monthly_earnings.append(
            {
                "label": date(chart_year, chart_month, 1).strftime("%b"),
                "total": amount,
                "height": height,
            }
        )

    return render(
        request,
        "accounts/provider/dashboard.html",
        {
            "provider": provider,
            "page_title": "Dashboard",
            "active_nav": "dashboard",
            "show_search": True,
            "total_bookings": booking_stats["total"],
            "total_services": service_stats["total"],
            "active_services": service_stats["active"],
            "pending_booking_count": booking_stats["pending"],
            "accepted_booking_count": booking_stats["accepted"],
            "completed_booking_count": booking_stats["completed"],
            "cancelled_booking_count": booking_stats["cancelled"],
            "total_earnings": payment_stats["earned"] or Decimal("0.00"),
            "pending_payment_count": payment_stats["pending_count"],
            "pending_payment_total": (
                payment_stats["pending_amount"] or Decimal("0.00")
            ),
            "average_rating": review_stats["average"],
            "total_reviews": review_stats["total"],
            "pending_requests": pending_requests,
            "active_jobs": active_jobs,
            "completed_jobs": completed_jobs,
            "today_bookings": today_bookings,
            "recent_bookings": recent_bookings,
            "recent_messages": recent_messages,
            "recent_reviews": recent_reviews,
            "monthly_earnings": monthly_earnings,
            "has_monthly_earnings": bool(monthly_max),
        },
    )


def _provider_booking_display_queryset(provider):
    provider_service_duration = ProviderService.objects.filter(
        provider=provider,
        service_id=OuterRef("service_id"),
    ).values("duration_minutes")[:1]
    latest_customer_offer = (
        PriceOffer.objects.filter(
            booking_id=OuterRef("pk"),
            offered_by_id=OuterRef("customer_id"),
            offer_status="pending",
        )
        .order_by("-created_at", "-pk")
        .values("offered_price")[:1]
    )
    return (
        Booking.objects.filter(provider=provider)
        .select_related("customer__user", "service", "payment")
        .annotate(
            service_duration_minutes=Subquery(
                provider_service_duration,
                output_field=IntegerField(),
            ),
            pending_offer_amount=Subquery(
                latest_customer_offer,
                output_field=DecimalField(max_digits=10, decimal_places=2),
            ),
        )
    )


@login_required
def provider_bookings(request):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("accounts:public:home")

    status_labels = dict(Booking.STATUS_CHOICES)
    status_order = (
        "pending",
        "accepted",
        "confirmed",
        "in_progress",
        "completed",
        "cancelled",
        "declined",
        "expired",
    )
    status_filters = [
        {
            "value": status,
            "label": (
                "Rejected"
                if status == "declined"
                else status_labels[status]
            ),
        }
        for status in status_order
        if status in status_labels
    ]
    status_counts = {
        row["status"]: row["count"]
        for row in Booking.objects.filter(provider=provider)
        .values("status")
        .annotate(count=Count("id"))
    }
    for status_filter in status_filters:
        status_filter["count"] = status_counts.get(status_filter["value"], 0)
    total_booking_count = sum(status_counts.values())
    history_statuses = [
        status
        for status in ("completed", "cancelled", "declined", "expired")
        if status in status_labels
    ]
    history_count = sum(status_counts.get(status, 0) for status in history_statuses)

    selected_status = request.GET.get("status", "").strip()
    is_history = selected_status == "history"
    bookings = _provider_booking_display_queryset(provider).order_by(
        "-created_at",
        "-pk",
    )
    if is_history:
        bookings = bookings.filter(status__in=history_statuses)
    elif selected_status in status_labels:
        bookings = bookings.filter(status=selected_status)
    else:
        selected_status = ""

    filter_query = (
        "?status=history"
        if is_history
        else f"?status={selected_status}"
        if selected_status
        else ""
    )
    page_obj = Paginator(bookings, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "accounts/provider/bookings.html",
        {
            "page_title": "My Bookings",
            "active_nav": "bookings",
            "bookings": page_obj.object_list,
            "page_obj": page_obj,
            "status_filters": status_filters,
            "status_counts": status_counts,
            "total_booking_count": total_booking_count,
            "history_count": history_count,
            "selected_status": selected_status,
            "is_history": is_history,
            "filter_query": filter_query,
            "booking_count": page_obj.paginator.count,
        },
    )


@login_required
def provider_booking_details(request, booking_id):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("accounts:public:home")
    booking = get_object_or_404(
        _provider_booking_display_queryset(provider),
        pk=booking_id,
    )
    return render(
        request,
        "accounts/provider/booking_details.html",
        {
            "booking": booking,
            "provider": provider,
            "page_title": f"Booking #{booking.id}",
            "active_nav": "bookings",
        },
    )


# =========================================================

# PROVIDER SELECT SERVICES

# =========================================================

@login_required

def provider_select_services(request):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("accounts:public:home")
    services = (
        Service.objects.filter(is_active=True, category__is_active=True)
        .select_related("category")
        .order_by("category__name", "name")
    )
    categories = (
        ServiceCategory.objects.filter(
            is_active=True,
            services__is_active=True,
        )
        .distinct()
        .order_by("name")
    )
    selected_service_ids = set(
        ProviderService.objects.filter(
            provider=provider,
            is_active=True,
            service__is_active=True,
            service__category__is_active=True,
        ).values_list("service_id", flat=True)
    )
    if request.method != "POST":
        return render(
            request,
            "accounts/provider/select_services.html",
            {
                "page_title": "My Services",
                "active_nav": "services",
                "categories": categories,
                "services": services,
                "selected_service_ids": selected_service_ids,
            },
        )
    # JSON requests are used by checkbox auto-save JavaScript.
    if request.content_type == "application/json":
        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse(
                {"success": False, "error": "Invalid request data."},
                status=400,
            )
        service_id = data.get("service_id")
        selected = data.get("selected")
        if (
            isinstance(service_id, bool)
            or not isinstance(service_id, (int, str))
            or not str(service_id).isdigit()
            or not isinstance(selected, bool)
        ):
            return JsonResponse(
                {"success": False, "error": "Invalid service selection."},
                status=400,
            )
        service = Service.objects.filter(
            id=int(service_id),
            is_active=True,
            category__is_active=True,
        ).first()
        if service is None:
            return JsonResponse(
                {"success": False, "error": "This service is unavailable."},
                status=404,
            )
        if selected:
            ProviderService.objects.update_or_create(
                provider=provider,
                service=service,
                defaults={"is_active": True},
            )
        else:
            ProviderService.objects.filter(
                provider=provider,
                service=service,
            ).update(is_active=False)
        return JsonResponse({"success": True})
    # Traditional HTML form submission.
    selected_ids = request.POST.getlist("services")
    selected_services = services.filter(id__in=selected_ids)
    with transaction.atomic():
        ProviderService.objects.filter(
            provider=provider,
            is_active=True,
        ).exclude(service__in=selected_services).update(is_active=False)
        for service in selected_services:
            ProviderService.objects.update_or_create(
                provider=provider,
                service=service,
                defaults={"is_active": True},
            )
    messages.success(request, "Your service selections have been saved.")
    return redirect("accounts:provider:dashboard")

# =========================================================

# PROVIDER SERVICES

# =========================================================

def _render_provider_services(
    request,
    provider,
    bound_form=None,
    bound_action=None,
    bound_id=None,
):
    params = request.GET if request.method == "GET" else request.POST
    query = params.get("q", "").strip()
    category_raw = params.get("category", "")
    try:
        category_id = int(category_raw) if category_raw else None
    except (TypeError, ValueError):
        category_id = None

    all_provider_services = (
        ProviderService.objects.filter(provider=provider)
        .select_related("service", "service__category")
        .order_by("-is_active", "service__category__name", "service__name")
    )
    provider_services = all_provider_services
    available_services = Service.objects.filter(
        is_active=True,
        category__is_active=True,
    ).exclude(
        id__in=all_provider_services.values_list("service_id", flat=True)
    ).select_related("category")

    if query:
        matching_services = Q(
            service__name__icontains=query
        ) | Q(
            service__description__icontains=query
        ) | Q(
            service__category__name__icontains=query
        )
        provider_services = provider_services.filter(matching_services)
        available_services = available_services.filter(
            Q(name__icontains=query)
            | Q(description__icontains=query)
            | Q(category__name__icontains=query)
        )

    if category_id is not None:
        provider_services = provider_services.filter(
            service__category_id=category_id
        )
        available_services = available_services.filter(
            category_id=category_id
        )

    categories = ServiceCategory.objects.filter(is_active=True).order_by("name")
    relationships = {
        provider_service.service_id: provider_service
        for provider_service in all_provider_services
    }

    managed_services = []
    for provider_service in provider_services:
        form = (
            bound_form
            if bound_action == "update" and bound_id == provider_service.pk
            else ProviderServicePricingForm(
                instance=provider_service,
                prefix=f"edit-{provider_service.pk}",
            )
        )
        managed_services.append(
            {
                "provider_service": provider_service,
                "form": form,
            }
        )

    catalog_services = []
    for service in available_services.order_by("category__name", "name"):
        existing = relationships.get(service.pk)
        if existing is None:
            minimum_price = min(service.minimum_charge, service.starting_price)
            maximum_price = max(service.minimum_charge, service.starting_price)
            initial = {
                "minimum_price": minimum_price,
                "starting_price": service.starting_price,
                "maximum_price": maximum_price,
                "duration_minutes": 60,
                "preparation_buffer_minutes": 0,
            }
        else:
            initial = None

        form = (
            bound_form
            if bound_action == "add" and bound_id == service.pk
            else ProviderServicePricingForm(
                instance=existing,
                initial=initial,
                prefix=f"add-{service.pk}",
            )
        )
        catalog_services.append({"service": service, "form": form})

    return render(
        request,
        "accounts/provider/services.html",
        {
            "provider": provider,
            "provider_services": provider_services,
            "services": provider_services,
            "managed_services": managed_services,
            "catalog_services": catalog_services,
            "categories": categories,
            "query": query,
            "selected_category_id": category_id,
            "active_service_count": all_provider_services.filter(
                is_active=True
            ).count(),
            "page_title": "My Services",
            "active_nav": "services",
        },
    )


def _get_provider_service_or_404(provider, raw_id):
    try:
        provider_service_id = int(raw_id)
    except (TypeError, ValueError):
        raise Http404
    return get_object_or_404(
        ProviderService,
        pk=provider_service_id,
        provider=provider,
    )


@login_required

def provider_services(request):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("accounts:public:home")

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "add":
            try:
                service_id = int(request.POST.get("service_id", ""))
            except (TypeError, ValueError):
                messages.error(request, "Select a valid service to add.")
                return redirect("accounts:provider:services")

            service = Service.objects.filter(
                pk=service_id,
                is_active=True,
                category__is_active=True,
            ).first()
            if service is None:
                messages.error(
                    request,
                    "This service is no longer available to add.",
                )
                return redirect("accounts:provider:services")

            existing = ProviderService.objects.filter(
                provider=provider,
                service=service,
            ).first()
            if existing and existing.is_active:
                messages.error(
                    request,
                    "You already offer this service.",
                )
                return redirect("accounts:provider:services")

            form = ProviderServicePricingForm(
                request.POST,
                instance=existing,
                prefix=f"add-{service.pk}",
            )
            if not form.is_valid():
                messages.error(
                    request,
                    "Review the highlighted service pricing and duration fields.",
                )
                return _render_provider_services(
                    request,
                    provider,
                    bound_form=form,
                    bound_action="add",
                    bound_id=service.pk,
                )

            defaults = dict(form.cleaned_data)
            defaults["is_active"] = True
            with transaction.atomic():
                provider_service, created = ProviderService.objects.get_or_create(
                    provider=provider,
                    service=service,
                    defaults=defaults,
                )
                if not created and provider_service.is_active:
                    messages.error(
                        request,
                        "You already offer this service.",
                    )
                    return redirect("accounts:provider:services")
                if not created:
                    for field, value in form.cleaned_data.items():
                        setattr(provider_service, field, value)
                    provider_service.is_active = True
                    provider_service.save()

            messages.success(request, f"{service.name} was added to your services.")
            return redirect("accounts:provider:services")

        if action == "update":
            provider_service = _get_provider_service_or_404(
                provider,
                request.POST.get("provider_service_id"),
            )
            form = ProviderServicePricingForm(
                request.POST,
                instance=provider_service,
                prefix=f"edit-{provider_service.pk}",
            )
            if not form.is_valid():
                messages.error(
                    request,
                    "Review the highlighted service pricing and duration fields.",
                )
                return _render_provider_services(
                    request,
                    provider,
                    bound_form=form,
                    bound_action="update",
                    bound_id=provider_service.pk,
                )

            form.save()
            messages.success(
                request,
                f"{provider_service.service.name} pricing was updated.",
            )
            return redirect("accounts:provider:services")

        if action in {"activate", "deactivate"}:
            provider_service = _get_provider_service_or_404(
                provider,
                request.POST.get("provider_service_id"),
            )
            if action == "activate" and not (
                provider_service.service.is_active
                and provider_service.service.category.is_active
            ):
                messages.error(
                    request,
                    "This platform service is currently unavailable.",
                )
                return redirect("accounts:provider:services")

            provider_service.is_active = action == "activate"
            provider_service.save(update_fields=["is_active"])
            status = "activated" if provider_service.is_active else "deactivated"
            messages.success(
                request,
                f"{provider_service.service.name} was {status}.",
            )
            return redirect("accounts:provider:services")

        if action == "remove":
            provider_service = _get_provider_service_or_404(
                provider,
                request.POST.get("provider_service_id"),
            )
            service_name = provider_service.service.name
            provider_service.delete()
            messages.success(
                request,
                (
                    f"{service_name} was removed from your profile. "
                    "Existing bookings were preserved."
                ),
            )
            return redirect("accounts:provider:services")

        messages.error(request, "Choose a valid service management action.")
        return redirect("accounts:provider:services")

    return _render_provider_services(request, provider)

# =========================================================

# PROVIDER PROFILE

# =========================================================

@login_required

def provider_profile(request):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != "provider":
        return redirect("accounts:public:home")
    provider_services = (
        ProviderService.objects.filter(provider=profile)
        .select_related("service__category")
        .order_by("service__category__name", "service__name")
    )
    categories = ServiceCategory.objects.filter(
        services__provider_services__provider=profile,
    ).distinct().order_by("name")
    return render(
        request,
        "accounts/provider/profile.html",
        {
            "profile": profile,
            "provider_services": provider_services,
            "service_categories": categories,
            "page_title": "My Profile",
            "active_nav": "profile",
        },
    )


MESSAGE_MAX_LENGTH = 2000


def _booking_message_queryset(booking):
    return Message.objects.filter(booking=booking).filter(
        Q(sender_id=booking.customer_id, receiver_id=booking.provider_id)
        | Q(sender_id=booking.provider_id, receiver_id=booking.customer_id)
    )


def _message_conversations(profile, role):
    participant_field = "provider" if role == "provider" else "customer"
    latest_messages = Message.objects.filter(
        booking_id=OuterRef("pk"),
    ).order_by("-created_at", "-pk")
    return (
        Booking.objects.filter(
            **{participant_field: profile},
            messages__isnull=False,
        )
        .annotate(
            latest_message_text=Subquery(
                latest_messages.values("message")[:1]
            ),
            latest_message_at=Subquery(
                latest_messages.values("created_at")[:1]
            ),
            latest_message_sender_id=Subquery(
                latest_messages.values("sender_id")[:1]
            ),
            unread_count=Count(
                "messages",
                filter=Q(messages__receiver=profile, messages__is_read=False),
                distinct=True,
            ),
        )
        .select_related(
            "customer__user",
            "provider__user",
            "service",
        )
        .order_by("-latest_message_at", "-pk")
        .distinct()
    )


def _message_json(message):
    return {
        "id": message.id,
        "sender_id": message.sender_id,
        "sender_name": (
            message.sender.full_name or message.sender.user.username
        ),
        "message": message.message,
        "created_at": timezone.localtime(message.created_at).isoformat(),
        "is_read": message.is_read,
    }


def _messages_for_role(request, role):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != role:
        if request.method == "POST" or request.GET.get("format") == "json":
            return JsonResponse(
                {"error": "You are not allowed to access these conversations."},
                status=403,
            )
        return redirect("accounts:public:home")

    messages_url = reverse(f"accounts:{role}:messages")
    is_json = request.GET.get("format") == "json"

    if request.method == "POST":
        action = request.POST.get("action", "send")
        if action == "mark_read":
            booking_id_raw = request.POST.get("booking_id", "").strip()
            try:
                booking_id = int(booking_id_raw)
            except (TypeError, ValueError):
                return JsonResponse(
                    {"error": "Select a valid booking conversation."},
                    status=400,
                )
            if booking_id < 1:
                return JsonResponse(
                    {"error": "Select a valid booking conversation."},
                    status=400,
                )

            participant_field = "provider" if role == "provider" else "customer"
            conversation_booking = get_object_or_404(
                Booking.objects.select_related(
                    "customer__user",
                    "provider__user",
                    "service",
                ),
                pk=booking_id,
                **{participant_field: profile},
            )
            thread = _booking_message_queryset(conversation_booking)
            with transaction.atomic():
                thread.filter(receiver=profile, is_read=False).update(
                    is_read=True
                )
                Notification.objects.filter(
                    user=request.user,
                    booking=conversation_booking,
                    notification_type="message",
                    is_read=False,
                ).update(is_read=True)
            return JsonResponse(
                {
                    "success": True,
                    "unread_count": thread.filter(
                        receiver=profile,
                        is_read=False,
                    ).count(),
                }
            )
        if action != "send":
            return JsonResponse({"error": "Invalid message action."}, status=400)

        booking_id_raw = request.POST.get("booking_id", "").strip()
        message_text = request.POST.get("message", "").strip()
        try:
            booking_id = int(booking_id_raw)
        except (TypeError, ValueError):
            return JsonResponse(
                {"error": "Select a valid booking conversation."},
                status=400,
            )
        if booking_id < 1:
            return JsonResponse(
                {"error": "Select a valid booking conversation."},
                status=400,
            )
        if not message_text:
            return JsonResponse(
                {"error": "Enter a message before sending."},
                status=400,
            )
        if len(message_text) > MESSAGE_MAX_LENGTH:
            return JsonResponse(
                {
                    "error": (
                        f"Messages must be {MESSAGE_MAX_LENGTH} characters "
                        "or fewer."
                    )
                },
                status=400,
            )

        participant_field = "provider" if role == "provider" else "customer"
        with transaction.atomic():
            booking = get_object_or_404(
                Booking.objects.select_for_update().select_related(
                    "customer__user",
                    "provider__user",
                    "service",
                ),
                pk=booking_id,
                **{participant_field: profile},
            )
            receiver = (
                booking.customer if role == "provider" else booking.provider
            )
            message = Message.objects.create(
                booking=booking,
                sender=profile,
                receiver=receiver,
                message=message_text,
            )
            sender_name = profile.full_name or request.user.username
            create_user_notification(
                user=receiver.user,
                booking=booking,
                notification_type="message",
                message=(
                    f"New message from {sender_name} about "
                    f"{booking.service.name}."
                ),
            )
        return JsonResponse({"message": _message_json(message)}, status=201)

    booking_id_raw = request.GET.get("booking_id", "").strip()
    conversation_booking = None
    conversation_messages = []
    counterparty = None
    if is_json and not booking_id_raw:
        return JsonResponse(
            {"error": "Select a booking conversation to refresh."},
            status=400,
        )
    if booking_id_raw:
        try:
            booking_id = int(booking_id_raw)
        except ValueError:
            if is_json:
                return JsonResponse(
                    {"error": "Select a valid booking conversation."},
                    status=400,
                )
            raise Http404
        if booking_id < 1:
            if is_json:
                return JsonResponse(
                    {"error": "Select a valid booking conversation."},
                    status=400,
                )
            raise Http404

        participant_field = "provider" if role == "provider" else "customer"
        conversation_booking = get_object_or_404(
            Booking.objects.select_related(
                "customer__user",
                "provider__user",
                "service",
            ),
            pk=booking_id,
            **{participant_field: profile},
        )
        counterparty = (
            conversation_booking.customer
            if role == "provider"
            else conversation_booking.provider
        )
        thread = _booking_message_queryset(conversation_booking)
        after_id = 0
        if is_json:
            after_id_raw = request.GET.get("after_id", "0")
            try:
                after_id = int(after_id_raw)
            except (TypeError, ValueError):
                return JsonResponse(
                    {"error": "The message cursor must be a valid integer."},
                    status=400,
                )
            if after_id < 0:
                return JsonResponse(
                    {"error": "The message cursor must not be negative."},
                    status=400,
                )

        if is_json:
            new_messages = list(
                thread.filter(pk__gt=after_id)
                .select_related("sender__user")
                .order_by("created_at", "pk")
            )
            read_through_id = (
                thread.filter(sender=profile, is_read=True)
                .order_by("-pk")
                .values_list("pk", flat=True)
                .first()
                or 0
            )
            unread_count = thread.filter(
                receiver=profile,
                is_read=False,
            ).count()
            return JsonResponse(
                {
                    "messages": [
                        _message_json(message) for message in new_messages
                    ],
                    "latest_id": (
                        new_messages[-1].id if new_messages else after_id
                    ),
                    "read_through_id": read_through_id,
                    "unread_count": unread_count,
                }
            )

        conversation_messages = list(
            thread.select_related("sender__user")
            .order_by("created_at", "pk")
        )

    context = {
        "profile": profile,
        "provider": profile if role == "provider" else None,
        "is_provider": role == "provider",
        "conversations": _message_conversations(profile, role),
        "conversation_booking": conversation_booking,
        "conversation_messages": conversation_messages,
        "counterparty": counterparty,
        "messages_url": messages_url,
        "page_title": "Messages",
        "active_nav": "messages" if role == "provider" else None,
    }
    template_name = (
        "accounts/provider/messages.html"
        if role == "provider"
        else "accounts/customer/messages.html"
    )
    conversation_page = Paginator(
        _message_conversations(profile, role),
        20,
    ).get_page(request.GET.get("page"))
    context["conversations"] = conversation_page.object_list
    context["conversation_page"] = conversation_page
    return render(request, template_name, context)


@login_required
@require_http_methods(["GET", "POST"])
def provider_messages(request):
    return _messages_for_role(request, "provider")


@login_required
@require_http_methods(["GET", "POST"])
def customer_messages(request):
    return _messages_for_role(request, "customer")


@login_required
@require_GET
def provider_earnings(request):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("accounts:public:home")

    current_timezone = timezone.get_current_timezone()

    def start_of_day(day):
        return timezone.make_aware(
            datetime.combine(day, datetime.min.time()),
            current_timezone,
        )

    today = timezone.localdate()
    tomorrow = today + timedelta(days=1)
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)

    provider_payments = (
        Payment.objects.filter(booking__provider=provider)
        .annotate(
            effective_date=Coalesce(
                "payment_date",
                "created_at",
                output_field=DateTimeField(),
            )
        )
        .select_related(
            "booking__customer__user",
            "booking__service",
        )
    )
    successful_payments = provider_payments.filter(
        payment_status="successful"
    )
    earnings = successful_payments.aggregate(
        total=Sum("amount"),
        today=Sum(
            "amount",
            filter=Q(
                effective_date__gte=start_of_day(today),
                effective_date__lt=start_of_day(tomorrow),
            ),
        ),
        week=Sum(
            "amount",
            filter=Q(
                effective_date__gte=start_of_day(week_start),
                effective_date__lt=start_of_day(tomorrow),
            ),
        ),
        month=Sum(
            "amount",
            filter=Q(
                effective_date__gte=start_of_day(month_start),
                effective_date__lt=start_of_day(tomorrow),
            ),
        ),
    )
    pending_summary = provider_payments.filter(
        payment_status="pending"
    ).aggregate(
        total=Sum("amount"),
        count=Count("id"),
    )

    month_keys = []
    year, month = today.year, today.month
    for _ in range(6):
        month_keys.append((year, month))
        month -= 1
        if month == 0:
            year -= 1
            month = 12
    month_keys.reverse()
    chart_start = start_of_day(date(*month_keys[0], 1))
    last_year, last_month = month_keys[-1]
    next_month = (
        date(last_year + 1, 1, 1)
        if last_month == 12
        else date(last_year, last_month + 1, 1)
    )
    chart_end = start_of_day(next_month)
    monthly_totals = {
        (row["month"].year, row["month"].month): row["total"]
        for row in (
            successful_payments.filter(
                effective_date__gte=chart_start,
                effective_date__lt=chart_end,
            )
            .annotate(month=TruncMonth("effective_date"))
            .values("month")
            .annotate(total=Sum("amount"))
            .order_by("month")
        )
    }
    monthly_max = max(monthly_totals.values(), default=Decimal("0.00"))
    monthly_earnings = []
    for chart_year, chart_month in month_keys:
        amount = monthly_totals.get(
            (chart_year, chart_month),
            Decimal("0.00"),
        )
        monthly_earnings.append(
            {
                "label": date(chart_year, chart_month, 1).strftime("%b"),
                "total": amount,
                "height": (
                    max(4, int(amount * 100 / monthly_max))
                    if monthly_max
                    else 0
                ),
            }
        )

    from_date_raw = request.GET.get("from_date", "").strip()
    to_date_raw = request.GET.get("to_date", "").strip()
    status_filter = request.GET.get("status", "").strip()
    errors = []

    def parse_filter_date(value, label):
        if not value:
            return None
        try:
            return date.fromisoformat(value)
        except ValueError:
            errors.append(f"Enter a valid {label} date.")
            return None

    from_date = parse_filter_date(from_date_raw, "start")
    to_date = parse_filter_date(to_date_raw, "end")
    if from_date and to_date and from_date > to_date:
        errors.append("The start date must be on or before the end date.")
        from_date = None
        to_date = None

    valid_statuses = {value for value, _label in Payment.PAYMENT_STATUS_CHOICES}
    if status_filter and status_filter not in valid_statuses:
        errors.append("Choose a valid payment status.")
        status_filter = ""

    filtered_payments = provider_payments
    if from_date:
        filtered_payments = filtered_payments.filter(
            effective_date__gte=start_of_day(from_date)
        )
    if to_date:
        filtered_payments = filtered_payments.filter(
            effective_date__lt=start_of_day(to_date + timedelta(days=1))
        )
    if status_filter:
        filtered_payments = filtered_payments.filter(
            payment_status=status_filter
        )

    query_params = request.GET.copy()
    query_params.pop("page", None)
    payment_page = Paginator(
        filtered_payments.order_by("-effective_date", "-pk"),
        25,
    ).get_page(request.GET.get("page"))

    return render(
        request,
        "accounts/provider/earnings.html",
        {
            "provider": provider,
            "page_title": "Earnings",
            "active_nav": "earnings",
            "total_earnings": earnings["total"] or Decimal("0.00"),
            "today_earnings": earnings["today"] or Decimal("0.00"),
            "weekly_earnings": earnings["week"] or Decimal("0.00"),
            "monthly_earnings_total": earnings["month"] or Decimal("0.00"),
            "pending_earnings": pending_summary["total"] or Decimal("0.00"),
            "pending_payment_count": pending_summary["count"],
            "monthly_earnings": monthly_earnings,
            "has_monthly_earnings": bool(monthly_max),
            "payment_page": payment_page,
            "payments": payment_page.object_list,
            "payment_statuses": Payment.PAYMENT_STATUS_CHOICES,
            "from_date": from_date_raw,
            "to_date": to_date_raw,
            "status_filter": status_filter,
            "filter_errors": errors,
            "filter_query": query_params.urlencode(),
        },
    )


@login_required
@require_GET
def provider_reviews(request):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("accounts:public:home")

    all_reviews = Review.objects.filter(provider=provider)
    stats = all_reviews.aggregate(
        average=Avg("rating"),
        total=Count("id"),
    )
    counts = {
        row["rating"]: row["total"]
        for row in all_reviews.values("rating").annotate(total=Count("id"))
    }
    rating_distribution = [
        {
            "rating": rating,
            "count": counts.get(rating, 0),
            "percent": (
                int(counts.get(rating, 0) * 100 / stats["total"])
                if stats["total"]
                else 0
            ),
        }
        for rating in range(5, 0, -1)
    ]

    rating_filter = request.GET.get("rating", "").strip()
    sort_order = request.GET.get("sort", "newest").strip()
    errors = []
    if rating_filter:
        if rating_filter not in {str(rating) for rating in range(1, 6)}:
            errors.append("Choose a rating from 1 to 5.")
            rating_filter = ""
    if sort_order not in {"newest", "oldest"}:
        errors.append("Choose a valid review sort order.")
        sort_order = "newest"

    reviews = all_reviews
    if rating_filter:
        reviews = reviews.filter(rating=int(rating_filter))
    reviews = (
        reviews.select_related("customer__user", "booking__service")
        .order_by(
            "created_at" if sort_order == "oldest" else "-created_at",
            "pk" if sort_order == "oldest" else "-pk",
        )
    )
    review_page = Paginator(reviews, 20).get_page(request.GET.get("page"))
    query_params = request.GET.copy()
    query_params.pop("page", None)

    return render(
        request,
        "accounts/provider/reviews.html",
        {
            "reviews": review_page.object_list,
            "review_page": review_page,
            "average_rating": stats["average"],
            "total_reviews": stats["total"],
            "rating_values": range(1, 6),
            "rating_distribution": rating_distribution,
            "rating_filter": rating_filter,
            "sort_order": sort_order,
            "filter_errors": errors,
            "filter_query": query_params.urlencode(),
            "page_title": "Reviews",
            "active_nav": "reviews",
        },
    )


@login_required
def provider_notifications(request):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != "provider":
        return redirect("accounts:public:home")
    notification_queryset = Notification.objects.filter(user=request.user)
    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "mark_all":
            notification_queryset.filter(is_read=False).update(is_read=True)
            messages.success(request, "All notifications marked as read.")
        elif action == "mark_read":
            notification = get_object_or_404(
                notification_queryset,
                pk=request.POST.get("notification_id"),
            )
            if not notification.is_read:
                notification.is_read = True
                notification.save(update_fields=["is_read"])
                messages.success(request, "Notification marked as read.")
        else:
            messages.error(request, "Choose a valid notification action.")
        return redirect("accounts:provider:notifications")

    notification_page = Paginator(
        notification_queryset.select_related(
            "booking__customer",
            "booking__service",
        ).order_by("-created_at", "-pk"),
        25,
    ).get_page(request.GET.get("page"))
    unread_count = notification_queryset.filter(is_read=False).count()
    return render(
        request,
        "accounts/provider/notifications.html",
        {
            "notifications": notification_page.object_list,
            "notification_page": notification_page,
            "unread_count": unread_count,
            "page_title": "Notifications",
            "active_nav": None,
        },
    )

# =========================================================

# EDIT PROVIDER PROFILE

# =========================================================

@login_required

def edit_provider_profile(request):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != "provider":
        return redirect("accounts:public:home")
    form = ProviderProfileForm(
        request.POST or None,
        request.FILES or None,
        instance=profile,
    )
    if request.method == "POST":
        if form.is_valid():
            form.save()
            messages.success(request, "Your provider profile has been updated.")
            return redirect("accounts:provider:profile")

    return render(
        request,
        "accounts/provider/edit_profile.html",
        {
            "profile": profile,
            "form": form,
            "page_title": "Edit Profile",
            "active_nav": "profile",
            "location_reverse_url": reverse("services:location_reverse"),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def provider_settings(request):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != "provider":
        return redirect("accounts:public:home")
    form = ProviderNotificationPreferencesForm(
        request.POST or None,
        instance=profile,
    )
    if request.method == "POST":
        if form.is_valid():
            form.save()
            messages.success(
                request,
                "Your in-app notification preferences were saved.",
            )
            return redirect("accounts:provider:settings")

    return render(
        request,
        "accounts/provider/settings.html",
        {
            "profile": profile,
            "preferences_form": form,
            "page_title": "Settings",
            "active_nav": "settings",
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def provider_email_update(request):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != "provider":
        return redirect("accounts:public:home")

    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()
        try:
            validate_email(email)
        except ValidationError:
            messages.error(request, "Enter a valid email address.")
            return redirect("accounts:provider:settings")

        if User.objects.filter(email__iexact=email).exclude(
            pk=request.user.pk
        ).exists():
            messages.error(request, "That email address is already in use.")
            return redirect("accounts:provider:settings")
        if email == request.user.email.lower():
            messages.info(request, "That is already your current email.")
            return redirect("accounts:provider:settings")

        existing_verification = EmailChangeVerification.objects.filter(
            user=request.user
        ).first()
        if (
            existing_verification
            and existing_verification.created_at
            > timezone.now() - timedelta(seconds=60)
        ):
            messages.error(
                request,
                "Wait a minute before requesting another verification code.",
            )
            return redirect("accounts:provider:settings")

        otp = generate_email_otp()
        EmailChangeVerification.objects.update_or_create(
            user=request.user,
            defaults={
                "pending_email": email,
                "otp_hash": hash_otp(otp),
                "expires_at": timezone.now() + timedelta(minutes=10),
                "attempts": 0,
                "created_at": timezone.now(),
            },
        )
        try:
            send_mail(
                subject="Verify your SewaSense email change",
                message=(
                    f"Your SewaSense email update verification code is: {otp}\n\n"
                    "This code is valid for 10 minutes."
                ),
                from_email=None,
                recipient_list=[email],
                fail_silently=False,
            )
        except (OSError, smtplib.SMTPException):
            EmailChangeVerification.objects.filter(user=request.user).delete()
            messages.error(
                request,
                "We could not send a verification code. Your email was not changed.",
            )
            return redirect("accounts:provider:settings")

        request.session["provider_email_change_user_id"] = request.user.id
        messages.info(request, f"A verification code was sent to {email}.")
        return redirect("accounts:provider:verify_email_change")

    return redirect("accounts:provider:settings")


@login_required
@require_http_methods(["GET", "POST"])
def provider_verify_email_change(request):
    profile = _profile_for_user(request.user)
    if (
        not profile
        or profile.role != "provider"
        or request.session.get("provider_email_change_user_id")
        != request.user.id
    ):
        return redirect("accounts:provider:settings")
    verification = get_object_or_404(
        EmailChangeVerification,
        user=request.user,
    )

    error = ""
    if request.method == "POST":
        otp = request.POST.get("otp", "").strip()
        if not otp.isdigit() or len(otp) != 6:
            error = "Enter a valid six-digit verification code."
        elif verification.attempts >= 5:
            error = "Too many incorrect attempts. Request a new email change."
        elif timezone.now() > verification.expires_at:
            error = "This code has expired. Request a new email change."
        elif hash_otp(otp) != verification.otp_hash:
            verification.attempts += 1
            verification.save(update_fields=["attempts"])
            error = "That verification code is incorrect."
        elif User.objects.filter(
            email__iexact=verification.pending_email
        ).exclude(pk=request.user.pk).exists():
            error = "That email address is now in use. Start the update again."
        else:
            new_email = verification.pending_email
            with transaction.atomic():
                request.user.email = new_email
                request.user.save(update_fields=["email"])
                verification.delete()
                create_user_notification(
                    user=request.user,
                    notification_type="account",
                    message="Your account email address was updated.",
                )
            request.session.pop("provider_email_change_user_id", None)
            messages.success(request, "Your email address has been verified and updated.")
            return redirect("accounts:provider:settings")

    return render(
        request,
        "accounts/provider/verify_email_change.html",
        {
            "pending_email": verification.pending_email,
            "error": error,
            "page_title": "Verify Email",
            "active_nav": "settings",
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def provider_change_password(request):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != "provider":
        return redirect("accounts:public:home")
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        create_user_notification(
            user=user,
            notification_type="account",
            message="Your account password was changed.",
        )
        messages.success(request, "Your password was changed successfully.")
        return redirect("accounts:provider:settings")
    return render(
        request,
        "accounts/provider/change_password.html",
        {
            "form": form,
            "page_title": "Change Password",
            "active_nav": "settings",
        },
    )

# =========================================================

# ACCEPT BOOKING

# =========================================================

def _provider_booking_action_redirect(request):
    if request.POST.get("return_to") == "bookings":
        return redirect("accounts:provider:bookings")
    return redirect("accounts:provider:dashboard")


@login_required

@require_POST

def accept_booking(request, booking_id):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        messages.error(request, "Only service providers can accept bookings.")
        return redirect("accounts:public:home")
    with transaction.atomic():
        booking = get_object_or_404(
            Booking.objects.select_for_update(),
            id=booking_id,
            provider=provider,
        )
        if booking.status != "pending":
            messages.error(request, "Only pending bookings can be accepted.")
            return _provider_booking_action_redirect(request)
        offer = (
            PriceOffer.objects.select_for_update()
            .filter(
                booking=booking,
                offered_by=booking.customer,
                offer_status="pending",
            )
            .order_by("-created_at")
            .first()
        )
        if offer is None or offer.offered_price <= Decimal("0"):
            messages.error(
                request,
                "No valid pending customer price offer was found. "
                "Please agree on a valid price before accepting this booking.",
            )
            return _provider_booking_action_redirect(request)
        # IMPORTANT:
        # This preserves the current implementation's customer-offer acceptance.
        # It does not implement counter-offers or minimum-charge validation because
        # the relevant model field names and negotiation views have not been verified.
        offer.offer_status = "accepted"
        offer.save(update_fields=["offer_status"])
        PriceOffer.objects.filter(
            booking=booking,
            offer_status="pending",
        ).exclude(pk=offer.pk).update(offer_status="rejected")
        booking.final_price = offer.offered_price
        booking.status = "accepted"
        booking.save(update_fields=["final_price", "status"])
        create_user_notification(
            user=booking.customer.user,
            booking=booking,
            notification_type="status",
            message=f"Your {booking.service.name} booking was accepted.",
        )
    messages.success(
        request,
        f"Booking accepted. Agreed price: NPR {booking.final_price:.2f}.",
    )
    return _provider_booking_action_redirect(request)

# =========================================================

# DECLINE BOOKING

# =========================================================

@login_required

@require_POST

def decline_booking(request, booking_id):
    """Allow the assigned provider to decline a pending booking."""
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        messages.error(request, "Only service providers can decline bookings.")
        return redirect("accounts:public:home")
    with transaction.atomic():
        booking = get_object_or_404(
            Booking.objects.select_for_update(),
            id=booking_id,
            provider=provider,
        )
        if booking.status != "pending":
            messages.error(request, "Only pending bookings can be declined.")
            return _provider_booking_action_redirect(request)
        booking.status = "declined"
        booking.save(update_fields=["status"])
        create_user_notification(
            user=booking.customer.user,
            booking=booking,
            notification_type="status",
            message=f"Your {booking.service.name} booking was declined.",
        )
        PriceOffer.objects.filter(
            booking=booking,
            offer_status="pending",
        ).update(offer_status="rejected")
    messages.success(request, "Booking declined successfully.")
    return _provider_booking_action_redirect(request)

# =========================================================

# START BOOKING

# =========================================================

@login_required

@require_POST

def start_booking(request, booking_id):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        messages.error(request, "Only service providers can start bookings.")
        return redirect("accounts:public:home")
    with transaction.atomic():
        booking = get_object_or_404(
            Booking.objects.select_for_update(),
            id=booking_id,
            provider=provider,
        )
        if booking.status not in {"accepted", "confirmed"}:
            messages.error(
                request,
                "Only accepted or confirmed bookings can be started.",
            )
            return _provider_booking_action_redirect(request)
        booking.status = "in_progress"
        booking.save(update_fields=["status"])
        create_user_notification(
            user=booking.customer.user,
            booking=booking,
            notification_type="status",
            message=f"Your {booking.service.name} service is now in progress.",
        )
    messages.success(request, "The service has been marked as in progress.")
    return _provider_booking_action_redirect(request)

# =========================================================

# COMPLETE BOOKING

# =========================================================

@login_required

@require_POST

def complete_booking(request, booking_id):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        messages.error(request, "Only service providers can complete bookings.")
        return redirect("accounts:public:home")
    with transaction.atomic():
        booking = get_object_or_404(
            Booking.objects.select_for_update(),
            id=booking_id,
            provider=provider,
        )
        if booking.status != "in_progress":
            messages.error(
                request,
                "Only in-progress bookings can be completed.",
            )
            return _provider_booking_action_redirect(request)
        booking.status = "completed"
        booking.save(update_fields=["status", "updated_at"])
        create_user_notification(
            user=booking.customer.user,
            booking=booking,
            notification_type="status",
            message=f"Your {booking.service.name} service was marked complete.",
        )
    messages.success(request, "Booking marked as completed.")
    return _provider_booking_action_redirect(request)

# =========================================================

# ADMIN DASHBOARD

# =========================================================

@login_required

@user_passes_test(_is_staff)

def admin_dashboard(request):
    return render(
        request,
        "accounts/admin/dashboard.html",
        {
            "total_users": User.objects.count(),
            "total_customers": Profile.objects.filter(
                role="customer"
            ).count(),
            "total_providers": Profile.objects.filter(
                role="provider"
            ).count(),
            "total_bookings": Booking.objects.count(),
            "recent_bookings": (
                Booking.objects.select_related(
                    "customer__user",
                    "provider__user",
                    "service",
                )
                .order_by("-created_at")[:10]
            ),
        },
    )

# =========================================================

# ADMIN USERS

# =========================================================

@login_required
@user_passes_test(_is_staff)
def admin_users(request):
    # Get the search text from the URL
    query = request.GET.get("q", "").strip()

    # Get all users, newest first
    users = User.objects.select_related(
        "profile"
    ).order_by("-date_joined")

    # Search users when a search term is provided
    if query:
        users = users.filter(
            Q(username__icontains=query)
            | Q(email__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(profile__full_name__icontains=query)
            | Q(profile__phone__icontains=query)
        )

    # Prepare data for the template
    context = {
        "users": users,
        "query": query,
        "total_users": User.objects.count(),
        "total_customers": Profile.objects.filter(
            role="customer"
        ).count(),
        "total_providers": Profile.objects.filter(
            role="provider"
        ).count(),
    }

    return render(
        request,
        "accounts/admin/users.html",
        context,
    )


# =========================================================


# =========================================================
# ADMIN MANAGE PROVIDERS
# =========================================================

@login_required
@user_passes_test(_is_staff)
def admin_providers(request):
    query = request.GET.get("q", "").strip()
    selected_status = request.GET.get("status", "").strip()

    providers = User.objects.filter(
        profile__role="provider"
    ).select_related(
        "profile"
    ).order_by("-date_joined")

    # Search providers by name, username, email or phone
    if query:
        providers = providers.filter(
            Q(username__icontains=query)
            | Q(email__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(profile__full_name__icontains=query)
            | Q(profile__phone__icontains=query)
        )

    # Filter by account status
    if selected_status == "active":
        providers = providers.filter(is_active=True)
    elif selected_status == "inactive":
        providers = providers.filter(is_active=False)

    context = {
        "providers": providers,
        "query": query,
        "selected_status": selected_status,
        "total_providers": Profile.objects.filter(
            role="provider"
        ).count(),
        "active_providers": Profile.objects.filter(
            role="provider",
            user__is_active=True,
        ).count(),
        "inactive_providers": Profile.objects.filter(
            role="provider",
            user__is_active=False,
        ).count(),
    }

    return render(
        request,
        "accounts/admin/providers.html",
        context,
    )


# ADMIN USER DETAIL

# =========================================================

@login_required

@user_passes_test(_is_staff)

def admin_user_detail(request, user_id):
    selected_user = get_object_or_404(
        User.objects.select_related("profile"),
        id=user_id,
    )
    user_bookings = (
        Booking.objects.filter(
            Q(customer__user=selected_user)
            | Q(provider__user=selected_user)
        )
        .select_related("customer__user", "provider__user", "service")
        .order_by("-created_at")
    )
    return render(
        request,
        "accounts/admin/user_detail.html",
        {
            "selected_user": selected_user,
            "profile_user": selected_user,
            "user_bookings": user_bookings,
            "bookings": user_bookings,
        },
    )



# =========================================================
# ADMIN BOOKING HISTORY
# =========================================================

@login_required
@user_passes_test(_is_staff)
def admin_booking_history(request):
    query = request.GET.get("q", "").strip()
    selected_status = request.GET.get("status", "").strip()
    start_date = request.GET.get("start_date", "").strip()
    end_date = request.GET.get("end_date", "").strip()

    bookings = Booking.objects.select_related(
        "customer__user",
        "provider__user",
        "service",
    ).order_by("-created_at")

    # Search by booking ID, customer, provider or service
    if query:
        search_filter = (
            Q(customer__user__username__icontains=query)
            | Q(customer__full_name__icontains=query)
            | Q(provider__user__username__icontains=query)
            | Q(provider__full_name__icontains=query)
            | Q(service__name__icontains=query)
        )

        if query.isdigit():
            search_filter |= Q(id=int(query))

        bookings = bookings.filter(search_filter)

    # Filter by booking status
    valid_statuses = {
        value for value, label in Booking._meta.get_field(
            "status"
        ).choices
    }

    if selected_status in valid_statuses:
        bookings = bookings.filter(status=selected_status)
    else:
        selected_status = ""

    # Filter by the actual requested service date
    if start_date:
        bookings = bookings.filter(booking_date__gte=start_date)

    if end_date:
        bookings = bookings.filter(booking_date__lte=end_date)

    context = {
        "bookings": bookings,
        "query": query,
        "selected_status": selected_status,
        "start_date": start_date,
        "end_date": end_date,
        "total_bookings": Booking.objects.count(),
    }

    return render(
        request,
        "accounts/admin/booking_history.html",
        context,
    )
