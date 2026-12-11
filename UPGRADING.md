# Upgrading Guide

This document explains how to safely upgrade `django_machine_auth` between releases.

## Versioning Contract

- The project follows Semantic Versioning.
- Breaking changes are introduced only in major versions.
- Minor and patch versions remain backward-compatible unless explicitly noted.

## Upgrade Checklist

1. Read `CHANGELOG.md` for the target version.
2. Upgrade package in a branch and run:
   - `python manage.py machine_auth_sync --dry-run`
   - your test suite
3. Apply DB migrations if present.
4. Run `python manage.py machine_auth_sync` in staging and production.
5. Verify machine-auth protected endpoints with a smoke test key.

## Configuration Compatibility

Review these settings after each upgrade:

- `MACHINE_AUTH.KEY_PREFIX`
- `MACHINE_AUTH.ENABLE_REQUEST_LOGGING`
- `MACHINE_AUTH.LOGGING_MODE`
- `MACHINE_AUTH.CACHE_TIMEOUT` (default `0` since 0.4.0)
- `MACHINE_AUTH.STRICT_ACTION_VALIDATION` (default `False` since 0.3.1)
- `MACHINE_AUTH.WARN_ON_UNDECLARED_ACTIONS` (default `False` since 0.3.2)
- `MACHINE_AUTH.UNDECLARED_ACTIONS` (default `"deny"` since 0.4.0)
- `MACHINE_AUTH.POLICY_CLASS` (since 0.4.0)

If new settings are introduced, defaults are chosen to preserve prior behavior unless release notes specify otherwise.

## Deprecation Policy

- Deprecated behavior is announced in changelog and documentation before removal.
- Removals occur only in a major release unless critical security reasons require earlier action.

## Upgrading to 0.4.0

0.4.0 is a security release. Upgrade, but check each item below: five defaults changed.

### Before you upgrade

1. Pin the version you run today (`django-machine-auth==0.3.2`) so a deploy cannot pull 0.4.0 by accident.
2. If request logging is on, list the custom actions machine keys call:
   ```python
   APIKeyRequestLog.objects.values("method", "url").distinct()
   ```
   Every custom `@action` in that list must be declared in `api_key_perm.py`, or it returns 403 after the upgrade.

### What changed and what to do

| Change | Who is affected | What to do |
| --- | --- | --- |
| Undeclared custom `@action`s return 403 | Viewsets whose actions are not all in `api_key_perm.py`, including actions inherited from base classes | Declare them and run `machine_auth_sync`, or set `UNDECLARED_ACTIONS: "allow"` |
| Non-superusers must delegate from a `parent` key when creating keys | Self-service key creation through `/machine-auth/machine-api-keys/` | Issue each user a root key as superuser, or write a policy class (for example, department admins grant within their module) |
| Non-superusers cannot widen permissions, extend expiry, or reactivate keys others deactivated | Portals that let owners edit their own keys | Same as above: grant through the policy class if your roles need it |
| Machine keys are rejected on management, catalog and log endpoints | Only projects that put `MachineAPIKeyAuthentication` in `DEFAULT_AUTHENTICATION_CLASSES` and called those endpoints with keys | Use JWT or session auth for management |
| Keys of inactive users return 401 | Integrations owned by deactivated accounts | Reassign the key to an active service user |
| `CACHE_TIMEOUT` defaults to 0 | Projects that relied on the default 3600 | Set it explicitly if you want the cache; invalidation now covers bulk updates |

Subclasses of `MachineAPIKeyManagementViewSet` that override `get_queryset` keep their queryset; the policy's `filter_keys` is then not used. Create and update rules are always enforced in `perform_create` / `perform_update`, including when you replace the serializers.

### Steps

```bash
pip install -U "django-machine-auth==0.4.0"
python manage.py migrate django_machine_auth   # adds parent, created_by, key_hint, deactivated_* fields
python manage.py machine_auth_sync --dry-run   # also lists keys holding deleted permissions
python manage.py machine_auth_sync
```

Keys created before 0.4.0 have an empty `key_hint` and no `parent`; they behave as root keys.

