from rest_framework.permissions import BasePermission


class CanManageMachineAPIKeys(BasePermission):
    """Authenticated users only. Which keys they reach is decided by the viewset's policy queryset."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if request.user.is_superuser:
            return True
        user_id = request.user.pk
        return (
            obj.user_id == user_id
            or obj.created_by_id == user_id
            or (obj.parent_id is not None and obj.parent.user_id == user_id)
        )
