import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import uuid
import zipfile
import xml.etree.ElementTree as ET

from collections import defaultdict
from datetime import timedelta
from html import escape, unescape
from pathlib import Path
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests

from django.contrib import messages

from django.contrib.auth import login as auth_login, logout, update_session_auth_hash

from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.hashers import identify_hasher, make_password

from django.contrib.auth.models import User
from django.contrib.sessions.models import Session

from django.contrib.auth.views import LoginView as DjangoLoginView
from django.core.exceptions import RequestDataTooBig
from django.core.files.base import ContentFile
from django.core.mail import send_mail
from django.core.management import call_command
from django.core.paginator import Paginator
from django.db import IntegrityError, close_old_connections, transaction
from django.db.models import Count, F, Max, Q
from django.db.models.deletion import ProtectedError
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from django.urls import reverse, reverse_lazy

from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.text import slugify
from django.utils.encoding import force_bytes
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode, urlsafe_base64_encode
from django.contrib.auth.tokens import default_token_generator

from django.utils.decorators import method_decorator

from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie

from django.views.decorators.http import require_GET, require_POST

from django.conf import settings
from django.core.cache import cache

from PIL import Image, ImageOps

from .forms import ApiConfigurationForm, BotSubscriptionChannelForm, BranchForm, DashboardQuoteForm, DeveloperTaskForm, EmployeeProfileForm, ExternalApiConnectionForm, IntakeRequestForm, LoginForm, ManagerAccountForm, OrganizationForm, PlatformForm, PositionForm, SiteIntakeForm, SiteRoleForm, SiteSettingsForm, StationForm, StyledPasswordChangeForm, UserForm, UserInfoForm, UserProfileForm, WebPlatformForm
from .excel_utils import ExcelParseError, build_xlsx, parse_xlsx, truthy
from .models import AdminChatMessage, AdminChatThread, ApiConfiguration, BotSubscriptionChannel, Branch, DashboardQuote, DeveloperTask, ExternalApiConnection, IntakeRequest, IntakeRequestHistory, InternalChat, InternalChatMessage, InternalChatParticipant, InternalContact, LoginDevice, Organization, PeopleImportJob, Platform, Position, PublicDocument, PublicDocumentEvent, PublicDocumentSession, RequestNotification, SecurityThrottle, SiteLog, SiteRole, SiteSettings, Station, TelegramAccountLink, TelegramPasswordReset, UserPresence, UserProfile, WebPlatform, WebPlatformFavorite
from .directory_localization import localize_directory_name
from .quote_translation import autotranslate_quote
from .site_logo import LogoLookupError, discover_logo_url
from .weather import current_weather, weather_forecast
from .uz_alphabet import LANGUAGE_LABELS, SITE_LANGUAGES, UZ_NEW, latin_to_cyrillic, latin_to_new_latin
from .site_logs import write_site_log
from .security import clear_failures, consume_rate_limit, is_locked, record_failure
from .middleware import get_platform_version
from .telegram import get_telegram_profile_photo, send_telegram_media, send_telegram_message
from .password_policy import archive_current_password, mark_password_changed, mark_temporary_password
from .account_security import register_login_device
from .utils import (
    generate_login,
    generate_password,
    mask_value,
    user_can_api_settings,
    user_can_administer,
    user_can_chats,
    user_can_dashboard,
    user_can_directories,
    user_can_logs,
    user_can_manage,
    user_can_manage_manager_accounts,
    user_can_manage_organizations,
    user_can_manage_people,
    user_can_messages,
    user_can_programmers,
    user_can_requests,
    user_can_site_settings,
    user_can_tasks,
    user_is_branch_manager,
    user_is_organization_manager,
)


def _is_django_password_hash(value):
    if not value:
        return False
    try:
        identify_hasher(value)
    except ValueError:
        return False
    return True


def _request_password_cache(request):
    cache = request.session.setdefault("intake_plain_passwords", {})
    if not isinstance(cache, dict):
        cache = {}
        request.session["intake_plain_passwords"] = cache
    return cache


def _store_plain_request_password(request, item_id, password):
    cache = _request_password_cache(request)
    cache[str(item_id)] = password
    request.session.modified = True


def _get_plain_request_password(request, item):
    cache = _request_password_cache(request)
    password = cache.get(str(item.pk))
    if password:
        return password
    if item.generated_password and not _is_django_password_hash(item.generated_password):
        return item.generated_password
    return ""


def _safe_next_url(request, candidate, fallback):
    """Return ``candidate`` only when it points back to this site."""
    candidate = str(candidate or "").strip()
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return fallback


def _privileged_users_q():
    return (
        Q(is_superuser=True)
        | Q(groups__name="admin")
        | Q(profile__roles__is_admin_role=True, profile__roles__is_active=True)
    )


def _exclude_privileged_users_for_actor(users, actor):
    """Non-administrators must not edit, reset or delete administrator accounts."""
    if user_can_administer(actor):
        return users
    return users.exclude(pk__in=User.objects.filter(_privileged_users_q()).values("pk"))


def _actor_can_assign_role(actor, role):
    if user_can_administer(actor):
        return True
    return not role.is_admin_role and role.code != "branch_manager"


def _url_language(request):
    code = (request.path.strip("/").split("/") or ["ru"])[0] or "ru"
    return code if code in SITE_LANGUAGES else getattr(request, "LANGUAGE_CODE", "ru")


