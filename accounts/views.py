from datetime import timedelta

from decimal import Decimal

import hashlib

import json

import secrets

from django.contrib import messages

from django.contrib.auth import authenticate, login, logout

from django.contrib.auth.decorators import login_required, user_passes_test

from django.contrib.auth.models import User

from django.core.mail import send_mail

from django.db import transaction

from django.db.models import Q

from django.http import JsonResponse

from django.shortcuts import get_object_or_404, redirect, render

from django.utils import timezone

from django.views.decorators.http import require_POST

from bookings.models import Booking, PriceOffer

from services.models import ProviderService, Service, ServiceCategory

from .forms import RegistrationForm

from .models import EmailVerification, Profile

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
        return redirect("customer_dashboard")
    if profile.role == "provider":
        has_services = ProviderService.objects.filter(
            provider=profile,
            is_active=True,
            service__is_active=True,
            service__category__is_active=True,
        ).exists()
        if not has_services:
            return redirect("provider_select_services")
        return redirect("provider_dashboard")
    return redirect("home")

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
        return redirect("admin_dashboard")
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
    return redirect("verify_email")

# =========================================================

# VERIFY EMAIL

# =========================================================

def verify_email(request):
    user_id = request.session.get("email_verification_user_id")
    if not user_id:
        return redirect("register")
    user = get_object_or_404(User, id=user_id)
    if user.is_active:
        request.session.pop("email_verification_user_id", None)
        return redirect("login")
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
    return redirect("login")

# =========================================================

# RESEND EMAIL OTP

# =========================================================

@require_POST

def resend_email_otp(request):
    user_id = request.session.get("email_verification_user_id")
    if not user_id:
        return redirect("register")
    user = get_object_or_404(User, id=user_id)
    if user.is_active:
        request.session.pop("email_verification_user_id", None)
        return redirect("login")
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
    return redirect("login")

# =========================================================

# CUSTOMER DASHBOARD

# =========================================================

@login_required

def customer_dashboard(request):
    customer = _profile_for_user(request.user)
    if not customer or customer.role != "customer":
        return redirect("home")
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
        return redirect("home")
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
        return redirect("home")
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
        return redirect("home")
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
    return redirect("customer_profile")

# =========================================================

# CUSTOMER BOOKINGS

# =========================================================

@login_required

def customer_my_bookings(request):
    customer = _profile_for_user(request.user)
    if not customer or customer.role != "customer":
        return redirect("home")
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
        return redirect("home")
    pending_requests = (
        Booking.objects.filter(provider=provider, status="pending")
        .select_related("customer__user", "service")
        .order_by("-created_at")
    )
    active_jobs = (
        Booking.objects.filter(
            provider=provider,
            status__in=["accepted", "confirmed", "in_progress"],
        )
        .select_related("customer__user", "service")
        .order_by("-created_at")
    )
    completed_jobs = (
        Booking.objects.filter(provider=provider, status="completed")
        .select_related("customer__user", "service")
        .order_by("-updated_at")
    )
    # This assumes Booking has a reverse relation named "payment" and that
    # Payment.payment_status uses "successful". Verify these names in models.py.
    paid_completed_jobs = completed_jobs.filter(payment__payment_status="successful")
    total_earnings = sum(
        (booking.final_price or Decimal("0.00"))
        for booking in paid_completed_jobs
    )
    return render(
        request,
        "accounts/provider/dashboard.html",
        {
            "provider": provider,
            "pending_requests": pending_requests,
            "active_jobs": active_jobs,
            "completed_jobs": completed_jobs,
            "total_earnings": total_earnings,
        },
    )

# =========================================================

# PROVIDER SELECT SERVICES

# =========================================================

@login_required

def provider_select_services(request):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("home")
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
    return redirect("provider_dashboard")

# =========================================================

# PROVIDER SERVICES

# =========================================================

@login_required

def provider_services(request):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("home")
    services = (
        ProviderService.objects.filter(provider=provider)
        .select_related("service", "service__category")
        .order_by("service__name")
    )
    return render(
        request,
        "accounts/provider/services.html",
        {
            "provider": provider,
            "provider_services": services,
            "services": services,
        },
    )

# =========================================================

