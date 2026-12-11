from __future__ import annotations

from copy import deepcopy
from importlib import import_module

from django.apps import apps

from django_machine_auth.exceptions import MachineAuthConfigurationError

MODULE_REGISTRY = {}
CRUD_PERMISSIONS = {"view", "create", "update", "delete"}


def _normalize_methods(methods):
    return [str(method).lower() for method in methods]


def _build_permissions(module_name, crud, actions, custom):
    permissions = []
    for perm in crud:
        permissions.append(f"{module_name}.{perm}")
    for action_name, methods in actions.items():
        for method in _normalize_methods(methods):
            permissions.append(f"{module_name}.{action_name}.{method}")
    for name in custom:
        permissions.append(f"{module_name}.{name}")
    return sorted(set(permissions))


def _label_for_permission(permission):
    tail = permission.split(".", 1)[-1].replace(".", " ").replace("_", " ")
    return tail.title()


def _normalize_custom(module_name, custom):
    if not custom:
        return {}
    if isinstance(custom, (list, tuple, set)):
        custom = {name: None for name in custom}
    normalized = {}
    for name, label in custom.items():
        name = str(name)
        if name in CRUD_PERMISSIONS or "." in name or not name:
            raise ValueError(
                f"Invalid custom permission '{name}' for module '{module_name}': "
                "use a plain name that is not view/create/update/delete"
            )
        normalized[name] = label
    return normalized


def register_module(module_name, label, crud=None, actions=None, custom=None):
    """Register a machine-auth module.

    ``custom`` adds permission names that are not tied to one action or HTTP method,
    for example ``{"partner_operations": "All partner writes"}`` gives
    ``<module>.partner_operations``. Check them in your own permission class.
    """
    crud = [p.lower() for p in (crud if crud is not None else ["view", "create", "update", "delete"])]
    actions = actions or {}
    invalid = set(crud) - CRUD_PERMISSIONS
    if invalid:
        raise ValueError(f"Invalid CRUD permissions for module '{module_name}': {sorted(invalid)}")
    custom = _normalize_custom(module_name, custom)
    clashes = sorted(set(custom) & set(actions))
    if clashes:
        raise ValueError(f"Custom permissions clash with action names in module '{module_name}': {clashes}")

    labels = {f"{module_name}.{name}": text for name, text in custom.items() if text}
    entry = {
        "label": label,
        "crud": crud,
        "actions": {k: _normalize_methods(v) for k, v in actions.items()},
        "custom": sorted(custom),
        "labels": labels,
        "permissions": _build_permissions(module_name, crud, actions, custom),
    }
    existing = MODULE_REGISTRY.get(module_name)
    if existing is not None and _definition(existing) != _definition(entry):
        raise MachineAuthConfigurationError(
            f"Machine-auth module '{module_name}' is registered twice with different definitions. "
            "Module names must be unique across apps."
        )
    MODULE_REGISTRY[module_name] = entry


def _definition(entry):
    return (entry["crud"], entry["actions"], entry.get("custom", []))


def get_registry():
    return deepcopy(MODULE_REGISTRY)


def get_module(module_name):
    return MODULE_REGISTRY.get(module_name)


def iter_permission_rows():
    for module_name, data in MODULE_REGISTRY.items():
        labels = data.get("labels") or {}
        for permission in data["permissions"]:
            yield {
                "module": module_name,
                "permission": permission,
                "label": labels.get(permission) or _label_for_permission(permission),
            }


def discover_modules():
    for app_config in apps.get_app_configs():
        module_path = f"{app_config.name}.api_key_perm"
        try:
            import_module(module_path)
        except ModuleNotFoundError as exc:
            if exc.name != module_path:
                raise
            continue
