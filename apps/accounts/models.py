
from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as DjangoUserManager
from django.db import models
from django.utils import timezone

from apps.geography.models import District, Municipality


class Role(models.Model):
    role_id = models.BigAutoField(primary_key=True)
    role_name = models.CharField(max_length=50, unique=True)

    def __str__(self):
        return self.role_name


class UserManager(DjangoUserManager):

    def create_superuser(
        self,
        username,
        email=None,
        password=None,
        **extra_fields,
    ):
        # Every user needs a role, so the initial setup account
        # is created as a verified Superadmin.
        if (
            extra_fields.get('role') is None
            and extra_fields.get('role_id') is None
        ):
            extra_fields['role'] = Role.objects.get(
                role_name='Superadmin'
            )

        extra_fields.setdefault('email_verified_at', timezone.now())

        return super().create_superuser(
            username,
            email,
            password,
            **extra_fields,
        )


class User(AbstractUser):
    LANGUAGE_CHOICES = [
        ('en', 'English'),
        ('ne', 'Nepali'),
    ]

    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        related_name='users'
    )
    district = models.ForeignKey(
        District,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='district_admins'
    )
    municipality = models.ForeignKey(
        Municipality,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='municipality_staff'
    )
    full_name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    phone_number = models.CharField(max_length=20, blank=True)
    profile_picture = models.URLField(blank=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    preferred_language = models.CharField(
        max_length=2,
        choices=LANGUAGE_CHOICES,
        default='en'
    )

    objects = UserManager()

    REQUIRED_FIELDS = ['email', 'full_name']

    def __str__(self):
        return self.username
