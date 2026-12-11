from rest_framework.exceptions import PermissionDenied

from django_machine_auth.policy import get_policy


class RejectMachineKeyMixin:
    """Management endpoints are for people. A machine key must never manage keys or read logs."""

    def initial(self, request, *args, **kwargs):
        self.perform_authentication(request)
        if getattr(request, "machine_api_key", None) is not None:
            raise PermissionDenied("Machine API keys cannot be used on management endpoints.")
        return super().initial(request, *args, **kwargs)


class PolicyMixin:
    policy_class = None

    def get_policy(self):
        if self.policy_class is not None:
            return self.policy_class()
        return get_policy()
