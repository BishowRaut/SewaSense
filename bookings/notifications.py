from .models import Notification


NOTIFICATION_PREFERENCE_FIELDS = {
    "booking": "notify_bookings",
    "status": "notify_bookings",
    "message": "notify_messages",
    "review": "notify_reviews",
    "payment": "notify_payments",
    "account": "notify_account",
}


def create_user_notification(user, notification_type, message, booking=None):
    profile = getattr(user, "profile", None)
    preference_field = NOTIFICATION_PREFERENCE_FIELDS.get(notification_type)
    if (
        profile is not None
        and preference_field
        and not getattr(profile, preference_field)
    ):
        return None

    return Notification.objects.create(
        user=user,
        booking=booking,
        notification_type=notification_type,
        message=message,
    )
