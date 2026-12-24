
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework import serializers

from apps.accounts.models import Role, User
from apps.geography.models import District, Municipality
from apps.accounts.email_verification import send_verification_email
from apps.accounts.password_reset import get_user_from_reset_link


# Handles user registration
class RegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(
        write_only=True,
        required=True,
        validators=[validate_password],
        trim_whitespace=False,
    )

    password_confirm = serializers.CharField(
        write_only=True,
        required=True,
        trim_whitespace=False,
    )

    class Meta:
        model = User
        fields = [
            'username',
            'full_name',
            'email',
            'phone_number',
            'preferred_language',
            'password',
            'password_confirm',
        ]

    def validate_email(self, value):
        value = value.strip().lower()

        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                'An account with this email already exists.'
            )

        return value

    def validate(self, attrs):
        if attrs['password'] != attrs['password_confirm']:
            raise serializers.ValidationError({
                'password_confirm': 'Passwords do not match.'
            })

        return attrs

    def create(self, validated_data):
        validated_data.pop('password_confirm')
        password = validated_data.pop('password')

        registered_role = Role.objects.get(
            role_name='Registered User'
        )

        user = User(
            **validated_data,
            role=registered_role,
        )

        user.set_password(password)
        user.save()

        return user


# Handles user login
class LoginSerializer(serializers.Serializer):
    login = serializers.CharField()

    password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    def validate(self, attrs):
        login = attrs.get('login', '').strip()
        password = attrs.get('password')

        user = User.objects.filter(
            email__iexact=login
        ).first()

        if user is None:
            user = User.objects.filter(
                username=login
            ).first()

        if user is None:
            raise serializers.ValidationError(
                'Invalid login credentials.'
            )

        authenticated_user = authenticate(
            request=self.context.get('request'),
            username=user.username,
            password=password,
        )

        if authenticated_user is None:
            raise serializers.ValidationError(
                'Invalid login credentials.'
            )

        attrs['user'] = authenticated_user
        return attrs


# Handles viewing and updating the user's profile
class UserProfileSerializer(serializers.ModelSerializer):
    # The role name, as the login response gives it, so the frontend knows
    # the user's role after a page reload. Read-only: users cannot change it.
    role = serializers.CharField(source='role.role_name', read_only=True)

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'full_name',
            'email',
            'phone_number',
            'profile_picture',
            'preferred_language',
            'role',
        ]
        read_only_fields = ['id', 'username']

    def validate_email(self, value):
        value = value.strip().lower()

        existing_user = User.objects.filter(
            email__iexact=value
        ).exclude(pk=self.instance.pk)

        if existing_user.exists():
            raise serializers.ValidationError(
                'An account with this email already exists.'
            )

        return value

    def update(self, instance, validated_data):
        new_email = validated_data.get('email', instance.email)

        email_changed = (
            new_email.lower() != instance.email.lower()
        )

        if email_changed:
            instance.email_verified_at = None

        user = super().update(instance, validated_data)

        if email_changed:
            send_verification_email(user)

        return user


# Handles changing the user's password
class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    new_password = serializers.CharField(
        write_only=True,
        validators=[validate_password],
        trim_whitespace=False,
    )

    confirm_new_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    def validate_current_password(self, value):
        user = self.context['request'].user

        if not user.check_password(value):
            raise serializers.ValidationError(
                'Your current password is incorrect.'
            )

        return value

    def validate(self, attrs):
        if attrs['new_password'] != attrs['confirm_new_password']:
            raise serializers.ValidationError({
                'confirm_new_password': 'New passwords do not match.'
            })

        if attrs['current_password'] == attrs['new_password']:
            raise serializers.ValidationError({
                'new_password': (
                    'Your new password must be different '
                    'from your current password.'
                )
            })

        return attrs

    def save(self):
        user = self.context['request'].user

        user.set_password(self.validated_data['new_password'])
        user.save(update_fields=['password'])

        return user


# Handles displaying users to administrators
class UserManagementListSerializer(serializers.ModelSerializer):
    role_name = serializers.CharField(
        source='role.role_name',
        read_only=True,
    )

    district_name = serializers.CharField(
        source='district.district_name',
        read_only=True,
        allow_null=True,
    )

    municipality_name = serializers.CharField(
        source='municipality.municipality_name',
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'full_name',
            'email',
            'phone_number',
            'role_name',
            'district_name',
            'municipality_name',
            'is_active',
            'date_joined',
        ]
        read_only_fields = fields


# Handles creating Municipality Staff and District Admin accounts
class StaffAccountCreationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(
        write_only=True,
        validators=[validate_password],
        trim_whitespace=False,
    )

    password_confirm = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    role_name = serializers.ChoiceField(
        choices=[
            ('Municipality Staff', 'Municipality Staff'),
            ('District Admin', 'District Admin'),
        ],
        write_only=True,
    )

    district = serializers.PrimaryKeyRelatedField(
        queryset=District.objects.all(),
        required=False,
        allow_null=True,
    )

    municipality = serializers.PrimaryKeyRelatedField(
        queryset=Municipality.objects.all(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = User
        fields = [
            'username',
            'full_name',
            'email',
            'phone_number',
            'password',
            'password_confirm',
            'role_name',
            'district',
            'municipality',
        ]

    def validate_email(self, value):
        value = value.strip().lower()

        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                'An account with this email already exists.'
            )

        return value

    def validate(self, attrs):
        role_name = attrs['role_name']
        district = attrs.get('district')
        municipality = attrs.get('municipality')

        if attrs['password'] != attrs['password_confirm']:
            raise serializers.ValidationError({
                'password_confirm': 'Passwords do not match.'
            })

        if role_name == 'Municipality Staff':
            if municipality is None:
                raise serializers.ValidationError({
                    'municipality': (
                        'A municipality is required for Municipality Staff.'
                    )
                })

            if (
                district is not None
                and district.pk != municipality.district_id
            ):
                raise serializers.ValidationError({
                    'district': (
                        'The selected district does not match '
                        'the municipality.'
                    )
                })

            attrs['district'] = municipality.district

        elif role_name == 'District Admin':
            if district is None:
                raise serializers.ValidationError({
                    'district': 'A district is required for District Admin.'
                })

            if municipality is not None:
                raise serializers.ValidationError({
                    'municipality': (
                        'District Admin accounts cannot be assigned '
                        'to a municipality.'
                    )
                })

        return attrs

    def create(self, validated_data):
        validated_data.pop('password_confirm')
        role_name = validated_data.pop('role_name')
        password = validated_data.pop('password')

        role = Role.objects.get(role_name=role_name)

        user = User(
            **validated_data,
            role=role,
        )

        user.set_password(password)
        user.save()

        return user


# Handles suspending and reactivating user accounts
class UserAccountStatusSerializer(serializers.Serializer):
    is_active = serializers.BooleanField(required=True)


# Handles requesting a password reset email
class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


# Handles choosing a new password from a password reset link
class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()

    new_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    confirm_new_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    def validate(self, attrs):
        user = get_user_from_reset_link(
            attrs['uid'],
            attrs['token'],
        )

        if user is None:
            raise serializers.ValidationError({
                'detail': (
                    'Invalid or expired password reset link. '
                    'Please request a new one.'
                )
            })

        if attrs['new_password'] != attrs['confirm_new_password']:
            raise serializers.ValidationError({
                'confirm_new_password': 'New passwords do not match.'
            })

        try:
            validate_password(attrs['new_password'], user)
        except DjangoValidationError as error:
            raise serializers.ValidationError({
                'new_password': list(error.messages)
            })

        attrs['user'] = user
        return attrs
