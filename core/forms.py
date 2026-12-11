import re

from django import forms

from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm

from django.contrib.auth.models import User

from .models import ApiConfiguration, BotSubscriptionChannel, Branch, DashboardQuote, DeveloperTask, ExternalApiConnection, IntakeRequest, Organization, Platform, Position, SiteRole, SiteSettings, Station, UserProfile, WebPlatform
from .directory_localization import localize_directory_name
from .password_policy import password_was_used
from .uz_alphabet import SITE_LANGUAGES, UZ_NEW, derive_new_latin
from .utils import user_is_admin, user_is_branch_manager, user_is_organization_manager


PUBLIC_INTAKE_TEXTS = {
    "ru": {
        "platform": "Платформа",
        "full_name": "Ф.И.О",
        "full_name_placeholder": "Фамилия Имя Отчество",
        "pnfl": "ПИНФЛ",
        "pnfl_placeholder": "14 цифр",
        "passport": "Паспорт",
        "company": "Предприятие",
        "position": "Должность",
        "phone": "Телефон",
        "cause": "Причина",
        "cause_placeholder": "Кратко опишите причину обращения",
        "select_platform": "Выберите платформу",
        "select_company": "Выберите предприятие",
        "select_position": "Выберите должность",
        "full_name_error": "Введите Ф.И.О полностью.",
        "pnfl_error": "ПИНФЛ должен состоять из 14 цифр.",
        "passport_error": "Паспорт должен быть в формате AB1234567.",
        "phone_error": "Телефон должен быть в формате +998-XX-XXX-XX-XX.",
        "success": "Ваша заявка принята. Администратор обработает ее в ближайшее время.",
        "not_found": "Сервисе проблема с ПНФЛ (Не нашел сотрудника). Попробуйте позже. Или обратитесь в отдел кадров (Приказ, Перевод, и т.д.).",
    },
    "uz": {
        "platform": "Platforma",
        "full_name": "F.I.Sh",
        "full_name_placeholder": "Familiya Ism Otasining ismi",
        "pnfl": "PNFL",
        "pnfl_placeholder": "14 ta raqam",
        "passport": "Pasport",
        "company": "Korxona",
        "position": "Lavozim",
        "phone": "Telefon",
        "cause": "Sabab",
        "cause_placeholder": "Murojaat sababini qisqacha yozing",
        "select_platform": "Platformani tanlang",
        "select_company": "Korxonani tanlang",
        "select_position": "Lavozimni tanlang",
        "full_name_error": "F.I.Shni to'liq kiriting.",
        "pnfl_error": "PNFL 14 ta raqamdan iborat bo'lishi kerak.",
        "passport_error": "Pasport AB1234567 formatida bo'lishi kerak.",
        "phone_error": "Telefon +998-XX-XXX-XX-XX formatida bo'lishi kerak.",
        "success": "Arizangiz qabul qilindi. Administrator uni yaqin vaqt ichida ko'rib chiqadi.",
        "not_found": "Servisda PNFL bilan muammo bor (xodim topilmadi). Keyinroq urinib ko'ring. Yoki kadrlar bo'limiga murojaat qiling (buyruq, o'tkazish va h.k.).",
    },
    "uz-cyrl": {
        "platform": "Платформа",
        "full_name": "Ф.И.Ш",
        "full_name_placeholder": "Фамилия Исм Отасининг исми",
        "pnfl": "ПНФЛ",
        "pnfl_placeholder": "14 та рақам",
        "passport": "Паспорт",
        "company": "Корхона",
        "position": "Лавозим",
        "phone": "Телефон",
        "cause": "Сабаб",
        "cause_placeholder": "Мурожаат сабабини қисқача ёзинг",
        "select_platform": "Платформани танланг",
        "select_company": "Корхонани танланг",
        "select_position": "Лавозимни танланг",
        "full_name_error": "Ф.И.Шни тўлиқ киритинг.",
        "pnfl_error": "ПНФЛ 14 та рақамдан иборат бўлиши керак.",
        "passport_error": "Паспорт AB1234567 форматида бўлиши керак.",
        "phone_error": "Телефон +998-XX-XXX-XX-XX форматида бўлиши керак.",
        "success": "Аризангиз қабул қилинди. Администратор уни яқин вақт ичида кўриб чиқади.",
        "not_found": "Сервисда ПНФЛ билан муаммо бор (ходим топилмади). Кейинроқ уриниб кўринг. Ёки кадрлар бўлимига мурожаат қилинг (буйруқ, ўтказиш ва ҳ.к.).",
    },
    "en": {
        "platform": "Platform",
        "full_name": "Full name",
        "full_name_placeholder": "Surname Name Patronymic",
        "pnfl": "PINFL",
        "pnfl_placeholder": "14 digits",
        "passport": "Passport",
        "company": "Company",
        "position": "Position",
        "phone": "Phone",
        "cause": "Reason",
        "cause_placeholder": "Briefly describe the reason for your request",
        "select_platform": "Select platform",
        "select_company": "Select company",
        "select_position": "Select position",
        "full_name_error": "Enter your full name.",
        "pnfl_error": "PINFL must contain 14 digits.",
        "passport_error": "Passport must be in AB1234567 format.",
        "phone_error": "Phone must be in +998-XX-XXX-XX-XX format.",
        "success": "Your request has been accepted. An administrator will process it soon.",
        "not_found": "There is a service problem with PINFL (employee not found). Try again later or contact HR (order, transfer, etc.).",
    },
}