# PROVIDER PROFILE

# =========================================================

@login_required

def provider_profile(request):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != "provider":
        return redirect("home")
    return render(
        request,
        "accounts/provider/profile.html",
        {"profile": profile},
    )

# =========================================================

# EDIT PROVIDER PROFILE

# =========================================================

@login_required

def edit_provider_profile(request):
    profile = _profile_for_user(request.user)
    if not profile or profile.role != "provider":
        return redirect("home")
    if request.method != "POST":
        return render(
            request,
            "accounts/provider/edit_profile.html",
            {"profile": profile},
        )
    full_name = request.POST.get("full_name", "").strip()
    phone = request.POST.get("phone", "").strip()
    address = request.POST.get("address", "").strip()
    city = request.POST.get("city", "").strip()
    if phone and (not phone.isdigit() or len(phone) != 10):
        return render(
            request,
            "accounts/provider/edit_profile.html",
            {
                "profile": profile,
                "error": "Phone number must contain exactly 10 digits.",
            },
        )
    if phone and Profile.objects.filter(phone=phone).exclude(pk=profile.pk).exists():
        return render(
            request,
            "accounts/provider/edit_profile.html",
            {
                "profile": profile,
                "error": "This phone number is already registered.",
            },
        )
    profile.full_name = full_name
    profile.phone = phone
    profile.address = address
    profile.city = city
    if "urgent_service_enabled" in request.POST:
        profile.urgent_service_enabled = (
            request.POST.get("urgent_service_enabled") == "on"
        )
    if "is_online" in request.POST:
        profile.is_online = request.POST.get("is_online") == "on"
    if request.FILES.get("profile_photo"):
        profile.profile_photo = request.FILES["profile_photo"]
    profile.save()
    messages.success(request, "Your provider profile has been updated.")
    return redirect("provider_profile")

# =========================================================

# ACCEPT BOOKING

# =========================================================

@login_required

@require_POST

def accept_booking(request, booking_id):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("home")
    with transaction.atomic():
        booking = get_object_or_404(
            Booking.objects.select_for_update(),
            id=booking_id,
            provider=provider,
            status="pending",
        )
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
            return redirect("provider_dashboard")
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
    messages.success(
        request,
        f"Booking accepted. Agreed price: NPR {booking.final_price:.2f}.",
    )
    return redirect("provider_dashboard")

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
        return redirect("home")
    with transaction.atomic():
        booking = get_object_or_404(
            Booking.objects.select_for_update(),
            id=booking_id,
            provider=provider,
        )
        if booking.status != "pending":
            messages.error(request, "Only pending bookings can be declined.")
            return redirect("provider_dashboard")
        booking.status = "declined"
        booking.save(update_fields=["status"])
        PriceOffer.objects.filter(
            booking=booking,
            offer_status="pending",
        ).update(offer_status="rejected")
    messages.success(request, "Booking declined successfully.")
    return redirect("provider_dashboard")

# =========================================================

# START BOOKING

# =========================================================

@login_required

@require_POST

def start_booking(request, booking_id):
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("home")
    booking = get_object_or_404(
        Booking,
        id=booking_id,
        provider=provider,
        status__in=["accepted", "confirmed"],
    )
    booking.status = "in_progress"
    booking.save(update_fields=["status"])
    messages.success(request, "The service has been marked as in progress.")
    return redirect("provider_dashboard")

# =========================================================

# COMPLETE BOOKING

# =========================================================

@login_required

@require_POST

def complete_booking(request, booking_id):
    """
    Provider-side completion action.
    Current model/status information supplied so far does not establish an
    intermediate 'awaiting customer confirmation' status. Therefore this
    function intentionally does NOT set the booking to COMPLETED. The final
    customer-confirmation workflow must be implemented after checking the
    Booking model's supported status choices and existing customer views.
    """
    provider = _profile_for_user(request.user)
    if not provider or provider.role != "provider":
        return redirect("home")
    booking = get_object_or_404(
        Booking,
        id=booking_id,
        provider=provider,
        status="in_progress",
    )
    messages.warning(
        request,
        "Customer-confirmed completion is not configured yet. "
        "The booking status has not been changed.",
    )
    return redirect("provider_dashboard")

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
