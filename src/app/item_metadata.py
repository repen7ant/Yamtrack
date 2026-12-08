import gzip
import logging
import re
from decimal import Decimal

import requests
from django.conf import settings
from django.core.cache import cache
from django.db.models import F
from django.utils import timezone
from requests_ratelimiter import LimiterAdapter

from app import helpers
from app.models import Item, MediaTypes, Sources
from app.providers import services, tmdb

logger = logging.getLogger(__name__)

IMDB_RATINGS_URL = "https://datasets.imdbws.com/title.ratings.tsv.gz"
SHIKIMORI_URL = "https://shikimori.io"
# Shikimori allows 5 requests per second and 90 per minute
services.session.mount(SHIKIMORI_URL, LimiterAdapter(per_second=4, per_minute=85))
KINOPOISK_URL = "https://kinopoiskapiunofficial.tech"
# the search by IMDb id allows 5 requests per second
services.session.mount(KINOPOISK_URL, LimiterAdapter(per_second=4))

DATE_KEYS = ("release_date", "first_air_date", "start_date", "publish_date")
TMDB_TYPES = (MediaTypes.MOVIE.value, MediaTypes.TV.value)
RATING_LABELS = {Sources.TMDB.value: "TMDB", Sources.MAL.value: "MAL"}
CYRILLIC = re.compile(r"[\u0430-\u044f\u0451]", re.IGNORECASE)


def year_from_metadata(metadata):
    """Return the release year from the first known date in the details."""
    details = metadata.get("details") or {}
    for key in DATE_KEYS:
        match = re.search(r"\b(1[89]\d\d|2\d\d\d)\b", str(details.get(key) or ""))
        if match:
            return int(match.group(1))
    return None


def imdb_id_from_metadata(metadata):
    """Return the IMDb id from the TMDB external links, or an empty string."""
    url = (metadata.get("external_links") or {}).get("IMDb", "")
    match = re.search(r"tt\d+", url)
    return match.group() if match else ""


def fetch_russian_title(item):
    """Return the Russian title from TMDB or Shikimori, empty if unknown."""
    if item.source == Sources.TMDB.value and item.media_type in TMDB_TYPES:
        response = services.api_request(
            Sources.TMDB.value,
            "GET",
            f"{tmdb.base_url}/{item.media_type}/{item.media_id}/translations",
            params={"api_key": settings.TMDB_API},
        )
        translations = [
            translation["data"]
            for translation in response.get("translations", [])
            if translation["iso_639_1"] == "ru"
        ]
        title = next(
            (data.get("title") or data.get("name") for data in translations),
            None,
        )
    elif item.source == Sources.MAL.value and item.media_type == MediaTypes.ANIME.value:
        response = services.api_request(
            "shikimori",
            "GET",
            f"{SHIKIMORI_URL}/api/animes/{item.media_id}",
            headers={"User-Agent": "Yamtrack"},
        )
        title = response.get("russian") or ""
    else:
        return ""
    return title if title and title != item.title else ""


def search_anime_russian(query, page):
    """Search anime by Russian title on Shikimori; results use MyAnimeList ids."""
    cache_key = f"search_shikimori_anime_{query}_{page}"
    data = cache.get(cache_key)
    if data is None:
        response = services.api_request(
            "shikimori",
            "GET",
            f"{SHIKIMORI_URL}/api/animes",
            params={"search": query, "limit": settings.PER_PAGE, "page": page},
            headers={"User-Agent": "Yamtrack"},
        )
        results = [
            {
                "media_id": anime["id"],
                "source": Sources.MAL.value,
                "media_type": MediaTypes.ANIME.value,
                "title": anime["name"],
                "image": f"{SHIKIMORI_URL}{anime['image']['original']}",
            }
            for anime in response
        ]
        # like MyAnimeList search, allow up to three pages
        data = helpers.format_search_response(
            page,
            settings.PER_PAGE,
            settings.PER_PAGE * 3,
            results,
        )
        cache.set(cache_key, data)
    return data


