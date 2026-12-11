from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from django_machine_auth.utils.cache import invalidate_auth_payload

# Fields whose change must drop a cached auth payload.
_AUTH_FIELDS = ("hashed_key", "permissions", "is_active", "expires_at", "user_id")
# Fields a bulk update may touch without invalidating the auth cache.
_NON_AUTH_UPDATE_FIELDS = {"last_used_at", "updated_at", "name"}


class MachineAPIKeyQuerySet(models.QuerySet):
    """QuerySet whose bulk update() and delete() keep the auth cache consistent."""

    def update(self, **kwargs):
        if set(kwargs) <= _NON_AUTH_UPDATE_FIELDS:
            return super().update(**kwargs)
        hashed_keys = list(self.values_list("hashed_key", flat=True))
        rows = super().update(**kwargs)
        for hashed_key in hashed_keys:
            invalidate_auth_payload(hashed_key)
        if "hashed_key" in kwargs:
            invalidate_auth_payload(kwargs["hashed_key"])
        return rows

    def delete(self):
        hashed_keys = list(self.values_list("hashed_key", flat=True))
        result = super().delete()
        for hashed_key in hashed_keys:
            invalidate_auth_payload(hashed_key)
        return result

    def touch_last_used(self, when=None):
        """Record usage without touching the auth cache."""
        return models.QuerySet.update(self, last_used_at=when or timezone.now())

    def deactivate(self, by=None):
        """Deactivate each key with save(), so children are deactivated too. Returns the count."""
        count = 0
        for key in self.filter(is_active=True):
            key.deactivate(by=by)
            count += 1
        return count


class MachineAPIKey(models.Model):
    name = models.CharField(max_length=255)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="machine_api_keys")
    hashed_key = models.CharField(max_length=64, unique=True, db_index=True)
    key_hint = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="Non-secret start of the raw key, for telling keys apart. Empty for keys created before 0.4.0.",
    )
    permissions = models.JSONField(default=list)
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="children",
        help_text="Key this key was delegated from. A child never holds more than its parent.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deactivated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = MachineAPIKeyQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.key_hint or self.pk})"

    @property
    def is_expired(self):
        return bool(self.expires_at and self.expires_at <= timezone.now())

    @property
    def is_usable(self):
        return self.is_active and not self.is_expired

    def clean(self):
        from django_machine_auth.models.permission import MachinePermission

        valid = set(MachinePermission.objects.values_list("permission", flat=True))
        invalid = [perm for perm in self.permissions if perm not in valid]
        if invalid:
            raise ValidationError({"permissions": f"Invalid permissions: {', '.join(sorted(invalid))}"})
        if self.parent_id:
            extra = sorted(set(self.permissions) - set(self.parent.permissions))
            if extra:
                raise ValidationError({"permissions": f"Not held by the parent key: {', '.join(extra)}"})

    def deactivate(self, by=None):
        if not self.is_active:
            return
        self.is_active = False
        self.deactivated_at = timezone.now()
        self.deactivated_by = by
        self.save()

    def save(self, *args, **kwargs):
        previous = None
        if self.pk:
            previous = (
                MachineAPIKey.objects.filter(pk=self.pk)
                .values("hashed_key", "permissions", "is_active", "expires_at", "user_id")
                .first()
            )
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "is_active" in update_fields:
            kwargs["update_fields"] = set(update_fields) | {"deactivated_at", "deactivated_by"}
        if previous and previous["is_active"] and not self.is_active and self.deactivated_at is None:
            self.deactivated_at = timezone.now()
        if self.is_active:
            self.deactivated_at = None
            self.deactivated_by = None

        with transaction.atomic():
            super().save(*args, **kwargs)
            if previous and self._narrowed_since(previous):
                self._propagate_to_children()

        if not previous:
            invalidate_auth_payload(self.hashed_key)
            return
        if any(previous[field] != getattr(self, field) for field in _AUTH_FIELDS):
            invalidate_auth_payload(previous["hashed_key"])
            invalidate_auth_payload(self.hashed_key)
        if previous["is_active"] and not self.is_active:
            from django_machine_auth.signals import key_deactivated

            key_deactivated.send(sender=MachineAPIKey, api_key=self, deactivated_by=self.deactivated_by)

    def delete(self, *args, **kwargs):
        hashed_keys = [self.hashed_key, *self._descendant_hashes()]
        result = super().delete(*args, **kwargs)
        for hashed_key in hashed_keys:
            invalidate_auth_payload(hashed_key)
        return result

    def _narrowed_since(self, previous):
        if previous["is_active"] and not self.is_active:
            return True
        if not set(previous["permissions"] or []) <= set(self.permissions or []):
            return True
        return previous["expires_at"] != self.expires_at

    def _propagate_to_children(self):
        allowed = set(self.permissions or [])
        for child in self.children.all():
            changed = False
            if not self.is_active and child.is_active:
                child.is_active = False
                child.deactivated_at = timezone.now()
                child.deactivated_by = self.deactivated_by
                changed = True
            narrowed = [perm for perm in child.permissions or [] if perm in allowed]
            if narrowed != list(child.permissions or []):
                child.permissions = narrowed
                changed = True
            if self.expires_at and (child.expires_at is None or child.expires_at > self.expires_at):
                child.expires_at = self.expires_at
                changed = True
            if changed:
                child.save()

    def _descendant_hashes(self):
        hashes = []
        frontier = [self.pk]
        while frontier:
            rows = list(MachineAPIKey.objects.filter(parent_id__in=frontier).values_list("pk", "hashed_key"))
            hashes.extend(hashed for _, hashed in rows)
            frontier = [pk for pk, _ in rows]
        return hashes
