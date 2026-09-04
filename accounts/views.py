from django.contrib.auth.models import User
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect

from .models import Profile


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


# =========================================================
# CUSTOMER DASHBOARD
# =========================================================

@login_required
def customer_dashboard(request):

    if request.user.profile.role != 'customer':
        return redirect('home')

    return render(
        request,
        'accounts/customer/dashboard.html'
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

    return render(
        request,
        'accounts/provider/dashboard.html'
    )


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

    return render(
        request,
        'accounts/admin/dashboard.html'
    )