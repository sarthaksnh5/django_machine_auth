"""Regression tests for the 0.4.0 security fixes and delegated granting."""

import json
from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.http import StreamingHttpResponse
from django.test import RequestFactory, override_settings
from django.urls import include, path
from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter
from rest_framework.test import APIClient

from django_machine_auth.exceptions import MachineAuthConfigurationError
from django_machine_auth.middleware.logging_middleware import MachineAuthLoggingMiddleware
from django_machine_auth.models import APIKeyRequestLog, MachineAPIKey, MachinePermission
from django_machine_auth.registry.module_registry import MODULE_REGISTRY, register_module
from django_machine_auth.utils.cache import get_cached_auth_payload
from django_machine_auth.utils.hashing import hash_api_key
from django_machine_auth.views import (
    MachineAPIKeyManagementViewSet,
    MachineAPIKeyRequestLogViewSet,
    MachineAuthViewSet,
)

pytestmark = pytest.mark.django_db

MACHINE_AND_SESSION_AUTH = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "django_machine_auth.authentication.MachineAPIKeyAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_THROTTLE_RATES": {"machine_api_key": "1000/hour"},
}


class ProbeViewSet(MachineAuthViewSet):
    module = "users"

    def list(self, request):
        return Response({"ok": True})

    def create(self, request):
        return Response({"ok": True, "fields": sorted(request.data.keys())}, status=201)

    @action(detail=False, methods=["get"])
    def export(self, request):
        return Response({"ok": True})


router = DefaultRouter()
router.register("probe", ProbeViewSet, basename="probe")
router.register("keys", MachineAPIKeyManagementViewSet, basename="keys")
router.register("logs", MachineAPIKeyRequestLogViewSet, basename="logs")
urlpatterns = [
    path("", include(router.urls)),
    path("v<int:version>/", include(router.urls)),
]


def _setup():
    MODULE_REGISTRY.clear()
    register_module("users", "Users", crud=["view", "create"], actions={})
    register_module("billing", "Billing", crud=["view"], actions={})
    for module, perm in [("users", "users.view"), ("users", "users.create"), ("billing", "billing.view")]:
        MachinePermission.objects.get_or_create(module=module, permission=perm, defaults={"label": perm})
    cache.clear()


def _key(user, perms, raw="mac_probe1", **extra):
    return MachineAPIKey.objects.create(
        name="k", user=user, hashed_key=hash_api_key(raw), permissions=perms, **extra
    )


def _user(name, **extra):
    return get_user_model().objects.create_user(username=name, password="x", **extra)


def _auth(raw="mac_probe1"):
    return {"HTTP_AUTHORIZATION": f"machine_auth {raw}"}


# Authentication ---------------------------------------------------------------------


@pytest.mark.parametrize("cache_timeout", [0, 3600])
@override_settings(ROOT_URLCONF=__name__)
def test_inactive_owner_cannot_authenticate(cache_timeout):
    _setup()
    user = _user("owner")
    _key(user, ["users.view"])
    with override_settings(MACHINE_AUTH={"CACHE_TIMEOUT": cache_timeout}):
        client = APIClient()
        assert client.get("/probe/", **_auth()).status_code == 200
        user.is_active = False
        user.save()
        assert client.get("/probe/", **_auth()).status_code == 401


@override_settings(ROOT_URLCONF=__name__)
def test_cache_is_off_by_default():
    _setup()
    key = _key(_user("nocache"), ["users.view"])
    assert APIClient().get("/probe/", **_auth()).status_code == 200
    assert get_cached_auth_payload(key.hashed_key) is None


@override_settings(ROOT_URLCONF=__name__, MACHINE_AUTH={"CACHE_TIMEOUT": 3600})
def test_bulk_delete_invalidates_cache():
    _setup()
    key = _key(_user("bulkdel"), ["users.view"])
    assert APIClient().get("/probe/", **_auth()).status_code == 200
    assert get_cached_auth_payload(key.hashed_key) is not None
    MachineAPIKey.objects.filter(pk=key.pk).delete()
    assert get_cached_auth_payload(key.hashed_key) is None
    assert APIClient().get("/probe/", **_auth()).status_code == 401