PUBLIC_INTAKE_TEXTS[UZ_NEW] = derive_new_latin(PUBLIC_INTAKE_TEXTS["uz"])


def public_intake_texts(lang_code):
    lang = (lang_code or "ru").lower()
    if lang in PUBLIC_INTAKE_TEXTS:
        return PUBLIC_INTAKE_TEXTS[lang]
    return PUBLIC_INTAKE_TEXTS.get(lang.split("-")[0], PUBLIC_INTAKE_TEXTS["ru"])





class LoginForm(AuthenticationForm):

    username = forms.CharField(widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Логин"}))

    password = forms.CharField(widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Пароль"}))

    remember_me = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={"class": "form-check-input"}))





class StyledPasswordChangeForm(PasswordChangeForm):

    def __init__(self, *args, **kwargs):

        super().__init__(*args, **kwargs)

        for field in self.fields.values():

            field.widget.attrs.update({"class": "form-control"})

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("new_password2")
        if password and "new_password2" not in self.errors and password_was_used(self.user, password):
            self.add_error(
                "new_password2",
                "Нельзя повторно использовать один из последних 5 паролей.",
            )
        return cleaned_data





class UserProfileForm(forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = ["avatar"]
        widgets = {"avatar": forms.FileInput(attrs={"class": "form-control", "accept": "image/*"})}


class EmployeeProfileForm(forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = [
            "employee_pinfl",
            "middle_name",
            "phone",
            "birth_date",
        ]
        widgets = {
            "employee_pinfl": forms.TextInput(attrs={"class": "form-control", "placeholder": "14 цифр"}),
            "middle_name": forms.TextInput(attrs={"class": "form-control"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "+998-XX-XXX-XX-XX"}),
            "birth_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["birth_date"].input_formats = ["%Y-%m-%d"]


class UserInfoForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]
        widgets = {
            "first_name": forms.TextInput(attrs={"class": "form-control"}),
            "last_name": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
        }


class IntakeRequestForm(forms.ModelForm):

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        editable_fields = {
            "pnfl", "full_name", "company", "department", "position",
            "passport", "phone", "telegram_id", "platform",
        }
        for name in editable_fields:
            self.fields[name].widget.attrs.update({
                "readonly": "readonly",
                "data-request-editable": "",
            })
        self.fields["cause"].widget.attrs.update({"readonly": "readonly"})

    def clean_platform(self):
        value = self.cleaned_data["platform"].strip()
        if (
            self.user
            and self.user.is_authenticated
            and not self.user.is_superuser
            and not user_is_branch_manager(self.user)
            and not user_is_organization_manager(self.user)
        ):
            allowed_values = set()
            profile = getattr(self.user, "profile", None)
            if profile:
                for name, code in profile.allowed_platforms.values_list("name", "code"):
                    if name:
                        allowed_values.add(name)
                    if code:
                        allowed_values.add(code)
            if value not in allowed_values:
                raise forms.ValidationError("У вас нет доступа к этой платформе.")
        return value

    def clean_company(self):
        value = self.cleaned_data["company"].strip()
        if self.user and self.user.is_authenticated and not self.user.is_superuser:
            allowed_values = set()
            profile = getattr(self.user, "profile", None)
            if profile:
                stations = Station.objects.filter(is_active=True)
                if user_is_organization_manager(self.user):
                    stations = stations.filter(organization__name=profile.organization)
                    if profile.branch:
                        stations = stations.filter(branch__name=profile.branch)
                elif user_is_branch_manager(self.user):
                    stations = stations.filter(branch__name=profile.branch)
                else:
                    stations = profile.allowed_stations.all()
                for name, code in stations.values_list("name", "code"):
                    if name:
                        allowed_values.add(name)
                    if code:
                        allowed_values.add(code)
            if value not in allowed_values:
                raise forms.ValidationError("У вас нет доступа к этому предприятию.")
        return value

    def clean_position(self):
        value = self.cleaned_data["position"].strip()
        if self.user and self.user.is_authenticated and not self.user.is_superuser:
            profile = getattr(self.user, "profile", None)
            positions = Position.objects.filter(is_active=True)
            if user_is_organization_manager(self.user):
                positions = positions.filter(organization__name=getattr(profile, "organization", ""))
                if getattr(profile, "branch", ""):
                    positions = positions.filter(branch__name=profile.branch)
            elif user_is_branch_manager(self.user):
                positions = positions.filter(branch__name=getattr(profile, "branch", ""))
            else:
                if profile and not profile.positions_access_configured:
                    return value
                positions = profile.allowed_positions.all() if profile else Position.objects.none()
            allowed_values = set(positions.values_list("name", flat=True))
            if (allowed_values and value not in allowed_values) or (
                not allowed_values and profile and profile.positions_access_configured
            ):
                raise forms.ValidationError("У вас нет доступа к этой должности.")
        return value

    class Meta:

        model = IntakeRequest

        fields = ["pnfl", "full_name", "company", "department", "position", "passport", "phone", "telegram_id", "platform", "cause", "status", "internal_notes"]

        widgets = {name: forms.TextInput(attrs={"class": "form-control"}) for name in fields if name != "status"}

        widgets["cause"] = forms.Textarea(attrs={"class": "form-control", "rows": 3})

        widgets["internal_notes"] = forms.Textarea(attrs={
            "class": "form-control",
            "rows": 5,
            "placeholder": "Добавьте внутреннюю заметку по заявке…",
        })

        widgets["status"] = forms.Select(attrs={"class": "form-select"})

        labels = {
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


class SiteIntakeForm(forms.Form):
    platform = forms.ChoiceField(widget=forms.Select(attrs={"class": "form-select"}))
    full_name = forms.CharField(max_length=180, widget=forms.TextInput(attrs={"class": "form-control"}))
    pnfl = forms.CharField(
        min_length=14,
        max_length=14,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "inputmode": "numeric",
            "minlength": "14",
            "maxlength": "14",
            "pattern": "[0-9]{14}",
            "autocomplete": "off",
        }),
    )
    passport = forms.CharField(max_length=9, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "AB1234567"}))
    company = forms.ChoiceField(widget=forms.Select(attrs={"class": "form-select"}))
    position = forms.ChoiceField(widget=forms.Select(attrs={"class": "form-select"}))
    phone = forms.CharField(max_length=32, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "+998-XX-XXX-XX-XX"}))
    cause = forms.CharField(max_length=255, widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}))

    def __init__(self, *args, **kwargs):
        self.lang_code = kwargs.pop("lang_code", "ru")
        self.user = kwargs.pop("user", None)
        self.texts = public_intake_texts(self.lang_code)
        super().__init__(*args, **kwargs)
        self.fields["platform"].label = self.texts["platform"]
        self.fields["full_name"].label = self.texts["full_name"]
        self.fields["pnfl"].label = self.texts["pnfl"]
        self.fields["passport"].label = self.texts["passport"]
        self.fields["company"].label = self.texts["company"]
        self.fields["position"].label = self.texts["position"]
        self.fields["phone"].label = self.texts["phone"]
        self.fields["cause"].label = self.texts["cause"]
        self.fields["full_name"].widget.attrs["placeholder"] = self.texts["full_name_placeholder"]
        self.fields["pnfl"].widget.attrs["placeholder"] = self.texts["pnfl_placeholder"]
        self.fields["cause"].widget.attrs["placeholder"] = self.texts["cause_placeholder"]
        platforms = Platform.objects.filter(is_active=True)
        if (
            self.user
            and self.user.is_authenticated
            and not self.user.is_superuser
            and not user_is_branch_manager(self.user)
            and not user_is_organization_manager(self.user)
        ):
            platforms = platforms.filter(allowed_users__user=self.user)
        self.fields["platform"].choices = [("", self.texts["select_platform"])] + [
            (item.name, localize_directory_name(item.name, self.lang_code)) for item in platforms
        ]
        stations = Station.objects.filter(is_active=True)
        positions = Position.objects.filter(is_active=True)
        profile = getattr(self.user, "profile", None) if self.user and self.user.is_authenticated else None
        branch_name = getattr(profile, "branch", "") if profile else ""
        organization_name = getattr(profile, "organization", "") if profile else ""
        if self.user and self.user.is_authenticated and not self.user.is_superuser:
            if user_is_organization_manager(self.user):
                stations = stations.filter(organization__name=organization_name, branch__name=branch_name)
            elif user_is_branch_manager(self.user):
                stations = stations.filter(branch__name=branch_name)
            else:
                stations = stations.filter(allowed_users__user=self.user)
                if profile and profile.positions_access_configured:
                    positions = positions.filter(allowed_users__user=self.user)
        if branch_name and not self.user.is_superuser:
            stations = stations.filter(branch__name=branch_name)
            positions = positions.filter(branch__name=branch_name)
        if organization_name and not self.user.is_superuser:
            stations = stations.filter(organization__name=organization_name)
            positions = positions.filter(organization__name=organization_name)
        self.fields["company"].choices = [("", self.texts["select_company"])] + [
            (item.name, localize_directory_name(item.name, self.lang_code)) for item in stations
        ]
        self.fields["position"].choices = [("", self.texts["select_position"])] + [
            (item.name, localize_directory_name(item.name, self.lang_code)) for item in positions
        ]

    def clean_full_name(self):
        value = re.sub(r"\s+", " ", self.cleaned_data["full_name"]).strip()
        if len(value) < 5:
            raise forms.ValidationError(self.texts["full_name_error"])
        return value

    def clean_pnfl(self):
        value = self.cleaned_data["pnfl"].strip()
        if not re.fullmatch(r"[0-9]{14}", value):
            raise forms.ValidationError(self.texts["pnfl_error"])
        return value

    def clean_passport(self):
        value = re.sub(r"\s+", "", self.cleaned_data["passport"]).upper()
        if not re.fullmatch(r"[A-Z]{2}\d{7}", value):
            raise forms.ValidationError(self.texts["passport_error"])
        return value

    def clean_phone(self):
        digits = re.sub(r"\D", "", self.cleaned_data["phone"])
        if len(digits) == 9:
            digits = f"998{digits}"
        if len(digits) != 12 or not digits.startswith("998"):
            raise forms.ValidationError(self.texts["phone_error"])
        return f"+998-{digits[3:5]}-{digits[5:8]}-{digits[8:10]}-{digits[10:12]}"




