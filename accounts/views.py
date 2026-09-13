from django.contrib.auth.models import User
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404

from .models import Profile
from bookings.models import Booking


def login_view(request):

    if request.method == 'POST':

        username = request.POST['username']
        password = request.POST['password']

        user = authenticate(
            request,
            username=username,
            password=password
        )

        if user is not None:

            login(request, user)

            # Check if the user is an administrator
            if user.is_staff:
                return redirect('admin_dashboard')

            # Check the SewaSense user role
            if user.profile.role == 'customer':
                return redirect('customer_dashboard')

            elif user.profile.role == 'provider':
                return redirect('provider_dashboard')

        return render(
            request,
            'accounts/login.html',
            {
                'error': 'Invalid username or password.'
            }
        )

    return render(
        request,
        'accounts/login.html'
    )


def home(request):

    return render(
        request,
        'accounts/home.html'
    )


def register_view(request):

    if request.method == 'POST':

        username = request.POST['username']
        email = request.POST['email']
        password = request.POST['password']
        role = request.POST['role']
        phone = request.POST['phone']
        address = request.POST['address']

        # Check if username already exists
        if User.objects.filter(username=username).exists():

            return render(
                request,
                'accounts/register.html',
                {
                    'error': 'Username already exists. Please choose another username.'
                }
            )

        # Create user account
        user = User.objects.create_user(
            username=username,
            email=email,
            password=password
        )

        # Create SewaSense profile
        Profile.objects.create(
            user=user,
            role=role,
            phone=phone,
            address=address
        )

        # Automatically login after registration
        login(request, user)

        # Redirect according to role
        if role == 'customer':
            return redirect('customer_dashboard')

        elif role == 'provider':
            return redirect('provider_dashboard')

    return render(
        request,
        'accounts/register.html'
    )


@login_required
def logout_view(request):

    logout(request)

    return redirect('login')


# =========================================================
# CUSTOMER DASHBOARD
# =========================================================

@login_required
def customer_dashboard(request):

    if request.user.profile.role != 'customer':
        return redirect('home')

    bookings = Booking.objects.filter(
        customer=request.user.profile
    ).select_related(
        'service',
        'provider__user'
    ).order_by('-created_at')[:5]

    return render(
        request,
        'accounts/customer/dashboard.html',
        {
            'bookings': bookings
        }
    )


# =========================================================
# CUSTOMER PROFILE
# =========================================================

@login_required
def customer_profile(request):

    if request.user.profile.role != 'customer':
        return redirect('home')

    profile = request.user.profile

    return render(
        request,
        'accounts/customer/profile.html',
        {
            'profile': profile
        }
    )


@login_required
def edit_customer_profile(request):

    if request.user.profile.role != 'customer':
        return redirect('home')

    profile = request.user.profile

    if request.method == 'POST':

        profile.full_name = request.POST['full_name']
        profile.phone = request.POST['phone']
        profile.address = request.POST['address']
        profile.city = request.POST['city']

        if request.FILES.get('profile_photo'):
            profile.profile_photo = request.FILES['profile_photo']

        profile.save()

        return redirect('customer_profile')

    return render(
        request,
        'accounts/customer/edit_profile.html',
        {
            'profile': profile
        }
    )


# =========================================================
# PROVIDER DASHBOARD
# =========================================================

@login_required
def provider_dashboard(request):

    if request.user.profile.role != 'provider':
        return redirect('home')

    provider = request.user.profile

    # New booking requests
    pending_requests = Booking.objects.filter(
        provider=provider,
        status='pending'
    ).select_related(
        'customer__user',
        'service'
    ).order_by('-created_at')

    # Active jobs
    active_jobs = Booking.objects.filter(
        provider=provider,
        status__in=[
            'accepted',
            'confirmed',
            'in_progress'
        ]
    ).select_related(
        'customer__user',
        'service'
    ).order_by('-created_at')

    # Completed bookings
    completed_jobs = Booking.objects.filter(
        provider=provider,
        status='completed'
    ).select_related(
        'customer__user',
        'service'
    ).order_by('-updated_at')

    # Only successfully paid completed bookings count as earnings
    paid_completed_jobs = completed_jobs.filter(
        payment__payment_status='successful'
    )

    # Calculate total earnings
    total_earnings = sum(
        booking.final_price or 0
        for booking in paid_completed_jobs
    )

    return render(
        request,
        'accounts/provider/dashboard.html',
        {
            'pending_requests': pending_requests,
            'active_jobs': active_jobs,
            'completed_jobs': completed_jobs,
            'total_earnings': total_earnings,
        }
    )
# =========================================================
# PROVIDER ACCEPT BOOKING
# =========================================================

@login_required
def accept_booking(request, booking_id):

    if request.user.profile.role != 'provider':
        return redirect('home')

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        provider=request.user.profile,
        status='pending'
    )

    booking.status = 'accepted'
    booking.save()

    return redirect('provider_dashboard')

# =========================================================
# PROVIDER DECLINE BOOKING
# =========================================================

@login_required
def decline_booking(request, booking_id):

    if request.user.profile.role != 'provider':
        return redirect('home')

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        provider=request.user.profile,
        status='pending'
    )

    booking.status = 'declined'
    booking.save()

    return redirect('provider_dashboard')


# =========================================================
# PROVIDER START BOOKING
# =========================================================

@login_required
def start_booking(request, booking_id):

    if request.user.profile.role != 'provider':
        return redirect('home')

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        provider=request.user.profile,
        status='accepted'
    )

    booking.status = 'in_progress'
    booking.save()

    return redirect('provider_dashboard')


# =========================================================
# PROVIDER COMPLETE BOOKING
# =========================================================

@login_required
def complete_booking(request, booking_id):

    if request.user.profile.role != 'provider':
        return redirect('home')

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        provider=request.user.profile,
        status='in_progress'
    )

    booking.status = 'completed'
    booking.save()

    return redirect('provider_dashboard')


# =========================================================
# PROVIDER PROFILE
# =========================================================

@login_required
def provider_profile(request):

    if request.user.profile.role != 'provider':
        return redirect('home')

    profile = request.user.profile

    return render(
        request,
        'accounts/provider/profile.html',
        {
            'profile': profile
        }
    )


# =========================================================
# ADMIN DASHBOARD
# =========================================================

@login_required
def admin_dashboard(request):

    if not request.user.is_staff:
        return redirect('home')

    total_users = User.objects.count()

    total_customers = Profile.objects.filter(
        role='customer'
    ).count()

    total_providers = Profile.objects.filter(
        role='provider'
    ).count()

    return render(
        request,
        'accounts/admin/dashboard.html',
        {
            'total_users': total_users,
            'total_customers': total_customers,
            'total_providers': total_providers,
        }
    )


# =========================================================
# ADMIN USER MANAGEMENT
# =========================================================

@login_required
def admin_users(request):

    if not request.user.is_staff:
        return redirect('home')

    users = User.objects.select_related('profile').all()

    return render(
        request,
        'accounts/admin/users.html',
        {
            'users': users
        }
    )


# =========================================================
# ADMIN USER DETAIL
# =========================================================

@login_required
def admin_user_detail(request, user_id):

    if not request.user.is_staff:
        return redirect('home')

    user = User.objects.select_related('profile').get(
        id=user_id
    )

    return render(
        request,
        'accounts/admin/user_detail.html',
        {
            'selected_user': user
        }
    )