from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from accounts.models import Profile
from bookings.models import Booking
from bookings.notifications import create_user_notification

from .forms import ReviewForm
from .models import Review


def _customer_profile_or_404(user):
    return get_object_or_404(Profile, user=user, role="customer")


@login_required
def customer_reviews(request):
    customer = _customer_profile_or_404(request.user)
    reviews = (
        Review.objects.filter(customer=customer)
        .select_related("booking__service", "provider__user")
        .order_by("-created_at")
    )
    completed_bookings = (
        Booking.objects.filter(customer=customer, status="completed")
        .select_related("service", "provider__user")
        .order_by("-created_at")
    )
    reviewed_booking_ids = set(
        reviews.values_list("booking_id", flat=True)
    )
    return render(
        request,
        "reviews/customer_reviews.html",
        {
            "customer": customer,
            "reviews": reviews,
            "completed_bookings": completed_bookings,
            "reviewed_booking_ids": reviewed_booking_ids,
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def booking_review(request, booking_id):
    customer = _customer_profile_or_404(request.user)
    booking = get_object_or_404(
        Booking.objects.select_related("service", "provider__user"),
        id=booking_id,
        customer=customer,
        status="completed",
    )
    review = Review.objects.filter(booking=booking).first()
    if review and review.customer_id != customer.id:
        raise Http404

    form = ReviewForm(request.POST or None, instance=review)
    if request.method == "POST" and form.is_valid():
        is_new_review = review is None
        review = form.save(commit=False)
        review.customer = customer
        review.provider = booking.provider
        review.booking = booking
        review.save()
        if is_new_review:
            create_user_notification(
                user=booking.provider.user,
                booking=booking,
                notification_type="review",
                message=(
                    f"{customer.full_name or customer.user.username} left "
                    f"a {review.rating}-star review for {booking.service.name}."
                ),
            )
        messages.success(request, "Your review has been saved.")
        return redirect("accounts:customer:reviews:my_reviews")

    return render(
        request,
        "reviews/booking_review.html",
        {
            "customer": customer,
            "booking": booking,
            "form": form,
        },
    )
