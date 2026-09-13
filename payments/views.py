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


@login_required
def process_payment(request, booking_id):
    if request.user.profile.role != 'customer':
        return redirect('home')

    booking = get_object_or_404(
        Booking,
        id=booking_id,
        customer=request.user.profile,
        status='completed'
    )

    if request.method == 'POST':
        payment_method = request.POST.get('payment_method')

    payment = booking.payment

    payment.payment_method = payment_method
    payment.payment_status = 'successful'
    payment.transaction_reference = f"SEWASENSE-{booking.id}"
    payment.save()

    return render(
        request,
        'payments/payment_success.html',
        {
            'booking': booking,
            'payment': payment,
        }
    )