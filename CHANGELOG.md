# Changelog

All notable changes to this project will be documented in this file.

The format follows Keep a Changelog and this project follows Semantic Versioning.

## [0.4.0] - 2026-12-11

Security release. Several defaults change; read UPGRADING.md before upgrading.

### Security
- Keys stop authenticating when their owner's `is_active` is `False` (cached and uncached paths).
- Custom `@action`s not declared in `api_key_perm.py` are denied by default (`UNDECLARED_ACTIONS: "deny"`). The old behaviour let any valid key, including one scoped to another module, call them. `"allow"` restores access only for keys holding a permission in the same module.
- Non-superusers can no longer grant themselves arbitrary permissions. Keys are granted by delegation from a parent key (see Added). Owners can no longer widen a key, extend its expiry, or reactivate a key someone else deactivated.
- `MachineAPIKey.objects.filter(...).update()` and `.delete()` now clear the auth cache, so bulk revocation takes effect immediately.
- Management, permission-catalog and request-log endpoints reject requests authenticated with a machine API key.
- Request logging no longer crashes multipart requests (`RawPostDataException`), reads bodies only for JSON up to `LOG_BODY_MAX_BYTES`, skips streaming responses, and never lets a logging error break a response.
- `Authorization`, `Cookie` and similar headers are redacted in every logging mode, including `raw`. Redaction now walks lists and matches name fragments (`access_token`, `client_secret`, `otp`).

### Added
- Delegated granting: `MachineAPIKey.parent`. Child keys are capped at the parent's permissions and expiry; deactivating or narrowing a parent cascades to all descendants.
- Policy class (`MACHINE_AUTH["POLICY_CLASS"]`, or `policy_class` on a viewset) with hooks `can_manage_user`, `filter_keys`, `filter_logs`, `can_use_parent`, `get_grant_ceiling`, `get_update_ceiling`, `can_extend_expiry`, `can_reactivate`. Enforced in the viewset, so serializer subclasses cannot bypass it.
- Audit fields: `key_hint`, `created_by`, `deactivated_at`, `deactivated_by` (migration `0002`).
- `custom` permissions on `@api_key_module` (for example `custom = {"partner_operations": "All partner writes"}`), with labels synced to the catalog.
- Signals: `auth_failed`, `key_created`, `key_deactivated`. Failed authentications are also logged to the `django_machine_auth` logger with a key hint, never the full key.
- `machine_auth_sync` warns about keys that still hold deleted permissions; `--prune-keys` removes them. Sync now runs in one transaction.
- `MachineAPIKey.objects.filter(...).deactivate(by=user)` for bulk revocation with cascade.
- Settings: `UNDECLARED_ACTIONS`, `LAST_USED_UPDATE_INTERVAL`, `LOG_BODY_MAX_BYTES`, `POLICY_CLASS`.

### Changed
- `CACHE_TIMEOUT` defaults to `0` (auth cache off). Auth without the cache is one indexed query joined to the user.
- `last_used_at` is written at most once per key per `LAST_USED_UPDATE_INTERVAL` seconds (default 60) instead of on every request.
- Registering one module name twice with different definitions raises `MachineAuthConfigurationError`.
- The `deactivate` action accepts extra URL kwargs (for example `version` from URL-path versioning).
- `user` is optional on key create and defaults to the caller.
- Requires Python 3.10+, Django 4.2+, DRF 3.14+. Tested on Django 4.2 and 5.2.

### Removed
- `default_app_config` (deprecated since Django 3.2).

## [0.3.2] - 2026-05-27

### Added
- `MACHINE_AUTH["WARN_ON_UNDECLARED_ACTIONS"]` (default `False`): control startup warnings for undeclared custom `@action`s.
- `should_validate_custom_actions_at_startup()` helper: skip custom-action startup scan when both `STRICT_ACTION_VALIDATION` and `WARN_ON_UNDECLARED_ACTIONS` are `False` (fast path).
- Startup validation runs once per process (`_VALIDATION_RAN`); warnings deduplicated when warn mode is on.

### Changed
- Default relaxed mode is now fully silent and skips custom-action startup checks (faster `runserver` / `migrate`).

## [0.3.1] - 2026-05-27

### Added
- `MACHINE_AUTH["STRICT_ACTION_VALIDATION"]` (default `False`): relaxed mode for custom `@action`s not listed in `api_key_perm.py`.
- When relaxed: startup logs warnings instead of raising; runtime skips permission check for undeclared custom actions (API key auth still required).
- CRUD actions (`list`, `create`, etc.) always require permissions regardless of this setting.

### Changed
- Default behavior is now relaxed for custom actions. Set `STRICT_ACTION_VALIDATION: True` to restore pre-0.3.1 strict startup errors and permission checks on all custom actions.

## [0.3.0] - 2026-05-27

### Added
- `MachineAPIKeyRequestLogViewSet` — read-only request log API at `GET /machine-auth/request-logs/`.
- `CanViewMachineAPIKeyLogs` permission class (superuser: all logs; users: logs for keys they own).
- Superuser filters: `?user=<id>`, `?api_key=<id>`.
- List serializer returns metadata only; detail includes headers and bodies (per `LOGGING_MODE`).
- Regular user `?api_key=<id>` returns 403 if the key is not theirs.

## [0.2.0] - 2026-03-17

### Added
- `MachinePermissionViewSet` for DB-backed permission catalog (`GET /machine-auth/permissions/`).
- Built-in permission filters: `?module=` and `?search=`.
- Expanded `MachineAPIKeyManagementViewSet`:
  - list, retrieve, partial update, deactivate
  - superuser can manage all keys; users manage own keys only
  - superuser can create keys for any user; users create keys for self only
- `CanManageMachineAPIKeys` permission class for scoped key management.
- List/detail/update serializers for API keys (permissions visible on retrieve/list; secrets never exposed).

### Changed
- API key create is no longer admin-only; authenticated users can create keys for themselves.
- Package URLs now register both `permissions` and `machine-api-keys` routes.

## [0.1.0] - 2026-03-16

### Added
- Initial `django_machine_auth` package scaffold.
- Machine API key authentication with SHA256 hash verification.
- Module registry and decorator-driven permission generation.
- DRF permission class, throttle class, and base machine viewset.
- DB models for API keys, permission registry, and request logs.
- Request logging middleware with `raw`, `redacted`, and `metadata_only` modes.
- Admin UI for key generation and permission assignment.
- Management commands: `machine_auth_sync`, `machine_auth_permissions`.
- Startup validation for module registration and custom action declarations.
- Test suite for auth, command behavior, middleware logging, admin validation, and cache invalidation.

## Release Notes Policy

- `MAJOR`: breaking API/configuration changes.
- `MINOR`: backward-compatible features and enhancements.
- `PATCH`: backward-compatible bug fixes only.

## Unreleased Template

```markdown
## [x.y.z] - YYYY-MM-DD

### Added
- ...

### Changed
- ...

### Fixed
- ...

### Deprecated
- ...

### Removed
- ...
```
