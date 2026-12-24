
from django.conf import settings
from django.db import transaction
from django.middleware.csrf import get_token
from django.views.decorators.csrf import ensure_csrf_cookie

from rest_framework import generics, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import (
    api_view,
    permission_classes,
    authentication_classes,
)
from rest_framework.permissions import (
    AllowAny,
    BasePermission,
    IsAuthenticated,
)
from rest_framework.response import Response

from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers

from apps.accounts.models import User
from apps.accounts.serializers import (
    RegistrationSerializer,
    LoginSerializer,
    UserProfileSerializer,
    ChangePasswordSerializer,
    UserManagementListSerializer,
    StaffAccountCreationSerializer,
    UserAccountStatusSerializer,
    PasswordResetRequestSerializer,
    PasswordResetConfirmSerializer,
)
from apps.accounts.email_verification import (
    EmailDeliveryFailed,
    send_verification_email,
    verify_email_token,
    mark_email_verified,
)
from apps.accounts.password_reset import (
    send_password_reset_email,
    log_out_all_sessions,
)


def delete_auth_cookies(response):
    for key in ('access_token', 'refresh_token'):
        response.delete_cookie(key, samesite=settings.AUTH_COOKIE_SAMESITE)


# Shared API documentation response for endpoints that return a message.
MESSAGE_RESPONSE = inline_serializer(
    "MessageResponse",
    fields={"message": serializers.CharField()},
)


# --------------------------------------------------
# REGISTRATION
# --------------------------------------------------

@extend_schema(request=RegistrationSerializer, responses={201: OpenApiTypes.OBJECT})
@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def register(request):
    serializer = RegistrationSerializer(data=request.data)

    if serializer.is_valid():
        # If the verification email cannot be sent, the account is not
        # created, so the user can simply register again.
        with transaction.atomic():
            user = serializer.save()
            send_verification_email(user, request)

        return Response(
            {
                'message': (
                    'Account created successfully. '
                    'Please check your email to verify your account.'
                ),
                'email_verification_required': True,
                'user': {
                    'id': user.id,
                    'username': user.username,
                    'full_name': user.full_name,
                    'email': user.email,
                    'phone_number': user.phone_number,
                    'role': user.role.role_name,
                    'email_verified': False,
                    'preferred_language': user.preferred_language,
                },
            },
            status=status.HTTP_201_CREATED,
        )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST,
    )


# --------------------------------------------------
# EMAIL VERIFICATION
# --------------------------------------------------