@override_settings(ROOT_URLCONF=__name__, MACHINE_AUTH={"LAST_USED_UPDATE_INTERVAL": 60})
def test_last_used_written_at_most_once_per_interval():
    _setup()
    key = _key(_user("lastused"), ["users.view"])
    client = APIClient()
    client.get("/probe/", **_auth())
    key.refresh_from_db()
    assert key.last_used_at is not None
    MachineAPIKey.objects.filter(pk=key.pk).update(last_used_at=None)
    client.get("/probe/", **_auth())
    key.refresh_from_db()
    assert key.last_used_at is None


@override_settings(ROOT_URLCONF=__name__)
def test_auth_failure_sends_signal_without_full_key():
    from django_machine_auth.signals import auth_failed

    _setup()
    seen = []

    def receiver(sender, **kwargs):
        seen.append(kwargs)

    auth_failed.connect(receiver)
    try:
        assert APIClient().get("/probe/", **_auth("mac_doesnotexist123")).status_code == 401
    finally:
        auth_failed.disconnect(receiver)
    assert seen[0]["reason"] == "unknown_key"
    assert seen[0]["key_hint"] == "mac_does"


# Undeclared actions -----------------------------------------------------------------


@override_settings(ROOT_URLCONF=__name__)
def test_undeclared_action_denied_by_default():
    _setup()
    _key(_user("deny"), ["users.view", "users.create"])
    response = APIClient().get("/probe/export/", **_auth())
    assert response.status_code == 403
    assert "not declared" in str(response.data)


@override_settings(ROOT_URLCONF=__name__, MACHINE_AUTH={"UNDECLARED_ACTIONS": "allow"})
def test_allow_mode_still_requires_a_permission_in_the_module():
    _setup()
    _key(_user("other-module"), ["billing.view"])
    _key(_user("same-module"), ["users.view"], raw="mac_probe2")
    client = APIClient()
    assert client.get("/probe/export/", **_auth()).status_code == 403
    assert client.get("/probe/export/", **_auth("mac_probe2")).status_code == 200


# Management endpoints ---------------------------------------------------------------


@override_settings(ROOT_URLCONF=__name__, REST_FRAMEWORK=MACHINE_AND_SESSION_AUTH)
def test_machine_key_cannot_use_management_endpoints():
    _setup()
    admin = get_user_model().objects.create_superuser("root", "root@example.com", "x")
    _key(admin, ["users.view"])
    client = APIClient()
    assert client.get("/keys/", **_auth()).status_code == 403
    assert client.post("/keys/", {"name": "n", "permissions": ["users.view"]}, format="json", **_auth()).status_code == 403
    assert client.get("/logs/", **_auth()).status_code == 403


@override_settings(ROOT_URLCONF=__name__)
def test_deactivate_accepts_url_kwargs():
    _setup()
    user = _user("versioned")
    key = _key(user, ["users.view"])
    client = APIClient()
    client.force_authenticate(user)
    response = client.post(f"/v1/keys/{key.pk}/deactivate/")
    assert response.status_code == 200
    key.refresh_from_db()
    assert key.is_active is False
    assert key.deactivated_by_id == user.pk


# Delegated granting -----------------------------------------------------------------


@override_settings(ROOT_URLCONF=__name__)
def test_non_superuser_must_delegate_from_a_parent_key():
    _setup()
    user = _user("noparent")
    client = APIClient()
    client.force_authenticate(user)
    response = client.post("/keys/", {"name": "n", "permissions": ["users.view"]}, format="json")
    assert response.status_code == 400
    assert "parent" in response.data


@override_settings(ROOT_URLCONF=__name__)
def test_child_key_cannot_exceed_parent():
    _setup()
    user = _user("delegator")
    parent = _key(user, ["users.view"])
    client = APIClient()
    client.force_authenticate(user)

    over = client.post(
        "/keys/", {"name": "n", "parent": parent.pk, "permissions": ["users.view", "billing.view"]}, format="json"
    )
    assert over.status_code == 400

    ok = client.post("/keys/", {"name": "n", "parent": parent.pk, "permissions": ["users.view"]}, format="json")
    assert ok.status_code == 201
    child = MachineAPIKey.objects.get(pk=ok.data["id"])
    assert child.parent_id == parent.pk
    assert child.created_by_id == user.pk
    assert child.user_id == user.pk
    assert ok.data["key_hint"] == ok.data["raw_api_key"][:8]


@override_settings(ROOT_URLCONF=__name__)
def test_cannot_delegate_from_someone_elses_or_inactive_key():
    _setup()
    owner = _user("owner-a")
    other = _user("owner-b")
    foreign = _key(other, ["users.view"])
    revoked = _key(owner, ["users.view"], raw="mac_probe2", is_active=False)
    client = APIClient()
    client.force_authenticate(owner)
    for parent in (foreign, revoked):
        response = client.post("/keys/", {"name": "n", "parent": parent.pk, "permissions": ["users.view"]}, format="json")
        assert response.status_code == 400