@require_GET
def pwa_manifest(request):
    settings_obj = SiteSettings.load()
    icon = request.build_absolute_uri(settings_obj.site_favicon.url) if settings_obj.site_favicon else "/static/img/mtu-forum-mark.svg"
    return JsonResponse({
        "name": settings_obj.site_name or "MTU FORUM",
        "short_name": "MTU FORUM",
        "description": settings_obj.site_description or "Корпоративная железнодорожная платформа",
        "start_url": "/app/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#0b1d29",
        "theme_color": "#0f766e",
        "icons": [{"src": icon, "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}],
    }, content_type="application/manifest+json")


@require_GET
def pwa_service_worker(request):
    script = """
const CACHE = 'mtu-forum-shell-v1';
const SHELL = ['/app/', '/manifest.webmanifest', '/static/img/mtu-forum-mark.svg'];
self.addEventListener('install', event => event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener('activate', event => event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key !== CACHE).map(key => caches.delete(key)))).then(() => self.clients.claim())));
self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET' || new URL(event.request.url).origin !== location.origin) return;
  event.respondWith(fetch(event.request).then(response => {
    const copy = response.clone();
    caches.open(CACHE).then(cache => cache.put(event.request, copy));
    return response;
  }).catch(() => caches.match(event.request).then(response => response || caches.match('/app/'))));
});
""".strip()
    response = HttpResponse(script, content_type="application/javascript")
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


def _public_web_platform_context():
    platforms = list(WebPlatform.objects.filter(is_active=True).order_by("sort_order", "name"))
    split_at = (len(platforms) + 1) // 2
    return {
        "web_platforms": platforms,
        "web_platforms_lane_one": platforms[:split_at],
        "web_platforms_lane_two": platforms[split_at:],
    }


def _allowed_intake_platform_values(user):
    """Return platform names/codes visible to a user, or None for administrators/managers."""
    if user_can_administer(user) or user_is_branch_manager(user) or user_is_organization_manager(user):
        return None
    profile = getattr(user, "profile", None)
    if not profile:
        return set()
    values = set()
    for name, code in profile.allowed_platforms.values_list("name", "code"):
        if name:
            values.add(name)
        if code:
            values.add(code)
    return values


def _allowed_intake_company_values(user):
    """Return enterprise names/codes visible to a user, or None for administrators."""
    if user_can_administer(user):
        return None
    profile = getattr(user, "profile", None)
    if not profile:
        return set()
    stations = Station.objects.filter(is_active=True)
    if user_is_organization_manager(user):
        if not profile.organization:
            return set()
        stations = stations.filter(organization__name=profile.organization)
        if profile.branch:
            stations = stations.filter(branch__name=profile.branch)
        return {
            value
            for name, code in stations.values_list("name", "code")
            for value in (name, code)
            if value
        }
    if user_is_branch_manager(user):
        if not profile.branch:
            return set()
        return {
            value
            for name, code in stations.filter(branch__name=profile.branch).values_list("name", "code")
            for value in (name, code)
            if value
        }
    values = set()
    for name, code in profile.allowed_stations.values_list("name", "code"):
        if name:
            values.add(name)
        if code:
            values.add(code)
    return values


def _allowed_intake_position_values(user):
    """Return position names visible to a user, or None when directory scope grants all."""
    if user_can_administer(user):
        return None
    profile = getattr(user, "profile", None)
    if not profile:
        return set()
    # Manager scope is determined by the selected enterprise. Position values in
    # older, Telegram and HRM requests are free text and may not exactly match the
    # current directory, so applying both filters can hide valid branch requests.
    if user_is_organization_manager(user) or user_is_branch_manager(user):
        return None
    if not profile.positions_access_configured:
        return None
    return set(profile.allowed_positions.values_list("name", flat=True))


def _intake_requests_for_user(user):
    queryset = IntakeRequest.objects.all()
    allowed_platforms = _allowed_intake_platform_values(user)
    allowed_companies = _allowed_intake_company_values(user)
    allowed_positions = _allowed_intake_position_values(user)
    if allowed_platforms is not None:
        queryset = queryset.filter(platform__in=allowed_platforms)
    if allowed_companies is not None:
        queryset = queryset.filter(company__in=allowed_companies)
    if allowed_positions is not None:
        queryset = queryset.filter(position__in=allowed_positions)
    return queryset


def _intake_platforms_for_user(user):
    queryset = Platform.objects.filter(is_active=True)
    if user.is_superuser or user_is_branch_manager(user) or user_is_organization_manager(user):
        return queryset
    return queryset.filter(allowed_users__user=user)


_REACT_LOGIN_CAPTCHA_KEY = "react_login_captcha"
_REACT_LOGIN_CAPTCHA_MAX_AGE = 10 * 60


def _issue_login_captcha(request):
    operator = secrets.choice(("+", "−", "×"))
    if operator == "+":
        left, right = secrets.randbelow(12) + 2, secrets.randbelow(10) + 1
        answer = left + right
    elif operator == "−":
        right = secrets.randbelow(9) + 1
        left = right + secrets.randbelow(10) + 1
        answer = left - right
    else:
        left, right = secrets.randbelow(7) + 2, secrets.randbelow(7) + 2
        answer = left * right
    request.session[_REACT_LOGIN_CAPTCHA_KEY] = {"answer": answer, "issued_at": timezone.now().timestamp()}
    return f"{left} {operator} {right}"


def _consume_login_captcha(request, answer):
    challenge = request.session.pop(_REACT_LOGIN_CAPTCHA_KEY, None)
    request.session.modified = True
    answer = str(answer or "").strip()
    if not challenge or not answer:
        return False
    try:
        age = timezone.now().timestamp() - float(challenge.get("issued_at", 0))
        return 0 <= age <= _REACT_LOGIN_CAPTCHA_MAX_AGE and secrets.compare_digest(
            answer, str(int(challenge.get("answer")))
        )
    except (TypeError, ValueError):
        return False





class LoginView(DjangoLoginView):

    authentication_form = LoginForm

    template_name = "login.html"

    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        if not _consume_login_captcha(request, request.POST.get("captcha_answer")):
            messages.error(request, "Неверный ответ. Решите новый пример.")
            return redirect(f"{reverse('login')}?legacy=1")
        username = request.POST.get("username", "")
        locked, remaining = is_locked("login", request, username)
        if locked:
            messages.error(request, f"Слишком много ошибок входа. Повторите через {max(1, remaining // 60 + 1)} мин.")
            write_site_log(request, level=SiteLog.Level.SECURITY, source="auth", action="login_locked", message=f"Locked login: {username}")
            return redirect("login")
        return super().post(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        if request.GET.get("legacy") == "1" or get_platform_version(request) == "legacy":
            return super().get(request, *args, **kwargs)
        if request.user.is_authenticated:
            return redirect("react_app_global")
        lang_code = _url_language(request)
        query = {"lang": lang_code}
        if request.GET.get("next"):
            query["next"] = request.GET["next"]
        return redirect(f"/app/login/?{urlencode(query)}")

    def get_success_url(self):
        if get_platform_version(self.request) == "legacy":
            return reverse("dashboard")
        return super().get_success_url()

    def form_valid(self, form):
        clear_failures("login", self.request, form.cleaned_data.get("username", ""))
        response = super().form_valid(form)
        register_login_device(self.request, form.get_user())
        if form.cleaned_data.get("remember_me"):
            self.request.session.set_expiry(getattr(settings, "REMEMBER_ME_COOKIE_AGE", 60 * 60 * 24 * 30))
        else:
            self.request.session.set_expiry(getattr(settings, "SESSION_COOKIE_AGE", 3600))
        return response

    def form_invalid(self, form):
        username = self.request.POST.get("username", "")
        record_failure("login", self.request, username)
        write_site_log(self.request, level=SiteLog.Level.SECURITY, source="auth", action="login_failed", message=f"Failed login: {username}")
        return super().form_invalid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(_public_web_platform_context())
        context["captcha_question"] = _issue_login_captcha(self.request)
        return context



# RU: Блок OneID/E-IMZO ниже отвечает за внешний вход через государственный SSO.
# UZ: Quyidagi OneID/E-IMZO bloki davlat SSO orqali tashqi kirishni boshqaradi.
# EN: The OneID/E-IMZO block below handles external login through the government SSO.
def index(request):
    lang_code = _url_language(request)
    if (
        request.method == "GET"
        and request.GET.get("legacy") != "1"
        and get_platform_version(request) != "legacy"
    ):
        return redirect(f"/app/public/?{urlencode({'lang': lang_code})}")
    form = SiteIntakeForm(request.POST or None, lang_code=lang_code, user=request.user)

    if request.method == "POST":
        if form.is_valid():
            data = form.cleaned_data
            item = IntakeRequest.objects.create(
                platform=data["platform"],
                cause=data["cause"],
                pnfl=data["pnfl"],
                company=data["company"],
                position=data["position"],
                full_name=data["full_name"],
                passport=data["passport"],
                phone=data["phone"],
                telegram_id=0,
                lang=lang_code,
                hrm_payload={"found": False, "message": "HRM integration disabled.", "raw": {"disabled": True}},
            )
            IntakeRequestHistory.objects.create(
                request=item,
                actor=request.user if request.user.is_authenticated else None,
                event=IntakeRequestHistory.Event.CREATED,
                changes={"Статус": {"old": "—", "new": item.get_status_display()}},
                to_status=item.status,
            )
            _auto_assign_request(item, actor=request.user if request.user.is_authenticated else None)
            write_site_log(
                request,
                source="site",
                action="site_intake_create",
                message=f"Created site intake request #{item.id}",
                meta={"request_id": item.id, "pnfl": data["pnfl"], "platform": data["platform"]},
            )
            messages.success(request, form.texts["success"])
            return redirect("index")

    return render(request, "index.html", {"form": form, **_public_web_platform_context()})


def _merge_query(url, params):
    # RU: Аккуратно добавляет параметры к URL, не ломая уже существующую query string.
    # UZ: URL ichidagi mavjud query string buzilmasdan yangi parametrlar qo'shiladi.
    # EN: Safely appends parameters to a URL without breaking an existing query string.
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.update({key: value for key, value in params.items() if value not in (None, "")})
    return urlunparse(parsed._replace(query=urlencode(query)))


def _unique_username(base):
    # RU: Создаёт свободный username, если OneID user_id уже занят в локальной базе.
    # UZ: OneID user_id lokal bazada band bo'lsa, bo'sh username yaratadi.
    # EN: Builds an available username when the OneID user_id already exists locally.
    username = (base or "oneid-user").strip().lower().replace(" ", ".")[:140].strip(".") or "oneid-user"
    candidate = username
    counter = 1
    while User.objects.filter(username=candidate).exists():
        suffix = f".{counter}"
        candidate = f"{username[:150 - len(suffix)]}{suffix}"
        counter += 1
    return candidate


def _jwt_payload(token):
    # RU: Поддержка JWT оставлена на случай, если OneID или другой SSO вернёт id_token.
    # UZ: OneID yoki boshqa SSO id_token qaytarsa, JWT payload o'qilishi uchun qoldirilgan.
    # EN: JWT support is kept in case OneID or another SSO returns an id_token.
    parts = str(token or "").split(".")
    if len(parts) < 2:
        return {}
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload.encode("ascii")).decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, ValueError, json.JSONDecodeError):
        return {}


def _oneid_value(data, *keys):
    # RU: OneID может вернуть одно и то же поле под разными именами, поэтому ищем несколько вариантов.
    # UZ: OneID bir xil qiymatni turli nomlarda qaytarishi mumkin, shuning uchun bir nechta kalit tekshiriladi.
    # EN: OneID can return the same value under different keys, so we check several aliases.
    for item in _walk_dicts(data):
        for key in keys:
            value = item.get(key)
            if value not in (None, ""):
                return str(value).strip()
    return ""


def _oneid_safe_payload(value):
    # RU: Сохраняем диагностический payload без токенов, секретов, паролей и временных code.
    # UZ: Diagnostika payload token, secret, parol va vaqtinchalik code qiymatlarisiz saqlanadi.
    # EN: Store diagnostic payload without tokens, secrets, passwords, or temporary codes.
    hidden = ("token", "secret", "password", "code")
    if isinstance(value, dict):
        return {
            key: _oneid_safe_payload(item)
            for key, item in value.items()
            if not any(marker in str(key).lower() for marker in hidden)
        }
    if isinstance(value, list):
        return [_oneid_safe_payload(item) for item in value]
    return value


def _oneid_names(data):
    # RU: Нормализуем ФИО из официальных OneID полей: first_name, sur_name, mid_name, full_name.
    # UZ: F.I.O. OneID rasmiy maydonlaridan normal holatga keltiriladi: first_name, sur_name, mid_name.
    # EN: Normalize full name data from official OneID fields: first_name, sur_name, mid_name, full_name.
    first_name = _oneid_value(data, "first_name", "firstname", "given_name", "name_latin")
    last_name = _oneid_value(data, "last_name", "lastname", "surname", "sur_name", "family_name", "surname_latin")
    middle_name = _oneid_value(data, "middle_name", "patronymic", "father_name", "mid_name", "middle_name_latin")
    full_name = _oneid_value(data, "full_name", "fullName", "fio", "name")
    if full_name and not (first_name or last_name):
        last_name, first_name, middle_name = _split_hrm_full_name(full_name)
    return first_name, last_name, middle_name, full_name


def _oneid_find_user(data):
    # RU: Главный ключ сопоставления - ПНФЛ/ЖШИР (pin), затем логин OneID/user_id и email.
    # UZ: Asosiy bog'lash kaliti JSHSHIR/PINFL (pin), keyin OneID login/user_id va email.
    # EN: Primary matching key is PINFL/JSHSHIR (pin), then OneID login/user_id and email.
    pinfl = _oneid_value(data, "pinfl", "pnfl", "pin", "jshshir", "personal_number")
    if pinfl:
        user = (
            User.objects.filter(Q(profile__pnfl=pinfl) | Q(profile__employee_pinfl=pinfl), is_active=True)
            .select_related("profile")
            .first()
        )
        if user:
            return user

    for key in ("username", "login", "user_login", "preferred_username", "user_id", "sub"):
        username = _oneid_value(data, key)
        if username:
            user = User.objects.filter(username=username, is_active=True).first()
            if user:
                return user

    email = _oneid_value(data, "email", "mail")
    if email:
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            return user
    return None


def _oneid_apply_profile(user, data):
    # RU: После успешного входа обновляем профиль сайта данными OneID, чтобы HRM/Face ID видели актуальные поля.
    # UZ: Muvaffaqiyatli kirishdan keyin sayt profili OneID ma'lumotlari bilan yangilanadi.
    # EN: After a successful login, update the local profile with OneID data for HRM/Face ID consistency.
    first_name, last_name, middle_name, full_name = _oneid_names(data)
    email = _oneid_value(data, "email", "mail")
    changed_fields = []
    if first_name and user.first_name != first_name:
        user.first_name = first_name
        changed_fields.append("first_name")
    if last_name and user.last_name != last_name:
        user.last_name = last_name
        changed_fields.append("last_name")
    if email and user.email != email:
        user.email = email
        changed_fields.append("email")
    if changed_fields:
        user.save(update_fields=changed_fields)

    profile = _ensure_user_profile(user)
    pinfl = _oneid_value(data, "pinfl", "pnfl", "pin", "jshshir", "personal_number")
    if pinfl:
        profile.pnfl = pinfl
        profile.employee_pinfl = pinfl
    if middle_name:
        profile.middle_name = middle_name
    phone = _oneid_value(data, "phone", "phone_number", "mobile_phone", "mob_phone")
    if phone:
        profile.phone = phone
    birth = _oneid_value(data, "birth_date", "birthDate", "date_of_birth")
    if birth:
        profile.birth_date = _profile_birth_date(birth)
    passport = _oneid_value(data, "pport_no", "passport", "passport_no")
    legal_tin = _oneid_value(data, "pkcs_legal_tin", "legal_tin")
    if full_name and not (profile.middle_name or user.first_name or user.last_name):
        last_name, first_name, middle_name = _split_hrm_full_name(full_name)
        user.first_name = first_name
        user.last_name = last_name
        user.save(update_fields=["first_name", "last_name"])
        profile.middle_name = middle_name
    profile.hrm_payload = {
        "oneid": _oneid_safe_payload(data),
        "oneid_passport": passport,
        "oneid_legal_tin": legal_tin,
        "oneid_auth_method": _oneid_value(data, "auth_method"),
    }
    profile.hrm_synced_at = timezone.now()
    profile.save()
    return profile


def _oneid_create_user(config, data):
    # RU: Если включено автосоздание, пользователь OneID получает локальный аккаунт без пароля.
    # UZ: Avtomatik yaratish yoqilgan bo'lsa, OneID foydalanuvchisi parolsiz lokal akkaunt oladi.
    # EN: When auto-create is enabled, the OneID user gets a local account with an unusable password.
    if not config.oneid_auto_create_user:
        return None
    first_name, last_name, middle_name, full_name = _oneid_names(data)
    pinfl = _oneid_value(data, "pinfl", "pnfl", "pin", "jshshir", "personal_number")
    username = _oneid_value(data, "username", "login", "preferred_username", "user_id")
    username = username or generate_login(full_name or f"{last_name} {first_name}", pinfl)
    user = User.objects.create_user(
        username=_unique_username(username),
        email=_oneid_value(data, "email", "mail"),
        first_name=first_name,
        last_name=last_name,
    )
    user.set_unusable_password()
    user.save()
    profile = _ensure_user_profile(user)
    profile.middle_name = middle_name
    profile.save(update_fields=["middle_name", "updated_at"])
    _oneid_apply_profile(user, data)
    return user


def _oneid_callback_url(request):
    # RU: Callback строится динамически, чтобы учитывать текущий язык: /ru/, /uz/, /en/.
    # UZ: Callback joriy til prefiksini hisobga olib dinamik yaratiladi: /ru/, /uz/, /en/.
    # EN: Callback is generated dynamically to include the active language prefix: /ru/, /uz/, /en/.
    return request.build_absolute_uri(reverse("oneid_callback"))


def _oneid_start(request, *, method):
    # RU: Старт SSO: генерируем state, сохраняем next и отправляем пользователя в OneID.
    # UZ: SSO boshlanishi: state yaratiladi, next saqlanadi va foydalanuvchi OneIDga yuboriladi.
    # EN: SSO start: generate state, store next URL, and redirect the user to OneID.
    config = ApiConfiguration.load()
    if not config.oneid_enabled:
        messages.error(request, "OneID не включен в настройках API.")
        return redirect("login")
    if method != "IDPW" and not config.eimzo_enabled:
        messages.error(request, "E-IMZO вход не включен в настройках API.")
        return redirect("login")
    if not config.oneid_client_id or not config.oneid_client_secret or not config.oneid_scope or not config.oneid_authorize_url:
        messages.error(request, "Заполните OneID client_id, client_secret, scope и Authorization URL в настройках API.")
        return redirect("login")

    state = secrets.token_urlsafe(24)
    request.session["oneid_state"] = state
    request.session["oneid_next"] = _safe_next_url(request, request.GET.get("next"), reverse("react_app_global"))
    request.session["oneid_method"] = method
    auth_url = _merge_query(
        config.oneid_authorize_url,
        {
            # RU: У OneID Узбекистана используется response_type=one_code, не стандартный OAuth code.
            # UZ: O'zbekiston OneID tizimida oddiy OAuth code emas, response_type=one_code ishlatiladi.
            # EN: Uzbekistan OneID uses response_type=one_code, not the standard OAuth code value.
            "client_id": config.oneid_client_id,
            "response_type": "one_code",
            "redirect_uri": _oneid_callback_url(request),
            "scope": config.oneid_scope,
            "state": state,
            "method": method,
        },
    )
    return redirect(auth_url)


def oneid_login_start(request):
    # RU: Обычный вход OneID через логин/пароль.
    # UZ: OneID oddiy login/parol orqali kirish.
    # EN: Standard OneID login through username/password.
    return _oneid_start(request, method="IDPW")


def eimzo_login_start(request):
    # RU: Вход через E-IMZO использует тот же OneID flow, но с отдельным method.
    # UZ: E-IMZO kirishi ham shu OneID flowdan foydalanadi, faqat method alohida.
    # EN: E-IMZO login uses the same OneID flow with a separate method value.
    config = ApiConfiguration.load()
    return _oneid_start(request, method=(config.eimzo_oneid_method or "EIMZO"))


def _oneid_token_data(config, code, redirect_uri):
    # RU: Меняем code на access_token через официальный OneID grant_type=one_authorization_code.
    # UZ: code rasmiy OneID grant_type=one_authorization_code orqali access_tokenga almashtiriladi.
    # EN: Exchange code for access_token through the official OneID grant_type=one_authorization_code.
    token_url = config.oneid_token_url or config.oneid_authorize_url
    if not token_url:
        raise ValueError("OneID token URL is not configured.")
    response = requests.post(
        token_url,
        data={
            "grant_type": "one_authorization_code",
            "client_id": config.oneid_client_id,
            "client_secret": config.oneid_client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
            "scope": config.oneid_scope,
        },
        headers={"Accept": "application/json"},
        timeout=20,
        verify=config.oneid_verify_ssl,
    )
    response.raise_for_status()
    return response.json()


def _oneid_userinfo(config, token_data):
    # RU: После получения access_token отдельно запрашиваем данные пользователя через one_access_token_identify.
    # UZ: access_token olingach, foydalanuvchi ma'lumotlari one_access_token_identify orqali so'raladi.
    # EN: After receiving access_token, fetch user data separately via one_access_token_identify.
    result = dict(token_data or {})
    id_payload = _jwt_payload(token_data.get("id_token"))
    if id_payload:
        result["id_token_payload"] = id_payload
    access_token = token_data.get("access_token") or token_data.get("token")
    userinfo_url = config.oneid_userinfo_url or config.oneid_token_url or config.oneid_authorize_url
    if userinfo_url and access_token:
        response = requests.post(
            userinfo_url,
            data={
                "grant_type": "one_access_token_identify",
                "client_id": config.oneid_client_id,
                "client_secret": config.oneid_client_secret,
                "access_token": access_token,
                "scope": config.oneid_scope,
            },
            headers={"Accept": "application/json"},
            timeout=20,
            verify=config.oneid_verify_ssl,
        )
        response.raise_for_status()
        result["userinfo"] = response.json()
    return result


def oneid_callback(request):
    # RU: Callback принимает ответ OneID, проверяет state, получает профиль и логинит пользователя в Django.
    # UZ: Callback OneID javobini qabul qiladi, state tekshiradi, profilni oladi va Django ichida login qiladi.
    # EN: Callback receives OneID response, verifies state, loads profile data, and logs the user into Django.
    config = ApiConfiguration.load()
    expected_state = request.session.pop("oneid_state", "")
    received_state = request.GET.get("state", "")
    if not expected_state or not received_state or received_state != expected_state:
        messages.error(request, "OneID state не совпал. Повторите вход.")
        return redirect("login")
    if request.GET.get("error"):
        messages.error(request, request.GET.get("error_description") or request.GET.get("error"))
        return redirect("login")

    code = request.GET.get("code")
    if request.GET.get("access_token"):
        token_data = {"access_token": request.GET.get("access_token")}
    elif code:
        try:
            token_data = _oneid_token_data(config, code, _oneid_callback_url(request))
        except Exception as exc:
            write_site_log(request, level=SiteLog.Level.ERROR, source="oneid", action="token", message=str(exc), status_code=502)
            messages.error(request, f"OneID token error: {exc}")
            return redirect("login")
    else:
        messages.error(request, "OneID не вернул code/access_token.")
        return redirect("login")

    try:
        oneid_data = _oneid_userinfo(config, token_data)
    except Exception as exc:
        write_site_log(request, level=SiteLog.Level.ERROR, source="oneid", action="userinfo", message=str(exc), status_code=502)
        messages.error(request, f"OneID userinfo error: {exc}")
        return redirect("login")

    user = _oneid_find_user(oneid_data) or _oneid_create_user(config, oneid_data)
    if not user:
        messages.error(request, "Пользователь OneID не найден. Включите автосоздание или привяжите ПНФЛ/ЖШИР.")
        return redirect("login")

    _oneid_apply_profile(user, oneid_data)
    auth_login(request, user, backend=settings.AUTHENTICATION_BACKENDS[0])
    write_site_log(request, source="oneid", action="login", message=f"OneID login: {user.username}")
    return redirect(_safe_next_url(request, request.session.pop("oneid_next", ""), reverse("react_app_global")))



def _normalized_face_image(source):
    image = Image.open(source)
    image = ImageOps.exif_transpose(image).convert("L")
    width, height = image.size
    side = min(width, height)
    left = max((width - side) // 2, 0)
    top = max((height - side) // 2, 0)
    image = image.crop((left, top, left + side, top + side))
    return ImageOps.equalize(image)


def _average_hash(image, size=16):
    sample = image.resize((size, size), Image.Resampling.LANCZOS)
    pixels = list(sample.getdata())
    average = sum(pixels) / len(pixels)
    return tuple(pixel >= average for pixel in pixels)


def _difference_hash(image, width=17, height=16):
    sample = image.resize((width, height), Image.Resampling.LANCZOS)
    pixels = list(sample.getdata())
    bits = []
    for row in range(height):
        offset = row * width
        for col in range(width - 1):
            bits.append(pixels[offset + col] > pixels[offset + col + 1])
    return tuple(bits)


def _hash_similarity(left, right):
    if not left or not right or len(left) != len(right):
        return 0
    distance = sum(a != b for a, b in zip(left, right))
    return 1 - (distance / len(left))


def _face_similarity(uploaded_image, profile_image):
    candidate = _normalized_face_image(uploaded_image)
    reference = _normalized_face_image(profile_image)
    average_score = _hash_similarity(_average_hash(candidate), _average_hash(reference))
    shape_score = _hash_similarity(_difference_hash(candidate), _difference_hash(reference))
    return max(average_score, shape_score)


FACE_MATCH_THRESHOLD = 0.62
FACE_AUTO_MATCH_THRESHOLD = 0.66


def _face_api_connections():
    markers = ("face", "faceid", "face_id", "face-login", "biometric", "biometr", "yuz")
    marker_query = Q()
    for marker in markers:
        marker_query |= Q(name__icontains=marker) | Q(base_url__icontains=marker) | Q(notes__icontains=marker)
    return list(
        ExternalApiConnection.objects.filter(is_active=True)
        .filter(Q(purpose=ExternalApiConnection.Purpose.FACE_ID) | marker_query)
    )


def _external_api_timeout(connection):
    timeout = connection.timeout_seconds or 15
    return max(1, min(timeout, 120))


def _remember_external_api_check(connection, *, status_code=None, error=""):
    connection.last_status_code = status_code
    connection.last_checked_at = timezone.now()
    connection.last_error = (error or "")[:1000]
    connection.save(update_fields=["last_status_code", "last_checked_at", "last_error", "updated_at"])


def _face_api_verified(data):
    if not isinstance(data, dict):
        return False
    if data.get("ok") is False or data.get("success") is False or data.get("error") is True:
        return False
    if data.get("matched") is True or data.get("verified") is True or data.get("found") is True or data.get("ok") is True:
        return True
    return data.get("success") is True


def _face_api_success(data):
    if _face_api_verified(data):
        return True
    if not isinstance(data, dict):
        return False
    if data.get("ok") is False or data.get("success") is False or data.get("error") is True:
        return False
    return any(isinstance(data.get(key), dict) for key in ("user", "employee", "data", "result"))


def _walk_dicts(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk_dicts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_dicts(item)


def _clean_identifier(value):
    return str(value or "").strip()


def _user_from_face_api_data(data, requested_username=""):
    if requested_username and _face_api_verified(data):
        return User.objects.filter(username=requested_username, is_active=True).first()

    for item in _walk_dicts(data):
        for key in ("username", "login", "user_login", "account", "account_login"):
            value = _clean_identifier(item.get(key))
            if value:
                user = User.objects.filter(username=value, is_active=True).first()
                if user:
                    return user

        email = _clean_identifier(item.get("email"))
        if email:
            user = User.objects.filter(email__iexact=email, is_active=True).first()
            if user:
                return user

        user_id = _clean_identifier(item.get("user_id") or item.get("django_user_id"))
        if user_id.isdigit():
            user = User.objects.filter(pk=int(user_id), is_active=True).first()
            if user:
                return user

        for key in ("pnfl", "pin", "pinfl"):
            value = _clean_identifier(item.get(key))
            if value:
                request_item = IntakeRequest.objects.filter(
                    Q(pnfl=value) | Q(generated_login=value),
                    django_user__isnull=False,
                    django_user__is_active=True,
                ).select_related("django_user").order_by("-created_at").first()
                if request_item:
                    return request_item.django_user
    return None


def _try_face_api_login(image_data, username=""):
    connections = _face_api_connections()
    if not connections:
        return None, "face_api_not_configured"

    image_base64 = image_data.split(",", 1)[1] if "," in image_data else image_data
    payload = {
        "image": image_data,
        "image_base64": image_base64,
        "username": username,
        "login": username,
    }

    last_error = "face_api_error"
    for connection in connections:
        if not connection.base_url:
            continue
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if connection.api_key:
            headers[connection.auth_header or "X-API-KEY"] = connection.api_key
        response = None
        try:
            response = requests.post(connection.base_url, json=payload, headers=headers, timeout=_external_api_timeout(connection))
            _remember_external_api_check(connection, status_code=response.status_code)
            response.raise_for_status()
            data = response.json()
        except Exception as exc:
            last_error = "face_api_error"
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code is None and response is not None:
                status_code = response.status_code
            _remember_external_api_check(connection, status_code=status_code, error=str(exc))
            write_site_log(
                None,
                level=SiteLog.Level.ERROR,
                source="face_id",
                action="external_face_api",
                message=f"{connection.name}: {exc}",
                status_code=502,
            )
            continue

        user = _user_from_face_api_data(data, requested_username=username)
        if user:
            return user, ""
        if _face_api_success(data):
            last_error = "face_user_not_found"
    return None, last_error


def _test_external_api_connection(connection):
    url = connection.test_url
    if not url:
        raise ValueError("Base URL or health-check URL is required.")

    headers = {"Accept": "application/json"}
    if connection.api_key:
        headers[connection.auth_header or "X-API-KEY"] = connection.api_key

    timeout = _external_api_timeout(connection)
    if connection.method == ExternalApiConnection.Method.GET:
        response = requests.get(url, headers=headers, timeout=timeout)
    else:
        headers["Content-Type"] = "application/json"
        response = requests.post(url, json={"ping": True, "source": "mtu_forum"}, headers=headers, timeout=timeout)

    error = "" if response.status_code < 400 else response.text[:500]
    _remember_external_api_check(connection, status_code=response.status_code, error=error)
    return response


def _image_from_data_url(value):
    if not value or "," not in value:
        raise ValueError("empty_image")
    _, encoded = value.split(",", 1)
    try:
        return BytesIO(base64.b64decode(encoded, validate=True))
    except (binascii.Error, ValueError) as exc:
        raise ValueError("bad_image") from exc


def _ensure_profile_avatar_for_face(profile):
    if profile.avatar:
        return True
    if profile.hrm_photo and _save_hrm_profile_photo(profile, profile.hrm_photo, replace=False):
        profile.save(update_fields=["avatar", "hrm_photo", "updated_at"])
        return True
    return False


def _local_face_login_user(image_data, username=""):
    uploaded_image = _image_from_data_url(image_data)
    uploaded_bytes = uploaded_image.getvalue()

    profiles = UserProfile.objects.select_related("user").filter(user__is_active=True)
    if username:
        if not User.objects.filter(username=username, is_active=True).exists():
            return None, "user_not_found", 0
        profiles = profiles.filter(user__username=username)

    best_user = None
    best_score = 0
    checked = 0
    for profile in profiles:
        if not _ensure_profile_avatar_for_face(profile):
            continue
        try:
            with profile.avatar.open("rb") as reference:
                similarity = _face_similarity(BytesIO(uploaded_bytes), reference)
        except (OSError, ValueError):
            continue
        checked += 1
        if similarity > best_score:
            best_score = similarity
            best_user = profile.user

    if not checked:
        return None, "face_not_configured", 0

    threshold = FACE_MATCH_THRESHOLD if username else FACE_AUTO_MATCH_THRESHOLD
    if best_user and best_score >= threshold:
        return best_user, "", best_score
    return None, "face_not_matched", best_score


@require_POST
def face_login_view(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (RequestDataTooBig, UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"ok": False, "message": "bad_request"}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"ok": False, "message": "bad_request"}, status=400)
    username = str(payload.get("username") or "").strip()
    image_data = payload.get("image") or ""
    if not image_data:
        return JsonResponse({"ok": False, "message": "face_read_error"}, status=400)

    # Face attempts share the lockout rules of password logins: without it the
    # endpoint could be probed with images without any limit.
    locked, remaining = is_locked("face_login", request, username)
    if locked:
        write_site_log(request, level=SiteLog.Level.SECURITY, source="auth", action="face_login_locked", message=f"Locked face login: {username}")
        return JsonResponse({"ok": False, "message": "face_not_matched", "retry_after": remaining}, status=429)

    def complete_login(user, source):
        user.backend = settings.AUTHENTICATION_BACKENDS[0]
        auth_login(request, user)
        register_login_device(request, user)
        clear_failures("face_login", request, username)
        write_site_log(request, source="auth", action="face_login", message=f"Face login ({source}): {user.username}")
        return JsonResponse({"ok": True, "redirect": reverse("react_app_global"), "source": source})

    def reject(message, status):
        record_failure("face_login", request, username)
        write_site_log(request, level=SiteLog.Level.SECURITY, source="auth", action="face_login_failed", message=f"Failed face login: {username}")
        # The similarity score is never returned: it would let a caller tune
        # an image until it passes.
        return JsonResponse({"ok": False, "message": message}, status=status)

    api_user, api_error = _try_face_api_login(image_data, username=username)
    if api_user:
        return complete_login(api_user, "api")

    if not getattr(settings, "FACE_LOCAL_FALLBACK_ENABLED", False):
        return reject(api_error or "face_not_configured", 403)

    try:
        local_user, local_error, _similarity = _local_face_login_user(image_data, username=username)
    except (OSError, ValueError):
        return JsonResponse({"ok": False, "message": "face_read_error"}, status=400)

    if not local_user:
        status = 404 if username and local_error in {"face_not_configured", "user_not_found"} else 403
        return reject(local_error or api_error or "face_not_matched", status)

    return complete_login(local_user, "local")





@login_required

def logout_view(request):

    logout(request)

    return redirect("login")





@login_required

def dashboard(request):

    can_requests = user_can_requests(request.user)
    can_chats = user_can_chats(request.user)
    visible_requests = _intake_requests_for_user(request.user)
    allowed_platform_values = _allowed_intake_platform_values(request.user)
    allowed_company_values = _allowed_intake_company_values(request.user)
    deleted_by_platform = defaultdict(int)
    platform_stats = []
    if can_requests:
        for meta in SiteLog.objects.filter(action="request_delete").values_list("meta", flat=True):
            if isinstance(meta, dict):
                platform_value = meta.get("platform") or ""
                company_value = meta.get("company") or ""
                platform_allowed = allowed_platform_values is None or platform_value in allowed_platform_values
                company_allowed = allowed_company_values is None or company_value in allowed_company_values
                if platform_allowed and company_allowed:
                    deleted_by_platform[platform_value] += 1

        platform_counts = defaultdict(lambda: {"total": 0, "done": 0, "blocked": 0})
        for row in visible_requests.values("platform", "status").annotate(total=Count("id")):
            platform_name = row["platform"] or ""
            platform_counts[platform_name]["total"] += row["total"]
            if row["status"] == IntakeRequest.Status.DONE:
                platform_counts[platform_name]["done"] += row["total"]
            elif row["status"] == IntakeRequest.Status.BLOCKED:
                platform_counts[platform_name]["blocked"] += row["total"]

        for platform in _intake_platforms_for_user(request.user):
            aliases = [platform.name]
            if platform.code and platform.code != platform.name:
                aliases.append(platform.code)

            platform_stats.append({
                "name": platform.name,
                "total": sum(platform_counts[alias]["total"] for alias in aliases),
                "done": sum(platform_counts[alias]["done"] for alias in aliases),
                "blocked_unblocked": sum(platform_counts[alias]["blocked"] for alias in aliases),
                "deleted": sum(deleted_by_platform[alias] for alias in aliases),
            })

    stats = {

        "new": visible_requests.filter(status=IntakeRequest.Status.NEW).count() if can_requests else 0,

        "done": visible_requests.filter(status=IntakeRequest.Status.DONE).count() if can_requests else 0,

        "blocked": visible_requests.filter(status=IntakeRequest.Status.BLOCKED).count() if can_requests else 0,

        "chats": AdminChatMessage.objects.filter(direction=AdminChatMessage.Direction.IN, is_read=False).count() if can_chats else 0,

        "today": visible_requests.filter(created_at__date=timezone.localdate()).count() if can_requests else 0,

        "done_week": visible_requests.filter(
            status=IntakeRequest.Status.DONE,
            updated_at__gte=timezone.now() - timedelta(days=7),
        ).count() if can_requests else 0,

        "online": UserPresence.objects.filter(
            user__is_active=True,
            last_seen_at__gte=timezone.now() - timedelta(seconds=70),
        ).count(),

    }

    favorite_platform_ids = set(WebPlatformFavorite.objects.filter(user=request.user).values_list("platform_id", flat=True))
    web_platforms = [
        {
            "id": item.id,
            "name": item.name,
            "url": item.url,
            "open_url": reverse_lazy("open_web_platform", kwargs={"pk": item.pk}),
            "image_url": item.display_image_url,
            "is_active": item.is_active,
            "is_favorite": item.id in favorite_platform_ids,
            "favorite_count": item.favorite_count,
            "uses": _compact_count(item.usage_count),
        }
        for item in WebPlatform.objects.annotate(favorite_count=Count("favorites"))
    ]

    return render(request, "dashboard.html", {
        "stats": stats,
        "platform_stats": platform_stats,
        "web_platforms": web_platforms,
        "show_admin_dashboard": can_requests or can_chats,
        "dashboard_can_requests": can_requests,
        "dashboard_can_chats": can_chats,
    })


@login_required
@require_POST
def toggle_web_platform_favorite(request, pk):
    platform = get_object_or_404(WebPlatform, pk=pk)
    favorite = WebPlatformFavorite.objects.filter(user=request.user, platform=platform).first()
    if favorite:
        favorite.delete()
    else:
        WebPlatformFavorite.objects.create(user=request.user, platform=platform)
    return redirect(_safe_next_url(request, request.POST.get("next"), reverse("dashboard")))


@login_required
def open_web_platform(request, pk):
    platform = get_object_or_404(WebPlatform, pk=pk, is_active=True)
    if not platform.url:
        return redirect("dashboard")
    WebPlatform.objects.filter(pk=platform.pk).update(usage_count=F("usage_count") + 1)
    return redirect(platform.url)




@login_required

@user_passes_test(user_can_requests)

def requests_view(request):

    return render(request, "requests.html", {"statuses": IntakeRequest.Status.choices})


def _request_display_department(item):
    """Hide a duplicated organization/station label in compact request rows."""
    company = " ".join(str(item.company or "").split()).casefold()
    department = " ".join(str(item.department or "").split())
    return "" if company and department.casefold() == company else department





@login_required

@user_passes_test(user_can_requests)

@require_GET

def dashboard_requests_api(request):

    query = request.GET.get("q", "").strip()

    status = request.GET.get("status", "").strip()

    platform = request.GET.get("platform", "").strip()
    company = request.GET.get("company", "").strip()
    position = request.GET.get("position", "").strip()

    base_qs = _intake_requests_for_user(request.user)
    qs = base_qs

    if query:

        qs = qs.filter(

            Q(full_name__icontains=query) | Q(pnfl__icontains=query) | Q(passport__icontains=query) |

            Q(phone__icontains=query) | Q(company__icontains=query) | Q(department__icontains=query)

        )

    if status:

        qs = qs.filter(status=status)

    if platform:
        qs = qs.filter(platform=platform)
    if company:
        qs = qs.filter(company=company)
    if position:
        qs = qs.filter(position=position)

    rows = []

    for item in qs[:250]:

        rows.append({

            "id": item.id,

            "date": timezone.localtime(item.created_at).strftime("%d.%m.%Y %H:%M"),

            "platform": item.platform,

            "cause": item.cause,

            "pnfl_masked": mask_value(item.pnfl),

            "company": item.company,

            "department": _request_display_department(item),

            "position": item.position,

            "full_name": item.full_name,

            "passport_masked": mask_value(item.passport, 2),
            "phone_masked": mask_value(item.phone, 4),
            "telegram_id_masked": mask_value(item.telegram_id, 2),

            "status": item.status,

            "status_label": item.get_status_display(),

            "edit_url": str(reverse_lazy("request_edit", kwargs={"pk": item.pk})), 

        })

    return JsonResponse({
        "rows": rows,
        "count": qs.count(),
        "filters": {
            "platforms": list(base_qs.exclude(platform="").order_by("platform").values_list("platform", flat=True).distinct()),
            "companies": list(base_qs.exclude(company="").order_by("company").values_list("company", flat=True).distinct()),
            "positions": list(base_qs.exclude(position="").order_by("position").values_list("position", flat=True).distinct()),
        },
    })


@login_required
@user_passes_test(user_can_requests)
@require_POST
def dashboard_request_reveal_api(request):
    try:
        payload = json.loads(request.body or "{}")
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse({"ok": False, "error": "Некорректный запрос."}, status=400)

    password = str(payload.get("password") or "")
    if not request.user.check_password(password):
        write_site_log(
            request,
            level=SiteLog.Level.SECURITY,
            source="requests",
            action="sensitive_reveal_denied",
            message="Неверный пароль при попытке просмотра персональных данных.",
            status_code=403,
        )
        return JsonResponse({"ok": False, "error": "Неверный пароль аккаунта."}, status=403)

    field = str(payload.get("field") or "")
    allowed_fields = {"pnfl", "passport", "phone", "telegram_id"}
    if field not in allowed_fields:
        return JsonResponse({"ok": False, "error": "Недоступное поле."}, status=400)

    item = get_object_or_404(_intake_requests_for_user(request.user), pk=payload.get("request_id"))
    value = getattr(item, field, "")
    write_site_log(
        request,
        level=SiteLog.Level.SECURITY,
        source="requests",
        action="sensitive_reveal",
        message=f"Открыто поле {field} заявки #{item.pk}.",
        meta={"request_id": item.pk, "field": field},
    )
    return JsonResponse({"ok": True, "value": str(value or "")})





def _request_workflow_users(item=None):
    candidates = [
        candidate
        for candidate in User.objects.filter(is_active=True).select_related("profile").prefetch_related("profile__roles")
        if user_can_requests(candidate)
    ]
    if item is None:
        return candidates
    return [candidate for candidate in candidates if _intake_requests_for_user(candidate).filter(pk=item.pk).exists()]


def _auto_assign_request(item, *, actor=None):
    """Assign an unassigned request to the least-loaded platform operator."""
    if item.assignee_id or not item.platform:
        return item.assignee
    candidates = []
    for candidate in User.objects.filter(is_active=True).select_related("profile").prefetch_related(
        "profile__roles", "profile__allowed_platforms"
    ):
        if not user_can_requests(candidate):
            continue
        profile = getattr(candidate, "profile", None)
        if not profile:
            continue
        platform_values = {
            value
            for name, code in profile.allowed_platforms.filter(is_active=True).values_list("name", "code")
            for value in (name, code)
            if value
        }
        if item.platform not in platform_values:
            continue
        open_count = candidate.assigned_intake_requests.exclude(status=IntakeRequest.Status.DONE).count()
        candidates.append((open_count, candidate.pk, candidate))
    if not candidates:
        return None
    assignee = min(candidates, key=lambda row: (row[0], row[1]))[2]
    item.assignee = assignee
    item.save(update_fields=["assignee", "updated_at"])
    IntakeRequestHistory.objects.create(
        request=item,
        actor=actor,
        event=IntakeRequestHistory.Event.ASSIGNMENT,
        changes={"Исполнитель": {"old": "—", "new": assignee.get_full_name() or assignee.username}},
    )
    _create_request_notifications(
        item,
        [assignee],
        kind=RequestNotification.Kind.ASSIGNED,
        title=f"Вам назначена заявка #{item.pk}",
        message=f"Платформа: {item.platform}",
        actor=actor,
    )
    return assignee


def _create_request_notifications(item, recipients, *, kind, title, message="", actor=None):
    recipient_ids = {user.pk for user in recipients if user and user.pk and (not actor or user.pk != actor.pk)}
    RequestNotification.objects.bulk_create([
        RequestNotification(
            recipient_id=recipient_id,
            request=item,
            kind=kind,
            title=title,
            message=message,
        )
        for recipient_id in recipient_ids
    ])


@login_required
@user_passes_test(user_can_requests)
def request_edit(request, pk):

    item = get_object_or_404(_intake_requests_for_user(request.user), pk=pk)
    if not item.assignee_id:
        _auto_assign_request(item)
    return_to = (request.POST.get("return_to") or request.GET.get("return_to") or "/app/requests/").strip()
    if not (return_to == "/app/requests/" or return_to.startswith("/app/requests/?")):
        return_to = "/app/requests/"

    if request.method == "POST":

        action = request.POST.get("action")

        if action == "delete":
            deleted_id = item.pk
            write_site_log(
                request,
                source="requests",
                action="request_delete",
                message=f"Deleted intake request #{deleted_id}",
                meta={
                    "request_id": deleted_id,
                    "telegram_id": item.telegram_id,
                    "platform": item.platform,
                    "company": item.company,
                },
            )
            item.delete()
            messages.success(request, "Заявка удалена.")
            return redirect("requests")

        if action == "save_workflow":
            before_assignee = item.assignee
            before_watchers = list(item.watchers.all())
            before_due = item.sla_due_at
            assignee_id = request.POST.get("assignee", "").strip()
            watcher_ids = request.POST.getlist("watchers")
            workflow_users = _request_workflow_users(item)
            allowed_ids = {candidate.pk for candidate in workflow_users}
            item.assignee = next((candidate for candidate in workflow_users if str(candidate.pk) == assignee_id), None)
            due_value = request.POST.get("sla_due_at", "").strip()
            parsed_due = parse_datetime(due_value) if due_value else None
            if parsed_due and timezone.is_naive(parsed_due):
                parsed_due = timezone.make_aware(parsed_due, timezone.get_current_timezone())
            item.sla_due_at = parsed_due
            item.save(update_fields=["assignee", "sla_due_at", "updated_at"])
            selected_watcher_ids = {int(value) for value in watcher_ids if value.isdigit()} & allowed_ids
            item.watchers.set(User.objects.filter(pk__in=selected_watcher_ids))

            new_watchers = list(item.watchers.all())
            changes = {}
            old_assignee_name = before_assignee.get_full_name() or before_assignee.username if before_assignee else "—"
            new_assignee_name = item.assignee.get_full_name() or item.assignee.username if item.assignee else "—"
            if before_assignee != item.assignee:
                changes["Исполнитель"] = {"old": old_assignee_name, "new": new_assignee_name}
            old_watcher_names = ", ".join(user.get_full_name() or user.username for user in before_watchers) or "—"
            new_watcher_names = ", ".join(user.get_full_name() or user.username for user in new_watchers) or "—"
            if {user.pk for user in before_watchers} != {user.pk for user in new_watchers}:
                changes["Наблюдатели"] = {"old": old_watcher_names, "new": new_watcher_names}
            if before_due != item.sla_due_at:
                changes["Срок SLA"] = {
                    "old": timezone.localtime(before_due).strftime("%d.%m.%Y %H:%M") if before_due else "—",
                    "new": timezone.localtime(item.sla_due_at).strftime("%d.%m.%Y %H:%M") if item.sla_due_at else "—",
                }
            if changes:
                event = IntakeRequestHistory.Event.ASSIGNMENT if "Исполнитель" in changes or "Наблюдатели" in changes else IntakeRequestHistory.Event.SLA
                IntakeRequestHistory.objects.create(request=item, actor=request.user, event=event, changes=changes)
                recipients = ([item.assignee] if item.assignee else []) + new_watchers
                _create_request_notifications(
                    item,
                    recipients,
                    kind=RequestNotification.Kind.ASSIGNED,
                    title=f"Назначение по заявке #{item.pk}",
                    message=f"Исполнитель: {new_assignee_name}. Срок SLA: {changes.get('Срок SLA', {}).get('new', timezone.localtime(item.sla_due_at).strftime('%d.%m.%Y %H:%M') if item.sla_due_at else 'не задан')}.",
                    actor=request.user,
                )
            messages.success(request, "Исполнитель, наблюдатели и срок SLA сохранены.")
            return redirect("request_edit", pk=item.pk)

        post_data = request.POST.copy()
        post_data["cause"] = item.cause
        if action == "block_request":
            post_data["status"] = IntakeRequest.Status.BLOCKED
        elif action == "unblock_request":
            post_data["status"] = IntakeRequest.Status.NEW
        elif action == "save" and post_data.get("status") == item.status:
            post_data["status"] = IntakeRequest.Status.DONE

        tracked_fields = [
            "pnfl", "full_name", "company", "department", "position",
            "passport", "phone", "telegram_id", "platform", "cause", "status",
            "internal_notes",
        ]
        before = {field: getattr(item, field) for field in tracked_fields}

        form = IntakeRequestForm(post_data, instance=item, user=request.user)

        if form.is_valid():

            item = form.save(commit=False)

            if action == "save_credentials":

                username = (request.POST.get("generated_login") or "").strip()

                password = request.POST.get("generated_password") or ""

                if not username:

                    messages.error(request, "Логин не может быть пустым.")

                    return redirect("request_edit", pk=item.pk)

                linked_user = item.django_user

                duplicate = User.objects.filter(username__iexact=username)

                if linked_user:

                    duplicate = duplicate.exclude(pk=linked_user.pk)

                if duplicate.exists():

                    messages.error(request, "Этот логин уже используется другим пользователем.")

                    return redirect("request_edit", pk=item.pk)

                item.generated_login = username[:150]

                if password:

                    item.generated_password = make_password(password)

                    _store_plain_request_password(request, item.pk, password)

                if linked_user:

                    linked_user.username = item.generated_login

                    if password:

                        linked_user.set_password(password)

                    linked_user.save()

            if action in {"generate", "create_user"}:

                item.generated_login = item.generated_login or generate_login(item.full_name, item.pnfl)

                password = generate_password()

                item.generated_password = make_password(password)

                _store_plain_request_password(request, item.pk, password)

            if action == "create_user":

                username = item.generated_login or generate_login(item.full_name, item.pnfl)

                password = _get_plain_request_password(request, item) or generate_password()

                user, _ = User.objects.get_or_create(username=username, defaults={"first_name": item.full_name[:150], "is_active": True})

                user.set_password(password)

                user.save()

                item.django_user = user

                item.generated_login = username

                item.generated_password = make_password(password)

                _store_plain_request_password(request, item.pk, password)

            item.save()

            field_labels = {
                "pnfl": "ПНФЛ",
                "full_name": "Ф.И.О",
                "company": "Предприятие",
                "department": "Подразделение",
                "position": "Должность",
                "passport": "Паспорт",
                "phone": "Телефон",
                "telegram_id": "Telegram ID",
                "platform": "Платформа",
                "cause": "Причина",
                "status": "Статус",
                "internal_notes": "Заметки",
            }
            status_labels = dict(IntakeRequest.Status.choices)
            changes = {}
            for field in tracked_fields:
                old_value = before[field]
                new_value = getattr(item, field)
                if old_value == new_value:
                    continue
                if field == "status":
                    old_value = status_labels.get(old_value, old_value)
                    new_value = status_labels.get(new_value, new_value)
                elif field in {"pnfl", "passport", "phone", "telegram_id"}:
                    old_value = mask_value(old_value, 2)
                    new_value = mask_value(new_value, 2)
                changes[field_labels[field]] = {
                    "old": str(old_value or "—"),
                    "new": str(new_value or "—"),
                }

            credentials_changed = action in {"generate", "create_user", "save_credentials"}
            status_changed = before["status"] != item.status
            history = None
            if changes or credentials_changed:
                event = (
                    IntakeRequestHistory.Event.STATUS
                    if status_changed
                    else IntakeRequestHistory.Event.CREDENTIALS
                    if credentials_changed
                    else IntakeRequestHistory.Event.UPDATED
                )
                if credentials_changed:
                    changes.setdefault("Данные доступа", {"old": "—", "new": "Обновлены"})
                history = IntakeRequestHistory.objects.create(
                    request=item,
                    actor=request.user,
                    event=event,
                    changes=changes,
                    from_status=before["status"] if status_changed else "",
                    to_status=item.status if status_changed else "",
                )
                write_site_log(
                    request,
                    source="requests",
                    action="request_status_change" if status_changed else "request_update",
                    message=f"Заявка #{item.pk}: {history.get_event_display()}",
                    meta={
                        "request_id": item.pk,
                        "event": event,
                        "changes": changes,
                    },
                )

            if status_changed and item.telegram_id:
                language = item.lang if item.lang in SITE_LANGUAGES else "ru"
                status_label = status_labels.get(item.status, item.status)
                messages_by_language = {
                    "ru": f"Статус заявки #{item.pk} изменён.\nНовый статус: <b>{status_label}</b>",
                    "uz": f"#{item.pk} ariza holati o‘zgardi.\nYangi holat: <b>{status_label}</b>",
                    UZ_NEW: f"#{item.pk} ariza holati özgardi.\nYangi holat: <b>{status_label}</b>",
                    "uz-cyrl": f"#{item.pk} ариза ҳолати ўзгарди.\nЯнги ҳолат: <b>{status_label}</b>",
                    "en": f"Request #{item.pk} status changed.\nNew status: <b>{status_label}</b>",
                }
                try:
                    telegram_result = send_telegram_message(item.telegram_id, messages_by_language[language])
                    notified = bool(telegram_result.get("ok"))
                    notification_error = "" if notified else str(telegram_result.get("description") or "Telegram API error")[:500]
                except Exception as exc:
                    notified = False
                    notification_error = str(exc)[:500]
                if history:
                    history.telegram_notified = notified
                    history.telegram_error = notification_error
                    history.save(update_fields=["telegram_notified", "telegram_error"])
                if notified:
                    messages.success(request, "Пользователь уведомлён о новом статусе в Telegram.")
                else:
                    messages.warning(request, "Статус сохранён, но Telegram-уведомление отправить не удалось.")

            if status_changed:
                recipients = ([item.assignee] if item.assignee else []) + list(item.watchers.all())
                _create_request_notifications(
                    item,
                    recipients,
                    kind=RequestNotification.Kind.STATUS,
                    title=f"Статус заявки #{item.pk} изменён",
                    message=f"Новый статус: {status_labels.get(item.status, item.status)}.",
                    actor=request.user,
                )

            if action == "send_credentials" and item.generated_login and item.generated_password:

                password = _get_plain_request_password(request, item)

                if not password:

                    messages.error(request, "Пароль хранится только в виде хэша. Сгенерируйте новый пароль и отправьте его сразу.")

                    return redirect("request_edit", pk=item.pk)

                if not _is_django_password_hash(item.generated_password):

                    item.generated_password = make_password(password)

                    item.save(update_fields=["generated_password", "updated_at"])

                send_telegram_message(item.telegram_id, f"Ваш доступ к MTU FORUM:\nЛогин: {item.generated_login}\nПароль: {password}")

                messages.success(request, "Логин и пароль отправлены в Telegram.")

            elif action == "save_credentials":

                messages.success(request, "Данные доступа обновлены.")

            elif action == "block_request":

                messages.success(request, "Заявка заблокирована.")

            elif action == "unblock_request":

                messages.success(request, "Заявка возвращена в новые.")

            else:

                messages.success(request, "Заявка сохранена.")

            if action in {"save", "save_credentials"}:

                return redirect(return_to)

            return redirect("request_edit", pk=item.pk)

    else:

        form = IntakeRequestForm(instance=item, user=request.user)

    plain_generated_password = _get_plain_request_password(request, item)

    return render(request, "request_edit.html", {
        "form": form,
        "item": item,
        "plain_generated_password": plain_generated_password,
        "password_is_hashed": _is_django_password_hash(item.generated_password),
        "request_history": item.history.select_related("actor").all()[:100],
        "request_status_labels": dict(IntakeRequest.Status.choices),
        "workflow_users": _request_workflow_users(item),
        "selected_watcher_ids": set(item.watchers.values_list("id", flat=True)),
        "editable_request_fields": {
            "pnfl", "full_name", "company", "department", "position",
            "passport", "phone", "telegram_id", "platform",
        },
        "return_to": return_to,
    })





@login_required

@user_passes_test(user_can_chats)

def admin_chat_list(request):
    if request.method == "POST":
        identity = request.POST.get("telegram_identity", request.POST.get("telegram_id", "")).strip()
        title = request.POST.get("title", "").strip()
        full_name = request.POST.get("full_name", "").strip()
        telegram_id = None
        telegram_username = ""
        if identity.lstrip("-").isdigit():
            telegram_id = int(identity)
            profile = UserProfile.objects.filter(telegram_id=telegram_id).first()
            known_thread = AdminChatThread.objects.filter(telegram_id=telegram_id).order_by("-updated_at").first()
            telegram_username = (
                (profile.telegram_username if profile else "")
                or (known_thread.telegram_username if known_thread else "")
            )
        elif identity:
            telegram_username = identity.lstrip("@").strip()
            profile = UserProfile.objects.filter(
                telegram_username__iexact=telegram_username,
                telegram_id__isnull=False,
            ).select_related("user").first()
            known_thread = AdminChatThread.objects.filter(
                telegram_username__iexact=telegram_username,
            ).order_by("-updated_at").first()
            known_message = AdminChatMessage.objects.filter(
                telegram_username__iexact=telegram_username,
            ).order_by("-created_at").first()
            source = profile or known_thread or known_message
            telegram_id = source.telegram_id if source else None
            telegram_username = getattr(source, "telegram_username", "") or telegram_username
            if not full_name:
                full_name = profile.user.get_full_name() if profile else (getattr(source, "full_name", "") if source else "")
        if telegram_id is not None:
            thread = AdminChatThread.objects.create(
                telegram_id=telegram_id,
                telegram_username=telegram_username,
                title=title,
                full_name=full_name,
                created_by=request.user,
            )
            return redirect("admin_chat_thread_detail", thread_id=thread.pk)
        messages.error(
            request,
            "Пользователь не найден. Введите Telegram ID или nickname пользователя, который уже писал боту.",
        )

    grouped = AdminChatMessage.objects.values("telegram_id").annotate(

        last_at=Max("created_at"), unread=Count("id", filter=Q(direction=AdminChatMessage.Direction.IN, is_read=False))

    ).order_by("-last_at")

    chats = []

    for thread in AdminChatThread.objects.prefetch_related("messages").all()[:200]:
        last = thread.messages.order_by("-created_at").first()
        unread = thread.messages.filter(direction=AdminChatMessage.Direction.IN, is_read=False).count()
        linked_profile = UserProfile.objects.filter(telegram_id=thread.telegram_id).first()
        chats.append({
            "thread_id": thread.id,
            "telegram_id": thread.telegram_id,
            "last": last,
            "unread": unread,
            "full_name": thread.title or thread.full_name or "",
            "telegram_username": thread.telegram_username or (
                linked_profile.telegram_username if linked_profile else ""
            ),
            "status": thread.status,
        })

    for row in grouped:

        last = AdminChatMessage.objects.filter(telegram_id=row["telegram_id"]).order_by("-created_at").first()
        if last and last.thread_id:
            continue

        profile = AdminChatMessage.objects.filter(telegram_id=row["telegram_id"]).order_by("-created_at").first()
        linked_profile = UserProfile.objects.filter(telegram_id=row["telegram_id"]).first()
        chats.append({
            "thread_id": None,
            "telegram_id": row["telegram_id"],
            "last": last,
            "unread": row["unread"],
            "full_name": profile.full_name if profile else "",
            "telegram_username": (
                (profile.telegram_username if profile else "")
                or (linked_profile.telegram_username if linked_profile else "")
            ),
            "status": "",
        })
    chats.sort(
        key=lambda chat: chat["last"].created_at.timestamp() if chat.get("last") else 0,
        reverse=True,
    )
    return render(request, "admin_chat_list.html", {
        "chats": chats,
        "chat_total": len(chats),
        "chat_open": sum(1 for chat in chats if chat.get("status") != AdminChatThread.Status.CLOSED),
        "chat_unread": sum(int(chat.get("unread") or 0) for chat in chats),
    })


def _telegram_avatar_svg(telegram_id, label=""):
    safe_label = "".join(ch for ch in (label or str(telegram_id)) if ch.isalnum() or ch.isspace()).strip()
    initials = "".join(part[0] for part in safe_label.split()[:2]).upper() or str(telegram_id)[-2:]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="120" height="120" viewBox="0 0 120 120">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#44d7b6"/><stop offset="1" stop-color="#4f9dff"/></linearGradient></defs>
<rect width="120" height="120" rx="36" fill="#102033"/>
<circle cx="60" cy="60" r="54" fill="url(#g)" opacity=".92"/>
<text x="60" y="72" text-anchor="middle" font-family="Arial, sans-serif" font-size="34" font-weight="700" fill="#061019">{initials[:2]}</text>
</svg>"""


@login_required
@user_passes_test(user_can_chats)
def telegram_profile_photo(request, telegram_id):
    photo = get_telegram_profile_photo(telegram_id)
    if photo:
        content, content_type = photo
        response = HttpResponse(content, content_type=content_type)
        response["Cache-Control"] = "private, max-age=3600"
        return response

    profile = AdminChatMessage.objects.filter(telegram_id=telegram_id).exclude(full_name="").order_by("-created_at").first()
    svg = _telegram_avatar_svg(telegram_id, profile.full_name if profile else "")
    response = HttpResponse(svg, content_type="image/svg+xml")
    response["Cache-Control"] = "private, max-age=300"
    return response


def _admin_chat_thread_for(telegram_id, full_name="", username="", user=None):
    thread = AdminChatThread.objects.filter(telegram_id=telegram_id, status=AdminChatThread.Status.OPEN).order_by("-updated_at").first()
    if thread:
        if full_name and not thread.full_name:
            thread.full_name = full_name
            thread.save(update_fields=["full_name"])
        return thread
    return AdminChatThread.objects.create(
        telegram_id=telegram_id,
        full_name=full_name,
        telegram_username=str(username or "").lstrip("@")[:64],
        created_by=user,
    )


def _admin_chat_screen(request, telegram_id, thread=None):
    if thread is None:
        thread = _admin_chat_thread_for(telegram_id, user=request.user)

    if request.method == "POST":
        action = request.POST.get("action", "send")
        if action == "close_chat":
            thread.status = AdminChatThread.Status.CLOSED
            thread.closed_at = timezone.now()
            thread.updated_at = timezone.now()
            thread.save(update_fields=["status", "closed_at", "updated_at"])
            return redirect("admin_chat_list")

        text = request.POST.get("text", "").strip()
        kind = request.POST.get("message_type", AdminChatMessage.Kind.TEXT)
        upload = request.FILES.get("attachment")
        latitude = request.POST.get("latitude", "").strip()
        longitude = request.POST.get("longitude", "").strip()

        valid_kinds = {choice.value for choice in AdminChatMessage.Kind}
        if kind not in valid_kinds:
            kind = AdminChatMessage.Kind.TEXT

        try:
            if kind == AdminChatMessage.Kind.TEXT:
                if text:
                    AdminChatMessage.objects.create(thread=thread, telegram_id=telegram_id, text=text, kind=kind, direction=AdminChatMessage.Direction.OUT, admin=request.user, is_read=True)
                    send_telegram_message(telegram_id, text)
            elif kind == AdminChatMessage.Kind.LOCATION:
                lat = Decimal(latitude)
                lng = Decimal(longitude)
                AdminChatMessage.objects.create(thread=thread, telegram_id=telegram_id, text=text, kind=kind, latitude=lat, longitude=lng, direction=AdminChatMessage.Direction.OUT, admin=request.user, is_read=True)
                send_telegram_media(telegram_id, kind, caption=text, latitude=str(lat), longitude=str(lng))
            elif upload:
                message = AdminChatMessage.objects.create(
                    thread=thread,
                    telegram_id=telegram_id,
                    text=text,
                    kind=kind,
                    media=upload,
                    media_name=upload.name,
                    direction=AdminChatMessage.Direction.OUT,
                    admin=request.user,
                    is_read=True,
                )
                with message.media.open("rb") as file_obj:
                    send_telegram_media(telegram_id, kind, file_obj=file_obj, filename=message.media_name, caption=text)
            else:
                messages.error(request, "Выберите файл или напишите сообщение.")
            thread.updated_at = timezone.now()
            thread.save(update_fields=["updated_at"])
        except (InvalidOperation, ValueError):
            messages.error(request, "Проверьте координаты.")
        except Exception as exc:
            write_site_log(request, level=SiteLog.Level.ERROR, source="telegram", action="send_media", message=str(exc), status_code=500)
            messages.error(request, "Не удалось отправить сообщение в Telegram. Проверьте Bot Token и логи.")

        return redirect("admin_chat_thread_detail", thread_id=thread.pk)

    messages_qs = AdminChatMessage.objects.filter(Q(thread=thread) | Q(thread__isnull=True, telegram_id=telegram_id))
    messages_qs.filter(direction=AdminChatMessage.Direction.IN).update(is_read=True)
    profile = messages_qs.exclude(full_name="").order_by("-created_at").first()
    return render(request, "admin_chat_detail.html", {
        "chat_messages": messages_qs,
        "telegram_id": telegram_id,
        "chat_name": thread.title or thread.full_name or (profile.full_name if profile else ""),
        "chat_thread": thread,
    })


@login_required
@user_passes_test(user_can_chats)
def admin_chat_thread_detail(request, thread_id):
    thread = get_object_or_404(AdminChatThread, pk=thread_id)
    return _admin_chat_screen(request, thread.telegram_id, thread)





@login_required

@user_passes_test(user_can_chats)

def admin_chat_detail(request, telegram_id):
    return _admin_chat_screen(request, telegram_id)


def _user_display_name(user):
    return user.get_full_name() or user.username


def _internal_chat_title(chat, viewer):
    if chat.title:
        return chat.title
    participants = [item.user for item in chat.participants.all()]
    other_users = [user for user in participants if user != viewer]
    if other_users:
        return ", ".join(_user_display_name(user) for user in other_users[:3])
    return "Избранное"


def _can_manage_internal_chat(user, chat):
    if user.is_staff or user.is_superuser or chat.created_by_id == user.id:
        return True
    return chat.participants.filter(user=user, is_admin=True).exists()


def _find_direct_chat(user, target):
    user_chats = InternalChat.objects.filter(
        chat_type=InternalChat.ChatType.DIRECT,
        is_deleted=False,
        participants__user=user,
    ).prefetch_related("participants")
    expected = {user.id, target.id}
    for chat in user_chats:
        if {item.user_id for item in chat.participants.all()} == expected:
            return chat
    return None


@login_required
@user_passes_test(user_can_messages)
def internal_messages_view(request, chat_id=None):
    active_chat = None
    active_membership = None

    if chat_id:
        active_chat = get_object_or_404(
            InternalChat.objects.prefetch_related("participants__user"),
            pk=chat_id,
            is_deleted=False,
            participants__user=request.user,
        )
        active_membership = InternalChatParticipant.objects.filter(chat=active_chat, user=request.user).first()

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "create_direct":
            target = get_object_or_404(User, pk=request.POST.get("user_id"), is_active=True)
            chat = _find_direct_chat(request.user, target)
            if not chat:
                chat = InternalChat.objects.create(chat_type=InternalChat.ChatType.DIRECT, created_by=request.user)
                InternalChatParticipant.objects.bulk_create([
                    InternalChatParticipant(chat=chat, user=request.user, is_admin=True, last_read_at=timezone.now()),
                    InternalChatParticipant(chat=chat, user=target),
                ])
            return redirect("internal_messages_detail", chat_id=chat.pk)

        if action == "create_group":
            title = request.POST.get("title", "").strip() or "Новая группа"
            member_ids = set(request.POST.getlist("member_ids"))
            member_ids.add(str(request.user.id))
            members = list(User.objects.filter(pk__in=member_ids, is_active=True))
            chat = InternalChat.objects.create(title=title, chat_type=InternalChat.ChatType.GROUP, created_by=request.user)
            InternalChatParticipant.objects.bulk_create([
                InternalChatParticipant(chat=chat, user=user, is_admin=(user == request.user), last_read_at=timezone.now() if user == request.user else None)
                for user in members
            ])
            return redirect("internal_messages_detail", chat_id=chat.pk)

        if action == "add_contact":
            target = User.objects.filter(pk=request.POST.get("user_id"), is_active=True).first()
            display_name = request.POST.get("display_name", "").strip() or (_user_display_name(target) if target else "")
            if display_name:
                InternalContact.objects.create(
                    owner=request.user,
                    user=target,
                    display_name=display_name,
                    notes=request.POST.get("notes", "").strip(),
                )
            return redirect("internal_messages")

        if action == "delete_contact":
            InternalContact.objects.filter(pk=request.POST.get("contact_id"), owner=request.user).delete()
            return redirect("internal_messages")

        if not active_chat:
            return redirect("internal_messages")

        if action == "send_message":
            text = request.POST.get("text", "").strip()
            if text:
                InternalChatMessage.objects.create(chat=active_chat, sender=request.user, text=text)
                active_chat.updated_at = timezone.now()
                active_chat.save(update_fields=["updated_at"])
            return redirect("internal_messages_detail", chat_id=active_chat.pk)

        if action == "edit_chat" and active_chat.chat_type == InternalChat.ChatType.GROUP and _can_manage_internal_chat(request.user, active_chat):
            active_chat.title = request.POST.get("title", "").strip() or active_chat.title
            active_chat.updated_at = timezone.now()
            active_chat.save(update_fields=["title", "updated_at"])
            member_ids = set(request.POST.getlist("member_ids"))
            member_ids.add(str(request.user.id))
            current_ids = set(active_chat.participants.values_list("user_id", flat=True))
            desired_ids = set(User.objects.filter(pk__in=member_ids, is_active=True).values_list("id", flat=True))
            InternalChatParticipant.objects.filter(chat=active_chat).exclude(user_id__in=desired_ids).delete()
            for user in User.objects.filter(pk__in=desired_ids - current_ids):
                InternalChatParticipant.objects.create(chat=active_chat, user=user)
            return redirect("internal_messages_detail", chat_id=active_chat.pk)

        if action == "delete_chat":
            if _can_manage_internal_chat(request.user, active_chat):
                active_chat.is_deleted = True
                active_chat.save(update_fields=["is_deleted"])
            else:
                InternalChatParticipant.objects.filter(chat=active_chat, user=request.user).delete()
            return redirect("internal_messages")

        if action in {"edit_message", "delete_message"}:
            message = get_object_or_404(InternalChatMessage, pk=request.POST.get("message_id"), chat=active_chat)
            can_edit = message.sender_id == request.user.id or _can_manage_internal_chat(request.user, active_chat)
            if can_edit and action == "edit_message":
                text = request.POST.get("text", "").strip()
                if text:
                    message.text = text
                    message.edited_at = timezone.now()
                    message.save(update_fields=["text", "edited_at"])
            if can_edit and action == "delete_message":
                message.is_deleted = True
                message.edited_at = timezone.now()
                message.save(update_fields=["is_deleted", "edited_at"])
            return redirect("internal_messages_detail", chat_id=active_chat.pk)

    if active_membership:
        active_membership.last_read_at = timezone.now()
        active_membership.save(update_fields=["last_read_at"])

    chat_queryset = (
        InternalChat.objects.filter(is_deleted=False, participants__user=request.user)
        .prefetch_related("participants__user", "messages")
        .distinct()
    )
    chats = []
    for chat in chat_queryset:
        membership = next((item for item in chat.participants.all() if item.user_id == request.user.id), None)
        last_message = chat.messages.filter(is_deleted=False).order_by("-created_at").first()
        unread_qs = chat.messages.filter(is_deleted=False).exclude(sender=request.user)
        if membership and membership.last_read_at:
            unread_qs = unread_qs.filter(created_at__gt=membership.last_read_at)
        chats.append({
            "item": chat,
            "title": _internal_chat_title(chat, request.user),
            "last": last_message,
            "unread": unread_qs.count(),
            "members": [item.user for item in chat.participants.all()],
        })
    chats.sort(key=lambda row: row["last"].created_at if row["last"] else row["item"].updated_at, reverse=True)

    users = User.objects.filter(is_active=True).exclude(pk=request.user.pk).order_by("first_name", "username")
    contacts = InternalContact.objects.filter(owner=request.user).select_related("user")
    active_messages = active_chat.messages.select_related("sender") if active_chat else []
    active_member_ids = set(active_chat.participants.values_list("user_id", flat=True)) if active_chat else set()

    return render(request, "internal_messages.html", {
        "active_chat": active_chat,
        "active_title": _internal_chat_title(active_chat, request.user) if active_chat else "",
        "active_messages": active_messages,
        "active_member_ids": active_member_ids,
        "can_manage_active_chat": _can_manage_internal_chat(request.user, active_chat) if active_chat else False,
        "chats": chats,
        "contacts": contacts,
        "users": users,
    })





@login_required

def profile(request):

    profile_obj, _ = UserProfile.objects.get_or_create(user=request.user)

    password_form = StyledPasswordChangeForm(request.user)

    avatar_form = UserProfileForm(instance=profile_obj)

    info_form = UserInfoForm(instance=request.user)

    employee_form = EmployeeProfileForm(instance=profile_obj)

    if request.method == "POST":

        action = request.POST.get("action")

        if action == "avatar":

            avatar_form = UserProfileForm(request.POST, request.FILES, instance=profile_obj)

            if avatar_form.is_valid():

                avatar_form.save()

                messages.success(request, "Фото профиля обновлено.")

                return redirect("profile")

            messages.error(request, "Выберите корректное изображение.")

        elif action == "info":

            info_form = UserInfoForm(request.POST, instance=request.user)
            employee_form = EmployeeProfileForm(request.POST, instance=profile_obj)

            if info_form.is_valid() and employee_form.is_valid():

                info_form.save()
                profile_obj = employee_form.save(commit=False)

                if profile_obj.employee_pinfl:

                    profile_obj.pnfl = profile_obj.employee_pinfl

                profile_obj.save()

                messages.success(request, "Данные профиля обновлены.")

                return redirect("profile")

            messages.error(request, "Проверьте имя, фамилию и email.")

        elif action == "employee":

            employee_form = EmployeeProfileForm(request.POST, instance=profile_obj)

            if employee_form.is_valid():

                profile_obj = employee_form.save(commit=False)

                if profile_obj.employee_pinfl:

                    profile_obj.pnfl = profile_obj.employee_pinfl

                profile_obj.save()

                messages.success(request, "Данные сотрудника сохранены.")

                return redirect("profile")

            messages.error(request, "Проверьте данные сотрудника.")

        elif action == "password":

            password_form = StyledPasswordChangeForm(request.user, request.POST)

            if password_form.is_valid():

                archive_current_password(request.user)
                user = password_form.save()

                mark_password_changed(user)

                update_session_auth_hash(request, user)
                register_login_device(request, user)

                messages.success(request, "Пароль обновлен.")

                return redirect("profile")

            messages.error(request, "Проверьте поля смены пароля.")

        elif action == "terminate_session":
            device = get_object_or_404(LoginDevice, pk=request.POST.get("device_id"), user=request.user)
            if device.session_key == request.session.session_key:
                messages.error(request, "Текущий сеанс можно завершить кнопкой «Выйти».")
            else:
                Session.objects.filter(session_key=device.session_key).delete()
                device.is_active = False
                device.save(update_fields=["is_active"])
                messages.success(request, "Сеанс завершён.")
            return redirect("profile")

        elif action == "terminate_other_sessions":
            current_key = request.session.session_key
            devices = LoginDevice.objects.filter(user=request.user, is_active=True).exclude(session_key=current_key)
            Session.objects.filter(session_key__in=list(devices.values_list("session_key", flat=True))).delete()
            devices.update(is_active=False)
            messages.success(request, "Все другие сеансы завершены.")
            return redirect("profile")

        elif action == "telegram_unlink":

            profile_obj.telegram_id = None
            profile_obj.telegram_username = ""
            profile_obj.telegram_phone = ""
            profile_obj.telegram_verified_at = None
            profile_obj.save(update_fields=["telegram_id", "telegram_username", "telegram_phone", "telegram_verified_at", "updated_at"])
            messages.success(request, "Telegram-аккаунт отключён.")
            return redirect("profile")

    active_keys = set(Session.objects.filter(expire_date__gt=timezone.now()).values_list("session_key", flat=True))
    LoginDevice.objects.filter(user=request.user, is_active=True).exclude(session_key__in=active_keys).update(is_active=False)
    active_devices = list(LoginDevice.objects.filter(user=request.user, is_active=True))
    for device in active_devices:
        device.session_exists = device.session_key in active_keys
        device.is_current = device.session_key == request.session.session_key
    stations = profile_obj.allowed_stations.select_related("branch", "organization").order_by("name")
    positions = profile_obj.allowed_positions.select_related("branch", "organization").order_by("name")
    assigned_branches = sorted({
        item.branch.name for item in [*stations, *positions] if item.branch_id
    })
    assigned_organizations = sorted({
        item.organization.name for item in [*stations, *positions] if item.organization_id
    })
    access_summary = {
        "roles": ["Суперадминистратор"] if request.user.is_superuser else list(
            profile_obj.roles.filter(is_active=True).order_by("sort_order", "name").values_list("name", flat=True)
        ),
        "platforms": list(profile_obj.allowed_platforms.filter(is_active=True).order_by("sort_order", "name").values_list("name", flat=True)),
        "stations": list(stations.values_list("name", flat=True)),
        "positions": list(positions.values_list("name", flat=True)),
        "branches": assigned_branches,
        "organizations": assigned_organizations,
        "full_access": request.user.is_superuser,
    }
    return render(request, "profile.html", {
        "password_form": password_form,
        "avatar_form": avatar_form,
        "info_form": info_form,
        "employee_form": employee_form,
        "profile_obj": profile_obj,
        "active_devices": active_devices,
        "access_summary": access_summary,
    })


@login_required
def telegram_profile_link(request):
    profile_obj, _ = UserProfile.objects.get_or_create(user=request.user)
    if not profile_obj.phone:
        messages.error(request, "Сначала укажите номер телефона в профиле.")
        return redirect("profile")
    bot_username = _telegram_bot_username()
    if not bot_username:
        messages.error(request, "Telegram-бот пока не настроен.")
        return redirect("profile")
    TelegramAccountLink.objects.filter(
        user=request.user, used_at__isnull=True, expires_at__gt=timezone.now()
    ).update(expires_at=timezone.now())
    token = secrets.token_urlsafe(32)
    TelegramAccountLink.objects.create(
        user=request.user,
        token_hash=_password_reset_token_hash(token),
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    return redirect(f"https://t.me/{bot_username}?start=bind_{token}")
  
  
def _developer_task_counts(queryset):
    return {
        "all": queryset.count(),
        "new": queryset.filter(status=DeveloperTask.Status.NEW).count(),
        "done": queryset.filter(status=DeveloperTask.Status.DONE).count(),
        "failed": queryset.filter(status=DeveloperTask.Status.FAILED).count(),
        "in_progress": queryset.filter(status=DeveloperTask.Status.IN_PROGRESS).count(),
        "done_late": queryset.filter(status=DeveloperTask.Status.DONE_LATE).count(),
        "approval": queryset.filter(status=DeveloperTask.Status.APPROVAL).count(),
        "unviewed": queryset.filter(is_viewed=False).count(),
        "coexecutor": queryset.filter(coexecutors__isnull=False).distinct().count(),
        "revision": queryset.filter(status=DeveloperTask.Status.REVISION).count(),
        "resumed": queryset.filter(status=DeveloperTask.Status.RESUMED).count(),
        "familiarized": queryset.filter(status=DeveloperTask.Status.FAMILIARIZED).count(),
    }


def _developer_task_filter(queryset, key):
    status_map = {
        "new": DeveloperTask.Status.NEW,
        "done": DeveloperTask.Status.DONE,
        "failed": DeveloperTask.Status.FAILED,
        "in_progress": DeveloperTask.Status.IN_PROGRESS,
        "done_late": DeveloperTask.Status.DONE_LATE,
        "approval": DeveloperTask.Status.APPROVAL,
        "revision": DeveloperTask.Status.REVISION,
        "resumed": DeveloperTask.Status.RESUMED,
        "familiarized": DeveloperTask.Status.FAMILIARIZED,
    }
    if key in status_map:
        return queryset.filter(status=status_map[key])
    if key == "unviewed":
        return queryset.filter(is_viewed=False)
    if key == "coexecutor":
        return queryset.filter(coexecutors__isnull=False).distinct()
    return queryset


@login_required
@user_passes_test(user_can_programmers)
def programmers_view(request):
    programmers = [
        {
            "name": "Muhammad Q.M.",
            "url": "https://www.instagram.com/k.muhammad_727",
            "image_url": "https://unavatar.io/instagram/k.muhammad_727",
            "image_fallback_url": "https://images.weserv.nl/?url=unavatar.io/instagram/k.muhammad_727",
            "icon_url": "https://www.google.com/s2/favicons?sz=128&domain_url=https://www.instagram.com/k.muhammad_727",
        },
        {
            "name": "Bekhruz A.J.",
            "url": "https://www.instagram.com/bekhruz2122",
            "image_url": "https://unavatar.io/instagram/bekhruz2122",
            "image_fallback_url": "https://images.weserv.nl/?url=unavatar.io/instagram/bekhruz2122",
            "icon_url": "https://www.google.com/s2/favicons?sz=128&domain_url=https://www.instagram.com/bekhruz2122",
        },
        {
            "name": "Lazizbek N.R.",
            "url": "https://github.com/Lazizbek0001",
            "image_url": "https://github.com/Lazizbek0001.png",
            "icon_url": "https://www.google.com/s2/favicons?sz=128&domain_url=https://github.com/Lazizbek0001",
        },
        {
            "name": "RJUIKT TOSHKENT",
            "url": "https://t.me/RJUIKT",
            "image_url": "https://t.me/i/userpic/320/RJUIKT.jpg",
            "icon_url": "https://www.google.com/s2/favicons?sz=128&domain_url=https://t.me/RJUIKT",
        },
        {
            "name": "Kamronbek Y.M.",
            "url": "https://github.com/necrolimmin",
            "image_url": "https://github.com/necrolimmin.png",
            "icon_url": "https://www.google.com/s2/favicons?sz=128&domain_url=https://github.com/necrolimmin",
        },
        {
            "name": "Saidov M.B.",
            "url": "https://t.me/rindoshimotesumto",
            "image_url": "https://t.me/i/userpic/320/rindoshimotesumto.jpg",
            "icon_url": "https://www.google.com/s2/favicons?sz=128&domain_url=https://t.me/rindoshimotesumto",
        },
    ]
    return render(request, "programmers.html", {"programmers": programmers})


def _developer_task_scope(user):
    queryset = DeveloperTask.objects.select_related("assignee", "created_by").prefetch_related("coexecutors")
    if user_can_tasks(user):
        return queryset
    return queryset.filter(Q(assignee=user) | Q(coexecutors=user) | Q(created_by=user)).distinct()


@login_required
def legacy_documents_view(request):
    """Use the shared document library inside the legacy application shell."""
    return render(request, "legacy_documents.html", {
        "documents_url": f'{reverse("public_document_root")}?embedded=1',
    })


def _developer_task_user_can_touch(user, task):
    return (
        user_can_tasks(user)
        or task.created_by_id == user.id
        or task.assignee_id == user.id
        or task.coexecutors.filter(pk=user.pk).exists()
    )


@login_required
def developer_tasks_view(request):
    active_filter = request.GET.get("status", "all")
    query = request.GET.get("q", "").strip()
    base_queryset = _developer_task_scope(request.user)
    counts = _developer_task_counts(base_queryset)
    tasks = _developer_task_filter(base_queryset, active_filter)

    if query:
        tasks = tasks.filter(
            Q(title__icontains=query) |
            Q(description__icontains=query) |
            Q(assignee__username__icontains=query) |
            Q(assignee__first_name__icontains=query) |
            Q(assignee__last_name__icontains=query) |
            Q(created_by__username__icontains=query)
        )

    counters_main = [
        ("all", "task_counter_all"),
        ("new", "task_counter_new"),
        ("in_progress", "task_counter_in_progress"),
        ("approval", "task_counter_approval"),
        ("done", "task_counter_done"),
        ("failed", "task_counter_failed"),
    ]
    counters_other = [
        ("done_late", "task_counter_done_late"),
        ("unviewed", "task_counter_unviewed"),
        ("coexecutor", "task_counter_coexecutor"),
        ("revision", "task_counter_revision"),
        ("resumed", "task_counter_resumed"),
        ("familiarized", "task_counter_familiarized"),
    ]
    counters_main = [{"key": key, "label_key": label_key, "count": counts.get(key, 0)} for key, label_key in counters_main]
    counters_other = [{"key": key, "label_key": label_key, "count": counts.get(key, 0)} for key, label_key in counters_other]
    paginator = Paginator(tasks, 20)
    page_obj = paginator.get_page(request.GET.get("page"))
    today = timezone.localdate()
    completed_statuses = {DeveloperTask.Status.DONE, DeveloperTask.Status.DONE_LATE}
    for task in page_obj.object_list:
        task.status_label_key = f"task_status_{task.status}"
        task.coexecutor_count = len(task.coexecutors.all())
        task.is_overdue = bool(task.due_date and task.due_date < today and task.status not in completed_statuses)
    return render(request, "developer_tasks.html", {
        "page_obj": page_obj,
        "counts": counts,
        "counters_main": counters_main,
        "counters_other": counters_other,
        "active_filter": active_filter,
        "query": query,
        "can_manage_tasks": user_can_tasks(request.user),
    })


@login_required
@user_passes_test(user_can_tasks)
def developer_task_create(request):
    form = DeveloperTaskForm(request.POST or None)
    if form.is_valid():
        executors = list(form.cleaned_data["executors"])
        task = form.save(commit=False)
        task.created_by = request.user
        task.assignee = executors[0]
        if task.status in {DeveloperTask.Status.DONE, DeveloperTask.Status.DONE_LATE} and not task.completed_at:
            task.completed_at = timezone.now()
        task.save()
        task.coexecutors.set(executors[1:])
        messages.success(request, "Задание создано.")
        return redirect("developer_tasks")
    return render(request, "developer_task_form.html", {"form": form, "task": None})


@login_required
def developer_task_edit(request, pk):
    task = get_object_or_404(_developer_task_scope(request.user), pk=pk)
    if not _developer_task_user_can_touch(request.user, task):
        messages.error(request, "У вас нет доступа к этому заданию.")
        return redirect("developer_tasks")

    form = DeveloperTaskForm(request.POST or None, instance=task)
    if not user_can_tasks(request.user):
        form.fields.pop("executors", None)
    if form.is_valid():
        executors = list(form.cleaned_data["executors"]) if "executors" in form.cleaned_data else None
        task = form.save(commit=False)
        if executors is not None:
            task.assignee = executors[0]
        if task.status in {DeveloperTask.Status.DONE, DeveloperTask.Status.DONE_LATE} and not task.completed_at:
            task.completed_at = timezone.now()
        if task.status not in {DeveloperTask.Status.DONE, DeveloperTask.Status.DONE_LATE}:
            task.completed_at = None
        task.save()
        if executors is not None:
            task.coexecutors.set(executors[1:])
        messages.success(request, "Задание сохранено.")
        return redirect("developer_tasks")
    return render(request, "developer_task_form.html", {"form": form, "task": task})


@login_required
def developer_task_action(request, pk):
    if request.method != "POST":
        return redirect("developer_tasks")
    task = get_object_or_404(_developer_task_scope(request.user), pk=pk)
    if not _developer_task_user_can_touch(request.user, task):
        messages.error(request, "У вас нет доступа к этому заданию.")
        return redirect("developer_tasks")

    action = request.POST.get("action")
    if action == "view":
        task.is_viewed = True
        task.save(update_fields=["is_viewed", "updated_at"])
        messages.success(request, "Задание отмечено как просмотренное.")
    elif action == "take":
        if not task.assignee_id:
            task.assignee = request.user
        task.status = DeveloperTask.Status.IN_PROGRESS
        task.is_viewed = True
        task.save(update_fields=["assignee", "status", "is_viewed", "updated_at"])
        messages.success(request, "Задание взято в работу.")
    elif action == "complete":
        task.status = DeveloperTask.Status.APPROVAL
        task.is_viewed = True
        task.save(update_fields=["status", "is_viewed", "updated_at"])
        messages.success(request, "Задание отправлено на утверждение.")
    elif action == "approve" and user_can_tasks(request.user):
        task.status = DeveloperTask.Status.DONE_LATE if task.due_date and task.due_date < timezone.localdate() else DeveloperTask.Status.DONE
        task.completed_at = timezone.now()
        task.save(update_fields=["status", "completed_at", "updated_at"])
        messages.success(request, "Задание утверждено.")
    elif action == "revision" and user_can_tasks(request.user):
        task.status = DeveloperTask.Status.REVISION
        task.completed_at = None
        task.save(update_fields=["status", "completed_at", "updated_at"])
        messages.success(request, "Задание отправлено на доработку.")
    else:
        messages.error(request, "Действие недоступно.")
    return redirect("developer_tasks")


USER_PROFILE_POST_FIELDS = [
    "pnfl",
    "middle_name",
    "phone",
    "birth_date",
    "employee_pinfl",
    "branch",
    "organization",
    "department",
    "position",
]


def _split_hrm_full_name(full_name):
    parts = [part for part in str(full_name or "").split() if part]
    if len(parts) >= 3:
        return parts[0], parts[1], " ".join(parts[2:])
    if len(parts) == 2:
        return parts[0], parts[1], ""
    return "", parts[0] if parts else "", ""


def _profile_birth_date(value):
    if not value:
        return None
    if hasattr(value, "year"):
        return value
    text = str(value).strip()
    parsed = parse_date(text[:10])
    if parsed:
        return parsed
    if "." in text:
        day, month, year, *_ = [part.strip() for part in text.split(".")] + ["", ""]
        if day.isdigit() and month.isdigit() and year.isdigit():
            return parse_date(f"{year.zfill(4)}-{month.zfill(2)}-{day.zfill(2)}")
    return None


def _ensure_user_profile(user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile


def _hrm_photo_bytes(photo_value):
    photo = str(photo_value or "").strip()
    if not photo:
        return None, ""

    ext = "jpg"
    if photo.startswith("data:image/") and "," in photo:
        header, encoded = photo.split(",", 1)
        content_type = header.split(":", 1)[1].split(";", 1)[0]
        ext = content_type.rsplit("/", 1)[-1] or ext
        content = base64.b64decode(encoded)
    elif photo.startswith(("http://", "https://")):
        response = requests.get(photo, timeout=15, verify=ApiConfiguration.load().hrm_verify_ssl)
        response.raise_for_status()
        content_type = (response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type.startswith("image/"):
            ext = content_type.rsplit("/", 1)[-1] or ext
        content = response.content
    else:
        encoded = "".join(photo.split())
        content = base64.b64decode(encoded, validate=True)

    if not content or len(content) > 6 * 1024 * 1024:
        raise ValueError("invalid_hrm_photo_size")
    Image.open(BytesIO(content)).verify()
    ext = "jpg" if ext in {"jpeg", "pjpeg"} else ext.split("+", 1)[0]
    if ext not in {"jpg", "png", "webp", "gif", "bmp"}:
        ext = "jpg"
    return content, ext


def _save_hrm_profile_photo(profile, photo_value, *, replace=True):
    photo = str(photo_value or "").strip()
    if photo:
        profile.hrm_photo = photo
    if not photo or (profile.avatar and not replace):
        return False
    try:
        content, ext = _hrm_photo_bytes(photo)
    except Exception as exc:
        write_site_log(
            None,
            level=SiteLog.Level.WARNING,
            source="hrm",
            action="photo_sync",
            message=f"{profile.user.username}: {exc}",
            status_code=502,
        )
        return False
    filename = f"hrm_{profile.user_id}_{timezone.now():%Y%m%d%H%M%S}.{ext}"
    profile.avatar.save(filename, ContentFile(content), save=False)
    return True


def _try_fill_profile_photo_from_hrm(profile):
    return False


def _save_user_profile_from_form(user, form):
    profile = _ensure_user_profile(user)
    for field in USER_PROFILE_POST_FIELDS:
        value = form.cleaned_data.get(field)
        if field == "birth_date":
            setattr(profile, field, _profile_birth_date(value))
        else:
            setattr(profile, field, value or "")
    avatar = form.cleaned_data.get("avatar")
    if avatar:
        profile.avatar = avatar
    elif form.cleaned_data.get("hrm_photo"):
        _save_hrm_profile_photo(profile, form.cleaned_data.get("hrm_photo"), replace=False)
    profile.save()
    if "roles" in form.cleaned_data:
        roles = form.cleaned_data.get("roles")
        profile.roles.set(roles)
        user.is_staff = bool(roles.filter(is_active=True, is_staff_role=True).exists())
        user.is_superuser = bool(roles.filter(is_active=True, is_admin_role=True).exists())
        user.save(update_fields=["is_staff", "is_superuser"])
    if "allowed_platforms" in form.cleaned_data:
        profile.allowed_platforms.set(form.cleaned_data.get("allowed_platforms"))
    if "allowed_stations" in form.cleaned_data:
        profile.allowed_stations.set(form.cleaned_data.get("allowed_stations"))
    if "allowed_positions" in form.cleaned_data:
        profile.allowed_positions.set(form.cleaned_data.get("allowed_positions"))
        if not profile.positions_access_configured:
            profile.positions_access_configured = True
            profile.save(update_fields=["positions_access_configured", "updated_at"])
    return profile


def _hrm_form_initial(hrm, post=None):
    post = post or {}
    full_name = hrm.get("full_name", "")
    last_name = hrm.get("last_name", "")
    first_name = hrm.get("first_name", "")
    middle_name = hrm.get("middle_name", "")
    if full_name and not (last_name or first_name):
        last_name, first_name, middle_name = _split_hrm_full_name(full_name)

    pnfl = hrm.get("pnfl") or hrm.get("employee_pinfl") or post.get("pnfl", "")
    initial = {key: post.get(key, "") for key in [
        "username", "first_name", "last_name", "email", "password", "hrm_photo", *USER_PROFILE_POST_FIELDS,
    ]}
    initial.update({
        "username": post.get("username") or generate_login(full_name or f"{last_name} {first_name}", pnfl),
        "first_name": first_name or post.get("first_name", ""),
        "last_name": last_name or post.get("last_name", ""),
        "middle_name": middle_name or post.get("middle_name", ""),
        "pnfl": pnfl,
        "employee_pinfl": hrm.get("employee_pinfl") or pnfl,
        "phone": hrm.get("phone", "") or post.get("phone", ""),
        "birth_date": _profile_birth_date(hrm.get("birth_date")) or post.get("birth_date", ""),
        "branch": hrm.get("branch", "") or post.get("branch", ""),
        "organization": hrm.get("organization", "") or hrm.get("company", "") or post.get("organization", ""),
        "department": hrm.get("department", "") or post.get("department", ""),
        "position": hrm.get("position", "") or post.get("position", ""),
        "hrm_photo": hrm.get("photo", "") or post.get("hrm_photo", ""),
    })
    return initial


def _apply_hrm_to_user(user, hrm, fallback_pnfl=""):
    last_name = hrm.get("last_name", "")
    first_name = hrm.get("first_name", "")
    middle_name = hrm.get("middle_name", "")
    if hrm.get("full_name") and not (last_name or first_name):
        last_name, first_name, middle_name = _split_hrm_full_name(hrm.get("full_name"))
    if first_name:
        user.first_name = first_name
    if last_name:
        user.last_name = last_name
    user.save(update_fields=["first_name", "last_name"])

    pnfl = hrm.get("pnfl") or hrm.get("employee_pinfl") or fallback_pnfl
    profile = _ensure_user_profile(user)
    profile.pnfl = pnfl or profile.pnfl
    profile.employee_pinfl = hrm.get("employee_pinfl") or pnfl or profile.employee_pinfl
    profile.middle_name = middle_name or profile.middle_name
    profile.phone = hrm.get("phone", "") or profile.phone
    profile.birth_date = _profile_birth_date(hrm.get("birth_date")) or profile.birth_date
    profile.branch = hrm.get("branch", "") or profile.branch
    profile.organization = hrm.get("organization", "") or hrm.get("company", "") or profile.organization
    profile.department = hrm.get("department", "") or profile.department
    profile.position = hrm.get("position", "") or profile.position
    _save_hrm_profile_photo(profile, hrm.get("photo", ""), replace=True)
    profile.hrm_payload = hrm.get("raw", {}) or {}
    profile.hrm_synced_at = timezone.now()
    profile.save()
    return profile


def _users_queryset(query=""):
    users = User.objects.select_related("profile").order_by("username")
    if query:
        users = users.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
            | Q(profile__pnfl__icontains=query)
            | Q(profile__middle_name__icontains=query)
            | Q(profile__phone__icontains=query)
            | Q(profile__employee_pinfl__icontains=query)
            | Q(profile__branch__icontains=query)
            | Q(profile__organization__icontains=query)
            | Q(profile__department__icontains=query)
            | Q(profile__position__icontains=query)
        )
    return users


def _actor_branch_name(user):
    profile = getattr(user, "profile", None)
    return getattr(profile, "branch", "") if profile else ""


def _actor_organization_name(user):
    profile = getattr(user, "profile", None)
    return getattr(profile, "organization", "") if profile else ""


def _scope_users_for_actor(users, actor):
    if user_is_branch_manager(actor):
        branch_name = _actor_branch_name(actor)
        return users.filter(profile__branch=branch_name) if branch_name else users.none()
    return users


def _scope_organizations_for_actor(organizations, actor):
    if user_is_organization_manager(actor):
        organization_name = _actor_organization_name(actor)
        branch_name = _actor_branch_name(actor)
        return organizations.filter(name=organization_name, branch__name=branch_name) if organization_name else organizations.none()
    if user_is_branch_manager(actor):
        branch_name = _actor_branch_name(actor)
        return organizations.filter(branch__name=branch_name) if branch_name else organizations.none()
    return organizations


def _scope_branch_directory_for_actor(queryset, actor):
    if user_can_administer(actor):
        return queryset
    if user_is_organization_manager(actor):
        organization_name = _actor_organization_name(actor)
        branch_name = _actor_branch_name(actor)
        if not organization_name:
            return queryset.none()
        return queryset.filter(organization__name=organization_name, organization__branch__name=branch_name)
    if user_is_branch_manager(actor):
        branch_name = _actor_branch_name(actor)
        return queryset.filter(branch__name=branch_name) if branch_name else queryset.none()
    profile = getattr(actor, "profile", None)
    if not profile:
        return queryset.none()
    if queryset.model is Station:
        return queryset.filter(allowed_users__user=actor)
    if queryset.model is Position:
        return queryset.filter(allowed_users__user=actor)
    return queryset.none()


def _request_activity_series(queryset, enabled):
    if not enabled:
        return {"today": [], "done": []}
    end_date = timezone.localdate()
    dates = [end_date - timedelta(days=offset) for offset in range(6, -1, -1)]
    created_counts = {
        row["created_at__date"]: row["total"]
        for row in queryset.filter(created_at__date__range=(dates[0], dates[-1]))
        .values("created_at__date")
        .annotate(total=Count("id"))
    }
    done_counts = {
        row["updated_at__date"]: row["total"]
        for row in queryset.filter(
            status=IntakeRequest.Status.DONE,
            updated_at__date__range=(dates[0], dates[-1]),
        )
        .values("updated_at__date")
        .annotate(total=Count("id"))
    }
    return {
        "today": [{"date": day.isoformat(), "value": created_counts.get(day, 0)} for day in dates],
        "done": [{"date": day.isoformat(), "value": done_counts.get(day, 0)} for day in dates],
    }


USER_EXCEL_HEADERS = [
    "username", "first_name", "last_name", "email", "phone", "pnfl",
    "branch", "organization", "department", "position", "role_code",
    "is_active", "password",
]


def _user_audit_snapshot(user):
    if not user:
        return {}
    profile = _ensure_user_profile(user)
    values = {
        "Логин": user.username,
        "Имя": user.first_name,
        "Фамилия": user.last_name,
        "Email": user.email,
        "Активен": "Да" if user.is_active else "Нет",
    }
    profile_labels = {
        "pnfl": "ПНФЛ",
        "middle_name": "Отчество",
        "phone": "Телефон",
        "birth_date": "Дата рождения",
        "employee_pinfl": "ПИНФЛ сотрудника",
        "branch": "Филиал",
        "organization": "Организация",
        "department": "Подразделение",
        "position": "Должность",
    }
    for field, label in profile_labels.items():
        values[label] = str(getattr(profile, field, "") or "")
    values["Роли"] = ", ".join(profile.roles.order_by("name").values_list("name", flat=True))
    values["Платформы"] = ", ".join(profile.allowed_platforms.order_by("name").values_list("name", flat=True))
    values["Предприятия"] = ", ".join(profile.allowed_stations.order_by("name").values_list("name", flat=True))
    values["Должности доступа"] = ", ".join(profile.allowed_positions.order_by("name").values_list("name", flat=True))
    return values


def _audit_changes(before, after):
    return {
        label: {"old": str(before.get(label) or "—"), "new": str(value or "—")}
        for label, value in after.items()
        if before.get(label) != value
    }
MANAGER_EXCEL_HEADERS = [
    "username", "first_name", "last_name", "email", "phone",
    "manager_type", "branch", "organization", "is_active", "password",
]


def _people_xlsx_response(filename, rows, headers):
    response = HttpResponse(
        build_xlsx(headers, rows),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _import_error_message(errors):
    preview = "; ".join(errors[:5])
    return f"Импорт не выполнен: {preview}" + (f"; ещё ошибок: {len(errors) - 5}" if len(errors) > 5 else "")


def _user_duplicate_errors(*, username="", email="", phone="", pnfl="", exclude_user=None):
    errors = []
    users = User.objects.all()
    profiles = UserProfile.objects.all()
    if exclude_user:
        users = users.exclude(pk=exclude_user.pk)
        profiles = profiles.exclude(user=exclude_user)
    if username and users.filter(username__iexact=username).exists():
        errors.append("логин уже используется")
    if email and users.filter(email__iexact=email).exists():
        errors.append("email уже используется")
    if phone and profiles.filter(phone=phone).exists():
        errors.append("телефон уже используется")
    if pnfl and profiles.filter(Q(pnfl=pnfl) | Q(employee_pinfl=pnfl)).exists():
        errors.append("ПИНФЛ уже используется")
    return errors


def _validate_user_import_rows(rows, actor):
    errors = []
    allowed_branches = set(Branch.objects.filter(is_active=True).values_list("name", flat=True))
    allowed_organizations = set(_scope_organizations_for_actor(
        Organization.objects.filter(is_active=True), actor,
    ).values_list("name", flat=True))
    seen = {"username": set(), "email": set(), "phone": set(), "pnfl": set()}
    for number, row in enumerate(rows, start=2):
        username = str(row.get("username", "")).strip()
        email = str(row.get("email", "")).strip()
        phone = str(row.get("phone", "")).strip()
        pnfl = str(row.get("pnfl", "")).strip()
        existing = User.objects.filter(username__iexact=username).first() if username else None
        if not username:
            errors.append(f"строка {number}: нет username")
            continue
        if existing and not _exclude_privileged_users_for_actor(
            _scope_users_for_actor(User.objects.filter(pk=existing.pk), actor), actor
        ).exists():
            errors.append(f"строка {number}: нет доступа к {username}")
        for field, value in (("username", username.lower()), ("email", email.lower()), ("phone", phone), ("pnfl", pnfl)):
            if value and value in seen[field]:
                errors.append(f"строка {number}: повторяется {field} в файле")
            seen[field].add(value)
        duplicate_errors = _user_duplicate_errors(
            username="" if existing else username, email=email, phone=phone, pnfl=pnfl, exclude_user=existing,
        )
        errors.extend(f"строка {number}: {error}" for error in duplicate_errors)
        branch = str(row.get("branch", "")).strip()
        organization = str(row.get("organization", "")).strip()
        if branch and branch not in allowed_branches:
            errors.append(f"строка {number}: филиал не найден")
        if organization and organization not in allowed_organizations:
            errors.append(f"строка {number}: организация недоступна")
        role_code = str(row.get("role_code", "")).strip()
        if role_code and not SiteRole.objects.filter(code=role_code, is_active=True).exists():
            errors.append(f"строка {number}: роль {role_code} не найдена")
    return errors


def _run_user_import_job(job_id):
    close_old_connections()
    job = PeopleImportJob.objects.select_related("created_by").get(pk=job_id)
    job.status = PeopleImportJob.Status.RUNNING
    job.started_at = timezone.now()
    job.save(update_fields=["status", "started_at"])
    try:
        created = updated = 0
        with transaction.atomic():
            for index, row in enumerate(job.rows, start=1):
                username = str(row.get("username", "")).strip()
                user = User.objects.filter(username__iexact=username).first()
                is_new = user is None
                if is_new:
                    user = User(username=username)
                user.first_name = str(row.get("first_name", "")).strip()
                user.last_name = str(row.get("last_name", "")).strip()
                user.email = str(row.get("email", "")).strip()
                user.is_active = truthy(row.get("is_active", "yes"))
                password = str(row.get("password", "")).strip()
                if password:
                    user.set_password(password)
                elif is_new:
                    user.set_password(generate_password())
                user.save()
                profile = _ensure_user_profile(user)
                for field in ("phone", "pnfl", "branch", "organization", "department", "position"):
                    setattr(profile, field, str(row.get(field, "")).strip())
                profile.save()
                role_code = str(row.get("role_code", "")).strip()
                role = SiteRole.objects.filter(code=role_code, is_active=True).first() if role_code else None
                if role and _actor_can_assign_role(actor, role):
                    profile.roles.set([role])
                    user.is_staff = role.is_staff_role
                    user.is_superuser = role.is_admin_role
                    user.save(update_fields=["is_staff", "is_superuser"])
                created += int(is_new)
                updated += int(not is_new)
                PeopleImportJob.objects.filter(pk=job_id).update(processed_rows=index)
                write_site_log(None, source="people", action="user_import_create" if is_new else "user_import_update",
                               message=f"{username} imported", meta={"target_user_id": user.pk, "job_id": job_id, "actor_id": job.created_by_id})
        job.status = PeopleImportJob.Status.COMPLETED
        job.created_count = created
        job.updated_count = updated
        job.finished_at = timezone.now()
        job.save(update_fields=["status", "created_count", "updated_count", "finished_at"])
    except Exception as exc:
        job.status = PeopleImportJob.Status.FAILED
        job.errors = [str(exc)]
        job.finished_at = timezone.now()
        job.save(update_fields=["status", "errors", "finished_at"])
    finally:
        close_old_connections()


def _start_user_import_job(job_id):
    threading.Thread(target=_run_user_import_job, args=(job_id,), daemon=True, name=f"user-import-{job_id}").start()


def _terminate_user_sessions(user):
    closed = 0
    for session in Session.objects.filter(expire_date__gte=timezone.now()):
        try:
            if str(session.get_decoded().get("_auth_user_id")) == str(user.pk):
                session.delete()
                closed += 1
        except Exception:
            continue
    UserPresence.objects.filter(user=user).delete()
    return closed


def _notify_user_telegram(user, text):
    profile = _ensure_user_profile(user)
    if not profile.telegram_id:
        return False
    try:
        send_telegram_message(profile.telegram_id, text)
        return True
    except Exception as exc:
        write_site_log(None, level=SiteLog.Level.ERROR, source="telegram", action="user_account_notification", message=str(exc), meta={"target_user_id": user.pk})
        return False


@login_required
@user_passes_test(user_can_manage_people)
def users_excel_view(request, mode):
    if mode == "export":
        rows = []
        queryset = _scope_users_for_actor(_users_queryset().prefetch_related("profile__roles"), request.user)
        for user in queryset:
            profile = _ensure_user_profile(user)
            role = profile.roles.filter(is_active=True).order_by("sort_order", "name").first()
            rows.append([
                user.username, user.first_name, user.last_name, user.email, profile.phone,
                profile.pnfl or profile.employee_pinfl, profile.branch, profile.organization,
                profile.department, profile.position, role.code if role else "",
                "yes" if user.is_active else "no", "",
            ])
        return _people_xlsx_response("users-export.xlsx", rows, USER_EXCEL_HEADERS)
    if mode == "sample":
        return _people_xlsx_response("users-sample.xlsx", [[
            "example.user", "Иван", "Иванов", "user@example.uz", "+998901234567",
            "12345678901234", "Филиал", "Организация", "Отдел", "Специалист",
            "employee", "yes", "ChangeMe123!",
        ]], USER_EXCEL_HEADERS)
    if mode == "confirm" and request.method == "POST":
        job = get_object_or_404(PeopleImportJob, pk=request.POST.get("job_id"), kind=PeopleImportJob.Kind.USERS, created_by=request.user, status=PeopleImportJob.Status.PREVIEW)
        if job.errors:
            messages.error(request, "Сначала исправьте ошибки в файле и загрузите его повторно.")
            return redirect("users")
        job.status = PeopleImportJob.Status.QUEUED
        job.save(update_fields=["status"])
        _start_user_import_job(job.pk)
        messages.success(request, "Импорт запущен в фоне. Прогресс отображается в журнале импорта.")
        return redirect("users")
    if mode != "import" or request.method != "POST":
        return HttpResponse(status=405)
    upload = request.FILES.get("excel_file")
    if not upload or not upload.name.lower().endswith(".xlsx"):
        messages.error(request, "Выберите файл XLSX.")
        return redirect("users")
    try:
        rows = parse_xlsx(upload)
    except Exception:
        messages.error(request, "Не удалось прочитать XLSX-файл.")
        return redirect("users")
    errors = _validate_user_import_rows(rows, request.user)
    job = PeopleImportJob.objects.create(
        kind=PeopleImportJob.Kind.USERS, filename=upload.name[:255], rows=rows,
        errors=errors, total_rows=len(rows), created_by=request.user,
    )
    preview_rows = [{**row, "password": "••••••" if row.get("password") else ""} for row in rows[:100]]
    return render(request, "people_import_preview.html", {
        "job": job, "rows": preview_rows, "headers": USER_EXCEL_HEADERS,
        "confirm_url": reverse("users_excel", args=["confirm"]), "back_url": reverse("users"),
    })


@login_required
@user_passes_test(user_can_manage_manager_accounts)
def manager_accounts_excel_view(request, mode):
    _manager_role(ManagerAccountForm.MANAGER_BRANCH)
    _manager_role(ManagerAccountForm.MANAGER_ORGANIZATION)
    queryset = _scope_users_for_actor(_manager_users_queryset(), request.user)
    if user_is_branch_manager(request.user):
        queryset = queryset.filter(profile__roles__code="organization_manager")
    if mode == "export":
        rows = []
        for user in queryset:
            profile = _ensure_user_profile(user)
            role = profile.roles.filter(code__in=["branch_manager", "organization_manager"]).first()
            rows.append([user.username, user.first_name, user.last_name, user.email, profile.phone,
                         "organization" if role and role.code == "organization_manager" else "branch",
                         profile.branch, profile.organization, "yes" if user.is_active else "no", ""])
        return _people_xlsx_response("managers-export.xlsx", rows, MANAGER_EXCEL_HEADERS)
    if mode == "sample":
        return _people_xlsx_response("managers-sample.xlsx", [[
            "manager.example", "Анна", "Иванова", "manager@example.uz", "+998901234567",
            "organization", "Филиал", "Организация", "yes", "ChangeMe123!",
        ]], MANAGER_EXCEL_HEADERS)
    if mode != "import" or request.method != "POST":
        return HttpResponse(status=405)
    upload = request.FILES.get("excel_file")
    if not upload or not upload.name.lower().endswith(".xlsx"):
        messages.error(request, "Выберите файл XLSX.")
        return redirect("manager_accounts")
    try:
        rows = parse_xlsx(upload)
    except Exception:
        messages.error(request, "Не удалось прочитать XLSX-файл.")
        return redirect("manager_accounts")
    errors, prepared = [], []
    for number, row in enumerate(rows, start=2):
        username = str(row.get("username", "")).strip()
        manager_type = str(row.get("manager_type", "organization")).strip().lower()
        branch = Branch.objects.filter(name=str(row.get("branch", "")).strip(), is_active=True).first()
        organization = Organization.objects.filter(name=str(row.get("organization", "")).strip(), is_active=True).first()
        existing = User.objects.filter(username=username).first() if username else None
        if not username:
            errors.append(f"строка {number}: нет username")
        if manager_type not in {"branch", "organization"}:
            errors.append(f"строка {number}: manager_type должен быть branch или organization")
        if user_is_branch_manager(request.user) and manager_type != "organization":
            errors.append(f"строка {number}: разрешён только organization")
        if not branch or (user_is_branch_manager(request.user) and branch.name != _actor_branch_name(request.user)):
            errors.append(f"строка {number}: филиал недоступен")
        if manager_type == "organization" and (not organization or organization.branch_id != getattr(branch, "id", None)):
            errors.append(f"строка {number}: организация не относится к филиалу")
        if existing and not _scope_users_for_actor(User.objects.filter(pk=existing.pk), request.user).exists():
            errors.append(f"строка {number}: нет доступа к {username}")
        prepared.append((row, existing, manager_type, branch, organization))
    if errors:
        messages.error(request, _import_error_message(errors))
        return redirect("manager_accounts")
    created = updated = 0
    with transaction.atomic():
        for row, user, manager_type, branch, organization in prepared:
            is_new = user is None
            if is_new:
                user = User(username=str(row["username"]).strip())
            user.first_name = str(row.get("first_name", "")).strip()
            user.last_name = str(row.get("last_name", "")).strip()
            user.email = str(row.get("email", "")).strip()
            user.is_active = truthy(row.get("is_active", "yes"))
            role = _manager_role(manager_type)
            user.is_staff = True
            password = str(row.get("password", "")).strip()
            if password:
                user.set_password(password)
            elif is_new:
                user.set_password(generate_password())
            user.save()
            profile = _ensure_user_profile(user)
            profile.phone = str(row.get("phone", "")).strip()
            profile.branch = branch.name
            profile.organization = organization.name if manager_type == "organization" else ""
            profile.position = role.name
            profile.save()
            profile.roles.set([role])
            created += int(is_new)
            updated += int(not is_new)
    messages.success(request, f"Импорт завершён: создано {created}, обновлено {updated}.")
    return redirect("manager_accounts")


@login_required
@user_passes_test(user_can_manage_people)
def users_view(request):
    user_form = UserForm(actor=request.user)
    query = request.GET.get("q", "").strip()
    presence_filter = request.GET.get("presence", "").strip()
    selected_account_type = "user"

    if request.method == "POST":
        action = request.POST.get("action") or "save"
        user_id = request.POST.get("id")
        instance_qs = _exclude_privileged_users_for_actor(
            _scope_users_for_actor(User.objects.all(), request.user), request.user
        )
        instance = get_object_or_404(instance_qs, pk=user_id) if user_id else None
        user_before = _user_audit_snapshot(instance)

        if action.startswith("bulk_"):
            selected_ids = request.POST.getlist("selected_users")
            targets = instance_qs.filter(pk__in=selected_ids).exclude(pk=request.user.pk)
            count = targets.count()
            if action == "bulk_activate":
                for target in targets:
                    target.is_active = True
                    target.save(update_fields=["is_active"])
                    _notify_user_telegram(target, "Ваш аккаунт MTU FORUM активирован.")
            elif action == "bulk_deactivate":
                for target in targets:
                    target.is_active = False
                    target.save(update_fields=["is_active"])
                    _notify_user_telegram(target, "Ваш аккаунт MTU FORUM временно заблокирован.")
            elif action == "bulk_delete":
                for target in targets:
                    _notify_user_telegram(target, "Ваш аккаунт MTU FORUM удалён администратором.")
                targets.delete()
            elif action == "bulk_role":
                role = SiteRole.objects.filter(pk=request.POST.get("bulk_role"), is_active=True).first()
                if role and not _actor_can_assign_role(request.user, role):
                    write_site_log(request, level=SiteLog.Level.SECURITY, source="people", action="bulk_role_denied", message=f"Role assignment denied: {role.code}", meta={"user_ids": selected_ids})
                    messages.error(request, "Недостаточно прав для назначения этой роли.")
                    return redirect("users")
                if role:
                    for target in targets:
                        profile = _ensure_user_profile(target)
                        profile.roles.set([role])
                        target.is_staff = role.is_staff_role
                        target.is_superuser = role.is_admin_role
                        target.save(update_fields=["is_staff", "is_superuser"])
                        _notify_user_telegram(target, f"В MTU FORUM вам назначена роль: {role.name}.")
            elif action == "bulk_logout":
                for target in targets:
                    _terminate_user_sessions(target)
                    _notify_user_telegram(target, "Все активные сессии вашего аккаунта MTU FORUM завершены администратором.")
            write_site_log(request, source="people", action=action, message=f"Bulk action for {count} users", meta={"user_ids": selected_ids})
            messages.success(request, f"Массовая операция выполнена для {count} пользователей.")
            return redirect("users")

        if action == "delete" and instance:
            if instance == request.user:
                messages.error(request, "Нельзя удалить текущего пользователя.")
            else:
                username = instance.username
                _notify_user_telegram(instance, "Ваш аккаунт MTU FORUM удалён администратором.")
                write_site_log(request, source="people", action="user_delete", message=f"Deleted user {username}", meta={"target_user_id": instance.pk})
                instance.delete()
                messages.success(request, f"Пользователь {username} удален.")
            return redirect("users")

        if action == "reset_password" and instance:
            new_password = generate_password()
            archive_current_password(instance)
            instance.set_password(new_password)
            instance.save(update_fields=["password"])
            mark_temporary_password(instance)
            _notify_user_telegram(instance, "Пароль вашего аккаунта MTU FORUM был сброшен администратором. Временный пароль действует 15 дней. После входа обязательно смените пароль в профиле.")
            write_site_log(request, source="people", action="user_password_reset", message=f"Password reset for {instance.username}", meta={"target_user_id": instance.pk})
            messages.success(request, f"Новый пароль пользователя {instance.username}: {new_password}")
            return redirect("users")

        if action == "terminate_sessions" and instance:
            closed = _terminate_user_sessions(instance)
            write_site_log(request, source="people", action="user_sessions_terminated", message=f"Closed {closed} sessions for {instance.username}", meta={"target_user_id": instance.pk})
            messages.success(request, f"Завершено сессий пользователя {instance.username}: {closed}.")
            return redirect("users")

        if action in {"hrm_lookup", "hrm_sync"}:
            messages.info(request, "HRM integration disabled.")
            return redirect("users")

        if action == "hrm_lookup":
            pnfl = (request.POST.get("pnfl") or request.POST.get("employee_pinfl") or "").strip()
            if not pnfl:
                messages.error(request, "Введите ПНФЛ/ЖШИР для поиска в HRM.")
                user_form = UserForm(initial=request.POST, actor=request.user)
            else:
                try:
                    hrm = HRMClient().find_employee(pnfl, request.POST.get("phone", ""))
                except Exception as exc:
                    messages.error(request, f"HRM API недоступен: {exc}")
                    user_form = UserForm(initial=request.POST, actor=request.user)
                else:
                    if hrm.get("found"):
                        messages.success(request, "Данные сотрудника получены из HRM.")
                        user_form = UserForm(initial=_hrm_form_initial(hrm, request.POST), actor=request.user)
                    else:
                        messages.error(request, hrm.get("message") or NOT_FOUND_MESSAGE)
                        user_form = UserForm(initial=request.POST, actor=request.user)
        elif action == "hrm_sync" and instance:
            pnfl = (request.POST.get("pnfl") or request.POST.get("employee_pinfl") or getattr(_ensure_user_profile(instance), "pnfl", "")).strip()
            if not pnfl:
                messages.error(request, "У пользователя нет ПНФЛ/ЖШИР для HRM.")
            else:
                try:
                    hrm = HRMClient().find_employee(pnfl, request.POST.get("phone", ""))
                except Exception as exc:
                    messages.error(request, f"HRM API недоступен: {exc}")
                else:
                    if hrm.get("found"):
                        _apply_hrm_to_user(instance, hrm, fallback_pnfl=pnfl)
                        messages.success(request, "Профиль пользователя обновлен из HRM.")
                    else:
                        messages.error(request, hrm.get("message") or NOT_FOUND_MESSAGE)
            return redirect("users")
        else:
            post_data = request.POST.copy()
            password_change_requested = instance is None or post_data.get("change_password") == "1"
            existing_password_hash = instance.password if instance is not None else ""
            if instance is not None and not password_change_requested:
                post_data["password"] = ""
            selected_account_type = (post_data.get("account_type") or "user").strip()
            manager_role = None
            if selected_account_type == "branch_manager" and not user_is_branch_manager(request.user):
                manager_role = _manager_role(ManagerAccountForm.MANAGER_BRANCH)
            elif selected_account_type == "organization_manager":
                manager_role = _manager_role(ManagerAccountForm.MANAGER_ORGANIZATION)
            if manager_role:
                post_data.setlist("roles", [str(manager_role.pk)])
                if not (post_data.get("position") or "").strip():
                    post_data["position"] = manager_role.name
            birth_date = (post_data.get("birth_date") or "").strip()
            if birth_date and not parse_date(birth_date):
                for separator in (".", "/", "-"):
                    parts = birth_date.split(separator)
                    if len(parts) == 3 and len(parts[0]) <= 2 and len(parts[1]) <= 2 and len(parts[2]) == 4:
                        post_data["birth_date"] = f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
                        break
            form = UserForm(post_data, request.FILES, instance=instance, actor=request.user)
            form_is_valid = form.is_valid()
            if instance is None and selected_account_type in {"branch_manager", "organization_manager"} and not (post_data.get("branch") or "").strip():
                form.add_error("branch", "Для менеджера выберите филиал.")
                form_is_valid = False
            if instance is None and selected_account_type == "organization_manager" and not (post_data.get("organization") or "").strip():
                form.add_error("organization", "Для менеджера организации выберите организацию.")
                form_is_valid = False
            if form_is_valid:
                duplicate_errors = _user_duplicate_errors(
                    email=form.cleaned_data.get("email", ""), phone=form.cleaned_data.get("phone", ""),
                    pnfl=form.cleaned_data.get("pnfl", "") or form.cleaned_data.get("employee_pinfl", ""),
                    exclude_user=instance,
                )
                if duplicate_errors:
                    messages.error(request, "Пользователь не сохранён: " + "; ".join(duplicate_errors) + ".")
                    user_form = form if instance is None else UserForm(actor=request.user)
                    form = None
                else:
                    user = form.save(commit=False)
                    password = form.cleaned_data.get("password")
                    if password and password_change_requested:
                        user.set_password(password)
                    elif instance is not None:
                        user.password = existing_password_hash
                    elif instance is None:
                        password = generate_password()
                        user.set_password(password)
                    user.save()
                    _save_user_profile_from_form(user, form)
                    event = "user_update" if instance else "user_create"
                    user_changes = _audit_changes(user_before, _user_audit_snapshot(user))
                    write_site_log(
                        request,
                        source="people",
                        action=event,
                        message=f"Saved user {user.username}",
                        meta={"target_user_id": user.pk, "changes": user_changes},
                    )
                    _notify_user_telegram(user, "Настройки и права доступа вашего аккаунта MTU FORUM были обновлены.")
                    if instance is None and password:
                        messages.success(request, f"Пользователь сохранен. Пароль: {password}")
                    else:
                        messages.success(request, "Пользователь сохранен.")
                    return redirect("users")
            if form is not None and not form_is_valid:
                user_form = form if instance is None else UserForm(actor=request.user)
                messages.error(request, "Проверьте поля пользователя.")

    users_queryset = _scope_users_for_actor(
        _users_queryset(query).prefetch_related("profile__allowed_platforms", "profile__allowed_stations", "profile__allowed_positions"),
        request.user,
    )
    online_ids = UserPresence.objects.filter(last_seen_at__gte=timezone.now() - timedelta(seconds=70)).values_list("user_id", flat=True)
    if presence_filter == "online":
        users_queryset = users_queryset.filter(pk__in=online_ids)
    elif presence_filter == "offline":
        users_queryset = users_queryset.exclude(pk__in=online_ids)
    page_obj = Paginator(users_queryset, 20).get_page(request.GET.get("page"))
    users = list(page_obj.object_list)
    for user in users:
        profile = _ensure_user_profile(user)
        selected_role = profile.roles.filter(is_active=True).order_by("sort_order", "name").first()
        user.selected_role_id = selected_role.pk if selected_role else None
        user.is_online = UserPresence.objects.filter(user=user, last_seen_at__gte=timezone.now() - timedelta(seconds=70)).exists()
    stations = list(_scope_branch_directory_for_actor(
        Station.objects.filter(is_active=True).select_related("branch", "organization"), request.user,
    ))
    positions = list(_scope_branch_directory_for_actor(
        Position.objects.filter(is_active=True).select_related("branch", "organization"), request.user,
    ))

    def directory_groups(items):
        groups = {}
        for item in items:
            branch = item.branch.name if item.branch else "Без филиала"
            organization = item.organization.name if item.organization else "Без организации"
            groups.setdefault(f"{branch} — {organization}", []).append(item)
        return [{"name": name, "items": values} for name, values in groups.items()]

    return render(request, "users.html", {
        "users": users,
        "page_obj": page_obj,
        "user_form": user_form,
        "query": query,
        "presence_filter": presence_filter,
        "selected_account_type": selected_account_type,
        "import_jobs": PeopleImportJob.objects.filter(created_by=request.user, kind=PeopleImportJob.Kind.USERS)[:8],
        "roles": user_form.fields["roles"].queryset.exclude(code__in=["branch_manager", "organization_manager"]),
        "platforms": Platform.objects.filter(is_active=True).order_by("sort_order", "name"),
        "stations": stations,
        "positions": positions,
        "station_groups": directory_groups(stations),
        "position_groups": directory_groups(positions),
        "branches": Branch.objects.filter(
            is_active=True,
            **({"name": _actor_branch_name(request.user)} if user_is_branch_manager(request.user) else {}),
        ).order_by("sort_order", "name"),
        "organizations": _scope_organizations_for_actor(
            Organization.objects.filter(is_active=True, branch__is_active=True).select_related("branch"),
            request.user,
        ),
    })


def _manager_role(manager_type):
    restricted_permissions = {
        "can_chats": False,
        "can_programmers": False,
        "can_tasks": False,
        "can_directories": False,
        "can_api_settings": False,
        "can_site_settings": False,
        "can_logs": False,
    }
    if manager_type == ManagerAccountForm.MANAGER_BRANCH:
        defaults = {
            "name": "Менеджер филиала",
            "description": "Доступ менеджера филиала к заявкам и рабочей панели.",
            "is_staff_role": True,
            "can_dashboard": True,
            "can_messages": True,
            "can_requests": True,
            "can_users": True,
            "can_profile": True,
            "is_active": True,
            "sort_order": 30,
            **restricted_permissions,
        }
        role, _ = SiteRole.objects.get_or_create(code="branch_manager", defaults=defaults)
    else:
        defaults = {
            "name": "Менеджер организации",
            "description": "Доступ менеджера организации к заявкам и рабочей панели.",
            "is_staff_role": True,
            "can_dashboard": True,
            "can_messages": True,
            "can_requests": True,
            "can_users": False,
            "can_profile": True,
            "is_active": True,
            "sort_order": 31,
            **restricted_permissions,
        }
        role, _ = SiteRole.objects.get_or_create(code="organization_manager", defaults=defaults)
    dirty_fields = []
    for field, value in defaults.items():
        if getattr(role, field) != value:
            setattr(role, field, value)
            dirty_fields.append(field)
    if dirty_fields:
        role.save(update_fields=dirty_fields + ["updated_at"])
    return role


def _manager_users_queryset(query=""):
    manager_codes = ["branch_manager", "organization_manager"]
    users = User.objects.select_related("profile").filter(
        profile__roles__code__in=manager_codes
    ).distinct().order_by("profile__branch", "profile__organization", "username")
    if query:
        users = users.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
            | Q(profile__phone__icontains=query)
            | Q(profile__branch__icontains=query)
            | Q(profile__organization__icontains=query)
        )
    return users


@login_required
@user_passes_test(user_can_manage_manager_accounts)
def manager_accounts_view(request):
    _manager_role(ManagerAccountForm.MANAGER_BRANCH)
    _manager_role(ManagerAccountForm.MANAGER_ORGANIZATION)
    default_manager_type = (
        ManagerAccountForm.MANAGER_ORGANIZATION
        if user_is_branch_manager(request.user)
        else ManagerAccountForm.MANAGER_BRANCH
    )
    form = ManagerAccountForm(
        initial={"manager_type": default_manager_type, "is_active": True},
        actor=request.user,
    )
    query = request.GET.get("q", "").strip()

    if request.method == "POST":
        action = request.POST.get("action") or "save"
        user_id = request.POST.get("id")
        instance_qs = _scope_users_for_actor(_manager_users_queryset(), request.user)
        if user_is_branch_manager(request.user):
            instance_qs = instance_qs.filter(profile__roles__code="organization_manager")
        instance = get_object_or_404(instance_qs, pk=user_id) if user_id else None

        if action == "delete" and instance:
            if instance == request.user:
                messages.error(request, "Нельзя удалить текущего пользователя.")
            else:
                username = instance.username
                instance.delete()
                messages.success(request, f"Менеджер {username} удалён.")
            return redirect("manager_accounts")

        if action == "reset_password" and instance:
            new_password = generate_password()
            archive_current_password(instance)
            instance.set_password(new_password)
            instance.save(update_fields=["password"])
            mark_temporary_password(instance)
            _notify_user_telegram(instance, "Пароль вашего аккаунта MTU FORUM был сброшен. Временный пароль действует 15 дней. После входа обязательно смените пароль в профиле.")
            messages.success(request, f"Новый пароль менеджера {instance.username}: {new_password}")
            return redirect("manager_accounts")

        form = ManagerAccountForm(request.POST, instance=instance, actor=request.user)
        if form.is_valid():
            user = form.save(commit=False)
            password = form.cleaned_data.get("password")
            if password:
                user.set_password(password)
            elif instance is None:
                password = generate_password()
                user.set_password(password)
            role = _manager_role(form.cleaned_data["manager_type"])
            user.is_staff = True
            user.is_superuser = role.is_admin_role
            user.save()
            profile = _ensure_user_profile(user)
            branch = form.cleaned_data["branch"]
            organization = form.cleaned_data.get("organization")
            profile.phone = form.cleaned_data.get("phone") or ""
            profile.branch = branch.name
            profile.organization = organization.name if organization else ""
            profile.position = role.name
            profile.save()
            profile.roles.set([role])
            if instance is None and password:
                messages.success(request, f"Аккаунт менеджера создан. Пароль: {password}")
            else:
                messages.success(request, "Аккаунт менеджера сохранён.")
            return redirect("manager_accounts")
        messages.error(request, "Проверьте данные менеджера.")

    manager_users_qs = _scope_users_for_actor(_manager_users_queryset(query), request.user)
    if user_is_branch_manager(request.user):
        manager_users_qs = manager_users_qs.filter(profile__roles__code="organization_manager")
    manager_users = list(manager_users_qs)
    for user in manager_users:
        profile = _ensure_user_profile(user)
        manager_role = profile.roles.filter(code__in=["branch_manager", "organization_manager"]).first()
        user.manager_role_name = manager_role.name if manager_role else ""
        user.manager_type = (
            ManagerAccountForm.MANAGER_ORGANIZATION
            if manager_role and manager_role.code == "organization_manager"
            else ManagerAccountForm.MANAGER_BRANCH
        )
        branch = Branch.objects.filter(name=profile.branch).first()
        organization = Organization.objects.filter(name=profile.organization, branch=branch).first() if branch else None
        if not organization and profile.organization:
            organization = Organization.objects.filter(name=profile.organization).first()
        user.manager_branch_id = branch.pk if branch else ""
        user.manager_organization_id = organization.pk if organization else ""
        user.is_online = UserPresence.objects.filter(user=user, last_seen_at__gte=timezone.now() - timedelta(seconds=70)).exists()

    branch_manager_users = [
        user for user in manager_users if user.manager_type == ManagerAccountForm.MANAGER_BRANCH
    ]
    organization_manager_users = [
        user for user in manager_users if user.manager_type == ManagerAccountForm.MANAGER_ORGANIZATION
    ]

    return render(request, "manager_accounts.html", {
        "form": form,
        "query": query,
        "manager_users": manager_users,
        "branch_manager_users": branch_manager_users,
        "organization_manager_users": organization_manager_users,
        "branches": form.fields["branch"].queryset,
        "organizations": form.fields["organization"].queryset,
    })


@login_required
@user_passes_test(user_can_site_settings)
def site_settings_view(request):
    settings_obj = SiteSettings.load()
    if request.method == "POST":
        form = SiteSettingsForm(request.POST, request.FILES, instance=settings_obj)
        if form.is_valid():
            form.save()
            messages.success(request, "Настройки сайта сохранены.")
            return redirect("site_settings")
        messages.error(request, "Проверьте поля настроек сайта.")
    else:
        form = SiteSettingsForm(instance=settings_obj)

    return render(request, "site_settings.html", {"form": form, "site_settings_obj": settings_obj})


@login_required
@user_passes_test(user_can_administer)
def database_export_view(request):
    # The dump contains password hashes and integration secrets, and an import
    # can create superusers, so both tools are limited to administrators.
    output = StringIO()
    call_command(
        "dumpdata",
        exclude=["sessions"],
        stdout=output,
        indent=2,
        natural_foreign=True,
        natural_primary=True,
    )
    filename = timezone.localtime().strftime("mtu-forum-db-%Y%m%d-%H%M%S.json")
    response = HttpResponse(output.getvalue(), content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    write_site_log(request, source="admin", action="database_export", message="Database export downloaded")
    return response


@login_required
@user_passes_test(user_can_administer)
@require_POST
def database_import_view(request):
    upload = request.FILES.get("database_file")
    if not upload:
        messages.error(request, "Выберите JSON-файл базы данных.")
        return redirect("site_settings")

    if not upload.name.lower().endswith(".json"):
        messages.error(request, "Импорт поддерживает только JSON-файл.")
        return redirect("site_settings")

    temp_path = ""
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as temp_file:
            for chunk in upload.chunks():
                temp_file.write(chunk)
            temp_path = temp_file.name

        call_command("loaddata", temp_path)
        write_site_log(request, source="admin", action="database_import", message=f"Database imported from {upload.name}")
        messages.success(request, "База данных импортирована.")
    except Exception as exc:
        write_site_log(request, source="admin", action="database_import_failed", message=str(exc), level=SiteLog.Level.ERROR)
        messages.error(request, f"Не удалось импортировать БД: {exc}")
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)

    return redirect("site_settings")


@login_required
@user_passes_test(user_can_logs)
def site_logs_view(request, category="all"):
    categories = {
        "all": {"label": "Все события", "filter": Q()},
        "requests": {
            "label": "Заявки",
            "filter": Q(source="requests") | Q(action__startswith="request_") | Q(action="site_intake_create") | Q(action="send_intake_response"),
        },
        "users": {
            "label": "Пользователи",
            "filter": Q(source="people") | Q(action__startswith="user_") | Q(path__contains="/users/"),
        },
        "auth": {
            "label": "Авторизация",
            "filter": Q(source__in=["auth", "oneid", "face_id"]) | Q(action__icontains="login") | Q(action__icontains="password_reset"),
        },
        "telegram": {
            "label": "Telegram и чаты",
            "filter": Q(source="telegram") | Q(path__contains="/chats/") | Q(path__contains="/messages/"),
        },
        "api": {
            "label": "API и интеграции",
            "filter": Q(source__in=["external_api", "hrm"]) | Q(path__startswith="/api/"),
        },
        "system": {
            "label": "Система",
            "filter": Q(source__in=["system", "django", "admin", "maintenance"]),
        },
    }
    if category not in categories:
        category = "all"
    category_filter = categories[category]["filter"]
    category_logs = SiteLog.objects.select_related("user").filter(category_filter)

    if request.method == "POST" and request.POST.get("action") == "clear":
        deleted_count = category_logs.count()
        category_logs.delete()
        write_site_log(request, source="admin", action="logs_clear", message=f"Cleared {category} logs: {deleted_count}")
        messages.success(request, f"Логи очищены. Удалено записей: {deleted_count}.")
        if category == "all":
            return redirect("site_logs")
        return redirect("site_logs_category", category=category)

    query = request.GET.get("q", "").strip()
    level = request.GET.get("level", "").strip()
    source = request.GET.get("source", "").strip()
    logs = category_logs

    if query:
        logs = logs.filter(
            Q(message__icontains=query) |
            Q(path__icontains=query) |
            Q(username__icontains=query) |
            Q(action__icontains=query) |
            Q(source__icontains=query)
        )
    if level:
        logs = logs.filter(level=level)
    if source:
        logs = logs.filter(source=source)

    paginator = Paginator(logs, 50)
    page_obj = paginator.get_page(request.GET.get("page"))
    for log in page_obj.object_list:
        full_name = log.user.get_full_name().strip() if log.user else ""
        log.actor_display = full_name or log.username or "Система"
        log.actor_login = log.username if full_name and log.username else ""
        profile = UserProfile.objects.filter(user=log.user).first() if log.user else None
        log.actor_roles = ", ".join(profile.roles.values_list("name", flat=True)) if profile else ""
        meta = log.meta if isinstance(log.meta, dict) else {}
        raw_changes = meta.get("changes") if isinstance(meta.get("changes"), dict) else {}
        log.change_items = []
        for label, values in raw_changes.items():
            if isinstance(values, dict):
                log.change_items.append({
                    "label": label,
                    "old": values.get("old", "—"),
                    "new": values.get("new", "—"),
                })
        if not log.change_items:
            if meta.get("field"):
                log.change_items.append({"label": "Поле", "old": "—", "new": meta["field"]})
            elif meta.get("request_id"):
                log.change_items.append({"label": "Заявка", "old": "—", "new": f"#{meta['request_id']}"})
            elif meta.get("target_user_id"):
                log.change_items.append({"label": "Пользователь", "old": "—", "new": f"ID {meta['target_user_id']}"})
    category_tabs = []
    for key, item in categories.items():
        category_tabs.append({
            "key": key,
            "label": item["label"],
            "count": SiteLog.objects.filter(item["filter"]).count(),
            "url": reverse("site_logs") if key == "all" else reverse("site_logs_category", kwargs={"category": key}),
        })
    return render(request, "site_logs.html", {
        "page_obj": page_obj,
        "levels": SiteLog.Level.choices,
        "sources": SiteLog.objects.order_by("source").values_list("source", flat=True).distinct(),
        "selected_level": level,
        "selected_source": source,
        "query": query,
        "total_logs": logs.count(),
        "category_tabs": category_tabs,
        "selected_category": category,
        "category_label": categories[category]["label"],
    })


@login_required
@user_passes_test(user_can_manage_organizations)
def settings_view(request, section="stations"):
    sections = {"stations", "positions", "platforms", "web-platforms", "channels", "branches", "organizations", "roles", "quotes"}
    branch_manager_sections = {"stations", "positions", "organizations"}
    if user_is_branch_manager(request.user) and section not in branch_manager_sections:
        return redirect("settings_section", section="organizations")
    if user_is_organization_manager(request.user) and section not in {"stations", "positions"}:
        return redirect("settings_section", section="stations")
    if section not in sections:
        return redirect("settings_section", section="stations")

    registry = {
        "station": (Station, StationForm, "Запись", "stations"),
        "position": (Position, PositionForm, "Запись", "positions"),
        "platform": (Platform, PlatformForm, "Платформа", "platforms"),
        "web_platform": (WebPlatform, WebPlatformForm, "WEB платформа", "web-platforms"),
        "channel": (BotSubscriptionChannel, BotSubscriptionChannelForm, "Telegram канал", "channels"),
        "role": (SiteRole, SiteRoleForm, "Роль", "roles"),
        "branch": (Branch, BranchForm, "Филиал", "branches"),
        "organization": (Organization, OrganizationForm, "Организация", "organizations"),
        "quote": (DashboardQuote, DashboardQuoteForm, "Цитата", "quotes"),
    }

    if request.method == "POST":

        form_section = request.POST.get("section")

        action = request.POST.get("action")

        bulk_registry = {
            "platform_bulk": (Platform, "platforms"),
            "web_platform_bulk": (WebPlatform, "web-platforms"),
            "channel_bulk": (BotSubscriptionChannel, "channels"),
            "branch_bulk": (Branch, "branches"),
            "organization_bulk": (Organization, "organizations"),
            "role_bulk": (SiteRole, "roles"),
            "quote_bulk": (DashboardQuote, "quotes"),
        }
        if form_section in bulk_registry:
            model, redirect_section = bulk_registry[form_section]
            if user_is_organization_manager(request.user) or (
                user_is_branch_manager(request.user) and form_section != "organization_bulk"
            ):
                messages.error(request, "У вас нет доступа к этому массовому действию.")
                return redirect("settings_section", section=redirect_section)
            selected_ids = [value for value in request.POST.getlist("selected_ids") if value.isdigit()]
            queryset = model.objects.filter(pk__in=selected_ids)
            if form_section == "organization_bulk":
                queryset = _scope_organizations_for_actor(queryset, request.user)
            selected_count = queryset.count()
            if not selected_count:
                messages.warning(request, "Выберите хотя бы одну запись.")
                return redirect("settings_section", section=redirect_section)
            if action in {"bulk_activate", "bulk_deactivate"}:
                is_active = action == "bulk_activate"
                updated = queryset.update(is_active=is_active)
                messages.success(request, f"Записи {'активированы' if is_active else 'отключены'}: {updated}.")
                return redirect("settings_section", section=redirect_section)
            if action == "bulk_delete":
                if model is SiteRole:
                    queryset = queryset.filter(is_builtin=False)
                    selected_count = queryset.count()
                    if not selected_count:
                        messages.error(request, "Встроенные роли нельзя удалить.")
                        return redirect("settings_section", section=redirect_section)
                try:
                    queryset.delete()
                except ProtectedError:
                    messages.error(request, "Выбранные записи используются в других разделах и не могут быть удалены.")
                    return redirect("settings_section", section=redirect_section)
                write_site_log(
                    request,
                    source="directories",
                    action="bulk_delete",
                    message=f"Deleted {selected_count} {redirect_section}",
                    meta={"section": redirect_section, "record_ids": selected_ids},
                )
                messages.success(request, f"Удалено записей: {selected_count}.")
                return redirect("settings_section", section=redirect_section)
            messages.error(request, "Неизвестное массовое действие.")
            return redirect("settings_section", section=redirect_section)

        if form_section in {"station_bulk", "position_bulk"}:
            model = Station if form_section == "station_bulk" else Position
            redirect_section = "stations" if model is Station else "positions"
            selected_ids = [value for value in request.POST.getlist("selected_ids") if value.isdigit()]
            queryset = _scope_branch_directory_for_actor(model.objects.all(), request.user).filter(pk__in=selected_ids)
            selected_count = queryset.count()
            if not selected_count:
                messages.warning(request, "Выберите хотя бы одну запись.")
                return redirect("settings_section", section=redirect_section)

            if action in {"bulk_activate", "bulk_deactivate"}:
                is_active = action == "bulk_activate"
                updated = queryset.update(is_active=is_active)
                state_label = "активированы" if is_active else "отключены"
                messages.success(request, f"Записи {state_label}: {updated}.")
                return redirect("settings_section", section=redirect_section)

            if action == "bulk_delete":
                try:
                    queryset.delete()
                except ProtectedError:
                    messages.error(
                        request,
                        "Выбранные записи используются в других разделах. Сначала удалите или перенесите связанные данные.",
                    )
                    return redirect("settings_section", section=redirect_section)
                write_site_log(
                    request,
                    source="directories",
                    action="bulk_delete",
                    message=f"Deleted {selected_count} {redirect_section}",
                    meta={"section": redirect_section, "record_ids": selected_ids},
                )
                messages.success(request, f"Удалено записей: {selected_count}.")
                return redirect("settings_section", section=redirect_section)

            if action == "bulk_move":
                if user_is_organization_manager(request.user):
                    messages.error(request, "Менеджер организации не может переносить записи.")
                    return redirect("settings_section", section=redirect_section)
                platform_ids = list(dict.fromkeys(request.POST.getlist("bulk_platform")))
                branch_id = request.POST.get("bulk_branch", "")
                organization_id = request.POST.get("bulk_organization", "")
                if not platform_ids or not all(value.isdigit() for value in (*platform_ids, branch_id, organization_id)):
                    messages.warning(request, "Выберите хотя бы одну платформу, филиал и организацию для переноса.")
                    return redirect("settings_section", section=redirect_section)
                target_platforms = list(Platform.objects.filter(is_active=True, pk__in=platform_ids))
                if len(target_platforms) != len(platform_ids):
                    raise Http404("Platform not found")
                organizations = _scope_organizations_for_actor(Organization.objects.select_related("branch"), request.user)
                organization = get_object_or_404(organizations, pk=organization_id, branch_id=branch_id)
                try:
                    with transaction.atomic():
                        moved = list(queryset)
                        updated = queryset.update(branch=organization.branch, organization=organization)
                        for record in moved:
                            record.platforms.set(target_platforms)
                except IntegrityError:
                    messages.error(request, "В выбранной организации уже есть запись с таким названием.")
                    return redirect("settings_section", section=redirect_section)
                platform_names = ", ".join(platform.name for platform in target_platforms)
                messages.success(request, f"Перенесено в «{platform_names} · {organization.branch.name} · {organization.name}»: {updated}.")
                return redirect("settings_section", section=redirect_section)

            messages.error(request, "Неизвестное массовое действие.")
            return redirect("settings_section", section=redirect_section)

        model, form_class, label, redirect_section = registry.get(form_section, (None, None, None, "stations"))
        if not model:
            messages.error(request, "Неизвестный справочник.")
            return redirect("settings_section", section="stations")
        if user_is_branch_manager(request.user) and form_section not in {"station", "position", "organization"}:
            messages.error(request, "У вас есть доступ только к справочникам своего филиала.")
            return redirect("settings_section", section="organizations")
        if user_is_organization_manager(request.user) and form_section not in {"station", "position"}:
            messages.error(request, "У вас есть доступ только к справочникам своей организации.")
            return redirect("settings_section", section="stations")
        instance_qs = model.objects.all()
        if (user_is_branch_manager(request.user) or user_is_organization_manager(request.user)) and form_section in {"station", "position"}:
            instance_qs = _scope_branch_directory_for_actor(instance_qs, request.user)
        elif user_is_branch_manager(request.user) and form_section == "organization":
            instance_qs = _scope_organizations_for_actor(instance_qs, request.user)
        instance_id = request.POST.get("record_id") or request.POST.get("id")
        instance = get_object_or_404(instance_qs, pk=instance_id) if instance_id else None

        if action == "delete" and instance:
            if isinstance(instance, SiteRole) and instance.is_builtin:
                messages.error(request, "Встроенную роль нельзя удалить.")
                return redirect("settings_section", section=redirect_section)
            try:
                instance.delete()
            except ProtectedError:
                messages.error(request, "Сначала удалите или перенесите связанные организации.")
                return redirect("settings_section", section=redirect_section)
            messages.success(request, f"{label.capitalize()} удалена.")
            return redirect("settings_section", section=redirect_section)

        if action == "save" and instance is None and form_section in {"station", "position"} and request.POST.get("multi_scope") == "1":
            # Several platforms may be ticked; they all attach to ONE record per
            # organization instead of producing a duplicate record per platform.
            platform_ids = {
                value
                for value in [*request.POST.getlist("platform_ids"), *request.POST.getlist("platform_id")]
                if value.isdigit()
            }
            platforms_selected = list(Platform.objects.filter(pk__in=platform_ids, is_active=True))
            if not platforms_selected:
                messages.warning(request, "Выберите хотя бы одну платформу.")
                return redirect("settings_section", section=redirect_section)

            organizations_selected = _scope_organizations_for_actor(
                Organization.objects.select_related("branch").filter(is_active=True, branch__is_active=True),
                request.user,
            )
            if user_is_organization_manager(request.user):
                organizations_selected = organizations_selected.filter(
                    name=_actor_organization_name(request.user),
                    branch__name=_actor_branch_name(request.user),
                )
            else:
                organization_ids = [value for value in request.POST.getlist("organization_ids") if value.isdigit()]
                organizations_selected = organizations_selected.filter(pk__in=organization_ids)
                if not user_is_branch_manager(request.user):
                    branch_ids = [value for value in request.POST.getlist("branch_ids") if value.isdigit()]
                    organizations_selected = organizations_selected.filter(branch_id__in=branch_ids)
            organizations_selected = list(organizations_selected)
            if not organizations_selected:
                messages.warning(request, "Выберите филиал и хотя бы одну организацию.")
                return redirect("settings_section", section=redirect_section)

            name = str(request.POST.get("name") or "").strip()
            if not name:
                messages.warning(request, "Введите название.")
                return redirect("settings_section", section=redirect_section)
            sort_order = _int_or_zero(request.POST.get("sort_order"))
            if sort_order <= 0:
                sort_order = _first_available_sort_order(instance_qs)
            is_active = truthy(request.POST.get("is_active", ""))
            created_count = 0
            updated_count = 0
            with transaction.atomic():
                for organization in organizations_selected:
                    record, created = model.objects.update_or_create(
                        branch=organization.branch,
                        organization=organization,
                        name=name,
                        defaults={"is_active": is_active, "sort_order": sort_order},
                    )
                    record.platforms.add(*platforms_selected)
                    created_count += int(created)
                    updated_count += int(not created)
            messages.success(
                request,
                f"Создано записей: {created_count}. Обновлено существующих: {updated_count}.",
            )
            return redirect("settings_section", section=redirect_section)
        post_data = request.POST.copy()
        if action == "save" and instance is None and _int_or_zero(post_data.get("sort_order")) <= 0:
            post_data["sort_order"] = str(_first_available_sort_order(instance_qs))
        if user_is_branch_manager(request.user) and form_section in {"station", "position", "organization"}:
            branch = Branch.objects.filter(name=_actor_branch_name(request.user), is_active=True).first()
            if not branch:
                messages.error(request, "Филиал менеджера не найден.")
                return redirect("settings_section", section="organizations")
            post_data["branch"] = str(branch.pk)
        if user_is_organization_manager(request.user) and form_section in {"station", "position"}:
            organization = Organization.objects.filter(
                name=_actor_organization_name(request.user),
                branch__name=_actor_branch_name(request.user),
                is_active=True,
            ).select_related("branch").first()
            if not organization:
                messages.error(request, "Организация менеджера не найдена.")
                return redirect("settings_section", section="stations")
            post_data["branch"] = str(organization.branch_id)
            post_data["organization"] = str(organization.pk)
        if form_section in {"station", "position"} and "platforms" not in post_data and post_data.get("platform"):
            post_data.setlist("platforms", [value for value in post_data.getlist("platform") if value])
        form = (
            form_class(post_data, request.FILES, instance=instance)
            if form_section == "web_platform"
            else form_class(post_data, instance=instance)
        )

        if form.is_valid():
            saved = form.save()
            messages.success(request, f"{label.capitalize()} сохранена.")
            if form_section == "web_platform":
                # No uploaded logo and no address given: take the logo from the site itself.
                wants_refresh = action == "fetch_logo"
                if saved.url and (wants_refresh or (not saved.logo and not saved.image_url)):
                    try:
                        saved.image_url = discover_logo_url(saved.url)
                        saved.save(update_fields=["image_url"])
                        messages.success(request, "Логотип найден на сайте автоматически.")
                    except LogoLookupError as exc:
                        messages.warning(
                            request,
                            f"Логотип с сайта получить не удалось: {exc} "
                            "Пока показывается стандартный значок сайта; можно загрузить свой файл.",
                        )
                elif wants_refresh:
                    messages.warning(request, "Укажите адрес сайта, чтобы найти логотип.")
            if form_section == "quote":
                translate_from = request.POST.get("translate_from", "")
                missing = autotranslate_quote(saved, translate_from if translate_from in SITE_LANGUAGES else None)
                if missing:
                    messages.warning(
                        request,
                        "Автоперевод сейчас недоступен для: "
                        + ", ".join(LANGUAGE_LABELS[code] for code in missing)
                        + ". Заполните эти языки вручную или сохраните цитату ещё раз позже.",
                    )
            return redirect("settings_section", section=redirect_section)
        if form_section == "quote" and form.non_field_errors():
            messages.error(request, " ".join(form.non_field_errors()))
        else:
            messages.error(request, "Проверьте поля формы.")


    branch_query = request.GET.get("branch_q", "").strip()
    organization_query = request.GET.get("organization_q", "").strip()
    organization_branch = request.GET.get("organization_branch", "").strip()
    station_query = request.GET.get("station_q", "").strip()
    station_platform = request.GET.get("station_platform", "").strip()
    station_branch = request.GET.get("station_branch", "").strip()
    station_organization = request.GET.get("station_organization", "").strip()
    station_status = request.GET.get("station_status", "").strip()
    position_query = request.GET.get("position_q", "").strip()
    position_platform = request.GET.get("position_platform", "").strip()
    position_branch = request.GET.get("position_branch", "").strip()
    position_organization = request.GET.get("position_organization", "").strip()
    position_status = request.GET.get("position_status", "").strip()

    branches = Branch.objects.all()
    if user_is_branch_manager(request.user):
        branches = branches.filter(name=_actor_branch_name(request.user))
    branch_rows = branches
    if branch_query:
        branch_rows = branch_rows.filter(Q(name__icontains=branch_query) | Q(code__icontains=branch_query))

    organizations = _scope_organizations_for_actor(
        Organization.objects.select_related("branch").all(),
        request.user,
    )
    organization_rows = organizations
    if organization_query:
        organization_rows = organization_rows.filter(
            Q(name__icontains=organization_query)
            | Q(code__icontains=organization_query)
            | Q(branch__name__icontains=organization_query)
            | Q(branch__code__icontains=organization_query)
        )
    if organization_branch:
        organization_rows = organization_rows.filter(branch_id=organization_branch)

    stations = _scope_branch_directory_for_actor(
        Station.objects.select_related("branch", "organization").prefetch_related("platforms").all(),
        request.user,
    )
    station_rows = stations
    if station_query:
        station_rows = station_rows.filter(
            Q(name__icontains=station_query)
            | Q(code__icontains=station_query)
            | Q(platforms__name__icontains=station_query)
            | Q(branch__name__icontains=station_query)
            | Q(organization__name__icontains=station_query)
        ).distinct()
    if station_platform:
        station_rows = station_rows.filter(platforms__id=station_platform).distinct()
    if station_branch:
        station_rows = station_rows.filter(branch_id=station_branch)
    if station_organization:
        station_rows = station_rows.filter(organization_id=station_organization)
    if station_status in {"active", "inactive"}:
        station_rows = station_rows.filter(is_active=station_status == "active")

    positions = _scope_branch_directory_for_actor(
        Position.objects.select_related("branch", "organization").prefetch_related("platforms").all(),
        request.user,
    )
    position_rows = positions
    if position_query:
        position_rows = position_rows.filter(
            Q(name__icontains=position_query)
            | Q(platforms__name__icontains=position_query)
            | Q(branch__name__icontains=position_query)
            | Q(organization__name__icontains=position_query)
        ).distinct()
    if position_platform:
        position_rows = position_rows.filter(platforms__id=position_platform).distinct()
    if position_branch:
        position_rows = position_rows.filter(branch_id=position_branch)
    if position_organization:
        position_rows = position_rows.filter(organization_id=position_organization)
    if position_status in {"active", "inactive"}:
        position_rows = position_rows.filter(is_active=position_status == "active")

    station_page = Paginator(station_rows, 40).get_page(request.GET.get("station_page"))
    position_page = Paginator(position_rows, 40).get_page(request.GET.get("position_page"))
    station_page_query = urlencode({
        key: value
        for key, value in {
            "station_q": station_query,
            "station_platform": station_platform,
            "station_branch": station_branch,
            "station_organization": station_organization,
            "station_status": station_status,
        }.items()
        if value
    })
    position_page_query = urlencode({
        key: value
        for key, value in {
            "position_q": position_query,
            "position_platform": position_platform,
            "position_branch": position_branch,
            "position_organization": position_organization,
            "position_status": position_status,
        }.items()
        if value
    })

    station_form = StationForm(initial={"sort_order": _first_available_sort_order(stations)})
    position_form = PositionForm(initial={"sort_order": _first_available_sort_order(positions)})
    station_form.fields["organization"].queryset = organizations.filter(is_active=True)
    position_form.fields["organization"].queryset = organizations.filter(is_active=True)

    return render(request, "settings.html", {
        "stations": stations,
        "station_rows": station_page,
        "station_query": station_query,
        "station_platform": station_platform,
        "station_branch": station_branch,
        "station_organization": station_organization,
        "station_status": station_status,
        "station_page_query": station_page_query,
        "positions": positions,
        "position_rows": position_page,
        "position_query": position_query,
        "position_platform": position_platform,
        "position_branch": position_branch,
        "position_organization": position_organization,
        "position_status": position_status,
        "position_page_query": position_page_query,
        "platforms": Platform.objects.all(),
        "web_platforms": WebPlatform.objects.all(),
        "channels": BotSubscriptionChannel.objects.all(),
        "branches": branches,
        "branch_rows": branch_rows,
        "organizations": organizations,
        "organization_rows": organization_rows,
        "branch_query": branch_query,
        "organization_query": organization_query,
        "organization_branch": organization_branch,
        # Manager access is selected through "Тип аккаунта" on the users page.
        # Keep the system roles in the database for permission checks, but do not
        # expose them as ordinary editable roles.
        "roles": SiteRole.objects.exclude(code__in=["branch_manager", "organization_manager"]),
        "quotes": DashboardQuote.objects.all(),
        "active_section": section,
        "station_form": station_form,

        "position_form": position_form,

        "platform_form": PlatformForm(initial={"sort_order": _first_available_sort_order(Platform.objects.all())}),

        "web_platform_form": WebPlatformForm(initial={"sort_order": _first_available_sort_order(WebPlatform.objects.all())}),

          "channel_form": BotSubscriptionChannelForm(initial={"sort_order": _first_available_sort_order(BotSubscriptionChannel.objects.all())}),
          "branch_form": BranchForm(initial={"sort_order": _first_available_sort_order(branches)}),
          "organization_form": OrganizationForm(initial={"sort_order": _first_available_sort_order(organizations)}),
          "role_form": SiteRoleForm(initial={"sort_order": _first_available_sort_order(SiteRole.objects.all())}),
          "quote_form": DashboardQuoteForm(initial={"sort_order": _first_available_sort_order(DashboardQuote.objects.all())}),
  
      })


def _int_or_zero(value):
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def _first_available_sort_order(queryset):
    used = {
        int(value)
        for value in queryset.values_list("sort_order", flat=True)
        if value is not None and int(value) > 0
    }
    candidate = 1
    while candidate in used:
        candidate += 1
    return candidate


def _compact_count(value):
    value = int(value or 0)
    if value >= 1000000:
        return f"{value / 1000000:.1f}".rstrip("0").rstrip(".") + "M"
    if value >= 1000:
        return f"{value / 1000:.1f}".rstrip("0").rstrip(".") + "K"
    return str(value)


def _favicon_url(url):
    parsed = urlparse(url or "")
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}/favicon.ico"


def _xlsx_response(section, mode, headers, rows):
    content = build_xlsx(headers, rows)
    filename = f"{section}_{mode}.xlsx"
    response = HttpResponse(content, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
@user_passes_test(user_can_manage_organizations)
def dictionary_excel_view(request, section, mode):
    configs = {
        "stations": {
            "headers": ["id", "platform", "branch", "organization", "name", "code", "is_active", "sort_order"],
            "sample": [["", "MTU FORUM", "Toshkent filiali", "Axborot texnologiyalari markazi", "Станция Ахангаран", "AG", "1", "10"]],
        },
        "positions": {
            "headers": ["id", "platform", "branch", "organization", "name", "is_active", "sort_order"],
            "sample": [["", "MTU FORUM", "Toshkent filiali", "Axborot texnologiyalari markazi", "Начальник станции", "1", "1"]],
        },
        "platforms": {
            "headers": ["id", "name", "code", "is_active", "sort_order"],
            "sample": [["", "MTU FORUM", "mtu_forum", "1", "1"]],
        },
        "web-platforms": {
            "headers": ["id", "name", "url", "image_url", "usage_count", "is_active", "sort_order"],
            "sample": [["", "MTU FORUM WEB", "https://example.com", "https://example.com/favicon.ico", "0", "1", "1"]],
        },
        "channels": {
            "headers": ["id", "name", "url", "telegram_chat_id", "is_required", "is_active", "sort_order"],
            "sample": [["", "MTU FORUM News", "https://t.me/mtu_forum_news", "@mtu_forum_news", "1", "1", "1"]],
        },
        "branches": {
            "headers": ["id", "name", "code", "is_active", "sort_order"],
            "sample": [["", "Toshkent filiali", "TOS", "1", "10"]],
        },
        "organizations": {
            "headers": ["id", "branch", "name", "code", "is_active", "sort_order"],
            "sample": [["", "Toshkent filiali", "Axborot texnologiyalari markazi", "ATM", "1", "10"]],
        },
    }
    if section not in configs or mode not in {"export", "sample", "import"}:
        messages.error(request, "Неизвестный Excel запрос.")
        return redirect("settings")
    if user_is_branch_manager(request.user) and section not in {"stations", "positions", "organizations"}:
        messages.error(request, "У вас есть доступ только к справочникам своего филиала.")
        return redirect("settings_section", section="organizations")
    if user_is_organization_manager(request.user) and section not in {"stations", "positions"}:
        messages.error(request, "У вас есть доступ только к справочникам своей организации.")
        return redirect("settings_section", section="stations")

    config = configs[section]
    headers = config["headers"]
    language = request.path.strip("/").split("/", 1)[0]
    localized_titles = {
        "ru": {"branches": "Филиалы", "organizations": "Организации"},
        "uz": {"branches": "Filiallar", "organizations": "Tashkilotlar"},
        UZ_NEW: {"branches": "Filiallar", "organizations": "Taşkilotlar"},
        "uz-cyrl": {"branches": "Филиаллар", "organizations": "Ташкилотлар"},
        "en": {"branches": "Branches", "organizations": "Organizations"},
    }
    localized_title = localized_titles.get(language, localized_titles["ru"]).get(section)
    if mode == "sample":
        if request.GET.get("download") != "1":
            titles = {
                "stations": "Предприятия",
                "positions": "Должности",
                "platforms": "Платформы",
                "web-platforms": "WEB Платформы",
                "channels": "Telegram каналы",
            }
            return render(request, "excel_sample.html", {
                "section": section,
                "title": localized_title or titles.get(section, section.replace("-", " ").title()),
                "headers": headers,
                "rows": config["sample"],
            })
        return _xlsx_response(section, "sample", headers, config["sample"])

    if mode == "export":
        if section == "stations":
            items = _scope_branch_directory_for_actor(Station.objects.select_related("branch", "organization").prefetch_related("platforms").all(), request.user)
            rows = [[item.id, "; ".join(platform.name for platform in item.platform_list), item.branch.name if item.branch else "", item.organization.name if item.organization else "", item.name, item.code, int(item.is_active), item.sort_order] for item in items]
        elif section == "positions":
            items = _scope_branch_directory_for_actor(Position.objects.select_related("branch", "organization").prefetch_related("platforms").all(), request.user)
            rows = [[item.id, "; ".join(platform.name for platform in item.platform_list), item.branch.name if item.branch else "", item.organization.name if item.organization else "", item.name, int(item.is_active), item.sort_order] for item in items]
        elif section == "platforms":
            rows = [[item.id, item.name, item.code, int(item.is_active), item.sort_order] for item in Platform.objects.all()]
        elif section == "web-platforms":
            rows = [[item.id, item.name, item.url, item.image_url, item.usage_count, int(item.is_active), item.sort_order] for item in WebPlatform.objects.all()]
        elif section == "channels":
            rows = [[item.id, item.name, item.url, item.telegram_chat_id, int(item.is_required), int(item.is_active), item.sort_order] for item in BotSubscriptionChannel.objects.all()]
        elif section == "branches":
            rows = [[item.id, item.name, item.code, int(item.is_active), item.sort_order] for item in Branch.objects.all()]
        else:
            organization_items = _scope_organizations_for_actor(
                Organization.objects.select_related("branch").all(),
                request.user,
            )
            rows = [[item.id, item.branch.name, item.name, item.code, int(item.is_active), item.sort_order] for item in organization_items]
        if request.GET.get("download") != "1":
            titles = {
                "stations": "Предприятия",
                "positions": "Должности",
                "platforms": "Платформы",
                "web-platforms": "WEB Платформы",
                "channels": "Telegram каналы",
            }
            return render(request, "excel_export.html", {
                "section": section,
                "title": localized_title or titles.get(section, section.replace("-", " ").title()),
                "headers": headers,
                "rows": rows[:200],
                "total": len(rows),
            })
        return _xlsx_response(section, "export", headers, rows)

    upload = request.FILES.get("file")
    if request.method != "POST" or not upload:
        messages.error(request, "Выберите Excel файл для импорта.")
        return redirect("settings_section", section=section)

    try:
        rows = parse_xlsx(upload)
    except ExcelParseError:
        messages.error(
            request,
            "Не удалось прочитать файл. Нужен файл Excel в формате .xlsx — скачайте «Образец» и заполните его.",
        )
        return redirect("settings_section", section=section)
    if rows and "name" not in rows[0]:
        messages.error(
            request,
            "В файле нет столбца «name» (название). Первая строка должна содержать заголовки: "
            + ", ".join(headers) + ".",
        )
        return redirect("settings_section", section=section)

    actor_is_admin = user_can_administer(request.user)
    imported = 0
    skipped = []

    def _find_or_create(model, value, **scope):
        # Administrators may introduce a new platform / branch / organization
        # straight from the file; managers stay inside what already exists.
        if not value:
            return None
        found = model.objects.filter(**scope).filter(Q(name__iexact=value) | Q(code__iexact=value)).first()
        if found or not actor_is_admin:
            return found
        return model.objects.create(name=value, **scope)

    with transaction.atomic():
        for row_number, row in enumerate(rows, start=2):
            row_id = _int_or_zero(row.get("id")) or None
            name = (row.get("name") or "").strip()
            if not name:
                skipped.append((row_number, "не заполнено название (name)"))
                continue

            if section in {"stations", "positions"}:
                model = Station if section == "stations" else Position
                platform_value = (row.get("platform") or "").strip()
                branch_value = (row.get("branch") or "").strip()
                organization_value = (row.get("organization") or "").strip()
                branch = _find_or_create(Branch, branch_value)
                if user_is_branch_manager(request.user):
                    branch = Branch.objects.filter(name=_actor_branch_name(request.user), is_active=True).first()
                if not branch:
                    skipped.append((
                        row_number,
                        f"филиал «{branch_value}» не найден" if branch_value else "не указан филиал (branch)",
                    ))
                    continue
                organization = _find_or_create(Organization, organization_value, branch=branch)
                if user_is_organization_manager(request.user):
                    organization = Organization.objects.filter(branch=branch, name=_actor_organization_name(request.user), is_active=True).first()
                if not organization:
                    skipped.append((
                        row_number,
                        f"организация «{organization_value}» не найдена в филиале «{branch.name}»"
                        if organization_value else "не указана организация (organization)",
                    ))
                    continue
                # The platform cell may list several platforms separated by ";".
                platform_values = [value.strip() for value in re.split(r"[;\n]+", platform_value) if value.strip()]
                row_platforms = [_find_or_create(Platform, value) for value in platform_values]
                missing_platforms = [value for value, found in zip(platform_values, row_platforms) if not found]
                if missing_platforms:
                    skipped.append((row_number, f"платформа «{missing_platforms[0]}» не найдена"))
                    continue
                scoped = _scope_branch_directory_for_actor(model.objects.all(), request.user)
                if row_id:
                    instance = scoped.filter(pk=row_id).first()
                else:
                    instance = scoped.filter(branch=branch, organization=organization, name=name).first()
                instance = instance or model()
                instance.branch = branch
                instance.organization = organization
                instance.name = name
                if section == "stations":
                    instance.code = (row.get("code") or "").strip()
                instance.is_active = truthy(row.get("is_active", "1"))
                instance.sort_order = _int_or_zero(row.get("sort_order"))
                try:
                    with transaction.atomic():
                        instance.save()
                        # With an id the cell is the full list; without one the
                        # row adds its platforms to the record found by name.
                        if row_id and row_platforms:
                            instance.platforms.set(row_platforms)
                        elif row_platforms:
                            instance.platforms.add(*row_platforms)
                except IntegrityError:
                    skipped.append((row_number, "такая запись уже есть"))
                    continue
            elif section == "platforms":
                instance = Platform.objects.filter(pk=row_id).first() if row_id else Platform.objects.filter(name=name).first()
                instance = instance or Platform()
                instance.name = name
                instance.code = (row.get("code") or "").strip()
                instance.is_active = truthy(row.get("is_active", "1"))
                instance.sort_order = _int_or_zero(row.get("sort_order"))
                instance.save()
            elif section == "web-platforms":
                instance = WebPlatform.objects.filter(pk=row_id).first() if row_id else WebPlatform.objects.filter(name=name).first()
                instance = instance or WebPlatform()
                instance.name = name
                instance.url = (row.get("url") or "").strip()
                instance.image_url = (row.get("image_url") or "").strip()
                instance.usage_count = _int_or_zero(row.get("usage_count"))
                instance.is_active = truthy(row.get("is_active", "1"))
                instance.sort_order = _int_or_zero(row.get("sort_order"))
                instance.save()
            elif section == "channels":
                chat_id = (row.get("telegram_chat_id") or "").strip()
                instance = BotSubscriptionChannel.objects.filter(pk=row_id).first() if row_id else None
                instance = instance or (BotSubscriptionChannel.objects.filter(telegram_chat_id=chat_id).first() if chat_id else None)
                instance = instance or BotSubscriptionChannel()
                instance.name = name
                instance.url = (row.get("url") or "").strip()
                instance.telegram_chat_id = chat_id
                instance.is_required = truthy(row.get("is_required", "1"))
                instance.is_active = truthy(row.get("is_active", "1"))
                instance.sort_order = _int_or_zero(row.get("sort_order"))
                instance.save()
            elif section == "branches":
                instance = Branch.objects.filter(pk=row_id).first() if row_id else Branch.objects.filter(name=name).first()
                instance = instance or Branch()
                instance.name = name
                instance.code = (row.get("code") or instance.code or "").strip()
                instance.is_active = truthy(row.get("is_active", "1"))
                instance.sort_order = _int_or_zero(row.get("sort_order"))
                instance.save()
            else:
                branch_value = (row.get("branch") or "").strip()
                branch = _find_or_create(Branch, branch_value)
                if user_is_branch_manager(request.user):
                    branch = Branch.objects.filter(name=_actor_branch_name(request.user), is_active=True).first()
                if not branch:
                    skipped.append((
                        row_number,
                        f"филиал «{branch_value}» не найден" if branch_value else "не указан филиал (branch)",
                    ))
                    continue
                scoped_organizations = _scope_organizations_for_actor(Organization.objects.all(), request.user)
                instance = scoped_organizations.filter(pk=row_id).first() if row_id else scoped_organizations.filter(branch=branch, name=name).first()
                instance = instance or Organization(branch=branch)
                instance.branch = branch
                instance.name = name
                instance.code = (row.get("code") or instance.code or "").strip()
                instance.is_active = truthy(row.get("is_active", "1"))
                instance.sort_order = _int_or_zero(row.get("sort_order"))
                instance.save()
            imported += 1

    messages.success(request, f"Импортировано строк: {imported}.")
    if skipped:
        details = "; ".join(f"строка {number}: {reason}" for number, reason in skipped[:5])
        more = f" и ещё {len(skipped) - 5}" if len(skipped) > 5 else ""
        messages.warning(request, f"Пропущено строк: {len(skipped)}. {details}{more}.")
    elif not imported:
        messages.warning(
            request,
            "В файле нет строк с данными. Первая строка — заголовки, данные начинаются со второй строки первого листа.",
        )
    return redirect("settings_section", section=section)


@login_required
@user_passes_test(user_can_api_settings)
def api_settings_view(request):
    config = ApiConfiguration.load()
    form = ApiConfigurationForm(instance=config)
    external_form = ExternalApiConnectionForm()

    if request.method == "POST":
        action = request.POST.get("action")
        if action in {"external_save", "external_delete", "external_test"}:
            instance = get_object_or_404(ExternalApiConnection, pk=request.POST.get("id")) if request.POST.get("id") else None
            if action == "external_delete" and instance:
                instance.delete()
                messages.success(request, "API подключение удалено.")
                return redirect("api_settings")

            if action == "external_test" and instance:
                try:
                    response = _test_external_api_connection(instance)
                except Exception as exc:
                    _remember_external_api_check(instance, error=str(exc))
                    write_site_log(
                        request,
                        level=SiteLog.Level.ERROR,
                        source="external_api",
                        action="connection_test",
                        message=f"{instance.name}: {exc}",
                        status_code=502,
                    )
                    messages.error(request, f"API test failed: {exc}")
                else:
                    if response.status_code < 400:
                        messages.success(request, f"API test OK: HTTP {response.status_code}.")
                    else:
                        messages.warning(request, f"API test returned HTTP {response.status_code}.")
                return redirect("api_settings")

            external_form = ExternalApiConnectionForm(request.POST, instance=instance)
            if external_form.is_valid():
                external_form.save()
                messages.success(request, "API подключение сохранено.")
                return redirect("api_settings")
            messages.error(request, "Проверьте поля API подключения.")
        else:

            form = ApiConfigurationForm(request.POST, instance=config)

            if form.is_valid():
                form.save()
                messages.success(request, "API настройки сохранены.")
                return redirect("api_settings")
            messages.error(request, "Проверьте поля API настроек.")
    return render(request, "api_settings.html", {
        "form": form,
        "config": config,
        "external_form": external_form,
        "external_apis": ExternalApiConnection.objects.all(),
    })


@login_required
@require_POST
def user_presence_heartbeat_api(request):
    UserPresence.objects.update_or_create(user=request.user, defaults={"last_seen_at": timezone.now()})
    return JsonResponse({"ok": True})


@login_required
@require_GET
def user_presence_state_api(request):
    if not (user_can_manage_people(request.user) or user_can_manage_manager_accounts(request.user)):
        return JsonResponse({"ok": False}, status=403)
    visible = _scope_users_for_actor(User.objects.all(), request.user)
    cutoff = timezone.now() - timedelta(seconds=70)
    online_ids = set(UserPresence.objects.filter(user__in=visible, last_seen_at__gte=cutoff).values_list("user_id", flat=True))
    return JsonResponse({
        "ok": True,
        "users": [{"id": user_id, "online": user_id in online_ids} for user_id in visible.values_list("id", flat=True)],
    })


@login_required
@user_passes_test(user_can_manage_people)
def user_history_view(request, pk):
    user = get_object_or_404(_scope_users_for_actor(User.objects.select_related("profile"), request.user), pk=pk)
    logs = SiteLog.objects.filter(
        Q(meta__target_user_id=user.pk) | Q(user=user) | Q(username=user.username)
    ).distinct().order_by("-created_at")
    page_obj = Paginator(logs, 30).get_page(request.GET.get("page"))
    return render(request, "user_history.html", {"target_user": user, "page_obj": page_obj})


@login_required
@require_GET
def people_import_job_state_api(request, pk):
    job = get_object_or_404(PeopleImportJob, pk=pk, created_by=request.user)
    return JsonResponse({
        "ok": True, "id": job.pk, "status": job.status,
        "processed": job.processed_rows, "total": job.total_rows,
        "created": job.created_count, "updated": job.updated_count,
        "errors": job.errors,
    })


@login_required
@require_GET
def notification_state_api(request):
    can_manage = user_can_manage(request.user)
    can_requests = user_can_requests(request.user)
    can_chats = user_can_chats(request.user)
    settings_obj = SiteSettings.load()
    last_request_id = 0
    last_chat_id = 0
    unread_chats = 0

    if can_requests:
        last_request_id = _intake_requests_for_user(request.user).order_by("-id").values_list("id", flat=True).first() or 0
    if can_chats:
        last_chat_id = AdminChatMessage.objects.filter(direction=AdminChatMessage.Direction.IN).order_by("-id").values_list("id", flat=True).first() or 0
        unread_chats = AdminChatMessage.objects.filter(direction=AdminChatMessage.Direction.IN, is_read=False).count()

    def file_url(field):
        return field.url if field else ""

    language_sounds = {
        "ru": {
            "request": file_url(settings_obj.request_notification_sound_ru) or file_url(settings_obj.request_notification_sound),
            "telegram_chat": file_url(settings_obj.telegram_chat_notification_sound_ru) or file_url(settings_obj.telegram_chat_notification_sound),
            "internal_chat": file_url(settings_obj.internal_chat_notification_sound_ru) or file_url(settings_obj.internal_chat_notification_sound),
        },
        "uz": {
            "request": file_url(settings_obj.request_notification_sound_uz) or file_url(settings_obj.request_notification_sound),
            "telegram_chat": file_url(settings_obj.telegram_chat_notification_sound_uz) or file_url(settings_obj.telegram_chat_notification_sound),
            "internal_chat": file_url(settings_obj.internal_chat_notification_sound_uz) or file_url(settings_obj.internal_chat_notification_sound),
        },
        # Özbekça is the same spoken language as "uz" and shares its sounds.
        UZ_NEW: {
            "request": file_url(settings_obj.request_notification_sound_uz) or file_url(settings_obj.request_notification_sound),
            "telegram_chat": file_url(settings_obj.telegram_chat_notification_sound_uz) or file_url(settings_obj.telegram_chat_notification_sound),
            "internal_chat": file_url(settings_obj.internal_chat_notification_sound_uz) or file_url(settings_obj.internal_chat_notification_sound),
        },
        "uz-cyrl": {
            "request": file_url(settings_obj.request_notification_sound_uz_cyrl) or file_url(settings_obj.request_notification_sound),
            "telegram_chat": file_url(settings_obj.telegram_chat_notification_sound_uz_cyrl) or file_url(settings_obj.telegram_chat_notification_sound),
            "internal_chat": file_url(settings_obj.internal_chat_notification_sound_uz_cyrl) or file_url(settings_obj.internal_chat_notification_sound),
        },
        "en": {
            "request": file_url(settings_obj.request_notification_sound_en) or file_url(settings_obj.request_notification_sound),
            "telegram_chat": file_url(settings_obj.telegram_chat_notification_sound_en) or file_url(settings_obj.telegram_chat_notification_sound),
            "internal_chat": file_url(settings_obj.internal_chat_notification_sound_en) or file_url(settings_obj.internal_chat_notification_sound),
        },
    }

    return JsonResponse({
        "ok": True,
        "enabled": settings_obj.notification_sound_enabled,
        "can_manage": can_manage,
        "last_request_id": last_request_id,
        "last_chat_id": last_chat_id,
        "unread_chats": unread_chats,
        "sounds": {
            "request": file_url(settings_obj.request_notification_sound),
            "telegram_chat": file_url(settings_obj.telegram_chat_notification_sound),
            "internal_chat": file_url(settings_obj.internal_chat_notification_sound),
            "by_language": language_sounds,
        },
    })





def _api_key_valid(request):
    config = ApiConfiguration.load()
    supplied_key = request.headers.get("X-API-KEY", "")
    if not supplied_key:
        return False

    # Keep the environment key valid during key rotation. The Telegram bot reads
    # its key from the environment when it starts, while administrators can save
    # a replacement in the database before the bot process is restarted.
    configured_keys = {
        key
        for key in (config.telegram_api_key, settings.TELEGRAM_API_KEY)
        if key and key != "change-me-api-key"
    }
    supplied = supplied_key.encode("utf-8")
    return any(secrets.compare_digest(supplied, key.encode("utf-8")) for key in configured_keys)





@csrf_exempt

@require_POST

def telegram_intake_api(request):

    if not _api_key_valid(request):

        return JsonResponse({"ok": False, "error": "invalid api key"}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "invalid json"}, status=400)

    pnfl = str(payload.get("pnfl", "")).strip()
    if not pnfl or not payload.get("telegram_id"):
        return JsonResponse({"ok": False, "error": "pnfl and telegram_id are required"}, status=400)
    if not re.fullmatch(r"[0-9]{14}", pnfl):
        return JsonResponse({"ok": False, "error": "pnfl must contain exactly 14 digits"}, status=400)

    # Telegram requests are accepted for manual review without an HRM/PINFL lookup.
    selected_position = payload.get("selected_position") or payload.get("position", "")
    selected_company = payload.get("company", "") or payload.get("station", "")
    selected_station = payload.get("station", "") or selected_company
    selected_department = payload.get("department", "")
    reply_via_bot = bool(payload.get("reply_via_bot"))

    item = IntakeRequest.objects.create(

        pnfl=pnfl,

        phone=payload.get("phone", ""),

        telegram_id=payload.get("telegram_id"),

        department=selected_department,

        position=selected_position,

        passport=payload.get("passport", ""),

        lang=payload.get("lang", "ru"),

        cause=payload.get("cause", ""),

        platform=payload.get("platform", ""),

        full_name=payload.get("full_name", ""),

        company=selected_company,

        station=selected_station,

    )
    IntakeRequestHistory.objects.create(
        request=item,
        event=IntakeRequestHistory.Event.CREATED,
        changes={"Статус": {"old": "—", "new": item.get_status_display()}},
        to_status=item.status,
    )
    _auto_assign_request(item)

    message = "Ваша заявка принята. Администратор обработает ее в ближайшее время."
    telegram_notified = False
    if reply_via_bot:
        return JsonResponse({"ok": True, "id": item.id, "message": message, "telegram_notified": False})

    try:
        send_telegram_message(item.telegram_id, message)
        telegram_notified = True
    except Exception as exc:
        telegram_notified = False
        write_site_log(
            request,
            level=SiteLog.Level.ERROR,
            source="telegram",
            action="send_intake_response",
            message=str(exc),
            status_code=502,
            meta={"request_id": item.id, "telegram_id": item.telegram_id},
        )

    return JsonResponse({"ok": True, "id": item.id, "message": message, "telegram_notified": telegram_notified})





@csrf_exempt

@require_POST

def telegram_chat_incoming_api(request):

    if not _api_key_valid(request):

        return JsonResponse({"ok": False}, status=403)

    if request.content_type and request.content_type.startswith("multipart/"):
        payload = request.POST
    else:
        payload = json.loads(request.body.decode("utf-8") or "{}")

    kind = payload.get("message_type", AdminChatMessage.Kind.TEXT)
    valid_kinds = {choice.value for choice in AdminChatMessage.Kind}
    if kind not in valid_kinds:
        kind = AdminChatMessage.Kind.TEXT

    upload = request.FILES.get("attachment")
    thread = None
    if payload.get("thread_id"):
        thread = AdminChatThread.objects.filter(pk=payload.get("thread_id"), telegram_id=payload.get("telegram_id")).first()
    if thread is None:
        thread = _admin_chat_thread_for(
            payload.get("telegram_id"),
            full_name=payload.get("full_name", ""),
            username=payload.get("username", ""),
        )
    create_kwargs = {
        "telegram_id": payload.get("telegram_id"),
        "telegram_username": str(payload.get("username") or "").lstrip("@")[:64],
        "thread": thread,
        "full_name": payload.get("full_name", ""),
        "text": payload.get("text", ""),
        "kind": kind,
        "direction": AdminChatMessage.Direction.IN,
    }
    if upload:
        create_kwargs["media"] = upload
        create_kwargs["media_name"] = upload.name
    if kind == AdminChatMessage.Kind.LOCATION:
        create_kwargs["latitude"] = payload.get("latitude") or None
        create_kwargs["longitude"] = payload.get("longitude") or None

    msg = AdminChatMessage.objects.create(**create_kwargs)
    thread.updated_at = timezone.now()
    update_fields = ["updated_at"]
    if payload.get("full_name") and not thread.full_name:
        thread.full_name = payload.get("full_name")
        update_fields.append("full_name")
    if payload.get("username"):
        thread.telegram_username = str(payload.get("username")).lstrip("@")[:64]
        update_fields.append("telegram_username")
    thread.save(update_fields=update_fields)

    return JsonResponse({"ok": True, "id": msg.id})


@csrf_exempt
def telegram_chat_threads_api(request):
    if not _api_key_valid(request):
        return JsonResponse({"ok": False}, status=403)

    if request.method == "GET":
        telegram_id = request.GET.get("telegram_id")
        threads = AdminChatThread.objects.filter(telegram_id=telegram_id, status=AdminChatThread.Status.OPEN).order_by("-updated_at")
        return JsonResponse({
            "ok": True,
            "threads": [
                {"id": item.id, "title": item.title or item.full_name or f"Чат #{item.id}", "updated_at": item.updated_at.isoformat()}
                for item in threads[:10]
            ],
        })

    payload = request.POST or json.loads(request.body.decode("utf-8") or "{}")
    action = payload.get("action")
    telegram_id = payload.get("telegram_id")
    if action == "create":
        thread = AdminChatThread.objects.create(
            telegram_id=telegram_id,
            telegram_username=str(payload.get("username") or "").lstrip("@")[:64],
            full_name=payload.get("full_name", ""),
            title=payload.get("title", "") or "Чат с администратором",
        )
        return JsonResponse({"ok": True, "id": thread.id, "title": thread.title})
    if action == "close":
        thread = AdminChatThread.objects.filter(pk=payload.get("thread_id"), telegram_id=telegram_id).first()
        if thread:
            thread.status = AdminChatThread.Status.CLOSED
            thread.closed_at = timezone.now()
            thread.updated_at = timezone.now()
            thread.save(update_fields=["status", "closed_at", "updated_at"])
        return JsonResponse({"ok": True})
    return JsonResponse({"ok": False, "error": "unknown action"}, status=400)


@require_GET
def telegram_intake_summary_api(request):
    if not _api_key_valid(request):
        return JsonResponse({"ok": False}, status=403)

    telegram_id = request.GET.get("telegram_id")
    qs = IntakeRequest.objects.filter(telegram_id=telegram_id).order_by("-created_at")
    latest = qs.first()
    rows = [
        {
            "id": item.id,
            "date": timezone.localtime(item.created_at).strftime("%d.%m.%Y %H:%M"),
            "platform": item.platform,
            "status": item.get_status_display(),
            "full_name": item.full_name,
            "phone": item.phone,
            "company": item.company,
            "position": item.position,
        }
        for item in qs[:5]
    ]
    pending = [row for row in rows if IntakeRequest.objects.filter(pk=row["id"], status=IntakeRequest.Status.NEW).exists()]
    return JsonResponse({
        "ok": True,
        "latest": rows[0] if latest else None,
        "history": rows,
        "pending": pending,
    })





def _platform_fields(item):
    """Platform keys for directory APIs: the full list plus the first id for old clients."""
    ids = [platform.pk for platform in item.platform_list]
    return {"platform_id": ids[0] if ids else None, "platform_ids": ids}


@require_GET

def public_stations_api(request):
    items = Station.objects.filter(is_active=True).prefetch_related("platforms")
    platform = str(request.GET.get("platform") or "").strip()
    if platform:
        items = items.filter(Q(platforms__name=platform) | Q(platforms__code=platform)).distinct()
    if request.user.is_authenticated and not request.user.is_superuser:
        profile = getattr(request.user, "profile", None)
        branch_name = getattr(profile, "branch", "")
        organization_name = getattr(profile, "organization", "")
        if user_is_organization_manager(request.user):
            items = items.filter(branch__name=branch_name, organization__name=organization_name)
        elif user_is_branch_manager(request.user):
            items = items.filter(branch__name=branch_name)
        else:
            items = items.filter(allowed_users__user=request.user)
    language = request.GET.get("lang") or "ru"
    return JsonResponse({"results": [
        {"id": item.id, "name": item.name, "label": localize_directory_name(item.name, language), "code": item.code, **_platform_fields(item)}
        for item in items
    ]})





@require_GET

def public_positions_api(request):
    items = Position.objects.filter(is_active=True).prefetch_related("platforms")
    platform = str(request.GET.get("platform") or "").strip()
    if platform:
        items = items.filter(Q(platforms__name=platform) | Q(platforms__code=platform)).distinct()
    if request.user.is_authenticated and not request.user.is_superuser:
        profile = getattr(request.user, "profile", None)
        branch_name = getattr(profile, "branch", "")
        organization_name = getattr(profile, "organization", "")
        if user_is_organization_manager(request.user):
            items = items.filter(branch__name=branch_name, organization__name=organization_name)
        elif user_is_branch_manager(request.user):
            items = items.filter(branch__name=branch_name)
        elif profile and profile.positions_access_configured:
            items = items.filter(allowed_users__user=request.user)
    language = request.GET.get("lang") or "ru"
    return JsonResponse({"results": [
        {"id": item.id, "name": item.name, "label": localize_directory_name(item.name, language), **_platform_fields(item)}
        for item in items
    ]})



@require_GET

def public_platforms_api(request):
    language = request.GET.get("lang") or "ru"
    return JsonResponse({"results": [
        {"id": item.id, "name": item.name, "label": localize_directory_name(item.name, language), "code": item.code}
        for item in Platform.objects.filter(is_active=True)
    ]})



@require_GET

def public_web_platforms_api(request):

    results = [
        {
            "id": item.id,
            "name": item.name,
            "url": item.url,
            "image_url": item.display_image_url,
            "usage_count": item.usage_count,
            "favorite_count": item.favorite_count,
        }
        for item in WebPlatform.objects.filter(is_active=True).annotate(favorite_count=Count("favorites"))
    ]
    return JsonResponse({"results": results})





@require_GET

def public_subscription_channels_api(request):

    qs = BotSubscriptionChannel.objects.filter(is_active=True, is_required=True).values("name", "url", "telegram_chat_id")

    return JsonResponse({"results": list(qs)})


PUBLIC_DOCUMENT_SLUG = "security-policy"
PUBLIC_DOCUMENT_TITLE = "Ахборот хавфсизлиги сиёсати"


def _docx_to_html(uploaded_file):
    namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(uploaded_file) as archive:
        root = ET.fromstring(archive.read("word/document.xml"))
    body = root.find("w:body", namespace)
    parts = []
    for child in list(body or []):
        kind = child.tag.rsplit("}", 1)[-1]
        if kind == "p":
            text = "".join(node.text or "" for node in child.findall(".//w:t", namespace)).strip()
            if not text:
                continue
            style = child.find(".//w:pStyle", namespace)
            style_name = style.get(f"{{{namespace['w']}}}val", "") if style is not None else ""
            tag = "h2" if style_name.lower().startswith("heading") else "p"
            parts.append(f"<{tag}>{escape(text)}</{tag}>")
        elif kind == "tbl":
            rows = []
            for row in child.findall("./w:tr", namespace):
                cells = []
                for cell in row.findall("./w:tc", namespace):
                    text = " ".join(
                        "".join(node.text or "" for node in paragraph.findall(".//w:t", namespace)).strip()
                        for paragraph in cell.findall("./w:p", namespace)
                    ).strip()
                    cells.append(f"<td>{escape(text)}</td>")
                rows.append(f"<tr>{''.join(cells)}</tr>")
            parts.append(f"<div class=\"table-scroll\"><table>{''.join(rows)}</table></div>")
    return "".join(parts) or "<p>Документ не содержит распознаваемого текста.</p>"


def _document_navigation(embedded=False):
    suffix = "?embedded=1" if embedded else ""
    documents = [{"title": PUBLIC_DOCUMENT_TITLE, "url": f'{reverse("public_document_root")}{suffix}', "slug": "ax"}]
    documents.extend(
        {"title": item.title, "url": f'{reverse("public_document_short", args=[item.slug])}{suffix}', "slug": item.slug}
        for item in PublicDocument.objects.filter(is_published=True)
    )
    return documents


def _public_document_stats(document_slug):
    recent_cutoff = timezone.now() - timedelta(seconds=90)
    events = PublicDocumentEvent.objects.filter(document_slug=document_slug)
    return {
        "views": events.filter(kind=PublicDocumentEvent.Kind.VIEW).count(),
        "visitors": events.values("visitor_id").distinct().count(),
        "downloads": events.filter(kind=PublicDocumentEvent.Kind.DOWNLOAD).count(),
        "online": PublicDocumentSession.objects.filter(
            document_slug=document_slug, last_seen__gte=recent_cutoff
        ).count(),
    }


@ensure_csrf_cookie
@require_GET
def public_document_view(request, slug=""):
    """A public document page that intentionally does not require a forum account."""
    normalized_slug = (slug or "ax").strip("/")
    is_builtin = normalized_slug in {"", "ax", PUBLIC_DOCUMENT_SLUG, PUBLIC_DOCUMENT_TITLE}
    document = None if is_builtin else get_object_or_404(PublicDocument, slug=normalized_slug, is_published=True)
    document_slug = PUBLIC_DOCUMENT_SLUG if is_builtin else document.slug
    return render(
        request,
        "document_viewer.html",
        {
            "document_title": PUBLIC_DOCUMENT_TITLE if is_builtin else document.title,
            "document_data_url": "/static/documents/security-policy/document.json?v=2" if is_builtin else "",
            "document_html": "" if is_builtin else document.content_html,
            "document_download_url": "/static/documents/security-policy/policy-2026.docx" if is_builtin else document.source_file.url,
            "document_base_url": "/static/documents/security-policy/" if is_builtin else "/",
            "stats_url": reverse("public_document_stats_api", args=[document_slug]),
            "event_url": reverse("public_document_event_api", args=[document_slug]),
            "available_documents": _document_navigation(request.GET.get("embedded") == "1"),
            "can_import_documents": request.user.is_authenticated and request.user.is_superuser,
            "import_url": reverse("public_document_import"),
        },
    )


@login_required
@require_POST
def public_document_import(request):
    if not request.user.is_superuser:
        return JsonResponse({"detail": "Доступ запрещён"}, status=403)
    uploaded = request.FILES.get("document")
    title = request.POST.get("title", "").strip()
    requested_slug = request.POST.get("slug", "").strip().lower()
    if not uploaded or not title:
        messages.error(request, "Укажите название и выберите документ.")
        return redirect("public_document_root")
    if uploaded.size > 25 * 1024 * 1024:
        messages.error(request, "Размер документа не должен превышать 25 МБ.")
        return redirect("public_document_root")
    extension = Path(uploaded.name).suffix.lower()
    if extension not in {".docx", ".pdf", ".txt"}:
        messages.error(request, "Поддерживаются только DOCX, PDF и TXT.")
        return redirect("public_document_root")
    document_slug = slugify(requested_slug or title)[:120] or f"document-{uuid.uuid4().hex[:8]}"
    if document_slug in {"ax", PUBLIC_DOCUMENT_SLUG} or PublicDocument.objects.filter(slug=document_slug).exists():
        messages.error(request, "Такой короткий адрес уже используется.")
        return redirect("public_document_root")
    try:
        if extension == ".docx":
            content_html = _docx_to_html(uploaded)
        elif extension == ".txt":
            content_html = "".join(f"<p>{escape(line)}</p>" for line in uploaded.read().decode("utf-8-sig").splitlines() if line.strip())
        else:
            content_html = ""
        uploaded.seek(0)
        document = PublicDocument.objects.create(
            title=title,
            slug=document_slug,
            source_file=uploaded,
            file_type=extension.lstrip("."),
            content_html=content_html,
            created_by=request.user,
        )
        if extension == ".pdf":
            document.content_html = f'<iframe class="document-pdf" src="{escape(document.source_file.url)}" title="{escape(title)}"></iframe>'
            document.save(update_fields=["content_html"])
    except (OSError, UnicodeDecodeError, zipfile.BadZipFile, KeyError, ET.ParseError):
        messages.error(request, "Не удалось прочитать документ. Проверьте файл и повторите попытку.")
        return redirect("public_document_root")
    messages.success(request, "Документ успешно импортирован.")
    return redirect("public_document_short", slug=document.slug)


@require_GET
def public_document_stats_api(request, document_slug):
    return JsonResponse(_public_document_stats(document_slug))


@csrf_exempt
@require_POST
def public_document_event_api(request, document_slug):
    """Records anonymous public-page activity; no IP address or account data is stored."""
    try:
        payload = json.loads(request.body.decode("utf-8"))
        visitor_id = uuid.UUID(str(payload.get("visitor_id", "")))
        event_id = uuid.UUID(str(payload.get("event_id", "")))
    except (UnicodeDecodeError, ValueError, TypeError, json.JSONDecodeError):
        return JsonResponse({"detail": "Некорректные данные"}, status=400)

    origin = request.headers.get("Origin")
    expected_origin = f"{request.scheme}://{request.get_host()}"
    if origin and origin != expected_origin:
        return JsonResponse({"detail": "Недопустимый источник"}, status=403)

    kind = payload.get("kind")
    if kind not in {PublicDocumentEvent.Kind.VIEW, PublicDocumentEvent.Kind.DOWNLOAD, "presence"}:
        return JsonResponse({"detail": "Некорректное событие"}, status=400)

    now = timezone.now()
    PublicDocumentSession.objects.update_or_create(
        document_slug=document_slug,
        visitor_id=visitor_id,
        defaults={"last_seen": now},
    )
    if kind != "presence":
        PublicDocumentEvent.objects.get_or_create(
            event_id=event_id,
            defaults={
                "document_slug": document_slug,
                "visitor_id": visitor_id,
                "kind": kind,
            },
        )
    return JsonResponse(_public_document_stats(document_slug))


@ensure_csrf_cookie
def react_app_view(request, path=""):
    """Serve the exported Next.js app while Django keeps authentication and APIs."""
    first_segment = (request.path.strip("/").split("/") or [""])[0]
    if first_segment in SITE_LANGUAGES:
        target = f"/app/{path.strip('/')}" if path else "/app/"
        response = redirect(target)
        response.set_cookie(settings.LANGUAGE_COOKIE_NAME, first_segment, max_age=60 * 60 * 24 * 365)
        return response
    export_root = settings.BASE_DIR / "static" / "next"
    safe_parts = [part for part in path.strip("/").split("/") if part and part not in {".", ".."}]
    index_path = export_root.joinpath(*safe_parts, "index.html") if safe_parts else export_root / "index.html"
    if not index_path.exists():
        index_path = export_root / "index.html"
    if index_path.exists():
        return HttpResponse(index_path.read_text(encoding="utf-8"), content_type="text/html; charset=utf-8")
    return render(request, "react_app.html", {"react_path": path})


@ensure_csrf_cookie
def react_public_api(request):
    """Public data and validated request submission for the React landing page."""
    if request.method not in {"GET", "POST"}:
        return JsonResponse({"detail": "Method not allowed."}, status=405)
    payload = {}
    if request.method == "POST":
        try:
            payload = json.loads(request.body or "{}")
        except (TypeError, ValueError):
            return JsonResponse({"detail": "Invalid JSON."}, status=400)
    lang_code = (payload.get("lang") if payload else request.GET.get("lang")) or "ru"
    if lang_code not in SITE_LANGUAGES:
        lang_code = "ru"
    form = SiteIntakeForm(payload if request.method == "POST" else None, lang_code=lang_code, user=request.user)
    if request.method == "POST":
        if not form.is_valid():
            return JsonResponse({"ok": False, "errors": form.errors.get_json_data()}, status=400)
        data = form.cleaned_data
        item = IntakeRequest.objects.create(
            platform=data["platform"], cause=data["cause"], pnfl=data["pnfl"],
            company=data["company"], position=data["position"], full_name=data["full_name"],
            passport=data["passport"], phone=data["phone"], telegram_id=0, lang=lang_code,
            hrm_payload={"found": False, "message": "HRM integration disabled.", "raw": {"disabled": True}},
        )
        IntakeRequestHistory.objects.create(
            request=item,
            actor=request.user if request.user.is_authenticated else None,
            event=IntakeRequestHistory.Event.CREATED,
            changes={"Статус": {"old": "—", "new": item.get_status_display()}},
            to_status=item.status,
        )
        _auto_assign_request(item, actor=request.user if request.user.is_authenticated else None)
        write_site_log(
            request, source="site", action="site_intake_create",
            message=f"Created site intake request #{item.id}",
            meta={"request_id": item.id, "pnfl": data["pnfl"], "platform": data["platform"]},
        )
        return JsonResponse({"ok": True, "request_id": item.id, "message": form.texts["success"]})

    settings_obj = SiteSettings.load()
    web_platforms = [
        {"id": item.id, "name": item.name, "url": item.url, "image_url": item.display_image_url}
        for item in WebPlatform.objects.filter(is_active=True).order_by("sort_order", "name")
    ]
    today = timezone.localdate()
    today_requests = IntakeRequest.objects.filter(created_at__date=today)
    completed_today = IntakeRequest.objects.filter(status=IntakeRequest.Status.DONE, updated_at__date=today)
    completed_durations = [
        max(0, int((item.updated_at - item.created_at).total_seconds() // 60))
        for item in completed_today.only("created_at", "updated_at")
    ]
    return JsonResponse({
        "site": _react_site_payload(settings_obj),
        "language": lang_code,
        "texts": form.texts,
        "choices": {
            "platforms": [{"value": value, "label": label} for value, label in form.fields["platform"].choices],
            "companies": [{"value": value, "label": label} for value, label in form.fields["company"].choices],
            "positions": [{"value": value, "label": label} for value, label in form.fields["position"].choices],
        },
        "web_platforms": web_platforms,
        "public_stats": {
            "requests_today": today_requests.count(),
            "completed_today": len(completed_durations),
            "average_processing_minutes": round(sum(completed_durations) / len(completed_durations)) if completed_durations else None,
            "active_services": len(web_platforms),
        },
        "links": {
            "legacy_public": f"/{lang_code}/?legacy=1",
            "legacy_login": f"/{lang_code}/login/?legacy=1",
            "oneid": f"/{lang_code}/login/oneid/",
            "eimzo": f"/{lang_code}/login/eimzo/",
        },
    })


@require_GET
@ensure_csrf_cookie
def react_captcha_api(request):
    """Create a short-lived, one-use arithmetic challenge for React login."""
    return JsonResponse({"question": _issue_login_captcha(request)})


@require_POST
@ensure_csrf_cookie
def react_login_api(request):
    """Authenticate the React login page using Django's standard login form."""
    try:
        payload = json.loads(request.body or "{}")
    except (TypeError, ValueError):
        return JsonResponse({"detail": "Invalid JSON."}, status=400)
    username = str(payload.get("username") or "").strip()
    locked, remaining = is_locked("login", request, username)
    if locked:
        write_site_log(request, level=SiteLog.Level.SECURITY, source="auth", action="login_locked", message=f"Locked React login: {username}")
        return JsonResponse({"ok": False, "error_code": "login_locked", "retry_after": remaining}, status=429)
    captcha_answer = str(payload.pop("captcha_answer", "")).strip()
    captcha_valid = _consume_login_captcha(request, captcha_answer)
    if not captcha_valid:
        return JsonResponse(
            {
                "ok": False,
                "error_code": "captcha_invalid",
                "captcha_refresh": True,
            },
            status=400,
        )
    form = LoginForm(request, data=payload)
    if not form.is_valid():
        record_failure("login", request, username)
        write_site_log(request, level=SiteLog.Level.SECURITY, source="auth", action="login_failed", message=f"Failed React login: {username}")
        return JsonResponse(
            {
                "ok": False,
                "errors": form.errors.get_json_data(),
                "captcha_refresh": True,
            },
            status=400,
        )
    auth_login(request, form.get_user())
    register_login_device(request, form.get_user())
    clear_failures("login", request, username)
    if form.cleaned_data.get("remember_me"):
        request.session.set_expiry(getattr(settings, "REMEMBER_ME_COOKIE_AGE", 60 * 60 * 24 * 30))
    else:
        request.session.set_expiry(getattr(settings, "SESSION_COOKIE_AGE", 3600))
    write_site_log(request, source="site", action="login", message=f"React login: {form.get_user().username}")
    return JsonResponse({
        "ok": True,
        "redirect": reverse("react_app_global"),
    })


def _password_reset_token_hash(token):
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def _phone_digits(value):
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[-9:] if len(digits) >= 9 else digits


def _telegram_bot_username():
    configured = settings.TELEGRAM_BOT_USERNAME
    if configured:
        return configured
    token = ApiConfiguration.load().telegram_bot_token or settings.TELEGRAM_BOT_TOKEN
    if not token:
        return ""
    try:
        response = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=5)
        if response.ok:
            return str((response.json().get("result") or {}).get("username") or "").strip()
    except (requests.RequestException, ValueError):
        pass
    return ""


@require_POST
def react_password_reset_request_api(request):
    """Create a short-lived Telegram deep link for an account already linked to Telegram."""
    try:
        payload = json.loads(request.body or "{}")
    except (TypeError, ValueError):
        return JsonResponse({"detail": "Invalid JSON."}, status=400)
    username = str(payload.get("username") or "").strip()
    if not username:
        return JsonResponse({"detail": "Введите логин."}, status=400)
    allowed, retry_after = consume_rate_limit("password_reset", request, username, limit=3, window_minutes=15)
    if not allowed:
        write_site_log(request, level=SiteLog.Level.SECURITY, source="auth", action="password_reset_limited", message=f"Password reset limited: {username}")
        return JsonResponse({"detail": "Слишком много запросов. Повторите через 15 минут.", "retry_after": retry_after}, status=429)
    bot_username = _telegram_bot_username()
    if not bot_username:
        return JsonResponse({"detail": "Восстановление через Telegram пока не настроено."}, status=503)
    user = User.objects.filter(username__iexact=username, is_active=True).first()
    linked_telegram_id = None
    if user:
        profile_obj = getattr(user, "profile", None)
        if profile_obj and profile_obj.telegram_id and profile_obj.telegram_verified_at:
            linked_telegram_id = profile_obj.telegram_id
    if not user or not linked_telegram_id:
        return JsonResponse(
            {"detail": "Для этого логина не найден привязанный Telegram-аккаунт."},
            status=400,
        )
    TelegramPasswordReset.objects.filter(
        user=user, used_at__isnull=True, expires_at__gt=timezone.now()
    ).update(expires_at=timezone.now())
    token = secrets.token_urlsafe(32)
    TelegramPasswordReset.objects.create(
        user=user,
        token_hash=_password_reset_token_hash(token),
        telegram_id=linked_telegram_id,
        expires_at=timezone.now() + timedelta(minutes=10),
    )
    return JsonResponse({
        "ok": True,
        "deep_link": f"https://t.me/{bot_username}?start=reset_{token}",
        "detail": "Откройте Telegram, чтобы получить новый пароль.",
    })


@require_POST
def react_password_reset_email_api(request):
    """Issue a temporary password through the account email without revealing account existence."""
    try:
        payload = json.loads(request.body or "{}")
    except (TypeError, ValueError):
        return JsonResponse({"detail": "Invalid JSON."}, status=400)
    username = str(payload.get("username") or "").strip()
    if not username:
        return JsonResponse({"detail": "Введите логин."}, status=400)
    allowed, retry_after = consume_rate_limit("password_reset_email", request, username, limit=3, window_minutes=15)
    if not allowed:
        return JsonResponse({"detail": "Слишком много запросов. Повторите через 15 минут.", "retry_after": retry_after}, status=429)
    user = User.objects.filter(username__iexact=username, is_active=True).exclude(email="").first()
    if user:
        # The password is NOT changed here: anyone can call this endpoint with a
        # known login. The owner confirms the reset through a one-time link.
        confirm_url = request.build_absolute_uri(reverse("password_reset_confirm", kwargs={
            "uidb64": urlsafe_base64_encode(force_bytes(user.pk)),
            "token": default_token_generator.make_token(user),
        }))
        minutes = max(1, int(getattr(settings, "PASSWORD_RESET_TIMEOUT", 3600)) // 60)
        send_mail(
            "Восстановление пароля MTU FORUM",
            f"Логин: {user.username}\n\n"
            f"Чтобы получить временный пароль, откройте ссылку (действует {minutes} мин.):\n{confirm_url}\n\n"
            "Если вы не запрашивали восстановление, просто проигнорируйте это письмо — пароль не изменится.",
            None,
            [user.email],
            fail_silently=True,
        )
        write_site_log(request, source="email", action="password_reset_requested", message=f"Email password reset link sent: {user.username}")
    return JsonResponse({
        "ok": True,
        "detail": "Если к аккаунту привязана почта, на неё отправлена ссылка для восстановления пароля.",
    })


def password_reset_confirm_view(request, uidb64, token):
    """Issue a temporary password once the owner opens the emailed one-time link."""
    user = None
    try:
        user = User.objects.filter(pk=int(urlsafe_base64_decode(uidb64).decode()), is_active=True).first()
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError):
        user = None
    valid = bool(user and default_token_generator.check_token(user, token))
    context = {"valid": valid, "new_password": "", "reset_username": user.username if valid else ""}
    if valid and request.method == "POST":
        password = generate_password()
        with transaction.atomic():
            archive_current_password(user)
            user.set_password(password)
            user.save(update_fields=["password"])
            mark_temporary_password(user)
        _terminate_user_sessions(user)
        write_site_log(request, level=SiteLog.Level.SECURITY, source="email", action="password_reset", message=f"Email password reset: {user.username}")
        context["new_password"] = password
    response = render(request, "password_reset_confirm.html", context, status=200 if valid else 400)
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


@csrf_exempt
@require_POST
def telegram_password_reset_complete_api(request):
    """Redeem a password-reset token from the trusted Telegram bot backend."""
    if not _api_key_valid(request):
        return JsonResponse({"ok": False, "message": "Unauthorized"}, status=401)
    try:
        payload = json.loads(request.body or "{}")
        telegram_id = int(payload.get("telegram_id"))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "message": "Invalid request"}, status=400)
    token = str(payload.get("token") or "").strip()
    reset = (
        TelegramPasswordReset.objects.select_related("user")
        .filter(
            token_hash=_password_reset_token_hash(token),
            telegram_id=telegram_id,
            used_at__isnull=True,
            expires_at__gt=timezone.now(),
            user__is_active=True,
        )
        .first()
    )
    if not reset:
        return JsonResponse({"ok": False, "message": "Ссылка недействительна или истекла."}, status=400)
    password = generate_password()
    with transaction.atomic():
        archive_current_password(reset.user)
        reset.user.set_password(password)
        reset.user.save(update_fields=["password"])
        mark_temporary_password(reset.user)
        reset.used_at = timezone.now()
        reset.save(update_fields=["used_at"])
    write_site_log(
        None,
        source="telegram",
        action="password_reset",
        message=f"Telegram password reset: {reset.user.username}",
        meta={"user_id": reset.user_id, "telegram_id": telegram_id},
    )
    return JsonResponse({
        "ok": True,
        "username": reset.user.username,
        "password": password,
        "temporary_password_days": 15,
        "message": "После входа смените пароль. Временный пароль действует 15 дней.",
    })


