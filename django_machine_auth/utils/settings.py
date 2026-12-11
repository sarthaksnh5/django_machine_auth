from django.conf import settings

DEFAULTS = {
    "KEY_PREFIX": "mac_",
    "ENABLE_REQUEST_LOGGING": False,
    "LOGGING_MODE": "redacted",
    # Seconds to cache a key's auth payload. 0 disables the cache (one indexed query per request).
    "CACHE_TIMEOUT": 0,
    "STRICT_ACTION_VALIDATION": False,
    "WARN_ON_UNDECLARED_ACTIONS": False,
    # Runtime handling of custom @actions not declared in api_key_perm.py: "deny" or "allow".
    # "allow" still requires the key to hold at least one permission of the view's module.
    "UNDECLARED_ACTIONS": "deny",
    # Write last_used_at at most once per key per this many seconds. 0 writes on every request.
    "LAST_USED_UPDATE_INTERVAL": 60,
    # Request/response bodies larger than this are not stored in request logs.
    "LOG_BODY_MAX_BYTES": 64 * 1024,
    # Dotted path of the class that decides who may create, grant, and reactivate keys.
    "POLICY_CLASS": "django_machine_auth.policy.DefaultMachineAuthPolicy",
}

UNDECLARED_ACTION_MODES = {"deny", "allow"}


def get_machine_auth_setting(name):
    config = getattr(settings, "MACHINE_AUTH", {}) or {}
    return config.get(name, DEFAULTS[name])


def key_prefix():
    return get_machine_auth_setting("KEY_PREFIX") or DEFAULTS["KEY_PREFIX"]


def request_logging_enabled():
    return bool(get_machine_auth_setting("ENABLE_REQUEST_LOGGING"))


def logging_mode():
    mode = str(get_machine_auth_setting("LOGGING_MODE") or "redacted").lower()
    if mode not in {"raw", "redacted", "metadata_only"}:
        return "redacted"
    return mode


def cache_timeout():
    value = get_machine_auth_setting("CACHE_TIMEOUT")
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0


def auth_cache_enabled():
    return cache_timeout() > 0


def strict_action_validation():
    return bool(get_machine_auth_setting("STRICT_ACTION_VALIDATION"))


def warn_on_undeclared_actions():
    return bool(get_machine_auth_setting("WARN_ON_UNDECLARED_ACTIONS"))


def undeclared_actions_mode():
    mode = str(get_machine_auth_setting("UNDECLARED_ACTIONS") or "deny").lower()
    return mode if mode in UNDECLARED_ACTION_MODES else "deny"


def last_used_update_interval():
    try:
        return max(int(get_machine_auth_setting("LAST_USED_UPDATE_INTERVAL") or 0), 0)
    except (TypeError, ValueError):
        return 0


def log_body_max_bytes():
    try:
        return max(int(get_machine_auth_setting("LOG_BODY_MAX_BYTES") or 0), 0)
    except (TypeError, ValueError):
        return DEFAULTS["LOG_BODY_MAX_BYTES"]


def policy_class_path():
    return get_machine_auth_setting("POLICY_CLASS") or DEFAULTS["POLICY_CLASS"]


def should_validate_custom_actions_at_startup():
    """Run custom @action startup checks only when strict or warn mode is enabled."""
    return strict_action_validation() or warn_on_undeclared_actions()