@override_settings(ROOT_URLCONF=__name__)
def test_child_expiry_is_capped_by_parent():
    _setup()
    user = _user("expiry")
    parent_expiry = timezone.now() + timedelta(days=5)
    parent = _key(user, ["users.view"], expires_at=parent_expiry)
    client = APIClient()
    client.force_authenticate(user)
    later = (timezone.now() + timedelta(days=30)).isoformat()
    response = client.post(
        "/keys/", {"name": "n", "parent": parent.pk, "permissions": ["users.view"], "expires_at": later}, format="json"
    )
    assert response.status_code == 201
    assert MachineAPIKey.objects.get(pk=response.data["id"]).expires_at == parent_expiry


@override_settings(ROOT_URLCONF=__name__)
def test_parent_changes_cascade_to_children():
    _setup()
    user = _user("cascade")
    parent = _key(user, ["users.view", "users.create"])
    child = _key(user, ["users.view", "users.create"], raw="mac_child1", parent=parent)
    grandchild = _key(user, ["users.create"], raw="mac_child2", parent=child)

    parent.permissions = ["users.view"]
    parent.save()
    child.refresh_from_db()
    grandchild.refresh_from_db()
    assert child.permissions == ["users.view"]
    assert grandchild.permissions == []

    parent.deactivate(by=user)
    child.refresh_from_db()
    assert child.is_active is False
    assert APIClient().get("/probe/", **_auth("mac_child1")).status_code == 401


@override_settings(ROOT_URLCONF=__name__)
def test_owner_cannot_widen_or_extend_a_root_key():
    _setup()
    user = _user("widen")
    key = _key(user, ["users.view"], expires_at=timezone.now() + timedelta(days=1))
    client = APIClient()
    client.force_authenticate(user)
    assert client.patch(f"/keys/{key.pk}/", {"permissions": ["users.view", "users.create"]}, format="json").status_code == 400
    later = (timezone.now() + timedelta(days=90)).isoformat()
    assert client.patch(f"/keys/{key.pk}/", {"expires_at": later}, format="json").status_code == 400
    assert client.patch(f"/keys/{key.pk}/", {"expires_at": None}, format="json").status_code == 400


@override_settings(ROOT_URLCONF=__name__)
def test_reactivation_rules():
    _setup()
    admin = get_user_model().objects.create_superuser("boss", "boss@example.com", "x")
    user = _user("react")
    self_revoked = _key(user, ["users.view"])
    admin_revoked = _key(user, ["users.view"], raw="mac_probe2")
    self_revoked.deactivate(by=user)
    admin_revoked.deactivate(by=admin)

    client = APIClient()
    client.force_authenticate(user)
    assert client.patch(f"/keys/{self_revoked.pk}/", {"is_active": True}, format="json").status_code == 200
    assert client.patch(f"/keys/{admin_revoked.pk}/", {"is_active": True}, format="json").status_code == 403

    admin_client = APIClient()
    admin_client.force_authenticate(admin)
    assert admin_client.patch(f"/keys/{admin_revoked.pk}/", {"is_active": True}, format="json").status_code == 200


@override_settings(ROOT_URLCONF=__name__)
def test_parent_owner_sees_and_can_revoke_delegated_keys():
    _setup()
    lead = _user("lead")
    member = _user("member")
    parent = _key(lead, ["users.view"])
    delegated = _key(member, ["users.view"], raw="mac_probe2", parent=parent, created_by=lead)
    client = APIClient()
    client.force_authenticate(lead)
    ids = {row["id"] for row in client.get("/keys/").data}
    assert delegated.pk in ids
    assert client.post(f"/keys/{delegated.pk}/deactivate/").status_code == 200


# Logging middleware -----------------------------------------------------------------


@override_settings(
    ROOT_URLCONF=__name__,
    MIDDLEWARE=["django_machine_auth.middleware.logging_middleware.MachineAuthLoggingMiddleware"],
    MACHINE_AUTH={"ENABLE_REQUEST_LOGGING": True, "LOGGING_MODE": "redacted"},
)
def test_multipart_request_with_logging_succeeds():
    _setup()
    _key(_user("multipart"), ["users.create"])
    response = APIClient().post("/probe/", {"a": "1"}, format="multipart", **_auth())
    assert response.status_code == 201
    log = APIKeyRequestLog.objects.latest("id")
    assert log.request_body == {"_omitted": log.request_body["_omitted"]}
    assert "multipart" in log.request_body["_omitted"]


