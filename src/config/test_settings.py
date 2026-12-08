from fakeredis import FakeRedisConnection

from .settings import *  # noqa: F403

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": REDIS_URL,  # noqa: F405
        "TIMEOUT": 18000,  # 5 hours
        "OPTIONS": {
            "CONNECTION_POOL_KWARGS": {"connection_class": FakeRedisConnection},
        },
    },
}

CELERY_TASK_ALWAYS_EAGER = True

TESTING = True

# Upstream behavior; fork restrictions are tested with override_settings
ALLOWED_MEDIA_TYPES = [
    "tv",
    "season",
    "episode",
    "movie",
    "anime",
    "manga",
    "game",
    "book",
    "comic",
    "boardgame",
]
START_DATE_MEDIA_TYPES = ALLOWED_MEDIA_TYPES
STATISTICS_PROGRESS_CARDS = True
STATISTICS_SEASONS = True
CONSUMPTION_ITEM_COUNTS = []
LISTS_ENABLED = True
HOME_ENABLED = True
EPISODE_TRACKING_ENABLED = True
CALENDAR_ENABLED = True
NOTIFICATIONS_ENABLED = True
INTEGRATIONS_ENABLED = True

# Steam API key for testing
STEAM_API_KEY = "test_steam_api_key"