class DeveloperTaskForm(forms.ModelForm):
    executors = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(),
        required=True,
        label="Исполнители",
        widget=forms.SelectMultiple(attrs={"class": "form-select", "size": 8}),
    )

    class Meta:
        model = DeveloperTask
        fields = ("title", "description", "status", "due_date", "is_viewed")
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "Название задания"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 4, "placeholder": "Описание, детали, ссылки"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "due_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "is_viewed": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        labels = {
            "title": "Название",
            "description": "Описание",
            "status": "Статус",
            "due_date": "Срок",
            "is_viewed": "Просмотрено",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        users = User.objects.filter(is_active=True).order_by("first_name", "last_name", "username")
        self.fields["executors"].queryset = users
        if self.instance and self.instance.pk:
            executor_ids = list(self.instance.coexecutors.values_list("pk", flat=True))
            if self.instance.assignee_id:
                executor_ids.insert(0, self.instance.assignee_id)
            self.initial["executors"] = list(dict.fromkeys(executor_ids))


class AdminStyledModelForm(forms.ModelForm):

    def __init__(self, *args, **kwargs):

        super().__init__(*args, **kwargs)

        for field in self.fields.values():

            css = "form-check-input" if isinstance(field.widget, forms.CheckboxInput) else "form-control"

            if isinstance(field.widget, forms.NumberInput):

                field.widget.attrs.update({"min": 0})

            field.widget.attrs.update({"class": css})





