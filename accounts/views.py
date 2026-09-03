from django.contrib.auth.models import User
from django.contrib.auth import authenticate, login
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

    return render(request, 'accounts/login.html')


def home(request):
    return render(request, 'accounts/home.html')


def register_view(request):
    if request.method == 'POST':
        username = request.POST['username']
        email = request.POST['email']
        password = request.POST['password']
        role = request.POST['role']
        phone = request.POST['phone']
        address = request.POST['address']

        user = User.objects.create_user(
            username=username,
            email=email,
            password=password
        )

        Profile.objects.create(
            user=user,
            role=role,
            phone=phone,
            address=address
        )

        # Automatically log in the newly registered user
        login(request, user)

        # Redirect based on selected role
        if role == 'customer':
            return redirect('customer_dashboard')

        elif role == 'provider':
            return redirect('provider_dashboard')

    return render(request, 'accounts/register.html')


def customer_dashboard(request):
    return render(
        request,
        'accounts/customer/dashboard.html'
    )


def provider_dashboard(request):
    return render(
        request,
        'accounts/provider/dashboard.html'
    )


def admin_dashboard(request):
    return render(
        request,
        'accounts/admin/dashboard.html'
    )