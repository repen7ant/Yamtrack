# https://docs.djangoproject.com/en/stable/ref/templates/api/#writing-your-own-context-processors

from django.conf import settings

from app.models import MediaTypes, Sources, Status, UserMessage


def export_vars(request):  # noqa: ARG001
    """Export variables to templates."""
    return {
        "REGISTRATION": settings.REGISTRATION,
        "PUBLIC_USERNAME": settings.PUBLIC_USERNAME,
        "HOME_ENABLED": settings.HOME_ENABLED,
        "EPISODE_TRACKING_ENABLED": settings.EPISODE_TRACKING_ENABLED,
        "REDIRECT_LOGIN_TO_SSO": settings.REDIRECT_LOGIN_TO_SSO,
        "IMG_NONE": settings.IMG_NONE,
        "TRACK_TIME": settings.TRACK_TIME,
        "START_DATE_MEDIA_TYPES": settings.START_DATE_MEDIA_TYPES,
        "STATISTICS_PROGRESS_CARDS": settings.STATISTICS_PROGRESS_CARDS,
        "LISTS_ENABLED": settings.LISTS_ENABLED,
        "CALENDAR_ENABLED": settings.CALENDAR_ENABLED,
        "NOTIFICATIONS_ENABLED": settings.NOTIFICATIONS_ENABLED,
        "INTEGRATIONS_ENABLED": settings.INTEGRATIONS_ENABLED,
    }


def media_enums(request):  # noqa: ARG001
    """Export media enums to templates."""
    return {
        "MediaTypes": MediaTypes,
        "Sources": Sources,
        "Status": Status,
    }


def persistent_messages(request):
    """Return persistent user notifications that have not been shown yet."""
    if not request.user.is_authenticated:
        return {"persistent_messages": []}

    return {
        "persistent_messages": list(
            UserMessage.objects.filter(
                user=request.user,
                shown_at__isnull=True,
            ),
        ),
    }
