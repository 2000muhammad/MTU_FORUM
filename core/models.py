from datetime import timedelta

from django.contrib.auth.models import User

from django.db import models

from django.utils import timezone
from django.utils.text import slugify


def default_request_sla_due_at():
    return timezone.now() + timedelta(hours=24)


def _make_unique_code(instance, name, max_length=32, queryset=None):
    """Generate a stable readable code and avoid collisions in its directory."""
    queryset = queryset if queryset is not None else instance.__class__.objects.all()
    base = slugify(name or "", allow_unicode=True).replace("-", "_") or "item"
    base = base[:max_length]
    candidate = base
    counter = 2
    if instance.pk:
        queryset = queryset.exclude(pk=instance.pk)
    while queryset.filter(code=candidate).exists():
        suffix = f"_{counter}"
        candidate = f"{base[:max_length - len(suffix)]}{suffix}"
        counter += 1
    return candidate


class AutomaticCodeMixin:
    code_max_length = 32

    def code_queryset(self):
        return self.__class__.objects.all()

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = _make_unique_code(
                self,
                self.name,
                max_length=self.code_max_length,
                queryset=self.code_queryset(),
            )
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {"code"}
        super().save(*args, **kwargs)





class Station(AutomaticCodeMixin, models.Model):
    # One record can serve several platforms instead of being duplicated per platform.
    platforms = models.ManyToManyField("Platform", blank=True, related_name="stations")
    branch = models.ForeignKey("Branch", null=True, blank=True, on_delete=models.PROTECT, related_name="stations")
    organization = models.ForeignKey("Organization", null=True, blank=True, on_delete=models.PROTECT, related_name="stations")
    name = models.CharField(max_length=180)

    code = models.CharField(max_length=32, blank=True)

    is_active = models.BooleanField(default=True)

    sort_order = models.PositiveIntegerField(default=0)



    class Meta:
        ordering = ["branch__sort_order", "branch__name", "sort_order", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["branch", "organization", "name"],
                name="unique_station_branch_org_name",
            )
        ]



    @property
    def platform_list(self):
        """Platforms of this record; uses the prefetch cache when there is one."""
        return list(self.platforms.all())

    @property
    def platform_names(self):
        return ", ".join(platform.name for platform in self.platform_list)

    @property
    def platform_ids_csv(self):
        return ",".join(str(platform.pk) for platform in self.platform_list)

    def __str__(self):

        return self.name





class Position(models.Model):
    # One record can serve several platforms instead of being duplicated per platform.
    platforms = models.ManyToManyField("Platform", blank=True, related_name="positions")
    branch = models.ForeignKey("Branch", null=True, blank=True, on_delete=models.PROTECT, related_name="positions")
    organization = models.ForeignKey("Organization", null=True, blank=True, on_delete=models.PROTECT, related_name="positions")
    name = models.CharField(max_length=180)

    is_active = models.BooleanField(default=True)

    sort_order = models.PositiveIntegerField(default=0)



    class Meta:
        ordering = ["branch__sort_order", "branch__name", "sort_order", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["branch", "organization", "name"],
                name="unique_position_branch_org_name",
            )
        ]



    @property
    def platform_list(self):
        """Platforms of this record; uses the prefetch cache when there is one."""
        return list(self.platforms.all())

    @property
    def platform_names(self):
        return ", ".join(platform.name for platform in self.platform_list)

    @property
    def platform_ids_csv(self):
        return ",".join(str(platform.pk) for platform in self.platform_list)

    def __str__(self):

        return self.name