### Restoring 0.3.x behaviour (not recommended)

```python
MACHINE_AUTH = {
    "UNDECLARED_ACTIONS": "allow",
    "CACHE_TIMEOUT": 3600,
    "POLICY_CLASS": "myproject.policy.LegacyPolicy",  # returns None from get_grant_ceiling and get_update_ceiling
}
```

## Upgrading to 0.2.0

### What changed

- **Management API expanded:** permission catalog and full API key lifecycle (list, retrieve, patch, deactivate).
- **Create keys:** no longer requires Django admin / `IsAdminUser`. Any authenticated user can create keys **for themselves**; superusers can create for any user.
- **Package URLs:** add `path("machine-auth/", include("django_machine_auth.urls"))` to expose:
  - `GET /machine-auth/permissions/`
  - CRUD-style routes under `/machine-auth/machine-api-keys/`

### Recommended steps

1. Upgrade the package: `pip install -U django-machine-auth>=0.2.0`
2. Add (or confirm) the URL include in your project `urls.py` (see [setup.md](setup.md#3-add-app-and-settings)).
3. Run migrations if you skipped any from 0.1.x: `python manage.py migrate`
4. Run `python manage.py machine_auth_sync`
5. Update any internal clients that assumed **admin-only** key creation to use JWT/session auth against `/machine-auth/machine-api-keys/`.
6. If you subclassed `MachineAPIKeyManagementViewSet` with custom `permission_classes = [IsAdminUser]`, review whether `CanManageMachineAPIKeys` (default on the viewset) meets your needs.

### Backward compatibility

- `MachineAuthViewSet`, authentication header format, and permission strings are unchanged.
- Existing API keys and `MachineAPIKey.permissions` JSON continue to work without migration of key data.
- Django admin key management remains available.

### Backward compatibility

- No migration required. Behavior change is configuration-driven.

## Upgrading to 0.3.2

### What changed

- New `WARN_ON_UNDECLARED_ACTIONS` (default **`False`**).
- When both `STRICT_ACTION_VALIDATION` and `WARN_ON_UNDECLARED_ACTIONS` are `False`, custom `@action` startup validation is **skipped** (faster startup; no migrate noise).
- Validation runs once per process; warnings deduplicated when warn mode is on.

### Recommended steps

```bash
pip install -U django-machine-auth>=0.3.2
```

Defaults are sufficient for silent fast startup. Optional explicit config:

```python
MACHINE_AUTH = {
    "STRICT_ACTION_VALIDATION": False,
    "WARN_ON_UNDECLARED_ACTIONS": False,
}
```

To audit undeclared actions without failing startup:

```python
MACHINE_AUTH = {"WARN_ON_UNDECLARED_ACTIONS": True}
```

## Upgrading to 0.3.1

### What changed

- New setting `STRICT_ACTION_VALIDATION` (default **`False`**).
- Custom `@action`s **not** listed in `api_key_perm.py` no longer fail Django startup by default; a warning is logged instead.
- Those undeclared actions require only a **valid API key** at runtime (no scoped permission string).
- **CRUD** actions still always require permissions (`module.view`, `module.create`, etc.).

### Recommended for existing strict integrations

If you relied on startup failing when `@action` was missing from `api_key_perm.py`, set:

```python
MACHINE_AUTH = {
    "STRICT_ACTION_VALIDATION": True,
}
```

### Backward compatibility

- No migration required. Behavior change is configuration-driven.

## Upgrading to 0.3.0

### What changed

- New optional route: `GET /machine-auth/request-logs/` (and retrieve by id).
- Requires existing `APIKeyRequestLog` table (no new migration).
- Logging must still be enabled via middleware + `ENABLE_REQUEST_LOGGING` for new rows.

### Recommended steps

1. Upgrade: `pip install -U django-machine-auth>=0.3.0`
2. Confirm `path("machine-auth/", include("django_machine_auth.urls"))` is present (new route is included automatically).
3. Wire your SuperAdmin / user portal to the request-logs endpoints (JWT/session auth).

### Backward compatibility

- No breaking changes to existing viewsets or authentication.
