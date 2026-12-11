"""Who may create, grant, view and reactivate machine API keys.

The default policy implements delegated granting:

* Superusers create keys for anyone, with any permission in the catalog.
* Everyone else grants from a key they already hold. They name that key as ``parent``,
  and the new key gets at most the parent's permissions and expiry. Revoking or
  narrowing a parent narrows every key delegated from it.
* By default a user creates keys only for themselves. A key authenticates as its
  owner, so creating one for another user means acting as that user. Projects with a
  real hierarchy (team leads, department admins) override ``can_manage_user``.

Point ``MACHINE_AUTH["POLICY_CLASS"]`` at a subclass, or set ``policy_class`` on a
management viewset subclass, to change any of these rules.
"""

from django.db.models import Q
from django.utils.module_loading import import_string

from django_machine_auth.utils.settings import policy_class_path


class DefaultMachineAuthPolicy:
    def is_admin(self, request):
        return bool(getattr(request.user, "is_superuser", False))

    # Who ---------------------------------------------------------------------------

    def can_manage_user(self, request, target_user):
        """May request.user create keys that act as target_user?"""
        return self.is_admin(request) or target_user.pk == request.user.pk

    def filter_keys(self, request, queryset):
        """Keys request.user may list, view and manage."""
        if self.is_admin(request):
            return queryset
        user = request.user
        return queryset.filter(Q(user=user) | Q(created_by=user) | Q(parent__user=user)).distinct()

    def filter_logs(self, request, queryset):
        """Request logs request.user may read."""
        if self.is_admin(request):
            return queryset
        return queryset.filter(api_key__user=request.user)

    # What --------------------------------------------------------------------------

    def can_use_parent(self, request, parent):
        """May request.user delegate from this key?"""
        if not parent.is_usable:
            return False
        return self.is_admin(request) or parent.user_id == request.user.pk

    def get_grant_ceiling(self, request, target_user, parent):
        """Permissions request.user may put on a new key. None means no limit."""
        if parent is not None:
            return set(parent.permissions or [])
        if self.is_admin(request):
            return None
        return set()

    def get_update_ceiling(self, request, key):
        """Permissions request.user may set on an existing key. None means no limit."""
        if self.is_admin(request):
            return None
        if key.parent_id:
            return set(key.parent.permissions or [])
        # A root key was issued by an admin: its holder may only narrow it.
        return set(key.permissions or [])

    def can_extend_expiry(self, request, key):
        """May request.user move expires_at later (or clear it)? Parents still cap children."""
        return self.is_admin(request)

    def can_reactivate(self, request, key):
        if key.parent_id and not key.parent.is_usable:
            return False
        if self.is_admin(request):
            return True
        return key.deactivated_by_id is not None and key.deactivated_by_id == request.user.pk


def get_policy(path=None):
    return import_string(path or policy_class_path())()