class Branch(AutomaticCodeMixin, models.Model):
    name = models.CharField(max_length=180, unique=True)
    code = models.CharField(max_length=32, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class Organization(AutomaticCodeMixin, models.Model):
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="organizations")
    name = models.CharField(max_length=220)
    code = models.CharField(max_length=32, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["branch__sort_order", "branch__name", "sort_order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["branch", "name"], name="unique_organization_name_per_branch"),
        ]

    def code_queryset(self):
        return self.__class__.objects.filter(branch=self.branch)

    def __str__(self):
        return f"{self.branch} — {self.name}"


class SiteRole(AutomaticCodeMixin, models.Model):
    code_max_length = 80
    name = models.CharField(max_length=120, unique=True)
    code = models.SlugField(max_length=80, unique=True)
    description = models.TextField(blank=True)
    is_builtin = models.BooleanField(default=False)
    is_staff_role = models.BooleanField(default=False)
    is_admin_role = models.BooleanField(default=False)
    can_dashboard = models.BooleanField(default=True)
    can_messages = models.BooleanField(default=True)
    can_requests = models.BooleanField(default=False)
    can_chats = models.BooleanField(default=False)
    can_programmers = models.BooleanField(default=False)
    can_tasks = models.BooleanField(default=False)
    can_users = models.BooleanField(default=False)
    can_directories = models.BooleanField(default=False)
    can_api_settings = models.BooleanField(default=False)
    can_site_settings = models.BooleanField(default=False)
    can_logs = models.BooleanField(default=False)
    can_profile = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class Platform(AutomaticCodeMixin, models.Model):

    name = models.CharField(max_length=180, unique=True)

    code = models.CharField(max_length=32, blank=True)

    is_active = models.BooleanField(default=True)

    sort_order = models.PositiveIntegerField(default=0)



    class Meta:

        ordering = ["sort_order", "name"]



    def __str__(self):

        return self.name





class DashboardQuote(models.Model):
    """A dashboard quote: one record holding the text and author in every site language."""

    LANGUAGE_CHOICES = [
        ("ru", "Русский"),
        ("uz", "O‘zbekcha"),
        ("uz-new", "Özbekça"),
        ("uz-cyrl", "Ўзбекча"),
        ("en", "English"),
    ]
    UZBEK_VARIANTS = ("uz", "uz-new", "uz-cyrl")

    text_ru = models.TextField(max_length=500, blank=True)
    text_uz = models.TextField(max_length=500, blank=True)
    text_uz_new = models.TextField(max_length=500, blank=True)
    text_uz_cyrl = models.TextField(max_length=500, blank=True)
    text_en = models.TextField(max_length=500, blank=True)
    author_ru = models.CharField(max_length=180, blank=True)
    author_uz = models.CharField(max_length=180, blank=True)
    author_uz_new = models.CharField(max_length=180, blank=True)
    author_uz_cyrl = models.CharField(max_length=180, blank=True)
    author_en = models.CharField(max_length=180, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return next((self.get_text(code)[:60] for code, _ in self.LANGUAGE_CHOICES if self.get_text(code)), f"Quote #{self.pk}")

    @staticmethod
    def field_name(prefix, language):
        return f"{prefix}_{language.replace('-', '_')}"

    def get_text(self, language):
        return getattr(self, self.field_name("text", language), "") or ""

    def get_author(self, language):
        return getattr(self, self.field_name("author", language), "") or ""

    def _localized(self, getter, language):
        value = getter(language)
        if value or language not in self.UZBEK_VARIANTS:
            return value
        # A missing Uzbek alphabet is derived from another one on the fly.
        from .uz_alphabet import convert_uzbek

        for source in self.UZBEK_VARIANTS:
            if getter(source):
                return convert_uzbek(getter(source), source, language)
        return ""

    def localized(self, language):
        """``(text, author)`` for a language; the text is empty when there is no translation."""
        text = self._localized(self.get_text, language)
        author = self._localized(self.get_author, language)
        if text and not author:
            author = next((self.get_author(code) for code, _ in self.LANGUAGE_CHOICES if self.get_author(code)), "")
        return text, author

    @property
    def language_rows(self):
        return [
            {
                "code": code,
                "label": label,
                "text_field": self.field_name("text", code),
                "author_field": self.field_name("author", code),
                "text": self.get_text(code),
                "author": self.get_author(code),
            }
            for code, label in self.LANGUAGE_CHOICES
        ]


class WebPlatform(models.Model):

    name = models.CharField(max_length=180, unique=True)

    url = models.URLField(max_length=500, blank=True)

    image_url = models.URLField(max_length=500, blank=True)

    # An uploaded logo wins over image_url; image_url wins over the site's /favicon.ico.
    logo = models.FileField(upload_to="web-platforms/", blank=True)

    usage_count = models.PositiveIntegerField(default=0)

    is_active = models.BooleanField(default=True)

    sort_order = models.PositiveIntegerField(default=0)



    class Meta:

        ordering = ["sort_order", "name"]



    @property
    def display_image_url(self):
        """The picture shown for this platform: uploaded logo, saved address or the site favicon."""
        if self.logo:
            return self.logo.url
        if self.image_url:
            return self.image_url
        from urllib.parse import urlparse

        parsed = urlparse(self.url or "")
        return f"{parsed.scheme}://{parsed.netloc}/favicon.ico" if parsed.scheme and parsed.netloc else ""

    def __str__(self):

        return self.name


class WebPlatformFavorite(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="web_platform_favorites")
    platform = models.ForeignKey(WebPlatform, on_delete=models.CASCADE, related_name="favorites")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ("user", "platform")
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user} -> {self.platform}"



class SiteSettings(models.Model):
    site_name = models.CharField(max_length=120, default="MTU FORUM")
    site_description = models.TextField(blank=True)
    site_tags = models.CharField(max_length=500, blank=True)
    site_logo = models.FileField(upload_to="site/branding/", blank=True)
    site_favicon = models.FileField(upload_to="site/branding/", blank=True)
    site_image = models.FileField(upload_to="site/branding/", blank=True)
    notification_sound_enabled = models.BooleanField(default=True)
    request_notification_sound = models.FileField(upload_to="site/sounds/", blank=True)
    telegram_chat_notification_sound = models.FileField(upload_to="site/sounds/", blank=True)
    internal_chat_notification_sound = models.FileField(upload_to="site/sounds/", blank=True)
    request_notification_sound_ru = models.FileField(upload_to="site/sounds/ru/", blank=True)
    request_notification_sound_uz = models.FileField(upload_to="site/sounds/uz/", blank=True)
    request_notification_sound_uz_cyrl = models.FileField(upload_to="site/sounds/uz-cyrl/", blank=True)
    request_notification_sound_en = models.FileField(upload_to="site/sounds/en/", blank=True)
    telegram_chat_notification_sound_ru = models.FileField(upload_to="site/sounds/ru/", blank=True)
    telegram_chat_notification_sound_uz = models.FileField(upload_to="site/sounds/uz/", blank=True)
    telegram_chat_notification_sound_uz_cyrl = models.FileField(upload_to="site/sounds/uz-cyrl/", blank=True)
    telegram_chat_notification_sound_en = models.FileField(upload_to="site/sounds/en/", blank=True)
    internal_chat_notification_sound_ru = models.FileField(upload_to="site/sounds/ru/", blank=True)
    internal_chat_notification_sound_uz = models.FileField(upload_to="site/sounds/uz/", blank=True)
    internal_chat_notification_sound_uz_cyrl = models.FileField(upload_to="site/sounds/uz-cyrl/", blank=True)
    internal_chat_notification_sound_en = models.FileField(upload_to="site/sounds/en/", blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Site settings"
        verbose_name_plural = "Site settings"

    def __str__(self):
        return self.site_name

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class IntakeRequest(models.Model):

    class Status(models.TextChoices):

        NEW = "new", "Новая"

        DONE = "done", "Сделано"

        BLOCKED = "blocked", "Заблокирована"



    created_at = models.DateTimeField(default=timezone.now)

    platform = models.CharField(max_length=80, blank=True)

    cause = models.CharField(max_length=255, blank=True)

    internal_notes = models.TextField(blank=True)

    pnfl = models.CharField(max_length=32, db_index=True)

    company = models.CharField(max_length=180, blank=True)

    department = models.CharField(max_length=180, blank=True)

    position = models.CharField(max_length=180, blank=True)

    full_name = models.CharField(max_length=180, blank=True, db_index=True)

    passport = models.CharField(max_length=32, blank=True)

    phone = models.CharField(max_length=32, blank=True, db_index=True)

    telegram_id = models.BigIntegerField(db_index=True)

    station = models.CharField(max_length=180, blank=True)

    lang = models.CharField(max_length=8, default="ru")

    generated_login = models.CharField(max_length=150, blank=True)

    generated_password = models.CharField(max_length=150, blank=True)

    django_user = models.OneToOneField(User, null=True, blank=True, on_delete=models.SET_NULL)

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.NEW)

    assignee = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_intake_requests",
    )

    watchers = models.ManyToManyField(User, blank=True, related_name="watched_intake_requests")

    sla_due_at = models.DateTimeField(default=default_request_sla_due_at, blank=True, db_index=True)

    hrm_payload = models.JSONField(default=dict, blank=True)

    updated_at = models.DateTimeField(auto_now=True)



    class Meta:

        ordering = ["-created_at"]



    def __str__(self):

        return f"#{self.pk} {self.full_name or self.pnfl}"