@csrf_exempt
@require_POST
def telegram_profile_link_complete_api(request):
    if not _api_key_valid(request):
        return JsonResponse({"ok": False, "message": "Unauthorized"}, status=401)
    try:
        payload = json.loads(request.body or "{}")
        telegram_id = int(payload.get("telegram_id"))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "message": "Некорректный запрос."}, status=400)
    token = str(payload.get("token") or "").strip()
    phone = str(payload.get("phone") or "").strip()
    link = (
        TelegramAccountLink.objects.select_related("user", "user__profile")
        .filter(
            token_hash=_password_reset_token_hash(token),
            used_at__isnull=True,
            expires_at__gt=timezone.now(),
            user__is_active=True,
        )
        .first()
    )
    if not link:
        return JsonResponse({"ok": False, "message": "Ссылка недействительна или истекла."}, status=400)
    profile_obj, _ = UserProfile.objects.get_or_create(user=link.user)
    if not _phone_digits(profile_obj.phone) or _phone_digits(profile_obj.phone) != _phone_digits(phone):
        return JsonResponse({
            "ok": False,
            "message": "Номер Telegram не совпадает с номером в профиле. Обновите номер профиля и повторите привязку.",
        }, status=400)
    conflict = UserProfile.objects.filter(telegram_id=telegram_id).exclude(pk=profile_obj.pk).exists()
    if conflict:
        return JsonResponse({"ok": False, "message": "Этот Telegram уже привязан к другому профилю."}, status=409)
    with transaction.atomic():
        profile_obj.telegram_id = telegram_id
        profile_obj.telegram_username = str(payload.get("username") or "").strip().lstrip("@")[:64]
        profile_obj.telegram_phone = phone[:32]
        profile_obj.telegram_verified_at = timezone.now()
        profile_obj.save(update_fields=[
            "telegram_id", "telegram_username", "telegram_phone", "telegram_verified_at", "updated_at"
        ])
        link.used_at = timezone.now()
        link.save(update_fields=["used_at"])
    write_site_log(
        None,
        source="telegram",
        action="telegram_profile_link",
        message=f"Telegram linked: {link.user.username}",
        meta={"user_id": link.user_id, "telegram_id": telegram_id},
    )
    return JsonResponse({"ok": True, "username": link.user.username})


