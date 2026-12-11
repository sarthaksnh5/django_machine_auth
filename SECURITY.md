# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.4.x | Yes |
| 0.3.x and older | No. Upgrade: 0.4.0 fixes several authorization issues (see CHANGELOG.md) |

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting on
[sarthaksnh5/django_machine_auth](https://github.com/sarthaksnh5/django_machine_auth/security/advisories/new).
Include the version, a description, and steps to reproduce. You should get a reply within 7 days.

## Security model in brief

- Keys are 32 random bytes (`secrets.token_urlsafe`) with a prefix, stored only as SHA-256 hashes. The raw key is shown once.
- A key authenticates as its owner (`request.user`) and only reaches views that use `MachineAuthViewSet` or `MachineAPIKeyAuthentication`. Do not add `MachineAPIKeyAuthentication` to `DEFAULT_AUTHENTICATION_CLASSES` unless every view behind it checks machine permissions.
- Permissions are granted down a tree: a delegated key never holds more than its parent, and revoking a parent revokes its descendants.
- Undeclared custom actions are denied by default.
- Request logs redact credentials in every mode; use `redacted` or `metadata_only` in production.
