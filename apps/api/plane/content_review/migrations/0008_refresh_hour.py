from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("content_review", "0007_approval_limit"),
    ]

    operations = [
        migrations.AddField(
            model_name="contentreviewsettings",
            name="refresh_hour",
            field=models.PositiveSmallIntegerField(default=9),
        ),
        migrations.AddField(
            model_name="contentreviewsettings",
            name="refreshed_before_change",
            field=models.DateTimeField(null=True),
        ),
    ]
