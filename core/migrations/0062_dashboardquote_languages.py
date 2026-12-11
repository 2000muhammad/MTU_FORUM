from django.db import migrations, models

LANGUAGE_SUFFIXES = ("ru", "uz", "uz_new", "uz_cyrl", "en")


class Migration(migrations.Migration):
    """Step 1 of 3: a quote gets a text and an author field for every site language."""

    dependencies = [("core", "0061_remove_single_platform")]

    operations = [
        *[
            migrations.AddField(
                model_name="dashboardquote",
                name=f"text_{suffix}",
                field=models.TextField(blank=True, max_length=500),
            )
            for suffix in LANGUAGE_SUFFIXES
        ],
        *[
            migrations.AddField(
                model_name="dashboardquote",
                name=f"author_{suffix}",
                field=models.CharField(blank=True, max_length=180),
            )
            for suffix in LANGUAGE_SUFFIXES
        ],
    ]
