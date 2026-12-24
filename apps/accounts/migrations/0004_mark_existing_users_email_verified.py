from django.db import migrations
from django.utils import timezone


def mark_existing_users_verified(apps, schema_editor):
    # Accounts created before email verification was introduced
    # would otherwise be treated as unverified and lose access.
    User = apps.get_model('accounts', 'User')

    User.objects.filter(
        email_verified_at__isnull=True,
    ).update(email_verified_at=timezone.now())


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_user_district_user_municipality'),
    ]

    operations = [
        migrations.RunPython(
            mark_existing_users_verified,
            migrations.RunPython.noop,
        ),
    ]
