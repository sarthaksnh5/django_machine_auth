"""Signals for metrics and alerting. Receivers must not raise."""

from django.dispatch import Signal

# Sent when a request carries a machine_auth header that fails authentication.
# kwargs: request, reason (str), key_hint (str: prefix plus first characters, never the full key)
auth_failed = Signal()

# Sent after a key is created through the management API or admin. kwargs: api_key, created_by
key_created = Signal()

# Sent after a key is deactivated (directly or by cascade from its parent). kwargs: api_key, deactivated_by
key_deactivated = Signal()