def _react_dashboard_payload(user):
    can_requests = user_can_requests(user)
    can_chats = user_can_chats(user)
    visible_requests = _intake_requests_for_user(user)
    activity = _request_activity_series(visible_requests, can_requests)
    allowed_platform_values = _allowed_intake_platform_values(user)
    allowed_company_values = _allowed_intake_company_values(user)
    deleted_by_platform = defaultdict(int)
    platform_rows = []

    if can_requests:
        for meta in SiteLog.objects.filter(action="request_delete").values_list("meta", flat=True):
            if not isinstance(meta, dict):
                continue
            platform_value = meta.get("platform") or ""
            company_value = meta.get("company") or ""
            if (
                (allowed_platform_values is None or platform_value in allowed_platform_values)
                and (allowed_company_values is None or company_value in allowed_company_values)
            ):
                deleted_by_platform[platform_value] += 1

        counts = defaultdict(lambda: {"total": 0, "done": 0, "blocked": 0})
        for row in visible_requests.values("platform", "status").annotate(total=Count("id")):
            platform_name = row["platform"] or ""
            counts[platform_name]["total"] += row["total"]
            if row["status"] == IntakeRequest.Status.DONE:
                counts[platform_name]["done"] += row["total"]
            elif row["status"] == IntakeRequest.Status.BLOCKED:
                counts[platform_name]["blocked"] += row["total"]

        for platform in _intake_platforms_for_user(user):
            aliases = [platform.name] + ([platform.code] if platform.code and platform.code != platform.name else [])
            platform_rows.append({
                "name": platform.name,
                "total": sum(counts[value]["total"] for value in aliases),
                "done": sum(counts[value]["done"] for value in aliases),
                "blocked": sum(counts[value]["blocked"] for value in aliases),
                "deleted": sum(deleted_by_platform[value] for value in aliases),
            })

    favorite_ids = set(WebPlatformFavorite.objects.filter(user=user).values_list("platform_id", flat=True))
    web_platforms = [
        {
            "id": item.id,
            "name": item.name,
            "open_url": str(reverse_lazy("open_web_platform", kwargs={"pk": item.pk})),
            "image_url": item.display_image_url,
            "favorite": item.id in favorite_ids,
            "uses": item.usage_count,
        }
        for item in WebPlatform.objects.filter(is_active=True).annotate(favorite_count=Count("favorites"))
    ]
    completed_durations = [
        max(0, (updated_at - created_at).total_seconds())
        for created_at, updated_at in visible_requests.filter(status=IntakeRequest.Status.DONE).values_list(
            "created_at", "updated_at"
        )
        if created_at and updated_at
    ] if can_requests else []
    average_processing_seconds = round(sum(completed_durations) / len(completed_durations)) if completed_durations else 0
    online_queryset = UserPresence.objects.filter(
        user__is_active=True,
        last_seen_at__gte=timezone.now() - timedelta(seconds=70),
    ).select_related("user", "user__profile").order_by("-last_seen_at")
    online_users = []
    for presence in online_queryset[:6]:
        online_user = presence.user
        online_profile = getattr(online_user, "profile", None)
        avatar_url = ""
        if online_profile:
            if online_profile.avatar:
                avatar_url = online_profile.avatar.url
            elif online_profile.hrm_photo:
                avatar_url = str(online_profile.hrm_photo)
        display_name = online_user.get_full_name().strip() or online_user.username
        initials = "".join(part[:1] for part in display_name.split()[:2]).upper() or "U"
        online_users.append({
            "id": online_user.id,
            "name": display_name,
            "avatar_url": avatar_url,
            "initials": initials,
        })
    now = timezone.now()
    active_sla = visible_requests.exclude(status=IntakeRequest.Status.DONE).filter(sla_due_at__isnull=False) if can_requests else IntakeRequest.objects.none()
    sla_items = []
    for sla_item in active_sla.select_related("assignee").order_by("sla_due_at")[:5]:
        remaining_seconds = int((sla_item.sla_due_at - now).total_seconds())
        sla_items.append({
            "id": sla_item.pk,
            "title": sla_item.cause or sla_item.platform or sla_item.full_name or f"Заявка #{sla_item.pk}",
            "company": sla_item.company,
            "assignee": (sla_item.assignee.get_full_name() or sla_item.assignee.username) if sla_item.assignee else "",
            "due_at": timezone.localtime(sla_item.sla_due_at).isoformat(),
            "remaining_seconds": remaining_seconds,
            "overdue": remaining_seconds < 0,
            "edit_url": reverse("react_app_global_path", kwargs={"path": f"requests/{sla_item.pk}/edit"}),
        })
    return {
        "stats": {
            "new": visible_requests.filter(status=IntakeRequest.Status.NEW).count() if can_requests else 0,
            "done": visible_requests.filter(status=IntakeRequest.Status.DONE).count() if can_requests else 0,
            "blocked": visible_requests.filter(status=IntakeRequest.Status.BLOCKED).count() if can_requests else 0,
            "chats": AdminChatMessage.objects.filter(direction=AdminChatMessage.Direction.IN, is_read=False).count() if can_chats else 0,
            "today": visible_requests.filter(created_at__date=timezone.localdate()).count() if can_requests else 0,
            "average_processing_seconds": average_processing_seconds,
            "online": online_queryset.count(),
        },
        "online_users": online_users,
        "sla": {
            "overdue": active_sla.filter(sla_due_at__lt=now).count(),
            "due_soon": active_sla.filter(sla_due_at__gte=now, sla_due_at__lte=now + timedelta(hours=24)).count(),
            "items": sla_items,
        },
        "platforms": platform_rows,
        "web_platforms": web_platforms,
        "activity": activity,
    }