class IntakeRequestHistory(models.Model):
    class Event(models.TextChoices):
        CREATED = "created", "Заявка создана"
        UPDATED = "updated", "Данные изменены"
        STATUS = "status", "Статус изменён"
        CREDENTIALS = "credentials", "Данные доступа изменены"
        ASSIGNMENT = "assignment", "Исполнитель изменён"
        SLA = "sla", "Срок SLA изменён"

    request = models.ForeignKey(
        IntakeRequest,
        on_delete=models.CASCADE,
        related_name="history",
    )
    actor = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="intake_request_changes",
    )
    event = models.CharField(max_length=24, choices=Event.choices)
    changes = models.JSONField(default=dict, blank=True)
    from_status = models.CharField(max_length=16, blank=True)
    to_status = models.CharField(max_length=16, blank=True)
    telegram_notified = models.BooleanField(default=False)
    telegram_error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"#{self.request_id}: {self.get_event_display()}"


class RequestNotification(models.Model):
    class Kind(models.TextChoices):
        CREATED = "created", "Новая заявка"
        ASSIGNED = "assigned", "Назначение"
        STATUS = "status", "Изменение статуса"
        SLA = "sla", "Контроль SLA"

    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name="request_notifications")
    request = models.ForeignKey(IntakeRequest, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    title = models.CharField(max_length=220)
    message = models.CharField(max_length=500, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.recipient}: {self.title}"


class TelegramPasswordReset(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="telegram_password_resets")
    token_hash = models.CharField(max_length=64, unique=True)
    telegram_id = models.BigIntegerField(db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.username}: {self.created_at:%Y-%m-%d %H:%M}"


class PasswordHistory(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="password_history")
    encoded_password = models.CharField(max_length=256)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-id"]


class LoginDevice(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="login_devices")
    fingerprint = models.CharField(max_length=64, db_index=True)
    session_key = models.CharField(max_length=40, blank=True, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=500, blank=True)
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-last_seen_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "fingerprint"], name="unique_login_device_per_user")
        ]


