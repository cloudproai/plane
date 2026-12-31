from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("content_review", "0008_refresh_hour"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="linkedinconnection",
            name="content_linkedin_one_per_project",
        ),
    ]
