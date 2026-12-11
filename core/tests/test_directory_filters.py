from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from core.models import Branch, Organization, Platform, Position, SiteRole, Station, UserProfile
from core.excel_utils import build_xlsx
from core.utils import user_can_api_settings, user_can_site_settings


class DirectoryFilterTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("directory-admin", password="test-password")
        self.client.force_login(self.admin)
        self.branch_one = Branch.objects.create(name="North branch", code="north")
        self.branch_two = Branch.objects.create(name="South branch", code="south")
        self.organization_one = Organization.objects.create(
            branch=self.branch_one,
            name="North organization",
            code="north-org",
        )
        self.organization_two = Organization.objects.create(
            branch=self.branch_two,
            name="South organization",
            code="south-org",
        )
        self.active_station = Station.objects.create(
            branch=self.branch_one,
            organization=self.organization_one,
            name="Central enterprise",
            code="central-enterprise",
        )
        self.inactive_station = Station.objects.create(
            branch=self.branch_two,
            organization=self.organization_two,
            name="Remote enterprise",
            code="remote-enterprise",
            is_active=False,
        )
        self.north_position = Position.objects.create(
            branch=self.branch_one,
            organization=self.organization_one,
            name="North engineer",
        )
        self.south_position = Position.objects.create(
            branch=self.branch_two,
            organization=self.organization_two,
            name="South engineer",
        )

    def test_station_search_and_status_filter(self):
        response = self.client.get(
            reverse("settings_section", kwargs={"section": "stations"}),
            {"station_q": "Remote", "station_status": "inactive"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["station_rows"].object_list), [self.inactive_station])

    def test_station_branch_filter(self):
        response = self.client.get(
            reverse("settings_section", kwargs={"section": "stations"}),
            {"station_branch": self.branch_one.pk},
        )

        self.assertEqual(list(response.context["station_rows"].object_list), [self.active_station])

    def test_one_station_serves_several_platforms(self):
        platform_a = Platform.objects.create(name="Platform A", code="platform-a")
        platform_b = Platform.objects.create(name="Platform B", code="platform-b")
        platform_c = Platform.objects.create(name="Platform C", code="platform-c")
        shared = Station.objects.create(
            branch=self.branch_one,
            organization=self.organization_one,
            name="Shared station",
        )
        shared.platforms.add(platform_a, platform_b)

        for platform, expected in ((platform_a, True), (platform_b, True), (platform_c, False)):
            ids = [row["id"] for row in self.client.get(reverse("public_stations_api"), {"platform": platform.name}).json()["results"]]
            self.assertEqual(shared.pk in ids, expected, platform.name)
            self.assertEqual(ids.count(shared.pk), int(expected))
        row = next(
            row for row in self.client.get(reverse("public_stations_api")).json()["results"] if row["id"] == shared.pk
        )
        self.assertEqual(row["platform_ids"], [platform_a.pk, platform_b.pk])

        listing = self.client.get(
            reverse("settings_section", kwargs={"section": "stations"}), {"station_platform": platform_b.pk}
        )
        self.assertEqual(list(listing.context["station_rows"].object_list), [shared])
        self.assertContains(listing, "Platform A, Platform B")

    def test_station_edit_form_saves_several_platforms(self):
        platform_a = Platform.objects.create(name="Platform A", code="platform-a")
        platform_b = Platform.objects.create(name="Platform B", code="platform-b")
        data = {
            "section": "station",
            "action": "save",
            "record_id": self.active_station.pk,
            "branch": self.branch_one.pk,
            "organization": self.organization_one.pk,
            "name": self.active_station.name,
            "sort_order": "1",
            "is_active": "on",
        }
        url = reverse("settings_section", kwargs={"section": "stations"})

        self.client.post(url, {**data, "platforms": [platform_a.pk, platform_b.pk]})
        self.assertEqual(set(self.active_station.platforms.all()), {platform_a, platform_b})

        # the React editor still posts a single "platform"
        self.client.post(url, {**data, "platform": platform_b.pk})
        self.assertEqual(set(self.active_station.platforms.all()), {platform_b})
        self.assertEqual(Station.objects.filter(name=self.active_station.name).count(), 1)

    def test_new_directory_form_uses_first_available_sort_order(self):
        for order in (1, 2, 3, 5):
            Platform.objects.create(name=f"Ordered platform {order}", sort_order=order)

        response = self.client.get(reverse("settings_section", kwargs={"section": "platforms"}))

        self.assertEqual(response.context["platform_form"].initial["sort_order"], 4)

    def test_add_forms_hide_automatic_sort_order_field(self):
        for section in (
            "stations", "positions", "platforms", "web-platforms", "channels",
            "branches", "organizations", "roles", "quotes",
        ):
            response = self.client.get(reverse("settings_section", kwargs={"section": section}))
            self.assertNotContains(response, 'id="id_sort_order"')

    def test_new_directory_record_fills_sort_order_gap_when_value_is_zero(self):
        for order in (1, 2, 3, 5):
            Platform.objects.create(name=f"Existing platform {order}", sort_order=order)

        response = self.client.post(
            reverse("settings_section", kwargs={"section": "platforms"}),
            {
                "section": "platform",
                "action": "save",
                "name": "Gap platform",
                "sort_order": "0",
                "is_active": "on",
            },
        )

        self.assertRedirects(response, reverse("settings_section", kwargs={"section": "platforms"}))
        self.assertEqual(Platform.objects.get(name="Gap platform").sort_order, 4)

    def _add_station(self, **extra):
        data = {
            "section": "station",
            "action": "save",
            "multi_scope": "1",
            "branch_ids": [self.branch_one.pk, self.branch_two.pk],
            "organization_ids": [self.organization_one.pk, self.organization_two.pk],
            "name": "Multi enterprise",
            "sort_order": "4",
            "is_active": "on",
        }
        data.update(extra)
        return self.client.post(reverse("settings_section", kwargs={"section": "stations"}), data, follow=True)

    def test_station_creation_makes_one_record_for_several_platforms(self):
        platform_a = Platform.objects.create(name="Multi platform A")
        platform_b = Platform.objects.create(name="Multi platform B")

        response = self._add_station(
            platform_ids=[platform_a.pk, platform_b.pk],
            branch_ids=[self.branch_one.pk],
            organization_ids=[self.organization_one.pk],
        )

        self.assertRedirects(response, reverse("settings_section", kwargs={"section": "stations"}))
        created = Station.objects.get(name="Multi enterprise")
        self.assertEqual(set(created.platforms.all()), {platform_a, platform_b})
        self.assertContains(response, "Создано записей: 1.")

    def test_adding_same_station_again_extends_its_platforms(self):
        platform_a = Platform.objects.create(name="Multi platform A")
        platform_b = Platform.objects.create(name="Multi platform B")
        scope = {"branch_ids": [self.branch_one.pk], "organization_ids": [self.organization_one.pk]}

        self._add_station(platform_ids=[platform_a.pk], **scope)
        self._add_station(platform_ids=[platform_b.pk], **scope)

        created = Station.objects.get(name="Multi enterprise")
        self.assertEqual(set(created.platforms.all()), {platform_a, platform_b})

    def test_position_creation_makes_one_record_for_several_platforms(self):
        platform_a = Platform.objects.create(name="Position platform A")
        platform_b = Platform.objects.create(name="Position platform B")
        url = reverse("settings_section", kwargs={"section": "positions"})
        data = {
            "section": "position",
            "action": "save",
            "multi_scope": "1",
            "branch_ids": [self.branch_one.pk],
            "organization_ids": [self.organization_one.pk],
            "name": "Single platform position",
            "is_active": "on",
        }

        self.client.post(url, {**data, "platform_ids": [platform_a.pk, platform_b.pk]})

        created = Position.objects.get(name="Single platform position")
        self.assertEqual(set(created.platforms.all()), {platform_a, platform_b})

    def test_station_creation_requires_a_platform(self):
        response = self._add_station()

        self.assertFalse(Station.objects.filter(name="Multi enterprise").exists())
        self.assertContains(response, "Выберите хотя бы одну платформу.")

    def test_station_and_position_forms_render_multi_scope_choices(self):
        Platform.objects.create(name="Form platform")
        station_response = self.client.get(reverse("settings_section", kwargs={"section": "stations"}))
        position_response = self.client.get(reverse("settings_section", kwargs={"section": "positions"}))
        for response in (station_response, position_response):
            self.assertContains(response, 'type="checkbox" name="platform_ids"')
            self.assertContains(response, 'type="checkbox" name="platforms"')
            self.assertContains(response, 'name="branch_ids"')
            self.assertContains(response, 'name="organization_ids"')
            self.assertContains(response, 'name="multi_scope" value="1"')

    def test_station_excel_export_and_sample_include_platform(self):
        platform = Platform.objects.create(name="Export platform", code="export-platform")
        second = Platform.objects.create(name="Second export platform")
        self.active_station.platforms.add(platform, second)

        export_response = self.client.get(
            reverse("dictionary_excel", kwargs={"section": "stations", "mode": "export"})
        )
        sample_response = self.client.get(
            reverse("dictionary_excel", kwargs={"section": "stations", "mode": "sample"})
        )

        self.assertIn("platform", export_response.context["headers"])
        self.assertEqual(export_response.context["rows"][0][1], "Export platform; Second export platform")
        self.assertIn("platform", sample_response.context["headers"])

    def test_position_excel_import_assigns_platform(self):
        platform = Platform.objects.create(name="Imported platform", code="imported-platform")
        content = build_xlsx(
            ["id", "platform", "branch", "organization", "name", "is_active", "sort_order"],
            [["", platform.code, self.branch_one.code, self.organization_one.code, "Imported position", "1", "7"]],
        )
        upload = SimpleUploadedFile(
            "positions.xlsx",
            content,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        response = self.client.post(
            reverse("dictionary_excel", kwargs={"section": "positions", "mode": "import"}),
            {"file": upload},
        )

        self.assertRedirects(response, reverse("settings_section", kwargs={"section": "positions"}))
        imported = Position.objects.get(name="Imported position")
        self.assertEqual(list(imported.platforms.all()), [platform])

    def _import(self, section, headers, rows, filename="import.xlsx", content=None):
        upload = SimpleUploadedFile(
            filename,
            content if content is not None else build_xlsx(headers, rows),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        return self.client.post(
            reverse("dictionary_excel", kwargs={"section": section, "mode": "import"}),
            {"file": upload},
            follow=True,
        )

    def test_station_sample_file_imports_into_empty_directories(self):
        # The downloadable sample names a platform, branch and organization that
        # do not exist yet; an administrator's import must create them.
        response = self._import(
            "stations",
            ["id", "platform", "branch", "organization", "name", "code", "is_active", "sort_order"],
            [["", "MTU FORUM", "Toshkent filiali", "Axborot texnologiyalari markazi", "Станция Ахангаран", "AG", "1", "10"]],
        )

        station = Station.objects.get(name="Станция Ахангаран")
        self.assertEqual(station.platform_names, "MTU FORUM")
        self.assertEqual(station.branch.name, "Toshkent filiali")
        self.assertEqual(station.organization.name, "Axborot texnologiyalari markazi")
        self.assertEqual(station.organization.branch, station.branch)
        self.assertContains(response, "Импортировано строк: 1.")

    def test_station_import_accepts_russian_headers_and_reports_skipped_rows(self):
        response = self._import(
            "stations",
            ["Филиал", "Организация", "Название", "Код"],
            [
                [self.branch_one.name, self.organization_one.name, "Russian header station", "RHS"],
                ["", "", "No branch station", "NBS"],
            ],
        )

        self.assertTrue(Station.objects.filter(name="Russian header station", branch=self.branch_one).exists())
        self.assertFalse(Station.objects.filter(name="No branch station").exists())
        self.assertContains(response, "Импортировано строк: 1.")
        self.assertContains(response, "Пропущено строк: 1.")
        self.assertContains(response, "строка 3: не указан филиал")

    def test_station_import_same_name_in_another_organization(self):
        response = self._import(
            "stations",
            ["branch", "organization", "name"],
            [[self.branch_one.name, "Second north organization", self.active_station.name]],
        )

        self.assertContains(response, "Импортировано строк: 1.")
        self.assertEqual(Station.objects.filter(name=self.active_station.name).count(), 2)
        self.active_station.refresh_from_db()
        self.assertEqual(self.active_station.organization, self.organization_one)

    def test_station_import_reads_several_platforms_from_one_cell(self):
        self._import(
            "stations",
            ["platform", "branch", "organization", "name"],
            [["Import platform A; Import platform B", self.branch_one.name, self.organization_one.name, "Two platform station"]],
        )

        station = Station.objects.get(name="Two platform station")
        self.assertEqual(station.platform_names, "Import platform A, Import platform B")

    def test_import_rejects_non_xlsx_file_with_message(self):
        response = self._import("stations", [], [], filename="stations.csv", content=b"name;code\nA;B\n")

        self.assertContains(response, "Не удалось прочитать файл")

    def test_import_reads_first_sheet_even_if_not_named_sheet1(self):
        import io
        import zipfile

        source = zipfile.ZipFile(io.BytesIO(build_xlsx(
            ["branch", "organization", "name"],
            [[self.branch_one.name, self.organization_one.name, "Renamed sheet station"]],
        )))
        renamed = io.BytesIO()
        with zipfile.ZipFile(renamed, "w") as target:
            for item in source.namelist():
                data = source.read(item).replace(b"sheet1.xml", b"data7.xml")
                target.writestr(item.replace("sheet1.xml", "data7.xml"), data)

        self._import("stations", [], [], content=renamed.getvalue())

        self.assertTrue(Station.objects.filter(name="Renamed sheet station").exists())

    def test_position_organization_filter(self):
        response = self.client.get(
            reverse("settings_section", kwargs={"section": "positions"}),
            {"position_organization": self.organization_two.pk},
        )

        self.assertEqual(list(response.context["position_rows"].object_list), [self.south_position])

    def test_position_list_is_paginated(self):
        Position.objects.bulk_create([
            Position(
                branch=self.branch_one,
                organization=self.organization_one,
                name=f"Position {number:02d}",
            )
            for number in range(39)
        ])

        response = self.client.get(reverse("settings_section", kwargs={"section": "positions"}))

        page = response.context["position_rows"]
        self.assertEqual(page.paginator.count, 41)
        self.assertEqual(page.paginator.num_pages, 2)
        self.assertEqual(len(page.object_list), 40)

    def test_bulk_station_status_change_updates_selected_rows_only(self):
        response = self.client.post(
            reverse("settings_section", kwargs={"section": "stations"}),
            {
                "section": "station_bulk",
                "action": "bulk_deactivate",
                "selected_ids": [self.active_station.pk],
            },
        )

        self.assertRedirects(response, reverse("settings_section", kwargs={"section": "stations"}))
        self.active_station.refresh_from_db()
        self.inactive_station.refresh_from_db()
        self.assertFalse(self.active_station.is_active)
        self.assertFalse(self.inactive_station.is_active)

    def test_bulk_delete_removes_only_selected_stations(self):
        response = self.client.post(
            reverse("settings_section", kwargs={"section": "stations"}),
            {
                "section": "station_bulk",
                "action": "bulk_delete",
                "selected_ids": [self.active_station.pk],
            },
        )

        self.assertRedirects(response, reverse("settings_section", kwargs={"section": "stations"}))
        self.assertFalse(Station.objects.filter(pk=self.active_station.pk).exists())
        self.assertTrue(Station.objects.filter(pk=self.inactive_station.pk).exists())

    def test_bulk_delete_removes_selected_positions(self):
        response = self.client.post(
            reverse("settings_section", kwargs={"section": "positions"}),
            {
                "section": "position_bulk",
                "action": "bulk_delete",
                "selected_ids": [self.north_position.pk, self.south_position.pk],
            },
        )

        self.assertRedirects(response, reverse("settings_section", kwargs={"section": "positions"}))
        self.assertFalse(Position.objects.filter(pk__in=[self.north_position.pk, self.south_position.pk]).exists())

    def test_bulk_actions_are_available_in_every_directory(self):
        expected_forms = {
            "stations": "station-bulk-form",
            "positions": "position-bulk-form",
            "platforms": "platform-bulk-form",
            "web-platforms": "web-platform-bulk-form",
            "channels": "channel-bulk-form",
            "branches": "branch-bulk-form",
            "organizations": "organization-bulk-form",
            "roles": "role-bulk-form",
            "quotes": "quote-bulk-form",
        }
        for section, form_id in expected_forms.items():
            with self.subTest(section=section):
                response = self.client.get(reverse("settings_section", kwargs={"section": section}))
                self.assertContains(response, f'id="{form_id}"')
                self.assertContains(response, "Удалить выбранное")

    def test_bulk_platform_actions_update_and_delete_selected_records(self):
        first = Platform.objects.create(name="Bulk platform A")
        second = Platform.objects.create(name="Bulk platform B")
        deactivate = self.client.post(
            reverse("settings_section", kwargs={"section": "platforms"}),
            {"section": "platform_bulk", "action": "bulk_deactivate", "selected_ids": [first.pk]},
        )
        self.assertRedirects(deactivate, reverse("settings_section", kwargs={"section": "platforms"}))
        first.refresh_from_db()
        self.assertFalse(first.is_active)
        self.assertTrue(second.is_active)

        delete = self.client.post(
            reverse("settings_section", kwargs={"section": "platforms"}),
            {"section": "platform_bulk", "action": "bulk_delete", "selected_ids": [first.pk]},
        )
        self.assertRedirects(delete, reverse("settings_section", kwargs={"section": "platforms"}))
        self.assertFalse(Platform.objects.filter(pk=first.pk).exists())
        self.assertTrue(Platform.objects.filter(pk=second.pk).exists())

    def test_bulk_position_move_updates_branch_and_organization(self):
        platform = Platform.objects.create(name="Destination platform", code="destination-platform")
        response = self.client.post(
            reverse("settings_section", kwargs={"section": "positions"}),
            {
                "section": "position_bulk",
                "action": "bulk_move",
                "selected_ids": [self.north_position.pk],
                "bulk_platform": platform.pk,
                "bulk_branch": self.branch_two.pk,
                "bulk_organization": self.organization_two.pk,
            },
        )

        self.assertRedirects(response, reverse("settings_section", kwargs={"section": "positions"}))
        self.north_position.refresh_from_db()
        self.assertEqual(self.north_position.organization, self.organization_two)
        self.assertEqual(self.north_position.branch, self.branch_two)
        self.assertEqual(list(self.north_position.platforms.all()), [platform])

    def test_bulk_move_accepts_several_platforms(self):
        first = Platform.objects.create(name="Destination one", code="destination-one")
        second = Platform.objects.create(name="Destination two", code="destination-two")
        response = self.client.post(
            reverse("settings_section", kwargs={"section": "positions"}),
            {
                "section": "position_bulk",
                "action": "bulk_move",
                "selected_ids": [self.north_position.pk],
                "bulk_platform": [first.pk, second.pk],
                "bulk_branch": self.branch_two.pk,
                "bulk_organization": self.organization_two.pk,
            },
        )

        self.assertRedirects(response, reverse("settings_section", kwargs={"section": "positions"}))
        self.north_position.refresh_from_db()
        self.assertEqual(self.north_position.organization, self.organization_two)
        self.assertEqual(set(self.north_position.platforms.all()), {first, second})

    def test_bulk_move_without_organization_is_validated(self):
        response = self.client.post(
            reverse("settings_section", kwargs={"section": "positions"}),
            {
                "section": "position_bulk",
                "action": "bulk_move",
                "selected_ids": [self.north_position.pk],
                "bulk_organization": "",
            },
        )

        self.assertRedirects(response, reverse("settings_section", kwargs={"section": "positions"}))
        self.north_position.refresh_from_db()
        self.assertEqual(self.north_position.organization, self.organization_one)

    def test_branch_manager_cannot_bulk_move_to_another_branch(self):
        platform = Platform.objects.create(name="Restricted platform", code="restricted-platform")
        branch_role = SiteRole.objects.create(name="Branch manager", code="branch_manager")
        branch_manager = User.objects.create_user("directory-branch-manager", password="test-password")
        profile = UserProfile.objects.create(user=branch_manager, branch=self.branch_one.name)
        profile.roles.add(branch_role)
        self.client.force_login(branch_manager)

        response = self.client.post(
            reverse("settings_section", kwargs={"section": "positions"}),
            {
                "section": "position_bulk",
                "action": "bulk_move",
                "selected_ids": [self.north_position.pk],
                "bulk_platform": platform.pk,
                "bulk_branch": self.branch_two.pk,
                "bulk_organization": self.organization_two.pk,
            },
        )

        self.assertEqual(response.status_code, 404)
        self.north_position.refresh_from_db()
        self.assertEqual(self.north_position.organization, self.organization_one)

    def test_compact_directory_controls_are_rendered(self):
        station_response = self.client.get(reverse("settings_section", kwargs={"section": "stations"}))
        position_response = self.client.get(reverse("settings_section", kwargs={"section": "positions"}))

        self.assertContains(station_response, 'id="station-bulk-form"')
        self.assertContains(station_response, 'id="station-edit-dialog"')
        self.assertContains(position_response, 'id="position-bulk-form"')
        self.assertContains(position_response, 'id="position-edit-dialog"')
        self.assertContains(station_response, 'data-directory-bulk-delete')
        self.assertContains(position_response, 'data-directory-bulk-delete')

    def test_manager_account_types_are_hidden_from_editable_roles(self):
        SiteRole.objects.create(name="Branch manager", code="branch_manager")
        SiteRole.objects.create(name="Organization manager", code="organization_manager")
        ordinary_role = SiteRole.objects.create(name="Operator", code="operator")

        response = self.client.get(reverse("settings_section", kwargs={"section": "roles"}))

        visible_roles = response.context["roles"]
        self.assertIn(ordinary_role, visible_roles)
        self.assertFalse(visible_roles.filter(code__in=["branch_manager", "organization_manager"]).exists())

    def test_modal_record_id_updates_existing_station(self):
        response = self.client.post(
            reverse("settings_section", kwargs={"section": "stations"}),
            {
                "section": "station",
                "action": "save",
                "record_id": self.active_station.pk,
                "branch": self.branch_one.pk,
                "organization": self.organization_one.pk,
                "name": "Renamed enterprise",
                "sort_order": 7,
                "is_active": "on",
            },
        )

        self.assertRedirects(response, reverse("settings_section", kwargs={"section": "stations"}))
        self.active_station.refresh_from_db()
        self.assertEqual(self.active_station.name, "Renamed enterprise")
        self.assertEqual(self.active_station.sort_order, 7)


class DirectoryRoleVisibilityTests(TestCase):
    def setUp(self):
        self.platform_a = Platform.objects.create(name="Platform A", code="platform-a")
        self.platform_b = Platform.objects.create(name="Platform B", code="platform-b")
        self.branch_a = Branch.objects.create(name="Branch A", code="branch-a")
        self.branch_b = Branch.objects.create(name="Branch B", code="branch-b")
        self.organization_a = Organization.objects.create(
            branch=self.branch_a, name="Organization A", code="organization-a"
        )
        self.organization_b = Organization.objects.create(
            branch=self.branch_b, name="Organization B", code="organization-b"
        )
        self.station_platform_a = Station.objects.create(
            branch=self.branch_a,
            organization=self.organization_a,
            name="Shared name",
        )
        self.station_platform_a.platforms.add(self.platform_a)
        self.station_platform_b = Station.objects.create(
            branch=self.branch_a,
            organization=self.organization_a,
            name="Second name",
        )
        self.station_platform_b.platforms.add(self.platform_b)
        self.station_scope_b = Station.objects.create(
            branch=self.branch_b,
            organization=self.organization_b,
            name="Shared name",
        )
        self.station_scope_b.platforms.add(self.platform_b)
        self.branch_role = SiteRole.objects.create(name="Branch manager", code="branch_manager")
        self.organization_role = SiteRole.objects.create(name="Organization manager", code="organization_manager")

    def _manager(self, username, role, branch, organization=""):
        user = User.objects.create_user(username, password="test-password")
        profile = UserProfile.objects.create(user=user, branch=branch, organization=organization)
        profile.roles.add(role)
        return user

    def _visible_station_ids(self, user):
        self.client.force_login(user)
        response = self.client.get(reverse("react_directory_api", kwargs={"section": "stations"}))
        self.assertEqual(response.status_code, 200)
        return {row["id"] for row in response.json()["rows"]}

    def test_every_role_sees_only_its_directory_scope(self):
        admin = User.objects.create_superuser("visibility-admin", password="test-password")
        branch_a_manager = self._manager("branch-a-manager", self.branch_role, self.branch_a.name)
        branch_b_manager = self._manager("branch-b-manager", self.branch_role, self.branch_b.name)
        organization_a_manager = self._manager(
            "organization-a-manager", self.organization_role, self.branch_a.name, self.organization_a.name
        )
        organization_b_manager = self._manager(
            "organization-b-manager", self.organization_role, self.branch_b.name, self.organization_b.name
        )

        first_two = {self.station_platform_a.id, self.station_platform_b.id}
        last_one = {self.station_scope_b.id}
        self.assertEqual(self._visible_station_ids(admin), first_two | last_one)
        self.assertEqual(self._visible_station_ids(branch_a_manager), first_two)
        self.assertEqual(self._visible_station_ids(branch_b_manager), last_one)
        self.assertEqual(self._visible_station_ids(organization_a_manager), first_two)
        self.assertEqual(self._visible_station_ids(organization_b_manager), last_one)

    def test_regular_user_only_receives_assigned_station(self):
        user = User.objects.create_user("limited-user", password="test-password")
        profile = UserProfile.objects.create(user=user)
        profile.allowed_platforms.add(self.platform_a)
        profile.allowed_stations.add(self.station_platform_a)
        self.client.force_login(user)

        response = self.client.get(reverse("public_stations_api"), {"platform": self.platform_a.name})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()["results"]], [self.station_platform_a.id])

    def test_public_directory_is_filtered_by_selected_platform(self):
        response = self.client.get(reverse("public_stations_api"), {"platform": self.platform_b.name})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {row["id"] for row in response.json()["results"]},
            {self.station_platform_b.id, self.station_scope_b.id},
        )

    def test_custom_admin_role_like_akt_sees_every_scope_and_has_full_admin_access(self):
        akt_role = SiteRole.objects.create(
            name="AKT",
            code="akt",
            is_admin_role=True,
            can_directories=True,
            can_api_settings=False,
            can_site_settings=False,
        )
        akt_user = User.objects.create_user("akt-user", password="test-password")
        profile = UserProfile.objects.create(
            user=akt_user,
            branch=self.branch_a.name,
            organization=self.organization_a.name,
        )
        profile.roles.add(akt_role)

        self.assertEqual(
            self._visible_station_ids(akt_user),
            {self.station_platform_a.id, self.station_platform_b.id, self.station_scope_b.id},
        )
        self.assertTrue(user_can_api_settings(akt_user))
        self.assertTrue(user_can_site_settings(akt_user))

    def test_non_admin_custom_role_only_sees_explicitly_assigned_directories(self):
        staff_role = SiteRole.objects.create(
            name="Scoped AKT",
            code="scoped-akt",
            is_staff_role=True,
            can_directories=True,
        )
        user = User.objects.create_user("scoped-akt-user", password="test-password")
        profile = UserProfile.objects.create(user=user)
        profile.roles.add(staff_role)
        profile.allowed_platforms.add(self.platform_a)
        profile.allowed_stations.add(self.station_platform_a)

        self.assertEqual(self._visible_station_ids(user), {self.station_platform_a.id})
