from django.core.management.base import BaseCommand
from django.db import transaction

from django_machine_auth.models import MachineAPIKey, MachinePermission
from django_machine_auth.registry.module_registry import discover_modules, iter_permission_rows


class Command(BaseCommand):
    help = "Synchronize machine auth permissions from module registry into database"

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument(
            "--prune-keys",
            action="store_true",
            help="Also remove deleted permissions from existing API keys.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        prune_keys = options["prune_keys"]
        discover_modules()

        desired = {(r["module"], r["permission"]): r for r in iter_permission_rows()}
        existing = {(r.module, r.permission): r for r in MachinePermission.objects.all()}

        to_create = sorted(
            (v for k, v in desired.items() if k not in existing),
            key=lambda row: (row["module"], row["permission"]),
        )
        to_delete = sorted(
            (v for k, v in existing.items() if k not in desired),
            key=lambda row: (row.module, row.permission),
        )
        to_update = []
        for key, desired_row in desired.items():
            current = existing.get(key)
            if current and current.label != desired_row["label"]:
                to_update.append((current, desired_row["label"]))
        to_update.sort(key=lambda row: (row[0].module, row[0].permission))

        removed = {row.permission for row in to_delete} - {row["permission"] for row in desired.values()}
        affected_keys = self._keys_holding(removed)

        self.stdout.write("Running Machine Auth Permission Sync")
        if dry_run:
            self.stdout.write("Mode: dry-run")

        with transaction.atomic():
            for row in to_create:
                self.stdout.write(f"+ Created: {row['permission']}")
                if not dry_run:
                    MachinePermission.objects.create(**row)

            for row in to_delete:
                self.stdout.write(f"- Deleted: {row.permission}")
                if not dry_run:
                    row.delete()

            for row, label in to_update:
                self.stdout.write(f"~ Updated label: {row.permission}")
                if not dry_run:
                    row.label = label
                    row.save(update_fields=["label"])

            for key, stale in affected_keys:
                if prune_keys:
                    self.stdout.write(f"! Pruned from key {key.pk} ({key.name}): {', '.join(stale)}")
                    if not dry_run:
                        key.permissions = [perm for perm in key.permissions if perm not in removed]
                        key.save()
                else:
                    self.stdout.write(
                        self.style.WARNING(
                            f"! Key {key.pk} ({key.name}) still holds deleted permissions: {', '.join(stale)}. "
                            "Run with --prune-keys to remove them."
                        )
                    )

        if not to_create and not to_delete and not to_update and not affected_keys:
            self.stdout.write("No changes detected.")
        self.stdout.write(self.style.SUCCESS("Sync Complete"))

    @staticmethod
    def _keys_holding(removed):
        if not removed:
            return []
        affected = []
        for key in MachineAPIKey.objects.all():  # pylint: disable=no-member
            stale = sorted(set(key.permissions or []) & removed)
            if stale:
                affected.append((key, stale))
        return affected