@override_settings(
    ROOT_URLCONF=__name__,
    MIDDLEWARE=["django_machine_auth.middleware.logging_middleware.MachineAuthLoggingMiddleware"],
    MACHINE_AUTH={"ENABLE_REQUEST_LOGGING": True, "LOGGING_MODE": "raw"},
)
def test_raw_mode_still_redacts_authorization_header():
    _setup()
    _key(_user("rawmode"), ["users.create"])
    APIClient().post("/probe/", {"a": "1"}, format="json", **_auth())
    log = APIKeyRequestLog.objects.latest("id")
    assert log.headers["Authorization"] == "***REDACTED***"
    assert log.request_body == {"a": "1"}


@override_settings(MACHINE_AUTH={"ENABLE_REQUEST_LOGGING": True, "LOGGING_MODE": "redacted"})
def test_redaction_walks_lists_and_matches_name_fragments():
    user = _user("lists")
    request = RequestFactory().post(
        "/machine",
        data=json.dumps({"items": [{"access_token": "t", "name": "ok"}], "client_secret": "s"}),
        content_type="application/json",
        HTTP_AUTHORIZATION="machine_auth mac_x",
    )
    request.user = user
    request.machine_api_key = _key(user, ["users.view"])
    middleware = MachineAuthLoggingMiddleware(get_response=lambda r: None)
    middleware.process_request(request)
    from django.http import JsonResponse

    middleware.process_response(request, JsonResponse({"ok": True}))
    body = APIKeyRequestLog.objects.latest("id").request_body
    assert body["items"][0]["access_token"] == "***REDACTED***"
    assert body["items"][0]["name"] == "ok"
    assert body["client_secret"] == "***REDACTED***"


@override_settings(MACHINE_AUTH={"ENABLE_REQUEST_LOGGING": True, "LOGGING_MODE": "redacted"})
def test_streaming_response_is_logged_without_body():
    user = _user("stream")
    request = RequestFactory().get("/machine", HTTP_AUTHORIZATION="machine_auth mac_x")
    request.user = user
    request.machine_api_key = _key(user, ["users.view"])
    middleware = MachineAuthLoggingMiddleware(get_response=lambda r: None)
    middleware.process_request(request)
    middleware.process_response(request, StreamingHttpResponse(iter([b"a", b"b"])))
    assert APIKeyRequestLog.objects.latest("id").response_body == {"_omitted": "streaming response"}


# Registry and sync ------------------------------------------------------------------


def test_conflicting_module_registration_raises():
    MODULE_REGISTRY.clear()
    register_module("users", "Users", crud=["view"])
    register_module("users", "Users", crud=["view"])  # identical: allowed
    with pytest.raises(MachineAuthConfigurationError):
        register_module("users", "Users", crud=["view", "create"])


def test_custom_permissions_are_generated_with_labels():
    MODULE_REGISTRY.clear()
    register_module("dept", "Dept", crud=["view"], custom={"partner_operations": "All partner writes"})
    assert "dept.partner_operations" in MODULE_REGISTRY["dept"]["permissions"]
    call_command("machine_auth_sync", stdout=StringIO())
    assert MachinePermission.objects.get(permission="dept.partner_operations").label == "All partner writes"
    with pytest.raises(ValueError):
        register_module("bad", "Bad", custom=["view"])


def test_sync_reports_and_prunes_keys_holding_deleted_permissions():
    MODULE_REGISTRY.clear()
    register_module("users", "Users", crud=["view"])
    MachinePermission.objects.create(module="users", permission="users.view", label="View")
    MachinePermission.objects.create(module="users", permission="users.old.post", label="Old")
    key = _key(_user("stale"), ["users.view", "users.old.post"])

    out = StringIO()
    call_command("machine_auth_sync", stdout=out)
    assert "still holds deleted permissions: users.old.post" in out.getvalue()
    key.refresh_from_db()
    assert key.permissions == ["users.view", "users.old.post"]

    MachinePermission.objects.create(module="users", permission="users.old.post", label="Old")
    call_command("machine_auth_sync", "--prune-keys", stdout=StringIO())
    key.refresh_from_db()
    assert key.permissions == ["users.view"]