class TelegramAccountLink(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="telegram_account_links")
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField(db_index=True)
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]


class SecurityThrottle(models.Model):
    key = models.CharField(max_length=64, unique=True)
    kind = models.CharField(max_length=32, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    window_started_at = models.DateTimeField(default=timezone.now)
    locked_until = models.DateTimeField(null=True, blank=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]





class AdminChatThread(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Открыт"
        CLOSED = "closed", "Закрыт"

    telegram_id = models.BigIntegerField(db_index=True)
    telegram_username = models.CharField(max_length=64, blank=True, db_index=True)
    full_name = models.CharField(max_length=180, blank=True)
    title = models.CharField(max_length=180, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="created_admin_chat_threads")

    class Meta:
        ordering = ["-updated_at", "-created_at"]

    def __str__(self):
        return self.title or self.full_name or str(self.telegram_id)


class AdminChatMessage(models.Model):

    class Direction(models.TextChoices):

        IN = "in", "От пользователя"

        OUT = "out", "От администратора"

    class Kind(models.TextChoices):
        TEXT = "text", "Text"
        PHOTO = "photo", "Photo"
        VIDEO = "video", "Video"
        DOCUMENT = "document", "Document"
        VOICE = "voice", "Voice"
        VIDEO_NOTE = "video_note", "Round video"
        LOCATION = "location", "Location"



    telegram_id = models.BigIntegerField(db_index=True)

    telegram_username = models.CharField(max_length=64, blank=True, db_index=True)

    thread = models.ForeignKey(AdminChatThread, null=True, blank=True, on_delete=models.SET_NULL, related_name="messages")

    full_name = models.CharField(max_length=180, blank=True)

    text = models.TextField(blank=True)

    direction = models.CharField(max_length=8, choices=Direction.choices)

    kind = models.CharField(max_length=24, choices=Kind.choices, default=Kind.TEXT)

    media = models.FileField(upload_to="chat_uploads/%Y/%m/", blank=True)

    media_name = models.CharField(max_length=255, blank=True)

    latitude = models.DecimalField(max_digits=10, decimal_places=7, null=True, blank=True)

    longitude = models.DecimalField(max_digits=10, decimal_places=7, null=True, blank=True)

    is_read = models.BooleanField(default=False)

    created_at = models.DateTimeField(default=timezone.now)

    admin = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)



    class Meta:

        ordering = ["created_at"]



    def __str__(self):

        return f"{self.telegram_id}: {self.text[:40]}"


class InternalChat(models.Model):
    class ChatType(models.TextChoices):
        DIRECT = "direct", "Direct"
        GROUP = "group", "Group"

    title = models.CharField(max_length=160, blank=True)
    chat_type = models.CharField(max_length=16, choices=ChatType.choices, default=ChatType.DIRECT)
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="created_internal_chats")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    is_deleted = models.BooleanField(default=False)

    class Meta:
        ordering = ["-updated_at", "-created_at"]

    def __str__(self):
        return self.title or f"{self.chat_type} #{self.pk}"