def update_imdb_ratings():
    """Update IMDb ratings from the daily dataset, return the updated count."""
    items_by_imdb_id = {}
    for item in Item.objects.exclude(imdb_id="").only("id", "imdb_id"):
        items_by_imdb_id.setdefault(item.imdb_id, []).append(item)
    if not items_by_imdb_id:
        return 0

    updated = []
    # stream the ~8 MB file instead of saving it
    response = requests.get(IMDB_RATINGS_URL, stream=True, timeout=60)
    try:
        response.raise_for_status()
        with gzip.open(response.raw, "rt", encoding="utf-8") as lines:
            next(lines)  # header
            for line in lines:
                imdb_id, rating, votes = line.rstrip("\n").split("\t")
                for item in items_by_imdb_id.get(imdb_id, ()):
                    item.imdb_rating = Decimal(rating)
                    item.imdb_votes = int(votes)
                    updated.append(item)
    finally:
        response.close()

    Item.objects.bulk_update(updated, ["imdb_rating", "imdb_votes"], batch_size=500)
    return len(updated)


def _fetch_kinopoisk_film(item):
    """Return the Kinopoisk film of an item, found by IMDb id the first time."""
    headers = {"X-API-KEY": settings.KINOPOISK_API_KEY}
    if item.kinopoisk_id:
        return services.api_request(
            "kinopoisk",
            "GET",
            f"{KINOPOISK_URL}/api/v2.2/films/{item.kinopoisk_id}",
            headers=headers,
        )
    found = services.api_request(
        "kinopoisk",
        "GET",
        f"{KINOPOISK_URL}/api/v2.2/films",
        params={"imdbId": item.imdb_id},
        headers=headers,
    )["items"]
    return found[0] if found else None


def update_kinopoisk_ratings():
    """Refresh Kinopoisk ratings within the daily budget, return the updated count.

    Never checked items go first, then the ones updated longest ago.
    """
    if not settings.KINOPOISK_API_KEY:
        return 0

    items = (
        Item.objects.filter(media_type__in=TMDB_TYPES)
        .exclude(imdb_id="")
        .order_by(F("kinopoisk_updated_at").asc(nulls_first=True), "id")
    )[: settings.KINOPOISK_DAILY_REQUESTS]
    updated = 0
    for item in items:
        try:
            film = _fetch_kinopoisk_film(item)
        except requests.exceptions.HTTPError as error:
            if error.response.status_code == requests.codes.payment_required:
                logger.warning("Kinopoisk request limit reached, stopping")
                break
            logger.warning("Failed to fetch Kinopoisk film of %s", item, exc_info=True)
            film = None
        except requests.exceptions.RequestException:
            logger.warning("Failed to fetch Kinopoisk film of %s", item, exc_info=True)
            film = None

        # also set when not found, so the item moves to the end of the queue
        item.kinopoisk_updated_at = timezone.now()
        if film:
            item.kinopoisk_id = film.get("kinopoiskId") or item.kinopoisk_id
            item.kinopoisk_rating = film.get("ratingKinopoisk")
            item.kinopoisk_votes = film.get(
                "ratingKinopoiskVoteCount",
                item.kinopoisk_votes,
            )
            updated += 1
        item.save(
            update_fields=[
                "kinopoisk_id",
                "kinopoisk_rating",
                "kinopoisk_votes",
                "kinopoisk_updated_at",
            ],
        )
    return updated


def public_rating(item):
    """Return the public rating shown for an item: IMDb for movies/TV if known."""
    if item.imdb_rating is not None:
        return {"label": "IMDb", "value": item.imdb_rating, "votes": item.imdb_votes}
    if item.provider_score is not None:
        return {
            "label": RATING_LABELS.get(item.source, Sources(item.source).label),
            "value": item.provider_score,
            "votes": None,
        }
    return None
