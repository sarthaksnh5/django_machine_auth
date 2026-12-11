import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework import authentication
from rest_framework.exceptions import AuthenticationFailed

from django_machine_auth.models import MachineAPIKey
from django_machine_auth.signals import auth_failed
from django_machine_auth.utils.cache import get_cached_auth_payload, set_cached_auth_payload
from django_machine_auth.utils.hashing import hash_api_key
from django_machine_auth.utils.key_generator import key_hint
from django_machine_auth.utils.settings import auth_cache_enabled, key_prefix, last_used_update_interval

logger = logging.getLogger("django_machine_auth")

LAST_USED_GATE_PREFIX = "machine_auth:last_used"


@dataclass
class CachedMachineKey:
    id: int
    user_id: int
    permissions: list = field(default_factory=list)
    expires_at: Optional[str] = None
    is_active: bool = True


class MachineAPIKeyAuthentication(authentication.BaseAuthentication):
    keyword = "machine_auth"
    payload_version = 2

    def authenticate(self, request):
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header:
            return None

        scheme, _, raw_key = auth_header.partition(" ")
        if scheme.lower() != self.keyword:
            return None
        raw_key = raw_key.strip()
        if not raw_key:
            self._fail(request, "Invalid authorization header format", "malformed_header", raw_key)

        if not raw_key.startswith(key_prefix()):
            self._fail(request, "Invalid machine API key prefix", "invalid_prefix", raw_key)

        hashed_key = hash_api_key(raw_key)
        payload, user, api_key = self._load(hashed_key)
        if payload is None:
            self._fail(request, "Invalid machine API key", "unknown_key", raw_key)

        if not payload.get("is_active"):
            self._fail(request, "Machine API key is inactive", "inactive_key", raw_key)
        expires_at = payload.get("expires_at")
        if expires_at and datetime.fromisoformat(expires_at) <= timezone.now():
            self._fail(request, "Machine API key has expired", "expired_key", raw_key)
        if user is None:
            self._fail(request, "Machine API key user does not exist", "missing_user", raw_key)
        if not getattr(user, "is_active", True):
            self._fail(request, "Machine API key owner is inactive", "inactive_user", raw_key)

        machine_key = api_key or CachedMachineKey(
            id=payload["id"],
            user_id=payload["user_id"],
            permissions=list(payload.get("permissions") or []),
            expires_at=expires_at,
            is_active=payload.get("is_active", True),
        )
        self._attach_machine_key(request, machine_key)
        self._touch_last_used(payload["id"])
        return user, machine_key

    def authenticate_header(self, request):
        return self.keyword

    def _load(self, hashed_key):
        """Return (payload, user, model instance or None). payload is None when the key is unknown."""
        use_cache = auth_cache_enabled()
        if use_cache:
            payload = get_cached_auth_payload(hashed_key)
            if payload and payload.get("v") == self.payload_version:
                user = get_user_model().objects.filter(pk=payload["user_id"]).first()
                return payload, user, None

        api_key = MachineAPIKey.objects.select_related("user").filter(hashed_key=hashed_key).first()  # pylint: disable=no-member
        if not api_key:
            return None, None, None
        payload = {
            "v": self.payload_version,
            "id": api_key.id,
            "user_id": api_key.user_id,
            "permissions": list(api_key.permissions or []),
            "expires_at": api_key.expires_at.isoformat() if api_key.expires_at else None,
            "is_active": api_key.is_active,
        }
        if use_cache:
            set_cached_auth_payload(hashed_key, payload)
        return payload, api_key.user, api_key

    @staticmethod
    def _touch_last_used(key_id):
        interval = last_used_update_interval()
        if interval and not cache.add(f"{LAST_USED_GATE_PREFIX}:{key_id}", 1, interval):
            return
        MachineAPIKey.objects.filter(pk=key_id).touch_last_used()  # pylint: disable=no-member

    @staticmethod
    def _fail(request, message, reason, raw_key):
        hint = key_hint(raw_key) if raw_key else ""
        logger.warning(
            "django_machine_auth: authentication failed reason=%s key_hint=%s path=%s",
            reason,
            hint,
            getattr(request, "path", ""),
        )
        try:
            auth_failed.send(sender=MachineAPIKeyAuthentication, request=request, reason=reason, key_hint=hint)
        except Exception:  # pragma: no cover - a broken receiver must not turn a 401 into a 500
            logger.exception("django_machine_auth: auth_failed receiver raised")
        raise AuthenticationFailed(message)

    @staticmethod
    def _attach_machine_key(request, machine_key):
        request.machine_api_key = machine_key
        # Middleware runs against Django HttpRequest (`request._request` in DRF views).
        # Mirror this attribute so logging middleware can reliably detect machine-auth context.
        if hasattr(request, "_request"):
            request._request.machine_api_key = machine_key
