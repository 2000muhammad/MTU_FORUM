from django.db import migrations


class Migration(migrations.Migration):
    """Step 3 of 3: drop the old one-language columns."""

    dependencies = [("core", "0063_merge_dashboard_quotes")]

    operations = [
        migrations.AlterModelOptions(name="dashboardquote", options={"ordering": ["sort_order", "id"]}),
        migrations.RemoveField(model_name="dashboardquote", name="language"),
        migrations.RemoveField(model_name="dashboardquote", name="text"),
        migrations.RemoveField(model_name="dashboardquote", name="author"),
    ]