class StationForm(AdminStyledModelForm):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["platforms"].queryset = Platform.objects.filter(is_active=True).order_by("sort_order", "name")
        self.fields["platforms"].required = False
        self.fields["platforms"].widget.attrs["class"] = "form-select"
        self.fields["branch"].queryset = Branch.objects.filter(is_active=True).order_by("sort_order", "name")
        self.fields["branch"].empty_label = "Выберите филиал"
        self.fields["branch"].required = True
        self.fields["branch"].widget.attrs["class"] = "form-select"
        self.fields["organization"].queryset = Organization.objects.filter(is_active=True, branch__is_active=True).select_related("branch")
        self.fields["organization"].empty_label = "Выберите организацию"
        self.fields["organization"].required = True
        self.fields["organization"].widget.attrs["class"] = "form-select"

    def clean(self):
        cleaned = super().clean()
        branch, organization = cleaned.get("branch"), cleaned.get("organization")
        if branch and organization and organization.branch_id != branch.pk:
            self.add_error("organization", "Организация не относится к выбранному филиалу.")
        return cleaned

    class Meta:

        model = Station

        fields = ["platforms", "branch", "organization", "name", "is_active", "sort_order"]





class PositionForm(AdminStyledModelForm):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["platforms"].queryset = Platform.objects.filter(is_active=True).order_by("sort_order", "name")
        self.fields["platforms"].required = False
        self.fields["platforms"].widget.attrs["class"] = "form-select"
        self.fields["branch"].queryset = Branch.objects.filter(is_active=True).order_by("sort_order", "name")
        self.fields["branch"].empty_label = "Выберите филиал"
        self.fields["branch"].required = True
        self.fields["branch"].widget.attrs["class"] = "form-select"
        self.fields["organization"].queryset = Organization.objects.filter(is_active=True, branch__is_active=True).select_related("branch")
        self.fields["organization"].empty_label = "Выберите организацию"
        self.fields["organization"].required = True
        self.fields["organization"].widget.attrs["class"] = "form-select"

    def clean(self):
        cleaned = super().clean()
        branch, organization = cleaned.get("branch"), cleaned.get("organization")
        if branch and organization and organization.branch_id != branch.pk:
            self.add_error("organization", "Организация не относится к выбранному филиалу.")
        return cleaned

    class Meta:

        model = Position

        fields = ["platforms", "branch", "organization", "name", "is_active", "sort_order"]