def _latin_uz_to_cyrillic(text):
    return latin_to_cyrillic(text)


def _translate_quote_text(text, language):
    if language == "en" or not text:
        return text
    target = "ru" if language == "ru" else "uz"
    cache_key = f"quote-translation:v2:{target}:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"
    translated = cache.get(cache_key)
    if not translated:
        try:
            response = requests.get(
                "https://api.mymemory.translated.net/get",
                params={"q": text[:480], "langpair": f"en|{target}"},
                timeout=6,
            )
            response.raise_for_status()
            translated = str(response.json().get("responseData", {}).get("translatedText") or "").strip()
            if not translated:
                raise ValueError("Translation service returned an empty result.")
            translated = unescape(unescape(translated))
            if translated.casefold() == text.casefold():
                raise ValueError("Translation service returned the source text unchanged.")
            cache.set(cache_key, translated, 60 * 60 * 24 * 30)
        except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
            # Never show the English source on a localized dashboard. The API
            # response will fall back to the built-in quote for that language.
            raise ValueError("Quote translation is unavailable.") from exc
    translated = unescape(unescape(translated))
    if language == "uz-cyrl":
        return _latin_uz_to_cyrillic(translated)
    return latin_to_new_latin(translated) if language == UZ_NEW else translated


@require_GET
def public_weather_api(request):
    """Current weather of the site's city for the card above the menu (also shown on the sign-in page)."""
    return JsonResponse(current_weather() or {})


