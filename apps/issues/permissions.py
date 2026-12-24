
from rest_framework import permissions


class IsRegisteredUser(permissions.BasePermission):
    message = "Only registered users can report issues."

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role
            and request.user.role.role_name == "Registered User"
        )


class IsDistrictAdminOrSuperadmin(permissions.BasePermission):
    message = "Only District Admins and Superadmins can assign issues."

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role
            and request.user.role.role_name in [
                "District Admin",
                "Superadmin",
            ]
        )


class IsMunicipalityStaff(permissions.BasePermission):
    message = "Only Municipality Staff can update issue statuses."

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role
            and request.user.role.role_name == "Municipality Staff"
        )


class IsSuperadmin(permissions.BasePermission):
    message = "Only Superadmins can manage categories."

    def has_permission(self, request, view):
        return (
            request.user
            and request.user.is_authenticated
            and request.user.role
            and request.user.role.role_name == "Superadmin"
        )
