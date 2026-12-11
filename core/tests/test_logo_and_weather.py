import io
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from core import site_logo, weather
from core.forms import WebPlatformForm
from core.models import WebPlatform


def png_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "#1f9e8a").save(buffer, "PNG")
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, body="", status=200, headers=None, json_data=None):
        self.status_code = status
        self.headers = headers or {}
        self.encoding = "utf-8"
        self._body = body.encode("utf-8")
        self._json = json_data
        self.is_redirect = status in {301, 302, 303, 307, 308}

    def iter_content(self, size):
        yield self._body

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise site_logo.requests.HTTPError(str(self.status_code))

    def close(self):
        pass


class LogoDiscoveryTests(TestCase):
    def test_internal_addresses_are_refused(self):
        for url in ("http://127.0.0.1/", "http://localhost:8000/", "http://10.0.0.5/", "ftp://example.com/", "file:///etc/passwd"):
            with self.assertRaises(site_logo.LogoLookupError, msg=url):
                site_logo.discover_logo_url(url)

    def test_best_icon_is_chosen_and_made_absolute(self):
        html = (
            '<html><head><link rel="icon" href="/small.ico" sizes="16x16">'
            '<link rel="icon" href="/big.png" sizes="192x192">'
            '<link rel="apple-touch-icon" href="touch.png">'
            '<meta property="og:image" content="https://cdn.example.com/social.jpg"></head></html>'
        )
        with mock.patch.object(site_logo, "_is_public_host", return_value=True), \
                mock.patch.object(site_logo.requests, "get", return_value=FakeResponse(html)):
            self.assertEqual(site_logo.discover_logo_url("https://example.com/app/"), "https://example.com/app/touch.png")

    def test_redirect_to_internal_host_is_refused(self):
        def public(host):
            return host == "example.com"

        redirect = FakeResponse(status=302, headers={"Location": "http://169.254.169.254/latest/"})
        with mock.patch.object(site_logo, "_is_public_host", side_effect=public), \
                mock.patch.object(site_logo.requests, "get", return_value=redirect):
            with self.assertRaises(site_logo.LogoLookupError):
                site_logo.discover_logo_url("https://example.com/")

    def test_page_without_icons_reports_error(self):
        with mock.patch.object(site_logo, "_is_public_host", return_value=True), \
                mock.patch.object(site_logo.requests, "get", return_value=FakeResponse("<html></html>")):
            with self.assertRaises(site_logo.LogoLookupError):
                site_logo.discover_logo_url("https://example.com/")


@override_settings(MEDIA_ROOT=None)
class WebPlatformLogoTests(TestCase):
    def setUp(self):
        import tempfile

        self._media = tempfile.TemporaryDirectory()
        self._override = override_settings(MEDIA_ROOT=self._media.name)
        self._override.enable()
        self.addCleanup(self._override.disable)
        self.addCleanup(self._media.cleanup)
        self.admin = get_user_model().objects.create_superuser("logo-admin", "", "x-Pass-12345")
        self.client.force_login(self.admin)
        self.url = reverse("settings_section", kwargs={"section": "web-platforms"})

    def post(self, **data):
        payload = {"section": "web_platform", "action": "save", "usage_count": "0", "sort_order": "0", "is_active": "on"}
        payload.update(data)
        return self.client.post(self.url, payload, follow=True)

    def test_logo_is_taken_from_site_when_nothing_is_given(self):
        with mock.patch("core.views.discover_logo_url", return_value="https://example.com/logo.png") as lookup:
            self.post(name="Example", url="https://example.com/")
        lookup.assert_called_once_with("https://example.com/")
        item = WebPlatform.objects.get(name="Example")
        self.assertEqual(item.image_url, "https://example.com/logo.png")
        self.assertEqual(item.display_image_url, "https://example.com/logo.png")

    def test_failed_lookup_still_saves_and_falls_back_to_favicon(self):
        with mock.patch("core.views.discover_logo_url", side_effect=site_logo.LogoLookupError("Сайт не ответил.")):
            response = self.post(name="Down", url="https://down.example.com/page")
        item = WebPlatform.objects.get(name="Down")
        self.assertEqual(item.image_url, "")
        self.assertEqual(item.display_image_url, "https://down.example.com/favicon.ico")
        self.assertContains(response, "Логотип с сайта получить не удалось")

    def test_uploaded_logo_wins_and_site_is_not_asked(self):
        upload = SimpleUploadedFile("logo.png", png_bytes(), content_type="image/png")
        with mock.patch("core.views.discover_logo_url") as lookup:
            self.post(name="Own", url="https://example.com/", logo=upload)
        lookup.assert_not_called()
        item = WebPlatform.objects.get(name="Own")
        self.assertTrue(item.logo.name.startswith("web-platforms/"))
        self.assertEqual(item.display_image_url, item.logo.url)
        api = self.client.get("/api/public/web-platforms/").json()
        self.assertIn(item.logo.url, str(api))

    def test_fetch_logo_button_refreshes_existing_address(self):
        item = WebPlatform.objects.create(name="Old", url="https://example.com/", image_url="https://example.com/old.png")
        with mock.patch("core.views.discover_logo_url", return_value="https://example.com/new.png"):
            self.post(id=str(item.id), name="Old", url="https://example.com/", image_url=item.image_url, action="fetch_logo")
        item.refresh_from_db()
        self.assertEqual(item.image_url, "https://example.com/new.png")

    def test_not_an_image_is_rejected(self):
        for name, body in (("logo.png", b"not an image"), ("logo.svg", b"<svg onload='x'/>"), ("page.html", b"<html>")):
            form = WebPlatformForm(
                {"name": name, "url": "", "image_url": "", "usage_count": 0, "sort_order": 1},
                {"logo": SimpleUploadedFile(name, body, content_type="image/png")},
            )
            self.assertFalse(form.is_valid(), name)
            self.assertIn("logo", form.errors)


