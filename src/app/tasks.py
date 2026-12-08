import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from app import item_metadata
from app.models import UserMessage

logger = logging.getLogger(__name__)


@shared_task(name="Cleanup user messages")
def cleanup_user_messages():
    """Delete shown user messages older than the configured retention window."""
    cutoff = timezone.now() - timedelta(days=settings.USER_MESSAGE_RETENTION_DAYS)
    deleted_count, _ = UserMessage.objects.filter(
        shown_at__isnull=False,
        shown_at__lt=cutoff,
    ).delete()

    logger.info("Deleted %s old shown user messages.", deleted_count)

    return deleted_count


@shared_task(name="Update Kinopoisk ratings")
def update_kinopoisk_ratings():
    """Refresh Kinopoisk ratings within the daily request budget."""
    updated = item_metadata.update_kinopoisk_ratings()
    logger.info("Updated Kinopoisk ratings for %s items.", updated)
    return updated


@shared_task(name="Update IMDb ratings")
def update_imdb_ratings():
    """Refresh IMDb ratings of items from the daily IMDb dataset."""
    updated = item_metadata.update_imdb_ratings()
    logger.info("Updated IMDb ratings for %s items.", updated)
    return updated
