from django.contrib.auth.hashers import check_password
from django.utils import timezone

from .models import PasswordHistory, UserProfile


def archive_current_password(user):
    if user.password:
        PasswordHistory.objects.create(user=user, encoded_password=user.password)
        stale_ids = list(user.password_history.values_list("id", flat=True)[5:])
        if stale_ids:
            PasswordHistory.objects.filter(id__in=stale_ids).delete()


def password_was_used(user, raw_password):
    if user.check_password(raw_password):
        return True
    return any(
        check_password(raw_password, encoded)
        for encoded in user.password_history.values_list("encoded_password", flat=True)[:5]
    )


def mark_password_changed(user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.password_changed_at = timezone.now()
    profile.temporary_password_expires_at = None
    profile.password_reminder_sent_on = None
    profile.save(update_fields=[
        "password_changed_at", "temporary_password_expires_at",
        "password_reminder_sent_on", "updated_at",
    ])
    return profile


def mark_temporary_password(user):
    return mark_password_changed(user)
