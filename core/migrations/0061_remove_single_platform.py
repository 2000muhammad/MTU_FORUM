from django.db import migrations, models


class Migration(migrations.Migration):
    """Step 3 of 3: drop the old single ``platform`` and make the name unique
    inside an organization."""

    dependencies = [("core", "0060_merge_platform_duplicates")]

    operations = [
        migrations.RemoveField(model_name="station", name="platform"),
        migrations.RemoveField(model_name="position", name="platform"),
        migrations.AddConstraint(
            model_name="station",
            constraint=models.UniqueConstraint(fields=("branch", "organization", "name"), name="unique_station_branch_org_name"),
        ),
        migrations.AddConstraint(
            model_name="position",
            constraint=models.UniqueConstraint(fields=("branch", "organization", "name"), name="unique_position_branch_org_name"),
        ),
    ]
