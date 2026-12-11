from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    """Step 1 of 3: add the many-to-many ``platforms`` next to the old ``platform``."""

    dependencies = [("core", "0058_intakerequest_internal_notes")]

    operations = [
        migrations.RemoveConstraint(model_name="station", name="unique_station_scope_name"),
        migrations.RemoveConstraint(model_name="position", name="unique_position_scope_name"),
        # Free the reverse names "stations" / "positions" for the new relation.
        migrations.AlterField(
            model_name="station",
            name="platform",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="core.platform"),
        ),
        migrations.AlterField(
            model_name="position",
            name="platform",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="core.platform"),
        ),
        migrations.AddField(
            model_name="station",
            name="platforms",
            field=models.ManyToManyField(blank=True, related_name="stations", to="core.platform"),
        ),
        migrations.AddField(
            model_name="position",
            name="platforms",
            field=models.ManyToManyField(blank=True, related_name="positions", to="core.platform"),
        ),
    ]
