import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("django_machine_auth", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="machineapikey",
            name="key_hint",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Non-secret start of the raw key, for telling keys apart. Empty for keys created before 0.4.0.",
                max_length=32,
            ),
        ),
        migrations.AddField(
            model_name="machineapikey",
            name="parent",
            field=models.ForeignKey(
                blank=True,
                help_text="Key this key was delegated from. A child never holds more than its parent.",
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="children",
                to="django_machine_auth.machineapikey",
            ),
        ),
        migrations.AddField(
            model_name="machineapikey",
            name="created_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="machineapikey",
            name="deactivated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="machineapikey",
            name="deactivated_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
