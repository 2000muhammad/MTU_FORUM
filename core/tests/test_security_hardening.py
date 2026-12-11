import json
import re

from django.contrib.auth.models import User
from django.core import mail
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from core.models import SiteRole, UserProfile
from core.security import client_ip, is_locked, record_failure

LOCMEM = "django.core.mail.backends.locmem.EmailBackend"


def _role(code, **flags):
    role, _ = SiteRole.objects.get_or_create(code=code, defaults={"name": code})
    for key, value in flags.items():
        setattr(role, key, value)
    role.is_active = True
    role.save()
    return role


class ClientIpTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_forwarded_header_is_ignored_without_trusted_proxy(self):
        request = self.factory.get("/", HTTP_X_FORWARDED_FOR="1.2.3.4", REMOTE_ADDR="10.0.0.9")
        self.assertEqual(client_ip(request), "10.0.0.9")

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_trusted_proxy_uses_rightmost_forwarded_address(self):
        request = self.factory.get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 1.2.3.4", REMOTE_ADDR="10.0.0.9")
        self.assertEqual(client_ip(request), "1.2.3.4")

    def test_rotating_forwarded_header_does_not_reset_lockout(self):
        for index in range(5):
            request = self.factory.post("/", HTTP_X_FORWARDED_FOR=f"9.9.9.{index}", REMOTE_ADDR="10.0.0.9")
            record_failure("login", request, "victim")
        request = self.factory.post("/", HTTP_X_FORWARDED_FOR="8.8.8.8", REMOTE_ADDR="10.0.0.9")
        self.assertTrue(is_locked("login", request, "victim")[0])

    def test_username_is_locked_across_addresses(self):
        for index in range(20):
            request = self.factory.post("/", REMOTE_ADDR=f"10.0.1.{index}")
            record_failure("login", request, "Victim")
        fresh = self.factory.post("/", REMOTE_ADDR="10.0.2.1")
        self.assertTrue(is_locked("login", fresh, "victim")[0])
        self.assertFalse(is_locked("login", fresh, "someone-else")[0])


class PrivilegeEscalationTests(TestCase):
    def setUp(self):
        self.admin_role = _role("admin_role_test", is_admin_role=True, is_staff_role=True)
        self.branch_role = _role("branch_manager", can_users=True)
        self.plain_role = _role("plain_role_test")
        self.manager = User.objects.create_user("branch-boss", password="test-password")
        profile = UserProfile.objects.create(user=self.manager, branch="North")
        profile.roles.set([self.branch_role])
        self.target = User.objects.create_user("branch-worker", password="test-password")
        UserProfile.objects.create(user=self.target, branch="North")
        self.admin = User.objects.create_superuser("north-admin", password="test-password")
        UserProfile.objects.create(user=self.admin, branch="North")
        self.client.force_login(self.manager)

    def test_branch_manager_cannot_bulk_assign_admin_role(self):
        self.client.post(reverse("users"), {
            "action": "bulk_role", "bulk_role": self.admin_role.pk, "selected_users": [self.target.pk],
        })
        self.target.refresh_from_db()
        self.assertFalse(self.target.is_superuser)
        self.assertFalse(self.target.profile.roles.filter(pk=self.admin_role.pk).exists())

    def test_branch_manager_can_bulk_assign_ordinary_role(self):
        self.client.post(reverse("users"), {
            "action": "bulk_role", "bulk_role": self.plain_role.pk, "selected_users": [self.target.pk],
        })
        self.assertTrue(self.target.profile.roles.filter(pk=self.plain_role.pk).exists())

    def test_branch_manager_cannot_reset_or_delete_administrator(self):
        old_hash = self.admin.password
        response = self.client.post(reverse("users"), {"action": "reset_password", "id": self.admin.pk})
        self.assertEqual(response.status_code, 404)
        response = self.client.post(reverse("users"), {"action": "delete", "id": self.admin.pk})
        self.assertEqual(response.status_code, 404)
        self.client.post(reverse("users"), {"action": "bulk_delete", "selected_users": [self.admin.pk]})
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.password, old_hash)

    def test_search_does_not_leak_users_of_other_branches(self):
        other = User.objects.create_user("southern-secret", password="test-password")
        UserProfile.objects.create(user=other, branch="South")
        response = self.client.get(reverse("react_global_search_api"), {"q": "southern-secret"})
        self.assertEqual(response.json()["results"], [])
        response = self.client.get(reverse("react_global_search_api"), {"q": "branch-worker"})
        self.assertEqual([item["subtitle"] for item in response.json()["results"]], ["@branch-worker"])

    def test_database_tools_require_administrator(self):
        settings_role = _role("settings_role_test", can_site_settings=True)
        self.manager.profile.roles.add(settings_role)
        self.assertEqual(self.client.get(reverse("database_export")).status_code, 302)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("database_export"))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("sessions.session", response.content.decode())


class RedirectTests(TestCase):
    def test_favorite_toggle_rejects_external_next(self):
        from core.models import WebPlatform

        user = User.objects.create_user("fav-user", password="test-password")
        platform = WebPlatform.objects.create(name="Portal", url="https://portal.example")
        self.client.force_login(user)
        url = reverse("toggle_web_platform_favorite", kwargs={"pk": platform.pk})
        response = self.client.post(url, {"next": "https://evil.example/"})
        self.assertNotIn("evil.example", response.url)
        response = self.client.post(url, {"next": "/ru/profile/"})
        self.assertEqual(response.url, "/ru/profile/")


class FaceLoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("face-user", password="test-password")
        self.image = "data:image/png;base64,iVBORw0KGgo="

    def _post(self):
        return self.client.post(
            reverse("face_login"),
            data=json.dumps({"username": "face-user", "image": self.image}),
            content_type="application/json",
        )

    def test_local_photo_hash_login_is_disabled_by_default(self):
        response = self._post()
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("score", response.json())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_face_login_is_locked_after_repeated_failures(self):
        for _ in range(5):
            self._post()
        self.assertEqual(self._post().status_code, 429)


@override_settings(EMAIL_BACKEND=LOCMEM)
class EmailPasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("mail-user", email="mail-user@example.com", password="old-password-1")

    def _request_link(self):
        response = self.client.post(
            reverse("react_password_reset_email_api"),
            data=json.dumps({"username": "mail-user"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        return re.search(r"http://testserver(\S+)", mail.outbox[-1].body).group(1)

    def test_request_alone_does_not_change_password(self):
        link = self._request_link()
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("old-password-1"))
        self.assertEqual(self.client.get(link).status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("old-password-1"))

    def test_confirming_link_issues_password_once(self):
        link = self._request_link()
        response = self.client.post(link)
        self.assertEqual(response.status_code, 200)
        new_password = response.context["new_password"]
        self.user.refresh_from_db()
        self.assertTrue(new_password and self.user.check_password(new_password))
        self.assertEqual(self.client.post(link).status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))

    def test_bad_token_is_rejected(self):
        link = self._request_link()
        self.assertEqual(self.client.post(link[:-3] + "xx/").status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("old-password-1"))