@require_GET
def public_weather_forecast_api(request):
    """The weather window: now, the next 24 hours and 10 days."""
    return JsonResponse(weather_forecast() or {"current": None, "hours": [], "days": []})


@require_GET
@login_required
def react_quote_api(request):
    language = request.GET.get("lang") or "ru"
    if language not in SITE_LANGUAGES:
        language = "ru"
    # Every quote is one record with all languages; show those translated into this one.
    localized_quotes = [
        (quote.pk, *quote.localized(language)) for quote in DashboardQuote.objects.filter(is_active=True)
    ]
    localized_quotes = [row for row in localized_quotes if row[1]]
    last_quote_id = request.session.get(f"dashboard_quote_{language}")
    if last_quote_id and len(localized_quotes) > 1:
        localized_quotes = [row for row in localized_quotes if row[0] != last_quote_id]
    if localized_quotes:
        quote_id, quote_text, quote_author = secrets.choice(localized_quotes)
        request.session[f"dashboard_quote_{language}"] = quote_id
        return JsonResponse({
            "ok": True,
            "quote": {"text": quote_text, "author": quote_author or "MTU FORUM"},
            "source": "Dashboard quotes",
        })
    connection = ExternalApiConnection.objects.filter(
        Q(name__iexact="API Ninjas Quotes") | Q(base_url__icontains="api.api-ninjas.com")
    ).filter(is_active=True).first()
    api_key = settings.API_NINJAS_API_KEY or (connection.api_key if connection else "")
    if not api_key:
        return JsonResponse({"ok": False, "configured": False, "fallback": True})
    endpoint = (connection.base_url if connection and connection.base_url else "https://api.api-ninjas.com/v2/randomquotes")
    try:
        response = requests.get(
            endpoint,
            params={"categories": "wisdom"},
            headers={(connection.auth_header if connection else "X-Api-Key"): api_key},
            timeout=min(connection.timeout_seconds if connection else 8, 15),
        )
        response.raise_for_status()
        rows = response.json()
        item = rows[0] if isinstance(rows, list) and rows else {}
        original = unescape(unescape(str(item.get("quote") or "").strip()))
        author = unescape(unescape(str(item.get("author") or "").strip())) or "Unknown"
        if not original:
            raise ValueError("Quotes API returned an empty result.")
        localized_text = _translate_quote_text(original, language)
        localized_author = author
        return JsonResponse({
            "ok": True,
            "quote": {"text": localized_text, "author": localized_author},
            "source": "API Ninjas",
        })
    except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
        write_site_log(request, level=SiteLog.Level.WARNING, source="api", action="quotes_api_error", message=str(exc)[:500])
        return JsonResponse({"ok": False, "configured": True, "fallback": True})


