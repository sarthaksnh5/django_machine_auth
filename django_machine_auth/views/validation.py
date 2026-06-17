import logging

from django.core.exceptions import ImproperlyConfigured
from django.urls import get_resolver

from django_machine_auth.exceptions import MachineAuthConfigurationError
from django_machine_auth.registry.module_registry import get_module
from django_machine_auth.utils.settings import (
    should_validate_custom_actions_at_startup,
    strict_action_validation,
    warn_on_undeclared_actions,
)

logger = logging.getLogger(__name__)

_VALIDATION_RAN = False
_WARNED_MESSAGES: set[str] = set()


def _walk_patterns(urlpatterns):
    for pattern in urlpatterns:
        if hasattr(pattern, "url_patterns"):
            yield from _walk_patterns(pattern.url_patterns)
            continue
        yield pattern


def validate_machine_viewsets():
    global _VALIDATION_RAN

    if _VALIDATION_RAN:
        return

    try:
        from django_machine_auth.views.base_viewset import MachineAuthViewSet
        patterns = get_resolver().url_patterns
    except (ImportError, ImproperlyConfigured):
        return

    for pattern in _walk_patterns(patterns):
        callback = getattr(pattern, "callback", None)
        view_cls = getattr(callback, "cls", None)
        if not view_cls:
            continue
        if not issubclass(view_cls, MachineAuthViewSet):
            continue

        module_name = getattr(view_cls, "module", None)
        if not module_name:
            raise MachineAuthConfigurationError(f"{view_cls.__name__} must define module")
        if get_module(module_name) is None:
            raise MachineAuthConfigurationError(
                f"Module '{module_name}' used by {view_cls.__name__} is not registered"
            )
        if should_validate_custom_actions_at_startup():
            _validate_custom_actions(view_cls, module_name)

    _VALIDATION_RAN = True


def _log_validation_warning(message):
    if message in _WARNED_MESSAGES:
        return
    _WARNED_MESSAGES.add(message)
    logger.warning("django_machine_auth: %s", message)


def _validate_custom_actions(view_cls, module_name):
    module_data = get_module(module_name) or {}
    declared_actions = module_data.get("actions", {})
    for action in view_cls.get_extra_actions():
        action_name = action.__name__
        if action_name not in declared_actions:
            message = (
                f'Action "{action_name}" found in {view_cls.__name__} but not defined in module '
                f'"{module_name}". Add it to your <app>/api_key_perm.py module actions mapping.'
            )
            if strict_action_validation():
                raise MachineAuthConfigurationError(message)
            if warn_on_undeclared_actions():
                _log_validation_warning(message)
            continue

        defined_methods = set(declared_actions.get(action_name, []))
        used_methods = set(getattr(action, "mapping", {}).keys())
        missing_methods = sorted(used_methods - defined_methods)
        if missing_methods:
            message = (
                f'Action "{action_name}" in {view_cls.__name__} uses methods {missing_methods} '
                f'not declared in module "{module_name}". Add them to <app>/api_key_perm.py.'
            )
            if strict_action_validation():
                raise MachineAuthConfigurationError(message)
            if warn_on_undeclared_actions():
                _log_validation_warning(message)