class BranchForm(AdminStyledModelForm):
    class Meta:
        model = Branch
        fields = ["name", "is_active", "sort_order"]


class OrganizationForm(AdminStyledModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["branch"].empty_label = "Выберите филиал"
        self.fields["branch"].widget.attrs["class"] = "form-select"

    class Meta:
        model = Organization
        fields = ["branch", "name", "is_active", "sort_order"]


class PlatformForm(AdminStyledModelForm):

    class Meta:

        model = Platform

        fields = ["name", "is_active", "sort_order"]



class DashboardQuoteForm(AdminStyledModelForm):
    """One quote with its text and author in every site language."""

    class Meta:
        model = DashboardQuote
        fields = [
            *[DashboardQuote.field_name(prefix, code) for code in SITE_LANGUAGES for prefix in ("text", "author")],
            "is_active",
            "sort_order",
        ]
        widgets = {
            DashboardQuote.field_name("text", code): forms.Textarea(attrs={"rows": 2, "maxlength": 500})
            for code in SITE_LANGUAGES
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for code in SITE_LANGUAGES:
            self.fields[DashboardQuote.field_name("text", code)].widget.attrs.setdefault("placeholder", "Текст цитаты")
            self.fields[DashboardQuote.field_name("author", code)].widget.attrs.setdefault("placeholder", "Автор")

    def clean(self):
        cleaned = super().clean()
        if not any((cleaned.get(DashboardQuote.field_name("text", code)) or "").strip() for code in SITE_LANGUAGES):
            raise forms.ValidationError("Введите текст цитаты хотя бы на одном языке.")
        return cleaned

    @property
    def language_rows(self):
        from .uz_alphabet import LANGUAGE_LABELS

        return [
            {
                "code": code,
                "label": LANGUAGE_LABELS[code],
                "text": self[DashboardQuote.field_name("text", code)],
                "author": self[DashboardQuote.field_name("author", code)],
            }
            for code in SITE_LANGUAGES
        ]


class SiteRoleForm(AdminStyledModelForm):
    class Meta:
        model = SiteRole
        fields = [
            "name",
            "description",
            "is_staff_role",
            "is_admin_role",
            "can_dashboard",
            "can_messages",
            "can_requests",
            "can_chats",
            "can_programmers",
            "can_tasks",
            "can_users",
            "can_directories",
            "can_api_settings",
            "can_site_settings",
            "can_logs",
            "can_profile",
            "is_active",
            "sort_order",
        ]
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}


class WebPlatformForm(AdminStyledModelForm):

    class Meta:

        model = WebPlatform

        fields = ["name", "url", "image_url", "logo", "usage_count", "is_active", "sort_order"]

    LOGO_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif", "ico"}
    LOGO_MAX_BYTES = 2 * 1024 * 1024

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["logo"].widget.attrs.update({"accept": ".png,.jpg,.jpeg,.webp,.gif,.ico", "class": "form-control"})

    def clean_logo(self):
        logo = self.cleaned_data.get("logo")
        # False = "clear" was ticked; an existing file has no content_type to check.
        if not logo or not hasattr(logo, "content_type"):
            return logo
        extension = logo.name.rsplit(".", 1)[-1].lower() if "." in logo.name else ""
        if extension not in self.LOGO_EXTENSIONS:
            raise forms.ValidationError("Логотип должен быть файлом PNG, JPG, WEBP, GIF или ICO.")
        if logo.size > self.LOGO_MAX_BYTES:
            raise forms.ValidationError("Логотип должен быть не больше 2 МБ.")
        try:
            from PIL import Image

            Image.open(logo).verify()
        except Exception:
            raise forms.ValidationError("Файл не является изображением.")
        finally:
            logo.seek(0)
        return logo





class BotSubscriptionChannelForm(AdminStyledModelForm):

    class Meta:

        model = BotSubscriptionChannel

        fields = ["name", "url", "telegram_chat_id", "is_required", "is_active", "sort_order"]





class ApiConfigurationForm(AdminStyledModelForm):

    # RU: Эта форма выводит все API-поля на странице /settings/api/.
    # UZ: Ushbu forma barcha API maydonlarini /settings/api/ sahifasida ko'rsatadi.
    # EN: This form exposes all API fields on the /settings/api/ page.
    class Meta:

        model = ApiConfiguration

        fields = [

            "site_base_url",

            "telegram_bot_token",

            "telegram_api_key",

            "telegram_webhook_url",

            "mobile_app_name",

            "mobile_api_key",

            "mobile_app_base_url",

            "mobile_app_enabled",

            "hrm_base_url",

            "hrm_client_id",

            "hrm_public_key",

            "hrm_secret_type",

            "hrm_secret",

            "hrm_verify_ssl",

            # RU: OneID/E-IMZO поля для реального SSO входа.
            # UZ: Haqiqiy SSO kirish uchun OneID/E-IMZO maydonlari.
            # EN: OneID/E-IMZO fields for the real SSO login flow.
            # RU: Порядок полей совпадает с логикой flow: включение -> credentials -> endpoint -> scope.
            # UZ: Maydonlar tartibi flow mantiqiga mos: yoqish -> credentials -> endpoint -> scope.
            # EN: Field order follows the flow: enable switch -> credentials -> endpoint -> scope.
            "oneid_enabled",

            "oneid_client_id",

            "oneid_client_secret",

            "oneid_authorize_url",

            "oneid_token_url",

            "oneid_userinfo_url",

            "oneid_scope",

            "oneid_verify_ssl",

            "oneid_auto_create_user",

            "eimzo_enabled",

            "eimzo_oneid_method",

            "notes",

        ]

        widgets = {

            "telegram_bot_token": forms.PasswordInput(render_value=True),

            "telegram_api_key": forms.PasswordInput(render_value=True),

            "mobile_api_key": forms.PasswordInput(render_value=True),

            "hrm_secret": forms.PasswordInput(render_value=True),

            "oneid_client_secret": forms.PasswordInput(render_value=True),

            "notes": forms.Textarea(attrs={"rows": 3}),

        }





class ExternalApiConnectionForm(AdminStyledModelForm):
    class Meta:
        model = ExternalApiConnection
        fields = [
            "name",
            "purpose",
            "base_url",
            "method",
            "healthcheck_url",
            "auth_header",
            "api_key",
            "timeout_seconds",
            "is_active",
            "sort_order",
            "notes",
        ]
        widgets = {
            "api_key": forms.PasswordInput(render_value=True),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def clean_timeout_seconds(self):
        timeout = self.cleaned_data.get("timeout_seconds") or 15
        if timeout < 1 or timeout > 120:
            raise forms.ValidationError("Timeout must be between 1 and 120 seconds.")
        return timeout


class SiteSettingsForm(AdminStyledModelForm):
    class Meta:
        model = SiteSettings
        fields = [
            "site_name",
            "site_description",
            "site_tags",
            "site_logo",
            "site_favicon",
            "site_image",
            "notification_sound_enabled",
            "request_notification_sound_ru",
            "request_notification_sound_uz",
            "request_notification_sound_uz_cyrl",
            "request_notification_sound_en",
            "telegram_chat_notification_sound_ru",
            "telegram_chat_notification_sound_uz",
            "telegram_chat_notification_sound_uz_cyrl",
            "telegram_chat_notification_sound_en",
            "internal_chat_notification_sound_ru",
            "internal_chat_notification_sound_uz",
            "internal_chat_notification_sound_uz_cyrl",
            "internal_chat_notification_sound_en",
        ]
        widgets = {
            "site_description": forms.Textarea(attrs={"rows": 3, "placeholder": "Короткое описание сайта для браузера, поиска и публичных экранов"}),
            "site_tags": forms.TextInput(attrs={"placeholder": "MTU FORUM, заявки, Telegram"}),
            "site_logo": forms.FileInput(attrs={"accept": "image/*,.svg"}),
            "site_favicon": forms.FileInput(attrs={"accept": "image/*,.svg,.ico"}),
            "site_image": forms.FileInput(attrs={"accept": "image/*,.svg"}),
            "request_notification_sound_ru": forms.FileInput(attrs={"accept": "audio/*"}),
            "request_notification_sound_uz": forms.FileInput(attrs={"accept": "audio/*"}),
            "request_notification_sound_uz_cyrl": forms.FileInput(attrs={"accept": "audio/*"}),
            "request_notification_sound_en": forms.FileInput(attrs={"accept": "audio/*"}),
            "telegram_chat_notification_sound_ru": forms.FileInput(attrs={"accept": "audio/*"}),
            "telegram_chat_notification_sound_uz": forms.FileInput(attrs={"accept": "audio/*"}),
            "telegram_chat_notification_sound_uz_cyrl": forms.FileInput(attrs={"accept": "audio/*"}),
            "telegram_chat_notification_sound_en": forms.FileInput(attrs={"accept": "audio/*"}),
            "internal_chat_notification_sound_ru": forms.FileInput(attrs={"accept": "audio/*"}),
            "internal_chat_notification_sound_uz": forms.FileInput(attrs={"accept": "audio/*"}),
            "internal_chat_notification_sound_uz_cyrl": forms.FileInput(attrs={"accept": "audio/*"}),
            "internal_chat_notification_sound_en": forms.FileInput(attrs={"accept": "audio/*"}),
        }


class SingleRoleRadioSelect(forms.RadioSelect):
    """Render one role while keeping ModelMultipleChoiceField's list contract."""

    def value_from_datadict(self, data, files, name):
        value = data.get(name)
        return [value] if value else []


class UserForm(AdminStyledModelForm):

    roles = forms.ModelMultipleChoiceField(
        queryset=SiteRole.objects.none(),
        required=False,
        widget=SingleRoleRadioSelect,
    )
    allowed_platforms = forms.ModelMultipleChoiceField(
        queryset=Platform.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Доступ к платформам",
    )
    allowed_stations = forms.ModelMultipleChoiceField(
        queryset=Station.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Доступ к предприятиям",
    )
    allowed_positions = forms.ModelMultipleChoiceField(
        queryset=Position.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Доступ к должностям",
    )
    password = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False))
    pnfl = forms.CharField(required=False, max_length=32)
    middle_name = forms.CharField(required=False, max_length=120)
    phone = forms.CharField(required=False, max_length=32)
    birth_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    employee_pinfl = forms.CharField(required=False, max_length=32)
    branch = forms.ChoiceField(required=False, choices=[])
    organization = forms.ChoiceField(required=False, choices=[])
    department = forms.CharField(required=False, max_length=220)
    position = forms.CharField(required=False, max_length=220)
    avatar = forms.ImageField(required=False, widget=forms.FileInput(attrs={"accept": "image/*"}))
    hrm_photo = forms.CharField(required=False, widget=forms.HiddenInput())

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        actor_profile = getattr(actor, "profile", None) if actor else None
        actor_branch = getattr(actor_profile, "branch", "") if actor_profile else ""
        actor_is_branch_manager = bool(
            actor_profile and actor_profile.roles.filter(code="branch_manager", is_active=True).exists()
        )
        self.actor_is_branch_manager = actor_is_branch_manager
        self.actor_branch = actor_branch
        roles = SiteRole.objects.filter(is_active=True).order_by("sort_order", "name")
        branches_qs = Branch.objects.filter(is_active=True)
        organizations_qs = Organization.objects.filter(is_active=True, branch__is_active=True)
        if actor is not None and not user_is_admin(actor):
            # Only administrators may hand out administrator or branch-manager roles.
            roles = roles.exclude(is_admin_role=True).exclude(code__in=["branch_manager"])
        if actor_is_branch_manager and actor_branch:
            branches_qs = branches_qs.filter(name=actor_branch)
            organizations_qs = organizations_qs.filter(branch__name=actor_branch)
            self.fields["branch"].initial = actor_branch
        self.fields["roles"].queryset = roles
        self.fields["allowed_platforms"].queryset = Platform.objects.filter(is_active=True).order_by("sort_order", "name")
        stations = Station.objects.filter(is_active=True).select_related("branch", "organization")
        if actor_is_branch_manager and actor_branch:
            stations = stations.filter(branch__name=actor_branch)
        self.fields["allowed_stations"].queryset = stations.order_by("branch__sort_order", "branch__name", "sort_order", "name")
        positions = Position.objects.filter(is_active=True).select_related("branch", "organization")
        if actor_is_branch_manager and actor_branch:
            positions = positions.filter(branch__name=actor_branch)
        self.fields["allowed_positions"].queryset = positions.order_by("branch__sort_order", "branch__name", "sort_order", "name")

        def grouped_choices(items):
            groups = {}
            for item in items:
                branch = item.branch.name if item.branch else "Без филиала"
                organization = item.organization.name if item.organization else "Без организации"
                groups.setdefault(f"{branch} — {organization}", []).append((item.pk, item.name))
            return list(groups.items())

        self.fields["allowed_stations"].choices = grouped_choices(self.fields["allowed_stations"].queryset)
        self.fields["allowed_positions"].choices = grouped_choices(self.fields["allowed_positions"].queryset)
        branch_names = list(branches_qs.values_list("name", flat=True))
        organization_names = list(organizations_qs.values_list("name", flat=True))
        user = self.instance if getattr(self.instance, "pk", None) else None
        if user:
            profile = getattr(user, "profile", None)
            if profile:
                if profile.branch and profile.branch not in branch_names:
                    branch_names.append(profile.branch)
                if profile.organization and profile.organization not in organization_names:
                    organization_names.append(profile.organization)
                selected_role = profile.roles.filter(is_active=True).order_by("sort_order", "name").first()
                self.fields["roles"].initial = [selected_role.pk] if selected_role else []
                self.fields["allowed_platforms"].initial = profile.allowed_platforms.values_list("pk", flat=True)
                self.fields["allowed_stations"].initial = profile.allowed_stations.values_list("pk", flat=True)
                self.fields["allowed_positions"].initial = profile.allowed_positions.values_list("pk", flat=True)
                for field in USER_PROFILE_FORM_FIELDS:
                    if field == "avatar":
                        continue
                    self.fields[field].initial = getattr(profile, field, None)
        for field_name, values, placeholder in (
            ("branch", branch_names, "Выберите филиал"),
            ("organization", organization_names, "Выберите организацию"),
        ):
            posted_value = self.data.get(field_name) if self.is_bound else self.initial.get(field_name)
            if posted_value and posted_value not in values:
                values.append(posted_value)
            self.fields[field_name].choices = [("", placeholder)] + [(value, value) for value in values]
            self.fields[field_name].widget.attrs["class"] = "form-select"

    def clean(self):
        cleaned_data = super().clean()
        branch = cleaned_data.get("branch")
        organization = cleaned_data.get("organization")
        if branch and organization:
            directory_matches = Organization.objects.filter(name=organization)
            if directory_matches.exists() and not directory_matches.filter(branch__name=branch).exists():
                self.add_error("organization", "Выбранная организация не относится к выбранному филиалу.")
        if getattr(self, "actor_is_branch_manager", False) and branch != getattr(self, "actor_branch", ""):
            self.add_error("branch", "Можно выбирать только свой филиал.")
        return cleaned_data



    class Meta:

        model = User

        fields = [
            "username",
            "first_name",
              "last_name",
              "email",
              "roles",
              "allowed_platforms",
              "allowed_stations",
              "allowed_positions",
              "is_staff",
            "is_superuser",
            "is_active",
            "password",
            "pnfl",
            "middle_name",
            "phone",
            "birth_date",
            "employee_pinfl",
            "branch",
            "organization",
            "department",
            "position",
            "avatar",
            "hrm_photo",
        ]


