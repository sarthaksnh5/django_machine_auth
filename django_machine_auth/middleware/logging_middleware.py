import json
import logging
import time

from django.http.request import RawPostDataException
from django.utils.deprecation import MiddlewareMixin

from django_machine_auth.models import APIKeyRequestLog
from django_machine_auth.utils.settings import log_body_max_bytes, logging_mode, request_logging_enabled

logger = logging.getLogger("django_machine_auth")

REDACTED = "***REDACTED***"
# Headers that are redacted in every logging mode, including "raw".
SENSITIVE_HEADERS = {
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "x-csrftoken",
}
# Body keys are redacted (in "redacted" mode) when their lowercased name contains any of these.
SENSITIVE_KEY_FRAGMENTS = ("password", "passwd", "secret", "token", "authorization", "api_key", "apikey", "cookie", "otp")
# Kept for backwards compatibility with code that imported it.
SENSITIVE_KEYS = {"authorization", "password", "token", "secret", "api_key"}

_BODY_ATTR = "_machine_auth_raw_body"


def _is_sensitive_key(key):
    lowered = str(key).lower()
    return any(fragment in lowered for fragment in SENSITIVE_KEY_FRAGMENTS)


def _redact(data):
    if isinstance(data, dict):
        return {key: REDACTED if _is_sensitive_key(key) else _redact(value) for key, value in data.items()}
    if isinstance(data, list):
        return [_redact(item) for item in data]
    return data


def _redact_mapping(data):
    """Backwards-compatible name for _redact."""
    return _redact(data)


def _is_json(content_type):
    return "json" in (content_type or "").lower()


def _decode(raw, content_type):
    if raw is None or raw == b"" or raw == "":
        return None
    if not _is_json(content_type):
        return {"_omitted": f"content type {content_type or 'unknown'}"}
    max_bytes = log_body_max_bytes()
    if max_bytes and len(raw) > max_bytes:
        return {"_omitted": f"body larger than {max_bytes} bytes"}
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(raw)
    except ValueError:
        return {"raw": raw}


def _safe_decode(value):
    """Backwards-compatible helper: decode a JSON body or wrap it as {"raw": ...}."""
    return _decode(value, "application/json")


def _is_machine_request(request):
    return request.META.get("HTTP_AUTHORIZATION", "").lower().startswith("machine_auth ")


class MachineAuthLoggingMiddleware(MiddlewareMixin):
    """Log requests that authenticated with a machine API key.

    Bodies are read only in "raw"/"redacted" mode, only for JSON, and only up to
    LOG_BODY_MAX_BYTES. The request body is captured before the view runs, so
    multipart uploads and DRF's stream parsing are never disturbed. A failure while
    writing the log row is logged and never breaks the response.
    """

    def process_request(self, request):
        request._machine_auth_started_at = time.monotonic()
        if not request_logging_enabled() or logging_mode() == "metadata_only":
            return
        if not _is_machine_request(request) or not _is_json(request.META.get("CONTENT_TYPE")):
            return
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        max_bytes = log_body_max_bytes()
        if max_bytes and length > max_bytes:
            return
        try:
            setattr(request, _BODY_ATTR, request.body)
        except RawPostDataException:
            pass

    def process_response(self, request, response):
        if not request_logging_enabled():
            return response
        api_key = getattr(request, "machine_api_key", None)
        if not api_key:
            return response
        try:
            self._write_log(request, response, api_key)
        except Exception:  # pylint: disable=broad-except
            logger.exception("django_machine_auth: failed to write request log")
        return response

    @staticmethod
    def _request_body(request):
        content_type = request.META.get("CONTENT_TYPE")
        raw = getattr(request, _BODY_ATTR, None)
        if raw is not None:
            return _decode(raw, content_type)
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if not length:
            return None
        if not _is_json(content_type):
            return {"_omitted": f"content type {content_type or 'unknown'}"}
        return {"_omitted": f"body larger than {log_body_max_bytes()} bytes"}

    def _write_log(self, request, response, api_key):
        started = getattr(request, "_machine_auth_started_at", None)
        duration = (time.monotonic() - started) if started else 0.0
        mode = logging_mode()

        if mode == "metadata_only":
            headers, request_body, response_body = {}, None, None
        else:
            headers = {
                name: REDACTED if name.lower() in SENSITIVE_HEADERS else value
                for name, value in request.headers.items()
            }
            request_body = self._request_body(request)
            if getattr(response, "streaming", False):
                response_body = {"_omitted": "streaming response"}
            else:
                response_body = _decode(getattr(response, "content", None), response.get("Content-Type"))
            if mode == "redacted":
                headers = _redact(headers)
                request_body = _redact(request_body)
                response_body = _redact(response_body)

        APIKeyRequestLog.objects.create(
            api_key_id=getattr(api_key, "id", None),
            user_id=getattr(getattr(request, "user", None), "id", None),
            url=request.build_absolute_uri(),
            method=request.method,
            headers=headers,
            request_body=request_body,
            response_body=response_body,
            status_code=response.status_code,
            ip_address=request.META.get("REMOTE_ADDR"),
            duration=duration,
        )
