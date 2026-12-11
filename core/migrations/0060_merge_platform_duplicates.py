from django.db import migrations


def merge_into_platforms(apps, schema_editor):
    """Step 2 of 3: copy ``platform`` into ``platforms`` and fold the per-platform
    duplicates (same branch, organization and name) into a single record."""
    UserProfile = apps.get_model("core", "UserProfile")
    for model_name, access_field in (("Station", "allowed_stations"), ("Position", "allowed_positions")):
        model = apps.get_model("core", model_name)
        through = getattr(UserProfile, access_field).through
        record_column = f"{model_name.lower()}_id"
        keepers = {}
        for record in model.objects.order_by("id"):
            key = (record.branch_id, record.organization_id, record.name)
            keeper = keepers.get(key)
            # Records without a branch/organization are never merged: the
            # database also treats their NULLs as distinct.
            if keeper is None or record.branch_id is None or record.organization_id is None:
                keepers.setdefault(key, record)
                if record.platform_id:
                    record.platforms.add(record.platform_id)
                continue
            if record.platform_id:
                keeper.platforms.add(record.platform_id)
            changed = []
            if record.is_active and not keeper.is_active:
                keeper.is_active = True
                changed.append("is_active")
            if model_name == "Station" and not keeper.code and record.code:
                keeper.code = record.code
                changed.append("code")
            if changed:
                keeper.save(update_fields=changed)
            # Users who had access to the duplicate keep it through the kept record.
            for link in through.objects.filter(**{record_column: record.pk}):
                through.objects.get_or_create(userprofile_id=link.userprofile_id, **{record_column: keeper.pk})
            through.objects.filter(**{record_column: record.pk}).delete()
            record.delete()


def restore_single_platform(apps, schema_editor):
    """Reverse: the first platform becomes the single one again (others are dropped)."""
    for model_name in ("Station", "Position"):
        model = apps.get_model("core", model_name)
        for record in model.objects.all():
            first = record.platforms.order_by("sort_order", "name", "id").first()
            if first and record.platform_id != first.pk:
                record.platform_id = first.pk
                record.save(update_fields=["platform"])


class Migration(migrations.Migration):
    dependencies = [("core", "0059_station_position_platforms")]
    operations = [migrations.RunPython(merge_into_platforms, restore_single_platform)]
