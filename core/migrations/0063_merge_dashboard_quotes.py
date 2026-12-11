from django.db import migrations

from core.uz_alphabet import convert_uzbek

UZBEK = ("uz", "uz-new", "uz-cyrl")


def _suffix(language):
    return language.replace("-", "_")


def merge_quotes(apps, schema_editor):
    """Step 2 of 3: the per-language rows of one quote become a single record.

    Rows of different languages that share a sort order are translations of
    the same quote (this is how the built-in quotes were seeded). A second row
    of the same language with that sort order starts a new quote.
    """
    DashboardQuote = apps.get_model("core", "DashboardQuote")
    groups_by_order = {}
    for row in DashboardQuote.objects.order_by("sort_order", "id"):
        groups = groups_by_order.setdefault(row.sort_order, [])
        group = next((item for item in groups if row.language not in item), None)
        if group is None:
            group = {}
            groups.append(group)
        group[row.language] = row

    next_order = 1
    for sort_order in sorted(groups_by_order):
        for group in groups_by_order[sort_order]:
            keeper = min(group.values(), key=lambda row: row.pk)
            for language, row in group.items():
                setattr(keeper, f"text_{_suffix(language)}", row.text)
                setattr(keeper, f"author_{_suffix(language)}", row.author)
            # The other Uzbek alphabets are derived from the one that exists.
            for prefix in ("text", "author"):
                source = next((code for code in UZBEK if getattr(keeper, f"{prefix}_{_suffix(code)}")), None)
                for code in UZBEK:
                    if source and not getattr(keeper, f"{prefix}_{_suffix(code)}"):
                        setattr(
                            keeper,
                            f"{prefix}_{_suffix(code)}",
                            convert_uzbek(getattr(keeper, f"{prefix}_{_suffix(source)}"), source, code),
                        )
            keeper.is_active = any(row.is_active for row in group.values())
            keeper.sort_order = next_order
            next_order += 1
            keeper.save()
            for row in group.values():
                if row.pk != keeper.pk:
                    row.delete()


def split_quotes(apps, schema_editor):
    """Reverse: one row per language again (Özbekça has no row in the old layout)."""
    DashboardQuote = apps.get_model("core", "DashboardQuote")
    for quote in list(DashboardQuote.objects.all()):
        first = True
        for language in ("ru", "uz", "uz-cyrl", "en"):
            text = getattr(quote, f"text_{_suffix(language)}")
            if not text:
                continue
            values = {
                "language": language,
                "text": text,
                "author": getattr(quote, f"author_{_suffix(language)}"),
            }
            if first:
                for name, value in values.items():
                    setattr(quote, name, value)
                quote.save()
                first = False
            else:
                DashboardQuote.objects.create(is_active=quote.is_active, sort_order=quote.sort_order, **values)


class Migration(migrations.Migration):
    dependencies = [("core", "0062_dashboardquote_languages")]
    operations = [migrations.RunPython(merge_quotes, split_quotes)]