@require_GET
@login_required
def react_global_search_api(request):
    query = (request.GET.get("q") or "").strip()
    if len(query) < 2:
        return JsonResponse({"query": query, "results": []})

    results = []
    if user_can_requests(request.user):
        request_rows = _intake_requests_for_user(request.user).filter(
            Q(full_name__icontains=query)
            | Q(pnfl__icontains=query)
            | Q(passport__icontains=query)
            | Q(phone__icontains=query)
            | Q(company__icontains=query)
            | Q(platform__icontains=query)
            | Q(cause__icontains=query)
        ).order_by("-created_at")[:6]
        results.extend({
            "id": f"request-{item.pk}",
            "type": "request",
            "title": item.full_name or item.platform or f"Заявка #{item.pk}",
            "subtitle": " · ".join(value for value in [item.platform, item.company, item.get_status_display()] if value),
            "url": reverse("react_app_global_path", kwargs={"path": f"requests/{item.pk}/edit"}),
        } for item in request_rows)

    if user_can_manage_people(request.user):
        user_rows = _scope_users_for_actor(User.objects.all(), request.user).filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
            | Q(profile__phone__icontains=query)
            | Q(profile__pnfl__icontains=query)
        ).distinct().order_by("username")[:6]
        results.extend({
            "id": f"user-{item.pk}",
            "type": "user",
            "title": item.get_full_name().strip() or item.username,
            "subtitle": f"@{item.username}",
            "url": reverse("react_app_global_path", kwargs={"path": "modules/users"}),
        } for item in user_rows)

    document_rows = PublicDocument.objects.filter(is_published=True).filter(
        Q(title__icontains=query) | Q(slug__icontains=query)
    ).order_by("-updated_at")[:6]
    results.extend({
        "id": f"document-{item.pk}",
        "type": "document",
        "title": item.title,
        "subtitle": item.file_type.upper(),
        "url": reverse("public_document_short", kwargs={"slug": item.slug}),
    } for item in document_rows)

    platform_rows = WebPlatform.objects.filter(is_active=True, name__icontains=query).order_by("sort_order", "name")[:6]
    favorite_ids = set(WebPlatformFavorite.objects.filter(user=request.user).values_list("platform_id", flat=True))
    results.extend({
        "id": f"platform-{item.pk}",
        "type": "platform",
        "title": item.name,
        "subtitle": "WEB",
        "url": reverse("open_web_platform", kwargs={"pk": item.pk}),
        "favorite": item.pk in favorite_ids,
    } for item in platform_rows)
    return JsonResponse({"query": query, "results": results[:18]})


