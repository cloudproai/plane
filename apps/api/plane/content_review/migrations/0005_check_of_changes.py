from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("content_review", "0004_review_settings_rules"),
    ]

    operations = [
        migrations.AddField(
            model_name="contentreview",
            name="is_check",
            field=models.BooleanField(default=False),
        ),
    ]
