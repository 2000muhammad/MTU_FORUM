from unittest.mock import Mock, patch

import requests
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from core.directory_localization import localize_directory_name
from core.forms import public_intake_texts
from core.models import DashboardQuote
from core.quote_translation import complete_translations
from core.templatetags.ui_i18n import UI
from core.uz_alphabet import convert_uzbek, cyrillic_to_latin, latin_to_new_latin, new_latin_to_latin


class NewAlphabetTests(SimpleTestCase):
    def test_four_letters_change(self):
        self.assertEqual(latin_to_new_latin("O‘zbekcha"), "Özbekça")
        self.assertEqual(latin_to_new_latin("G‘oya, bog‘, shahar, CHIQISH, to'liq"), "Ğoya, boğ, şahar, ÇIQIŞ, töliq")

    def test_glottal_stop_and_separate_s_h_are_kept(self):
        self.assertEqual(latin_to_new_latin("Ma’lumot"), "Ma’lumot")
        self.assertEqual(latin_to_new_latin("Is'hoq"), "Ishoq")

    def test_links_placeholders_and_foreign_words_are_not_touched(self):
        source = "Dashboard: https://sso.egov.uz/sho/chat /uz/chat/ {choice} <b>shu</b> push"
        self.assertEqual(latin_to_new_latin(source), "Dashboard: https://sso.egov.uz/sho/chat /uz/chat/ {choice} <b>şu</b> push")

    def test_round_trip_and_cyrillic(self):
        self.assertEqual(new_latin_to_latin("Özbekça şahar"), "O‘zbekcha shahar")
        self.assertEqual(cyrillic_to_latin("Ўзбекистон темир йўллари"), "O‘zbekiston temir yo‘llari")
        self.assertEqual(convert_uzbek("Яхши сўз — жон озиғи.", "uz-cyrl", "uz-new"), "Yaxşi söz — jon oziği.")
        self.assertEqual(convert_uzbek("Kuch — adolatda.", "uz", "uz-cyrl"), "Куч — адолатда.")

    def test_interface_texts_exist_in_new_alphabet(self):
        self.assertEqual(set(UI["uz-new"]), set(UI["uz"]))
        self.assertEqual(UI["uz-new"]["logout"], "Çiqiş")
        self.assertEqual(public_intake_texts("uz-new")["full_name"], "F.I.Ş")
        self.assertEqual(localize_directory_name("Начальник станции", "uz-new"), "Stansiya boşliği")


class NewAlphabetSiteTests(TestCase):
    def test_login_page_opens_in_new_alphabet(self):
        response = self.client.get("/uz-new/login/?legacy=1")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "/uz-new/")
        self.assertContains(response, UI["uz-new"]["sign_in"])

    def test_public_api_accepts_new_alphabet(self):
        response = self.client.get(reverse("react_public_api"), {"lang": "uz-new"})

        self.assertEqual(response.status_code, 200)


class QuoteTranslationTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @staticmethod
    def _service(translations):
        def fake_get(url, params=None, timeout=None):
            response = Mock()
            response.json.return_value = {"responseData": {"translatedText": translations[params["langpair"]]}}
            return response

        return fake_get

    @patch("core.quote_translation.requests.get")
    def test_one_language_fills_all_five(self, request_get):
        request_get.side_effect = self._service({"ru|uz": "Kuch — adolatda.", "ru|en": "Strength lies in justice."})

        values, failed = complete_translations({"ru": "Сила — в справедливости."})

        self.assertEqual(failed, [])
        self.assertEqual(values, {
            "ru": "Сила — в справедливости.",
            "uz": "Kuch — adolatda.",
            "uz-new": "Kuç — adolatda.",
            "uz-cyrl": "Куч — адолатда.",
            "en": "Strength lies in justice.",
        })

    @patch("core.quote_translation.requests.get")
    def test_uzbek_alphabets_need_no_service_and_existing_texts_are_kept(self, request_get):
        request_get.side_effect = requests.RequestException("offline")

        values, failed = complete_translations({"uz-cyrl": "Яхши сўз — жон озиғи.", "en": "Kept."})

        self.assertEqual(values["uz"], "Yaxshi so‘z — jon ozig‘i.")
        self.assertEqual(values["uz-new"], "Yaxşi söz — jon oziği.")
        self.assertEqual(values["en"], "Kept.")
        self.assertEqual(failed, ["ru"])

    @patch("core.quote_translation.requests.get")
    def test_retranslate_from_one_language_overwrites_the_rest(self, request_get):
        request_get.side_effect = self._service({"en|ru": "Новый текст.", "en|uz": "Yangi matn shu."})

        values, failed = complete_translations(
            {"ru": "Старый.", "uz": "Eski.", "uz-new": "Eski.", "uz-cyrl": "Эски.", "en": "New text."},
            overwrite_from="en",
        )

        self.assertEqual(failed, [])
        self.assertEqual(values["ru"], "Новый текст.")
        self.assertEqual(values["uz-new"], "Yangi matn şu.")
        self.assertEqual(values["uz-cyrl"], "Янги матн шу.")