@require_POST
@login_required
def react_platform_favorite_api(request, pk):
    platform = get_object_or_404(WebPlatform, pk=pk, is_active=True)
    favorite = WebPlatformFavorite.objects.filter(user=request.user, platform=platform).first()
    if favorite:
        favorite.delete()
        enabled = False
    else:
        WebPlatformFavorite.objects.create(user=request.user, platform=platform)
        enabled = True
    return JsonResponse({"ok": True, "id": platform.pk, "favorite": enabled})


def _react_site_payload(settings_obj):
    return {
        "name": settings_obj.site_name or "MTU FORUM",
        "description": settings_obj.site_description or "",
        "logo_url": settings_obj.site_logo.url if settings_obj.site_logo else "",
        "favicon_url": settings_obj.site_favicon.url if settings_obj.site_favicon else "",
        "image_url": settings_obj.site_image.url if settings_obj.site_image else "",
    }


@require_GET
def react_bootstrap_api(request):
    if not request.user.is_authenticated:
        return JsonResponse({"detail": "Authentication required.", "login_url": "/app/login/"}, status=401)
    user = request.user
    profile = getattr(user, "profile", None)
    settings_obj = SiteSettings.load()
    permissions = {
        "dashboard": user_can_dashboard(user),
        "requests": user_can_requests(user),
        "directories": user_can_manage_organizations(user),
        "messages": user_can_messages(user),
        "chats": user_can_chats(user),
        "tasks": user_can_tasks(user),
        "users": user_can_manage_people(user),
        "managers": user_can_manage_manager_accounts(user),
        "logs": user_can_logs(user),
        "api_settings": user_can_api_settings(user),
        "site_settings": user_can_site_settings(user),
        "programmers": user_can_programmers(user),
    }
    legacy_links = {
        "profile": reverse("profile"),
        "logout": reverse("logout"),
        "documents": reverse("public_document_root"),
    }
    optional_links = {
        "messages": (permissions["messages"], "internal_messages"),
        "chats": (permissions["chats"], "admin_chat_list"),
        "tasks": (permissions["tasks"], "developer_tasks"),
        "users": (permissions["users"], "users"),
        "managers": (permissions["managers"], "manager_accounts"),
        "logs": (permissions["logs"], "site_logs"),
        "settings": (permissions["directories"], "settings"),
        "api_settings": (permissions["api_settings"], "api_settings"),
        "site_settings": (permissions["site_settings"], "site_settings"),
        "programmers": (permissions["programmers"], "programmers"),
    }
    for key, (allowed, route_name) in optional_links.items():
        if allowed:
            legacy_links[key] = reverse(route_name)

    recent_notifications = RequestNotification.objects.filter(recipient=user).select_related("request")[:8]
    return JsonResponse({
        "site": _react_site_payload(settings_obj),
        "language": getattr(request, "LANGUAGE_CODE", "ru"),
        "page_title": "MTU FORUM",
        "user": {
            "username": user.username,
            "first_name": user.first_name,
            "initial": (user.first_name or user.username or "U")[:1].upper(),
            "role": "Суперадминистратор" if user.is_superuser else "Пользователь",
            "is_superuser": user.is_superuser,
            "is_branch_manager": user_is_branch_manager(user),
            "is_organization_manager": user_is_organization_manager(user),
            "branch": getattr(profile, "branch", "") if profile else "",
            "organization": getattr(profile, "organization", "") if profile else "",
        },
        "permissions": permissions,
        "legacy_links": legacy_links,
        "version_links": {
            "old": _merge_query(reverse("dashboard"), {"legacy": "1"}),
            "new": reverse("react_app_global"),
        },
        "legacy_directories": reverse("settings"),
        "dashboard": _react_dashboard_payload(user),
        "notifications": {
            "unread": RequestNotification.objects.filter(recipient=user, is_read=False).count(),
            "items": [
                {
                    "id": item.pk,
                    "kind": item.kind,
                    "title": item.title,
                    "message": item.message,
                    "is_read": item.is_read,
                    "created_at": timezone.localtime(item.created_at).isoformat(),
                    "url": reverse("react_app_global_path", kwargs={"path": f"requests/{item.request_id}/edit"}),
                }
                for item in recent_notifications
            ],
        },
    })


@login_required
def request_notifications_api(request):
    if request.method == "POST":
        try:
            payload = json.loads(request.body or "{}")
        except json.JSONDecodeError:
            return JsonResponse({"detail": "Invalid JSON."}, status=400)
        queryset = RequestNotification.objects.filter(recipient=request.user, is_read=False)
        notification_id = payload.get("id")
        if notification_id:
            queryset = queryset.filter(pk=notification_id)
        queryset.update(is_read=True)
    items = RequestNotification.objects.filter(recipient=request.user).select_related("request")[:12]
    return JsonResponse({
        "unread": RequestNotification.objects.filter(recipient=request.user, is_read=False).count(),
        "items": [
            {
                "id": item.pk,
                "kind": item.kind,
                "title": item.title,
                "message": item.message,
                "is_read": item.is_read,
                "created_at": timezone.localtime(item.created_at).isoformat(),
                "url": reverse("react_app_global_path", kwargs={"path": f"requests/{item.request_id}/edit"}),
            }
            for item in items
        ],
    })


@login_required
@user_passes_test(user_can_manage_organizations)
@require_GET
def react_directory_api(request, section):
    if section not in {"stations", "positions"}:
        return JsonResponse({"error": "unknown directory"}, status=404)
    model = Station if section == "stations" else Position
    rows = _scope_branch_directory_for_actor(
        model.objects.select_related("branch", "organization").prefetch_related("platforms"),
        request.user,
    )
    branches = Branch.objects.all()
    if user_is_branch_manager(request.user) or user_is_organization_manager(request.user):
        branch_name = _actor_branch_name(request.user)
        branches = branches.filter(name=branch_name) if branch_name else branches.none()
    organizations = _scope_organizations_for_actor(
        Organization.objects.select_related("branch"),
        request.user,
    )
    language = request.GET.get("lang") or "ru"
    return JsonResponse({
        "rows": [
            {
                "id": item.id,
                "name": item.name,
                "display_name": localize_directory_name(item.name, language),
                "code": getattr(item, "code", ""),
                "platform_id": item.platform_list[0].pk if item.platform_list else "",
                "platform_ids": [platform.pk for platform in item.platform_list],
                "platform_name": ", ".join(localize_directory_name(platform.name, language) for platform in item.platform_list),
                "branch_id": item.branch_id or "",
                "branch_name": localize_directory_name(item.branch.name, language) if item.branch else "",
                "organization_id": item.organization_id or "",
                "organization_name": localize_directory_name(item.organization.name, language) if item.organization else "",
                "sort_order": item.sort_order,
                "is_active": item.is_active,
            }
            for item in rows[:1000]
        ],
        "branches": [{"id": item.id, "name": localize_directory_name(item.name, language)} for item in branches],
        "platforms": [{"id": item.id, "name": localize_directory_name(item.name, language)} for item in Platform.objects.order_by("sort_order", "name")],
        "organizations": [
            {"id": item.id, "name": localize_directory_name(item.name, language), "branch_id": item.branch_id, "branch_name": localize_directory_name(item.branch.name, language)}
            for item in organizations
        ],
        "post_url": reverse("settings_section", kwargs={"section": section}),
    })





@require_GET

def mobile_config_api(request):

    config = ApiConfiguration.load()

    if not config.mobile_app_enabled:

        return JsonResponse({"ok": False, "error": "mobile app disabled"}, status=403)

    supplied_mobile_key = request.headers.get("X-MOBILE-API-KEY", "")
    if not config.mobile_api_key or not secrets.compare_digest(
        supplied_mobile_key.encode("utf-8"), config.mobile_api_key.encode("utf-8")
    ):

        return JsonResponse({"ok": False, "error": "invalid mobile api key"}, status=403)

    return JsonResponse({

        "ok": True,

        "app_name": config.mobile_app_name,

        "site_base_url": config.site_base_url,

        "stations_url": "/api/public/stations/",

        "positions_url": "/api/public/positions/",

        "platforms_url": "/api/public/platforms/",

        "web_platforms_url": "/api/public/web-platforms/",

    })
