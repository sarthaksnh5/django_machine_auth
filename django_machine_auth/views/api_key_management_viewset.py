from django.utils import timezone
from rest_framework import mixins, serializers, status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet

from django_machine_auth.models import MachineAPIKey
from django_machine_auth.permissions.management_permissions import CanManageMachineAPIKeys
from django_machine_auth.serializers import (
    MachineAPIKeyCreateSerializer,
    MachineAPIKeyDetailSerializer,
    MachineAPIKeyListSerializer,
    MachineAPIKeyUpdateSerializer,
)
from django_machine_auth.signals import key_created
from django_machine_auth.views.mixins import PolicyMixin, RejectMachineKeyMixin


class MachineAPIKeyManagementViewSet(
    RejectMachineKeyMixin,
    PolicyMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    GenericViewSet,
):
    """
    Manage machine API keys. Who may do what is decided by the policy class
    (``MACHINE_AUTH["POLICY_CLASS"]`` or ``policy_class`` on a subclass).

    Default policy: superusers manage everything; other users delegate from a key
    they hold (``parent``) and can never grant more than that key has.
    The policy is enforced here, not in the serializers, so serializer subclasses
    cannot bypass it.
    """

    permission_classes = [CanManageMachineAPIKeys]

    def get_queryset(self):
        queryset = MachineAPIKey.objects.select_related("user", "parent").order_by("-created_at")  # pylint: disable=no-member
        queryset = self.get_policy().filter_keys(self.request, queryset)
        user_id = self.request.query_params.get("user")
        if user_id:
            queryset = queryset.filter(user_id=user_id)
        return queryset

    def get_serializer_class(self):
        if self.action == "create":
            return MachineAPIKeyCreateSerializer
        if self.action in {"update", "partial_update"}:
            return MachineAPIKeyUpdateSerializer
        if self.action in {"retrieve", "deactivate"}:
            return MachineAPIKeyDetailSerializer
        return MachineAPIKeyListSerializer

    # Create ------------------------------------------------------------------------

    def perform_create(self, serializer):
        request = self.request
        policy = self.get_policy()
        data = serializer.validated_data
        target_user = data.get("user") or request.user
        parent = data.get("parent")
        permissions = list(data.get("permissions") or [])

        if not policy.can_manage_user(request, target_user):
            raise serializers.ValidationError({"user": "You cannot create API keys for this user."})
        if parent is not None and not policy.can_use_parent(request, parent):
            raise serializers.ValidationError({"parent": "Choose an active key that you own."})

        ceiling = policy.get_grant_ceiling(request, target_user, parent)
        if ceiling is not None:
            if parent is None and not ceiling:
                raise serializers.ValidationError(
                    {"parent": "Choose one of your own keys to delegate permissions from."}
                )
            _reject_over_ceiling(permissions, ceiling)

        expires_at = data.get("expires_at")
        if parent is not None and parent.expires_at:
            if expires_at is None or expires_at > parent.expires_at:
                expires_at = parent.expires_at

        instance = serializer.save(
            user=target_user,
            parent=parent,
            expires_at=expires_at,
            created_by=request.user,
        )
        key_created.send(sender=MachineAPIKey, api_key=instance, created_by=request.user)

    # Update ------------------------------------------------------------------------

    def perform_update(self, serializer):
        request = self.request
        policy = self.get_policy()
        key = serializer.instance
        data = serializer.validated_data
        extra = {}

        if "permissions" in data:
            ceiling = policy.get_update_ceiling(request, key)
            if ceiling is not None:
                _reject_over_ceiling(data["permissions"], ceiling)

        if "expires_at" in data:
            new_expiry = data["expires_at"]
            extends = key.expires_at is not None and (new_expiry is None or new_expiry > key.expires_at)
            if extends and not policy.can_extend_expiry(request, key):
                raise serializers.ValidationError({"expires_at": "You can only shorten this key's expiry."})
            if key.parent_id and key.parent.expires_at:
                if new_expiry is None or new_expiry > key.parent.expires_at:
                    extra["expires_at"] = key.parent.expires_at

        if "is_active" in data and data["is_active"] != key.is_active:
            if data["is_active"]:
                if not policy.can_reactivate(request, key):
                    raise PermissionDenied("You cannot reactivate this key.")
            else:
                extra["deactivated_by"] = request.user
                extra["deactivated_at"] = timezone.now()

        serializer.save(**extra)

    # Actions -----------------------------------------------------------------------

    @action(detail=True, methods=["post"])
    def deactivate(self, request, *args, **kwargs):
        obj = self.get_object()
        obj.deactivate(by=request.user)
        return Response(MachineAPIKeyDetailSerializer(obj).data, status=status.HTTP_200_OK)


def _reject_over_ceiling(permissions, ceiling):
    extra = sorted(set(permissions) - set(ceiling))
    if extra:
        raise serializers.ValidationError(
            {"permissions": f"You cannot grant permissions you do not hold: {', '.join(extra)}"}
        )
