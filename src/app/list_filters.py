from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.apps import apps

from app.models import Item


def _number(value):
    """Parse a filter bound, ignoring empty or non-numeric input."""
    try:
        number = Decimal(value)
    except (InvalidOperation, TypeError):
        return None
    return number if number.is_finite() else None


def parse_filters(params):
    """Read genre, score and public rating filters from GET params."""
    return {
        "genres": [genre for genre in params.getlist("genre") if genre],
        "score_min": _number(params.get("score_min")),
        "score_max": _number(params.get("score_max")),
        "rating_min": _number(params.get("rating_min")),
    }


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
        queryset = queryset.filter(item__provider_score__gte=filters["rating_min"])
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
    return model.objects.filter(
        user=user,
        item__provider_score__isnull=False,
    ).exists()


def filter_query(filters):
    """Return active filters as "&key=value" to append to list URLs."""
    params = [("genre", genre) for genre in filters["genres"]]
    params += [
        (key, filters[key])
        for key in ("score_min", "score_max", "rating_min")
        if filters[key] is not None
    ]
    return f"&{urlencode(params)}" if params else ""


def active_count(filters):
    """Return the number of active filters for the Filters button badge."""
    return len(filters["genres"]) + sum(
        filters[key] is not None for key in ("score_min", "score_max", "rating_min")
    )
