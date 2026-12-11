from django_machine_auth.registry.module_registry import register_module


def api_key_module(module_name, label=None):
    """Declare a machine-auth module on a class with ``crud``, ``actions`` and ``custom`` attributes."""

    def decorator(cls):
        crud = getattr(cls, "crud", ["view", "create", "update", "delete"])
        actions = getattr(cls, "actions", {})
        custom = getattr(cls, "custom", {})
        register_module(module_name, label or module_name.title(), crud=crud, actions=actions, custom=custom)
        return cls

    return decorator