class InternalChatParticipant(models.Model):
    chat = models.ForeignKey(InternalChat, on_delete=models.CASCADE, related_name="participants")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="internal_chat_memberships")
    is_admin = models.BooleanField(default=False)
    last_read_at = models.DateTimeField(null=True, blank=True)
    joined_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ("chat", "user")
        ordering = ["joined_at"]

    def __str__(self):
        return f"{self.user} in {self.chat}"


class InternalChatMessage(models.Model):
    chat = models.ForeignKey(InternalChat, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="internal_messages")
    text = models.TextField()
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return self.text[:60]


class InternalContact(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="internal_contacts")
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE, related_name="saved_as_internal_contact")
    display_name = models.CharField(max_length=160)
    notes = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["display_name"]

    def __str__(self):
        return self.display_name





class BotSubscriptionChannel(models.Model):
    name = models.CharField(max_length=160)

    url = models.URLField()

    telegram_chat_id = models.CharField(max_length=120)

    is_required = models.BooleanField(default=True)

    is_active = models.BooleanField(default=True)

    sort_order = models.PositiveIntegerField(default=0)



    class Meta:

        ordering = ["sort_order", "name"]



    def __str__(self):
        return self.name


class SiteLog(models.Model):
    class Level(models.TextChoices):
        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        ERROR = "error", "Error"
        SECURITY = "security", "Security"

    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    level = models.CharField(max_length=16, choices=Level.choices, default=Level.INFO, db_index=True)
    source = models.CharField(max_length=80, default="system", db_index=True)
    action = models.CharField(max_length=120, blank=True)
    message = models.TextField()
    method = models.CharField(max_length=12, blank=True)
    path = models.CharField(max_length=500, blank=True, db_index=True)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    username = models.CharField(max_length=150, blank=True)
    meta = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.level} {self.source}"


