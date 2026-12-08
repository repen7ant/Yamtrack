import logging

from django.core.management.base import BaseCommand

from app.models import Item, MediaTypes, Sources
from app.providers import services

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Store genres and provider score for items that don't have them yet."""

    help = "Fetch metadata for items without genres and store genres and score."

    def handle(self, *args, **options):  # noqa: ARG002
        """Fetch metadata item by item; provider rate limits apply."""
        items = (
            Item.objects.filter(genres=[])
            .exclude(
                media_type__in=[MediaTypes.SEASON.value, MediaTypes.EPISODE.value],
            )
            .exclude(source=Sources.MANUAL.value)
        )
        total = items.count()
        failed = 0
        for index, item in enumerate(items.iterator(), start=1):
            try:
                metadata = services.get_media_metadata(
                    item.media_type,
                    item.media_id,
                    item.source,
                )
            except Exception:
                # one broken item shouldn't stop the backfill
                logger.exception("Failed to fetch metadata for %s", item)
                failed += 1
                continue
            item.update_from_metadata(metadata)
            self.stdout.write(f"[{index}/{total}] {item}: {', '.join(item.genres)}")

        self.stdout.write(
            self.style.SUCCESS(f"Updated {total - failed} of {total} items"),
        )
