import logging

from django.core.management.base import BaseCommand
from django.db.models import Q

from app import item_metadata
from app.models import Anime, Item, MediaTypes, Sources, Status
from app.providers import services

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Fill data that imports left empty from provider metadata."""

    help = (
        "Store genres, score, year and Russian title for items missing them, "
        "set the progress of completed anime imported without it and update "
        "IMDb ratings."
    )

    def handle(self, *args, **options):  # noqa: ARG002
        """Fetch metadata item by item; provider rate limits apply."""
        self.backfill_items()
        self.backfill_anime_progress()
        self.stdout.write("Updating IMDb ratings...")
        updated = item_metadata.update_imdb_ratings()
        self.stdout.write(self.style.SUCCESS(f"Updated {updated} IMDb ratings"))
        self.stdout.write("Updating Kinopoisk ratings (daily request budget)...")
        updated = item_metadata.update_kinopoisk_ratings()
        self.stdout.write(self.style.SUCCESS(f"Updated {updated} Kinopoisk ratings"))

    def fetch_metadata(self, item):
        """Return the item's metadata or None if the provider fails."""
        try:
            return services.get_media_metadata(
                item.media_type,
                item.media_id,
                item.source,
            )
        except Exception:
            # one broken item shouldn't stop the backfill
            logger.exception("Failed to fetch metadata for %s", item)
            return None

    def backfill_items(self):
        """Store metadata fields for items that don't have them yet."""
        items = (
            Item.objects.filter(Q(genres=[]) | Q(year__isnull=True))
            .exclude(
                media_type__in=[MediaTypes.SEASON.value, MediaTypes.EPISODE.value],
            )
            .exclude(source=Sources.MANUAL.value)
        )
        total = items.count()
        failed = 0
        for index, item in enumerate(items.iterator(), start=1):
            metadata = self.fetch_metadata(item)
            if metadata is None:
                failed += 1
                continue
            item.update_from_metadata(metadata)
            if not item.title_ru:
                item.update_russian_title()
            self.stdout.write(f"[{index}/{total}] {item} ({item.year}) {item.title_ru}")

        self.stdout.write(
            self.style.SUCCESS(f"Updated {total - failed} of {total} items"),
        )

    def backfill_anime_progress(self):
        """Set completed anime with zero progress to the full episode count."""
        animes = Anime.objects.filter(
            status=Status.COMPLETED.value,
            progress=0,
        ).select_related("item")
        updated = 0
        for anime in animes:
            metadata = self.fetch_metadata(anime.item)
            if not metadata or not metadata.get("max_progress"):
                continue
            # update() skips save hooks and history, so the journal stays clean
            Anime.objects.filter(pk=anime.pk).update(progress=metadata["max_progress"])
            updated += 1
            self.stdout.write(f"{anime.item}: progress {metadata['max_progress']}")

        self.stdout.write(self.style.SUCCESS(f"Set progress for {updated} anime"))