class UserProfile(models.Model):
    user = models.OneToOneField(User, related_name="profile", on_delete=models.CASCADE)
    roles = models.ManyToManyField(SiteRole, blank=True, related_name="users")
    allowed_platforms = models.ManyToManyField(Platform, blank=True, related_name="allowed_users")
    allowed_stations = models.ManyToManyField(Station, blank=True, related_name="allowed_users")
    allowed_positions = models.ManyToManyField(Position, blank=True, related_name="allowed_users")
    positions_access_configured = models.BooleanField(default=False)
    avatar = models.ImageField(upload_to="profile_avatars/%Y/%m/", blank=True)
    pnfl = models.CharField(max_length=32, blank=True, db_index=True)
    middle_name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=32, blank=True, db_index=True)
    telegram_id = models.BigIntegerField(null=True, blank=True, unique=True)
    telegram_username = models.CharField(max_length=64, blank=True)
    telegram_phone = models.CharField(max_length=32, blank=True)
    telegram_verified_at = models.DateTimeField(null=True, blank=True)
    password_changed_at = models.DateTimeField(default=timezone.now)
    temporary_password_expires_at = models.DateTimeField(null=True, blank=True)
    password_reminder_sent_on = models.DateField(null=True, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    employee_pinfl = models.CharField(max_length=32, blank=True, db_index=True)
    branch = models.CharField(max_length=180, blank=True)
    organization = models.CharField(max_length=220, blank=True)
    department = models.CharField(max_length=220, blank=True)
    position = models.CharField(max_length=220, blank=True)
    hrm_photo = models.TextField(blank=True)
    hrm_payload = models.JSONField(default=dict, blank=True)
    hrm_synced_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.user.username


class UserPresence(models.Model):
    user = models.OneToOneField(User, related_name="presence", on_delete=models.CASCADE)
    last_seen_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-last_seen_at"]

    def __str__(self):
        return f"{self.user.username}: {self.last_seen_at:%Y-%m-%d %H:%M:%S}"


class PeopleImportJob(models.Model):
    class Kind(models.TextChoices):
        USERS = "users", "Пользователи"
        MANAGERS = "managers", "Менеджеры"

    class Status(models.TextChoices):
        PREVIEW = "preview", "Предпросмотр"
        QUEUED = "queued", "В очереди"
        RUNNING = "running", "Выполняется"
        COMPLETED = "completed", "Завершён"
        FAILED = "failed", "Ошибка"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PREVIEW, db_index=True)
    filename = models.CharField(max_length=255)
    rows = models.JSONField(default=list)
    errors = models.JSONField(default=list)
    total_rows = models.PositiveIntegerField(default=0)
    processed_rows = models.PositiveIntegerField(default=0)
    created_count = models.PositiveIntegerField(default=0)
    updated_count = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="people_import_jobs")
    created_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class ApiConfiguration(models.Model):
    site_base_url = models.URLField(default="http://127.0.0.1:8000")

    telegram_bot_token = models.CharField(max_length=255, blank=True)

    telegram_api_key = models.CharField(max_length=255, blank=True)

    telegram_webhook_url = models.URLField(blank=True)

    mobile_app_name = models.CharField(max_length=120, default="MTU FORUM Mobile")

    mobile_api_key = models.CharField(max_length=255, blank=True)

    mobile_app_base_url = models.URLField(blank=True)

    mobile_app_enabled = models.BooleanField(default=True)

    hrm_base_url = models.URLField(blank=True)

    hrm_client_id = models.CharField(max_length=180, blank=True)

    hrm_public_key = models.CharField(max_length=255, blank=True)

    hrm_secret_type = models.CharField(max_length=120, blank=True)

    hrm_secret = models.CharField(max_length=255, blank=True)

    hrm_verify_ssl = models.BooleanField(default=False)

    # RU: Настройки OneID/E-IMZO хранятся здесь, чтобы администратор менял API без правки кода.
    # UZ: Administrator kodni o'zgartirmasdan API sozlashi uchun OneID/E-IMZO sozlamalari shu yerda saqlanadi.
    # EN: OneID/E-IMZO settings live here so admins can change API values without editing code.
    # RU: Включает/выключает кнопку и backend flow OneID.
    # UZ: OneID tugmasi va backend flowni yoqadi/o'chiradi.
    # EN: Enables/disables the OneID button and backend flow.
    oneid_enabled = models.BooleanField(default=False)

    # RU: client_id выдаётся оператором OneID после регистрации приложения.
    # UZ: client_id ilova ro'yxatdan o'tgandan keyin OneID operatori tomonidan beriladi.
    # EN: client_id is issued by the OneID operator after app registration.
    oneid_client_id = models.CharField(max_length=180, blank=True)

    # RU: client_secret хранится только на backend и никогда не отправляется в браузер.
    # UZ: client_secret faqat backendda saqlanadi va brauzerga yuborilmaydi.
    # EN: client_secret stays on the backend and is never sent to the browser.
    oneid_client_secret = models.CharField(max_length=255, blank=True)

    # RU: Endpoint для первого redirect в OneID, где пользователь выбирает способ входа.
    # UZ: Foydalanuvchi kirish usulini tanlaydigan birinchi OneID redirect endpoint.
    # EN: Endpoint for the first redirect to OneID where the user chooses the login method.
    oneid_authorize_url = models.URLField(default="https://sso.egov.uz/sso/oauth/Authorization.do")

    # RU: Endpoint обмена code на access_token через grant_type=one_authorization_code.
    # UZ: code qiymatini access_tokenga grant_type=one_authorization_code orqali almashtirish endpointi.
    # EN: Endpoint for exchanging code for access_token via grant_type=one_authorization_code.
    oneid_token_url = models.URLField(default="https://sso.egov.uz/sso/oauth/Authorization.do", blank=True)

    # RU: Endpoint получения данных пользователя через grant_type=one_access_token_identify.
    # UZ: grant_type=one_access_token_identify orqali foydalanuvchi ma'lumotlarini olish endpointi.
    # EN: Endpoint for fetching user data via grant_type=one_access_token_identify.
    oneid_userinfo_url = models.URLField(default="https://sso.egov.uz/sso/oauth/Authorization.do", blank=True)

    # RU: scope также выдаётся оператором OneID и должен совпадать с зарегистрированным приложением.
    # UZ: scope ham OneID operatori tomonidan beriladi va ro'yxatdan o'tgan ilova bilan mos bo'lishi kerak.
    # EN: scope is also issued by the OneID operator and must match the registered app.
    oneid_scope = models.CharField(max_length=180, blank=True)

    # RU: Проверка SSL должна быть включена на production.
    # UZ: Production muhitida SSL tekshiruvi yoqilgan bo'lishi kerak.
    # EN: SSL verification should be enabled in production.
    oneid_verify_ssl = models.BooleanField(default=True)

    # RU: Если пользователь OneID найден, но локального аккаунта нет, система может создать его сама.
    # UZ: OneID foydalanuvchisi topilib, lokal akkaunt bo'lmasa, tizim uni o'zi yaratishi mumkin.
    # EN: If a OneID user is found but no local account exists, the system can create it automatically.
    oneid_auto_create_user = models.BooleanField(default=True)

    # RU: Отдельный переключатель для входа через E-IMZO.
    # UZ: E-IMZO orqali kirish uchun alohida yoqish/o'chirish maydoni.
    # EN: Separate switch for E-IMZO login.
    eimzo_enabled = models.BooleanField(default=False)

    # RU: method для E-IMZO redirect; при необходимости меняется под значение, выданное OneID.
    # UZ: E-IMZO redirect uchun method; kerak bo'lsa OneID bergan qiymatga o'zgartiriladi.
    # EN: method for E-IMZO redirect; change it if OneID issues a different value.
    eimzo_oneid_method = models.CharField(max_length=32, default="EIMZO")

    notes = models.TextField(blank=True)

    updated_at = models.DateTimeField(auto_now=True)



    class Meta:

        verbose_name = "API configuration"

        verbose_name_plural = "API configuration"



    def __str__(self):

        return "API configuration MTU FORUM"



    @classmethod

    def load(cls):

        obj, _ = cls.objects.get_or_create(pk=1)

        return obj


