from django.shortcuts import render

# Create your views here.
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, get_object_or_404, redirect

from bookings.models import Booking


@login_required
def payment_page(request, booking_id):
    if request.user.profile.role != 'customer':
        return redirect('home')

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=request.user.profile,
        status='completed'
    )

    return render(
        request,
        'payments/payment_page.html',
        {
            'booking': booking,
        }
    )