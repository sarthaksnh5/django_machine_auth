from rest_framework.permissions import BasePermission

from django_machine_auth.registry.module_registry import get_module
from django_machine_auth.utils.permission_resolver import resolve_permission, should_enforce_permission
from django_machine_auth.utils.settings import undeclared_actions_mode


class MachineAuthPermission(BasePermission):
    message = "Machine key does not have required permission"

    def has_permission(self, request, view):
        api_key = getattr(request, "machine_api_key", None)
        if not api_key:
            return False

        module_name = getattr(view, "module", None)
        if not module_name or get_module(module_name) is None:
            return False

        granted = set(getattr(api_key, "permissions", []) or [])
        action = getattr(view, "action", "") or ""
        if should_enforce_permission(module_name, action, request.method):
            return resolve_permission(module_name, action, request.method) in granted

        # Custom @action that is not declared in api_key_perm.py.
        if undeclared_actions_mode() == "allow":
            module_prefix = f"{module_name}."
            return any(perm.startswith(module_prefix) for perm in granted)
        self.message = (
            f'Action "{action}" is not declared for machine module "{module_name}". '
            "Declare it in api_key_perm.py, or set MACHINE_AUTH['UNDECLARED_ACTIONS'] = 'allow'."
        )
        return False