class ExternalApiConnection(models.Model):
    class Purpose(models.TextChoices):
        GENERIC = "generic", "Generic API"
        FACE_ID = "face_id", "Face ID"
        HRM = "hrm", "HRM"
        DATA_SYNC = "data_sync", "Data sync"
        NOTIFICATION = "notification", "Notification"

    class Method(models.TextChoices):
        GET = "GET", "GET"
        POST = "POST", "POST"

    name = models.CharField(max_length=160)
    purpose = models.CharField(max_length=32, choices=Purpose.choices, default=Purpose.GENERIC)
    base_url = models.URLField(max_length=500, blank=True)
    method = models.CharField(max_length=8, choices=Method.choices, default=Method.POST)
    healthcheck_url = models.URLField(max_length=500, blank=True)
    auth_header = models.CharField(max_length=80, default="X-API-KEY")
    api_key = models.CharField(max_length=255, blank=True)
    timeout_seconds = models.PositiveSmallIntegerField(default=15)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)
    last_status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name

    @property
    def test_url(self):
        return self.healthcheck_url or self.base_url


class DeveloperTask(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Новые"
        IN_PROGRESS = "in_progress", "Выполняются"
        DONE = "done", "Выполненные"
        FAILED = "failed", "Не выполненные"
        DONE_LATE = "done_late", "Выполнено с просрочкой"
        APPROVAL = "approval", "На утверждении"
        REVISION = "revision", "Отправленные на доработку"
        RESUMED = "resumed", "Возобновленные"
        FAMILIARIZED = "familiarized", "Ознакомленные"

    title = models.CharField(max_length=220)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.NEW)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="created_developer_tasks")
    assignee = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_developer_tasks")
    coexecutors = models.ManyToManyField(User, blank=True, related_name="coexecuted_developer_tasks")
    due_date = models.DateField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    is_viewed = models.BooleanField(default=False)
    priority = models.PositiveSmallIntegerField(default=2)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class PublicDocumentEvent(models.Model):
    class Kind(models.TextChoices):
        VIEW = "view", "Просмотр"
        DOWNLOAD = "download", "Скачивание"

    document_slug = models.SlugField(max_length=120, db_index=True)
    visitor_id = models.UUIDField(db_index=True)
    event_id = models.UUIDField(unique=True)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["document_slug", "kind", "created_at"])]


class PublicDocumentSession(models.Model):
    document_slug = models.SlugField(max_length=120)
    visitor_id = models.UUIDField()
    last_seen = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["document_slug", "visitor_id"],
                name="unique_public_document_visitor",
            )
        ]
        indexes = [models.Index(fields=["document_slug", "last_seen"])]


class PublicDocument(models.Model):
    title = models.CharField(max_length=240)
    slug = models.SlugField(max_length=120, unique=True)
    source_file = models.FileField(upload_to="public_documents/%Y/%m/")
    file_type = models.CharField(max_length=12)
    content_html = models.TextField(blank=True)
    is_published = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="imported_public_documents",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

