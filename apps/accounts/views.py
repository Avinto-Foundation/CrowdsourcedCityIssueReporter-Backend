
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

from apps.accounts.models import User
from apps.accounts.serializers import (
    RegistrationSerializer,
    LoginSerializer,
    UserProfileSerializer,
    ChangePasswordSerializer,
    UserManagementListSerializer,
    StaffAccountCreationSerializer,
    UserAccountStatusSerializer,
)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def register(request):
    serializer = RegistrationSerializer(data=request.data)

    if serializer.is_valid():
        user = serializer.save()

        return Response(
            {
                'message': 'Account created successfully.',
                'user': {
                    'id': user.id,
                    'username': user.username,
                    'full_name': user.full_name,
                    'email': user.email,
                    'phone_number': user.phone_number,
                    'role': user.role.role_name,
                },
            },
            status=status.HTTP_201_CREATED,
        )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST,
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
                },
            },
            status=status.HTTP_200_OK,
        )

        response.set_cookie(
            key='access_token',
            value=str(access),
            httponly=True,
            secure=False,
            samesite='Lax',
            max_age=15 * 60,
        )

        response.set_cookie(
            key='refresh_token',
            value=str(refresh),
            httponly=True,
            secure=False,
            samesite='Lax',
            max_age=7 * 24 * 60 * 60,
        )

        return response

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(['GET'])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def csrf_token(request):
    return Response({
        'csrfToken': get_token(request),
    })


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
        secure=False,
        samesite='Lax',
        max_age=15 * 60,
    )

    if 'refresh' in serializer.validated_data:
        response.set_cookie(
            key='refresh_token',
            value=serializer.validated_data['refresh'],
            httponly=True,
            secure=False,
            samesite='Lax',
            max_age=7 * 24 * 60 * 60,
        )

    return response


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

    response.delete_cookie('access_token', samesite='Lax')
    response.delete_cookie('refresh_token', samesite='Lax')

    return response


# --------------------------------------------------
# MY PROFILE
# --------------------------------------------------

class UserProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = UserProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user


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

        user = serializer.save()

        return Response(
            {
                'message': 'Staff account created successfully.',
                'user': {
                    'id': user.id,
                    'username': user.username,
                    'full_name': user.full_name,
                    'email': user.email,
                    'role': user.role.role_name,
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