class ManagerAccountForm(AdminStyledModelForm):
    MANAGER_BRANCH = "branch"
    MANAGER_ORGANIZATION = "organization"
    MANAGER_TYPE_CHOICES = (
        (MANAGER_BRANCH, "Менеджер филиала"),
        (MANAGER_ORGANIZATION, "Менеджер организации"),
    )

    manager_type = forms.ChoiceField(choices=MANAGER_TYPE_CHOICES, widget=forms.RadioSelect)
    password = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False))
    phone = forms.CharField(required=False, max_length=32)
    branch = forms.ModelChoiceField(queryset=Branch.objects.none(), required=True)
    organization = forms.ModelChoiceField(queryset=Organization.objects.none(), required=False)

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        actor_profile = getattr(actor, "profile", None) if actor else None
        actor_branch = getattr(actor_profile, "branch", "") if actor_profile else ""
        actor_is_branch_manager = bool(
            actor_profile and actor_profile.roles.filter(code="branch_manager", is_active=True).exists()
        )
        self.actor_is_branch_manager = actor_is_branch_manager
        self.actor_branch = actor_branch
        branch_qs = Branch.objects.filter(is_active=True).order_by("sort_order", "name")
        organization_qs = Organization.objects.filter(
            is_active=True, branch__is_active=True
        ).select_related("branch").order_by("branch__sort_order", "branch__name", "sort_order", "name")
        if actor_is_branch_manager and actor_branch:
            branch_qs = branch_qs.filter(name=actor_branch)
            organization_qs = organization_qs.filter(branch__name=actor_branch)
            self.fields["manager_type"].choices = ((self.MANAGER_ORGANIZATION, "Менеджер организации"),)
            self.fields["manager_type"].initial = self.MANAGER_ORGANIZATION
            branch = branch_qs.first()
            if branch:
                self.fields["branch"].initial = branch.pk
        self.fields["branch"].queryset = branch_qs
        self.fields["organization"].queryset = organization_qs
        self.fields["branch"].empty_label = "Выберите филиал"
        self.fields["organization"].empty_label = "Выберите организацию"
        self.fields["branch"].widget.attrs["class"] = "form-select"
        self.fields["organization"].widget.attrs["class"] = "form-select"
        self.fields["password"].widget.attrs["placeholder"] = "Оставьте пустым для случайного пароля"

    def clean(self):
        cleaned_data = super().clean()
        manager_type = cleaned_data.get("manager_type")
        branch = cleaned_data.get("branch")
        organization = cleaned_data.get("organization")
        if manager_type == self.MANAGER_ORGANIZATION and not organization:
            self.add_error("organization", "Выберите организацию для менеджера организации.")
        if branch and organization and organization.branch_id != branch.id:
            self.add_error("organization", "Организация не относится к выбранному филиалу.")
        if getattr(self, "actor_is_branch_manager", False):
            if manager_type != self.MANAGER_ORGANIZATION:
                self.add_error("manager_type", "Можно создавать только менеджера организации.")
            if branch and branch.name != getattr(self, "actor_branch", ""):
                self.add_error("branch", "Можно выбирать только свой филиал.")
        return cleaned_data

    class Meta:
        model = User
        fields = [
            "username",
            "first_name",
            "last_name",
            "email",
            "is_active",
            "password",
            "manager_type",
            "phone",
            "branch",
            "organization",
        ]


USER_PROFILE_FORM_FIELDS = [
    "pnfl",
    "middle_name",
    "phone",
    "birth_date",
    "employee_pinfl",
    "branch",
    "organization",
    "department",
    "position",
    "avatar",
    "hrm_photo",
]

