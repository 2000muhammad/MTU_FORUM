from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import UserProfile
from core.password_policy import mark_temporary_password


class PasswordPolicyRemovalTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("policy-user", password="old-password")
        self.profile = UserProfile.objects.create(user=self.user, telegram_id=12345)

    def test_old_password_does_not_expire_or_redirect(self):
        self.profile.password_changed_at = timezone.now() - timedelta(days=365)
        self.profile.save(update_fields=["password_changed_at"])

        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)

    def test_restored_password_has_no_temporary_expiry(self):
        mark_temporary_password(self.user)
        self.profile.refresh_from_db()

        self.assertIsNone(self.profile.temporary_password_expires_at)
        self.assertIsNone(self.profile.password_reminder_sent_on)