class SeededQuotesMigrationTests(TestCase):
    def test_built_in_quotes_became_single_records_with_every_language(self):
        # The test database is built by the migrations, including the merge of
        # the 72 seeded one-language rows into 18 quotes.
        self.assertEqual(DashboardQuote.objects.count(), 18)
        first = DashboardQuote.objects.order_by("sort_order").first()
        self.assertEqual(first.text_ru, "Сила — в справедливости.")
        self.assertEqual(first.text_uz, "Kuch — adolatda.")
        self.assertEqual(first.text_uz_new, "Kuç — adolatda.")
        self.assertEqual(first.text_uz_cyrl, "Куч — адолатда.")
        self.assertEqual(first.text_en, "Strength lies in justice.")
        self.assertEqual(first.author_uz_new, "Amir Temur")
        for quote in DashboardQuote.objects.all():
            for row in quote.language_rows:
                self.assertTrue(row["text"], (quote.pk, row["code"]))


class QuoteModuleTests(TestCase):
    def setUp(self):
        cache.clear()
        DashboardQuote.objects.all().delete()
        self.admin = User.objects.create_superuser("quote-admin", password="test-password")
        self.client.force_login(self.admin)
        self.url = reverse("settings_section", kwargs={"section": "quotes"})

    @patch("core.quote_translation.requests.get")
    def test_adding_a_quote_in_one_language_translates_it(self, request_get):
        def fake_get(url, params=None, timeout=None):
            response = Mock()
            response.json.return_value = {"responseData": {"translatedText": {
                "ru|uz": "Bilim — kuch.", "ru|en": "Knowledge is power.",
            }.get(params["langpair"], "Muallif")}}
            return response

        request_get.side_effect = fake_get

        response = self.client.post(
            self.url,
            {"section": "quote", "action": "save", "text_ru": "Знание — сила.", "is_active": "on"},
            follow=True,
        )

        quote = DashboardQuote.objects.get()
        self.assertEqual(quote.text_uz, "Bilim — kuch.")
        self.assertEqual(quote.text_uz_new, "Bilim — kuç.")
        self.assertEqual(quote.text_uz_cyrl, "Билим — куч.")
        self.assertEqual(quote.text_en, "Knowledge is power.")
        self.assertContains(response, "Özbekça")
        self.assertNotContains(response, "Автоперевод сейчас недоступен")

    @patch("core.quote_translation.requests.get")
    def test_quote_is_saved_when_translation_service_is_down(self, request_get):
        request_get.side_effect = requests.RequestException("offline")

        response = self.client.post(
            self.url,
            {"section": "quote", "action": "save", "text_uz": "Yaxshi so‘z.", "is_active": "on"},
            follow=True,
        )

        quote = DashboardQuote.objects.get()
        self.assertEqual(quote.text_uz_new, "Yaxşi söz.")
        self.assertEqual(quote.text_ru, "")
        self.assertContains(response, "Автоперевод сейчас недоступен для: Русский, English.")

    def test_empty_quote_is_rejected(self):
        response = self.client.post(self.url, {"section": "quote", "action": "save", "is_active": "on"}, follow=True)

        self.assertFalse(DashboardQuote.objects.exists())
        self.assertContains(response, "Введите текст цитаты хотя бы на одном языке.")

    def test_dashboard_api_serves_each_language_from_the_same_record(self):
        DashboardQuote.objects.create(
            text_ru="Русский текст.", text_uz="Yaxshi so‘z.", text_en="English text.", author_ru="Автор", author_en="Author"
        )
        expected = {
            "ru": ("Русский текст.", "Автор"),
            "uz": ("Yaxshi so‘z.", "Автор"),
            "uz-new": ("Yaxşi söz.", "Автор"),
            "uz-cyrl": ("Яхши сўз.", "Автор"),
            "en": ("English text.", "Author"),
        }
        for language, (text, author) in expected.items():
            payload = self.client.get(reverse("react_quote_api"), {"lang": language}).json()
            self.assertEqual(payload["quote"], {"text": text, "author": author}, language)
