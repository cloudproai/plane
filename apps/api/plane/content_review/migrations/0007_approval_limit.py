from django.db import migrations, models


def raise_the_old_limit(apps, schema_editor):
    """Projects got the limit of 5 when it became a setting, without anyone choosing it."""
    settings = apps.get_model("content_review", "ContentReviewSettings")
    settings.objects.filter(min_approval_score=5).update(min_approval_score=6)


class Migration(migrations.Migration):
    dependencies = [
        ("content_review", "0006_linkedin_and_zoho"),
    ]

    operations = [
        migrations.AlterField(
            model_name="contentreviewsettings",
            name="min_approval_score",
            field=models.PositiveSmallIntegerField(default=6),
        ),
        migrations.RunPython(raise_the_old_limit, migrations.RunPython.noop),
    ]
