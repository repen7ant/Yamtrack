from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from app.models import Item, MediaTypes, Movie, Sources, Status
from app.templatetags import app_tags

FORK_MEDIA_TYPES = ["tv", "season", "movie", "anime", "book"]


@override_settings(
    ALLOWED_MEDIA_TYPES=FORK_MEDIA_TYPES,
    LISTS_ENABLED=False,
    CALENDAR_ENABLED=False,
    NOTIFICATIONS_ENABLED=False,
    INTEGRATIONS_ENABLED=False,
)
class HiddenFeaturesTests(TestCase):
    """Media types and features hidden by fork settings."""

    def setUp(self):
        """Create a user with one movie and log in."""
        self.credentials = {"username": "test", "password": "12345"}
        self.user = get_user_model().objects.create_user(**self.credentials)
        self.client.login(**self.credentials)
        self.item = Item.objects.create(
            media_id="238",
            source=Sources.TMDB.value,
            media_type=MediaTypes.MOVIE.value,
            title="Test Movie",
            image="http://example.com/image.jpg",
        )
        Movie.objects.create(
            item=self.item,
            user=self.user,
            status=Status.COMPLETED.value,
            score=8,
        )

    def test_enabled_media_types_limited_to_allowed(self):
        """Only allowed media types are enabled even if user flags are on."""
        self.assertEqual(self.user.get_enabled_media_types(), FORK_MEDIA_TYPES)

    def test_search_media_types_limited_to_allowed(self):
        """Search selector offers only allowed types."""
        values = [t["value"] for t in app_tags.get_search_media_types(self.user)]
        self.assertEqual(values, ["tv", "movie", "anime", "book"])

    def test_preferences_toggles_limited_to_allowed(self):
        """Preferences page lists only allowed media types."""
        response = self.client.get(reverse("preferences"))
        self.assertEqual(response.context["media_types"], FORK_MEDIA_TYPES)

    def test_preferences_save_keeps_hidden_flags(self):
        """Saving preferences does not touch flags of hidden media types."""
        self.client.post(
            reverse("preferences"),
            {"media_types_checkboxes": ["movie"]},
        )
        self.user.refresh_from_db()
        self.assertFalse(self.user.tv_enabled)
        self.assertTrue(self.user.movie_enabled)
        self.assertTrue(self.user.game_enabled)

    def test_create_entry_media_types_limited_to_allowed(self):
        """Manual entry form offers only allowed types (plus episodes)."""
        response = self.client.get(reverse("create_entry"))
        self.assertEqual(
            response.context["media_types"],
            ["tv", "season", "episode", "movie", "anime", "book"],
        )

    def test_sidebar_hides_lists_and_calendar(self):
        """Sidebar has no Lists and Calendar links."""
        response = self.client.get(reverse("statistics"))
        self.assertNotContains(response, f'href="{reverse("lists")}"')
        self.assertNotContains(response, f'href="{reverse("calendar")}"')
        self.assertContains(response, f'href="{reverse("journal")}"')

    def test_settings_nav_hides_notifications_and_integrations(self):
        """Settings nav has no Notifications and Integrations tabs."""
        response = self.client.get(reverse("account"))
        self.assertNotContains(response, f'href="{reverse("notifications")}"')
        self.assertNotContains(response, f'href="{reverse("integrations")}"')
        self.assertContains(response, f'href="{reverse("import_data")}"')
        self.assertContains(response, f'href="{reverse("export_data")}"')

    def test_import_page_only_yamtrack(self):
        """Import page offers only the Yamtrack CSV import."""
        response = self.client.get(reverse("import_data"))
        self.assertContains(response, reverse("import_yamtrack"))
        for name in ("import_trakt_public", "import_mal", "import_goodreads"):
            self.assertNotContains(response, reverse(name))

    def test_lists_urls_404(self):
        """List pages are not reachable."""
        self.assertEqual(self.client.get(reverse("lists")).status_code, 404)
        response = self.client.get(
            reverse(
                "lists_modal",
                kwargs={
                    "source": Sources.TMDB.value,
                    "media_type": MediaTypes.MOVIE.value,
                    "media_id": "238",
                },
            ),
        )
        self.assertEqual(response.status_code, 404)

    def test_media_list_has_no_lists_button(self):
        """Media cards have no 'Add to lists' action in any layout."""
        url = reverse("medialist", args=[self.user.username, "movie"])
        for layout in ("grid", "table"):
            response = self.client.get(url, {"layout": layout})
            self.assertNotContains(response, "lists_modal")

    def test_home_has_no_lists_button(self):
        """Home cards have no 'Add to lists' action."""
        Movie.objects.filter(user=self.user).update(status=Status.IN_PROGRESS.value)
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Test Movie")
        self.assertNotContains(response, "lists_modal")

    @patch("app.providers.services.get_media_metadata")
    def test_media_details_has_no_lists_button(self, mock_get_metadata):
        """Media details page has no 'Add to lists' action."""
        mock_get_metadata.return_value = {
            "media_id": "238",
            "title": "Test Movie",
            "media_type": MediaTypes.MOVIE.value,
            "source": Sources.TMDB.value,
            "image": "http://example.com/image.jpg",
            "overview": "Test overview",
            "release_date": "2023-01-01",
        }
        response = self.client.get(
            reverse(
                "media_details",
                kwargs={
                    "source": Sources.TMDB.value,
                    "media_type": MediaTypes.MOVIE.value,
                    "media_id": "238",
                    "title": "test-movie",
                },
            ),
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "lists_modal")
