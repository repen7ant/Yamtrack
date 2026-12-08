from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.apps import apps
from django.db.models import Q
from django.db.models.functions import Coalesce

from app.models import Item

NUMBER_KEYS = (
    "score_min",
    "score_max",
    "rating_min",
    "kp_min",
    "year_min",
    "year_max",
)


def _number(value):
    """Parse a filter bound, ignoring empty or non-numeric input."""
    try:
        number = Decimal(value)
    except (InvalidOperation, TypeError):
        return None
    return number if number.is_finite() else None


def parse_filters(params):
    """Read genre, score and public rating filters from GET params."""
    filters = {key: _number(params.get(key)) for key in NUMBER_KEYS}
    filters["genres"] = [genre for genre in params.getlist("genre") if genre]
    return filters


def apply_filters(queryset, media_type, filters):
    """Filter a media list queryset; several genres must all match."""
    if filters["genres"]:
        wanted = set(filters["genres"])
        # JSONField contains isn't supported on SQLite, so match genres in Python
        item_ids = [
            item_id
            for item_id, genres in Item.objects.filter(
                media_type=media_type,
            ).values_list("id", "genres")
            if wanted.issubset(genres)
        ]
        queryset = queryset.filter(item_id__in=item_ids)
    if filters["score_min"] is not None:
        queryset = queryset.filter(score__gte=filters["score_min"])
    if filters["score_max"] is not None:
        queryset = queryset.filter(score__lte=filters["score_max"])
    if filters["rating_min"] is not None:
        # IMDb for movies/TV, provider score when there is no IMDb rating
        queryset = queryset.alias(
            public_rating=Coalesce("item__imdb_rating", "item__provider_score"),
        ).filter(public_rating__gte=filters["rating_min"])
    if filters["kp_min"] is not None:
        queryset = queryset.filter(item__kinopoisk_rating__gte=filters["kp_min"])
    if filters["year_min"] is not None:
        queryset = queryset.filter(item__year__gte=filters["year_min"])
    if filters["year_max"] is not None:
        queryset = queryset.filter(item__year__lte=filters["year_max"])
    return queryset


def genre_options(user, media_type):
    """Return the genres present in the user's list of a media type."""
    model = apps.get_model(app_label="app", model_name=media_type)
    genre_lists = model.objects.filter(user=user).values_list(
        "item__genres",
        flat=True,
    )
    return sorted({genre for genres in genre_lists for genre in genres or []})


def has_ratings(user, media_type):
    """Return True if any item in the user's list has a public rating."""
    model = apps.get_model(app_label="app", model_name=media_type)
    return (
        model.objects.filter(user=user)
        .filter(
            Q(item__provider_score__isnull=False) | Q(item__imdb_rating__isnull=False),
        )
        .exists()
    )


def has_kinopoisk(user, media_type):
    """Return True if any item in the user's list has a Kinopoisk rating."""
    model = apps.get_model(app_label="app", model_name=media_type)
    return model.objects.filter(
        user=user,
        item__kinopoisk_rating__isnull=False,
    ).exists()


def filter_query(filters):
    """Return active filters as "&key=value" to append to list URLs."""
    params = [("genre", genre) for genre in filters["genres"]]
    params += [(key, filters[key]) for key in NUMBER_KEYS if filters[key] is not None]
    return f"&{urlencode(params)}" if params else ""


def active_count(filters):
    """Return the number of active filters for the Filters button badge."""
    return len(filters["genres"]) + sum(filters[key] is not None for key in NUMBER_KEYS)
