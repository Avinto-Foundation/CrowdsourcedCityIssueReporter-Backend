
from django.urls import path

from apps.accounts import views


urlpatterns = [
    path('register/', views.register, name='register'),
    path('login/', views.login, name='login'),
    path('csrf/', views.csrf_token, name='csrf-token'),
    path('refresh/', views.refresh_token, name='refresh-token'),
    path('logout/', views.logout, name='logout'),

    # Email verification
    path(
        'verify-email/',
        views.verify_email,
        name='verify-email',
    ),

    path(
        'resend-verification/',
        views.resend_verification_email,
        name='resend-verification-email',
    ),

    # Password reset
    path(
        'password-reset/',
        views.password_reset_request,
        name='password-reset',
    ),

    path(
        'password-reset/confirm/',
        views.password_reset_confirm,
        name='password-reset-confirm',
    ),

    path(
        'profile/',
        views.UserProfileView.as_view(),
        name='user-profile',
    ),

    path(
        'change-password/',
        views.ChangePasswordView.as_view(),
        name='change-password',
    ),

    path(
        'manage-users/',
        views.UserManagementListView.as_view(),
        name='user-management-list',
    ),

    path(
        'create-staff/',
        views.StaffAccountCreationView.as_view(),
        name='staff-account-create',
    ),

    path(
        'manage-users/<int:pk>/status/',
        views.UserAccountStatusView.as_view(),
        name='user-account-status',
    ),
]