OPEN_METEO_CURRENT = {"current": {"temperature_2m": 3.6, "weather_code": 61, "is_day": 0}}


class WeatherApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_weather_is_public_cached_and_sends_only_the_city(self):
        with mock.patch.object(weather.requests, "get", return_value=FakeResponse(json_data=OPEN_METEO_CURRENT)) as get:
            first = self.client.get("/api/public/weather/")
            second = self.client.get("/api/public/weather/")
        self.assertEqual(first.json(), {"temp": 4, "code": 61, "day": False})
        self.assertEqual(second.json(), first.json())
        self.assertEqual(get.call_count, 1)
        params = get.call_args.kwargs["params"]
        self.assertEqual(set(params), {"latitude", "longitude", "timezone", "current"})

    def test_outage_gives_empty_answer_without_errors(self):
        with mock.patch.object(weather.requests, "get", side_effect=weather.requests.ConnectionError()) as get:
            self.assertEqual(self.client.get("/api/public/weather/").json(), {})
            self.assertEqual(self.client.get("/api/public/weather/").json(), {})
            forecast = self.client.get("/api/public/weather/forecast/").json()
        self.assertEqual(forecast, {"current": None, "hours": [], "days": []})
        self.assertEqual(get.call_count, 2)  # one per kind; the failure itself is cached briefly

    def test_forecast_is_parsed(self):
        raw = {
            "current": {"time": "2026-12-11T10:15", "temperature_2m": 5.4, "apparent_temperature": 2.2,
                        "relative_humidity_2m": 70, "wind_speed_10m": 9.6, "wind_direction_10m": 180,
                        "pressure_msl": 1021.4, "weather_code": 3, "is_day": 1},
            "hourly": {"time": ["2026-12-11T09:00", "2026-12-11T10:00", "2026-12-11T11:00"],
                       "temperature_2m": [4.0, 5.2, 6.1], "weather_code": [3, 3, 2], "is_day": [1, 1, 1],
                       "precipitation_probability": [10, 20, 30]},
            "daily": {"time": ["2026-12-11"], "weather_code": [3], "temperature_2m_max": [7.4],
                      "temperature_2m_min": [-0.6], "precipitation_probability_max": [30],
                      "sunrise": ["2026-12-11T07:38"], "sunset": ["2026-12-11T16:55"], "uv_index_max": [1.84]},
        }
        with mock.patch.object(weather.requests, "get", return_value=FakeResponse(json_data=raw)):
            data = self.client.get("/api/public/weather/forecast/").json()
        self.assertEqual(data["current"]["temp"], 5)
        self.assertEqual([hour["time"] for hour in data["hours"]], ["10:00", "11:00"])
        self.assertEqual(data["days"][0]["sunrise"], "07:38")
        self.assertEqual(data["days"][0]["uv"], 1.8)