@extend_schema(
    parameters=[OpenApiParameter("token", str, required=True)],
    responses=MESSAGE_RESPONSE,
)
@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def verify_email(request):
    token = request.query_params.get('token')

    if not token:
        return Response(
            {'detail': 'Verification token is required.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = verify_email_token(token)

    if user is None:
        return Response(
            {
                'detail': (
                    'Invalid or expired verification link. '
                    'Please request a new verification email.'
                ),
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    if user.email_verified_at is not None:
        return Response(
            {'message': 'Your email address is already verified.'},
            status=status.HTTP_200_OK,
        )

    mark_email_verified(user)

    return Response(
        {'message': 'Your email address has been verified successfully.'},
        status=status.HTTP_200_OK,
    )


# --------------------------------------------------
# RESEND VERIFICATION EMAIL
# --------------------------------------------------

@extend_schema(
    request=inline_serializer("ResendVerificationRequest", fields={
        "email": serializers.EmailField(),
    }),
    responses=MESSAGE_RESPONSE,
)
@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def resend_verification_email(request):
    email = request.data.get('email')

    if not email:
        return Response(
            {'email': ['Email address is required.']},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = User.objects.filter(
        email__iexact=email.strip(),
        is_active=True,
    ).first()

    # Use a generic response to avoid revealing whether
    # an email address belongs to an account.
    if user and user.email_verified_at is None:
        try:
            send_verification_email(user, request)
        except EmailDeliveryFailed:
            # Keep the generic response so the failure does not reveal
            # whether an unverified account exists. The error is logged.
            pass

    return Response(
        {
            'message': (
                'If an active, unverified account exists for that '
                'email address, a verification email has been sent.'
            ),
        },
        status=status.HTTP_200_OK,
    )


# --------------------------------------------------
# PASSWORD RESET REQUEST
# --------------------------------------------------

@extend_schema(request=PasswordResetRequestSerializer, responses=MESSAGE_RESPONSE)
@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def password_reset_request(request):
    serializer = PasswordResetRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    user = User.objects.filter(
        email__iexact=serializer.validated_data['email'].strip(),
        is_active=True,
    ).first()

    # Use a generic response to avoid revealing whether
    # an email address belongs to an account.
    if user:
        send_password_reset_email(user)

    return Response(
        {
            'message': (
                'If an active account exists for that email address, '
                'a password reset link has been sent.'
            ),
        },
        status=status.HTTP_200_OK,
    )


# --------------------------------------------------
# PASSWORD RESET CONFIRM
# --------------------------------------------------

@extend_schema(request=PasswordResetConfirmSerializer, responses=MESSAGE_RESPONSE)
@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def password_reset_confirm(request):
    serializer = PasswordResetConfirmSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    user = serializer.validated_data['user']

    user.set_password(serializer.validated_data['new_password'])
    user.save(update_fields=['password'])

    # Opening the reset link proves the user controls the email address.
    mark_email_verified(user)

    # Sign out every existing session after the password changes.
    log_out_all_sessions(user)

    return Response(
        {
            'message': (
                'Your password has been reset successfully. '
                'You can now log in with your new password.'
            ),
        },
        status=status.HTTP_200_OK,
    )


# --------------------------------------------------
# LOGIN
# --------------------------------------------------

@extend_schema(
    request=LoginSerializer,
    responses=OpenApiTypes.OBJECT,
    description="Sets HTTP-only access_token and refresh_token cookies.",
)
@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def login(request):
    SessionAuthentication().enforce_csrf(request._request)

    serializer = LoginSerializer(
        data=request.data,
        context={'request': request},
    )

    if serializer.is_valid():
        user = serializer.validated_data['user']

        if user.email_verified_at is None:
            return Response(
                {
                    'detail': (
                        'Please verify your email address '
                        'before logging in.'
                    ),
                    'email_verification_required': True,
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        refresh = RefreshToken.for_user(user)
        access = refresh.access_token

        response = Response(
            {
                'message': 'Login successful.',
                'user': {
                    'id': user.id,
                    'username': user.username,
                    'full_name': user.full_name,
                    'email': user.email,
                    'role': user.role.role_name,
                    'email_verified': True,
                    'preferred_language': user.preferred_language,
                },
            },
            status=status.HTTP_200_OK,
        )

        response.set_cookie(
            key='access_token',
            value=str(access),
            httponly=True,
            secure=settings.AUTH_COOKIE_SECURE,
            samesite=settings.AUTH_COOKIE_SAMESITE,
            max_age=15 * 60,
        )

        response.set_cookie(
            key='refresh_token',
            value=str(refresh),
            httponly=True,
            secure=settings.AUTH_COOKIE_SECURE,
            samesite=settings.AUTH_COOKIE_SAMESITE,
            max_age=7 * 24 * 60 * 60,
        )

        return response

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST,
    )


# --------------------------------------------------
# CSRF TOKEN
# --------------------------------------------------

@extend_schema(responses=inline_serializer(
    "CsrfTokenResponse",
    fields={"csrfToken": serializers.CharField()},
))
@api_view(['GET'])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def csrf_token(request):
    return Response({
        'csrfToken': get_token(request),
    })


# --------------------------------------------------
# REFRESH ACCESS TOKEN
# --------------------------------------------------


@extend_schema(
    request=None,
    responses=MESSAGE_RESPONSE,
    description="Uses the refresh_token cookie and sets new cookies.",
)
@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def refresh_token(request):
    SessionAuthentication().enforce_csrf(request._request)

    refresh = request.COOKIES.get('refresh_token')

    if not refresh:
        return Response(
            {'detail': 'Refresh token not found.'},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    # Check the refresh token and account before rotating tokens.
    try:
        refresh_object = RefreshToken(refresh)
        user_id = refresh_object.get('user_id')

        user = User.objects.filter(
            pk=user_id,
            is_active=True,
        ).first()

    except TokenError:
        return Response(
            {'detail': 'Invalid or expired refresh token.'},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if user is None or user.email_verified_at is None:
        response = Response(
            {
                'detail': (
                    'Email verification is required '
                    'before refreshing your session.'
                ),
            },
            status=status.HTTP_403_FORBIDDEN,
        )

        delete_auth_cookies(response)

        return response

    # Only verified, active users can refresh their tokens.
    serializer = TokenRefreshSerializer(
        data={'refresh': refresh},
    )

    if not serializer.is_valid():
        return Response(
            serializer.errors,
            status=status.HTTP_401_UNAUTHORIZED,
        )

    response = Response(
        {'message': 'Token refreshed successfully.'},
        status=status.HTTP_200_OK,
    )

    response.set_cookie(
        key='access_token',
        value=serializer.validated_data['access'],
        httponly=True,
        secure=settings.AUTH_COOKIE_SECURE,
        samesite=settings.AUTH_COOKIE_SAMESITE,
        max_age=15 * 60,
    )

    if 'refresh' in serializer.validated_data:
        response.set_cookie(
            key='refresh_token',
            value=serializer.validated_data['refresh'],
            httponly=True,
            secure=settings.AUTH_COOKIE_SECURE,
            samesite=settings.AUTH_COOKIE_SAMESITE,
            max_age=7 * 24 * 60 * 60,
        )

    return response


# --------------------------------------------------
# LOGOUT
# --------------------------------------------------

@extend_schema(
    request=None,
    responses=MESSAGE_RESPONSE,
    description="Blacklists the refresh token and clears the cookies.",
)
@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def logout(request):
    SessionAuthentication().enforce_csrf(request._request)

    refresh = request.COOKIES.get('refresh_token')

    if refresh:
        try:
            RefreshToken(refresh).blacklist()
        except TokenError:
            pass

    response = Response(
        {'message': 'Logout successful.'},
        status=status.HTTP_200_OK,
    )

    delete_auth_cookies(response)

    return response


# --------------------------------------------------
# MY PROFILE
# --------------------------------------------------

class UserProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = UserProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user

    def perform_update(self, serializer):
        # An email change is undone if its verification email fails.
        with transaction.atomic():
            serializer.save()


# --------------------------------------------------
# CHANGE PASSWORD
# --------------------------------------------------

class ChangePasswordView(generics.GenericAPIView):
    serializer_class = ChangePasswordSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = self.get_serializer(
            data=request.data,
            context={'request': request},
        )

        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response(
            {'message': 'Password changed successfully.'},
            status=status.HTTP_200_OK,
        )


# --------------------------------------------------
# USER MANAGEMENT PERMISSIONS
# --------------------------------------------------

class CanManageUserAccounts(BasePermission):
    message = "You do not have permission to manage user accounts."

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False

        role_name = request.user.role.role_name

        return role_name in [
            'Superadmin',
            'District Admin',
        ]


class IsSuperadmin(BasePermission):
    message = "Only Superadmins can create staff accounts."

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role
            and request.user.role.role_name == 'Superadmin'
        )


# --------------------------------------------------
# USER MANAGEMENT LIST
# --------------------------------------------------

class UserManagementListView(generics.ListAPIView):
    serializer_class = UserManagementListSerializer
    permission_classes = [IsAuthenticated, CanManageUserAccounts]

    def get_queryset(self):
        user = self.request.user
        role_name = user.role.role_name

        if role_name == 'Superadmin':
            return User.objects.select_related(
                'role',
                'district',
                'municipality',
            ).all().order_by('id')

        if role_name == 'District Admin':
            if not user.district_id:
                return User.objects.none()

            return User.objects.select_related(
                'role',
                'district',
                'municipality',
            ).filter(
                role__role_name='Municipality Staff',
                municipality__district_id=user.district_id,
            ).order_by('id')

        return User.objects.none()


# --------------------------------------------------
# STAFF ACCOUNT CREATION
# --------------------------------------------------

class StaffAccountCreationView(generics.CreateAPIView):
    serializer_class = StaffAccountCreationSerializer
    permission_classes = [IsAuthenticated, IsSuperadmin]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            user = serializer.save()
            send_verification_email(user, request)

        return Response(
            {
                'message': (
                    'Staff account created successfully. '
                    'A verification email has been sent to the staff member.'
                ),
                'email_verification_required': True,
                'user': {
                    'id': user.id,
                    'username': user.username,
                    'full_name': user.full_name,
                    'email': user.email,
                    'role': user.role.role_name,
                    'email_verified': False,
                    'district': (
                        user.district.district_name
                        if user.district else None
                    ),
                    'municipality': (
                        user.municipality.municipality_name
                        if user.municipality else None
                    ),
                },
            },
            status=status.HTTP_201_CREATED,
        )


# --------------------------------------------------
# ACCOUNT SUSPENSION / REACTIVATION
# --------------------------------------------------

class UserAccountStatusView(generics.GenericAPIView):
    serializer_class = UserAccountStatusSerializer
    permission_classes = [IsAuthenticated, CanManageUserAccounts]

    def get_queryset(self):
        user = self.request.user

        queryset = User.objects.select_related(
            'role',
            'district',
            'municipality',
        )

        if user.role.role_name == 'Superadmin':
            return queryset.all()

        if user.role.role_name == 'District Admin':
            if not user.district_id:
                return User.objects.none()

            return queryset.filter(
                role__role_name='Municipality Staff',
                municipality__district_id=user.district_id,
            )

        return User.objects.none()

    def patch(self, request, pk):
        target_user = self.get_object()

        if target_user.pk == request.user.pk:
            return Response(
                {'detail': 'You cannot change your own account status.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        target_user.is_active = serializer.validated_data['is_active']
        target_user.save(update_fields=['is_active'])

        account_status = (
            'activated' if target_user.is_active else 'suspended'
        )

        return Response(
            {
                'message': f'User account {account_status} successfully.',
                'user': {
                    'id': target_user.id,
                    'username': target_user.username,
                    'full_name': target_user.full_name,
                    'is_active': target_user.is_active,
                },
            },
            status=status.HTTP_200_OK,
        )
