import gzip
from datetime import UTC, datetime
from io import BytesIO, StringIO
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from app import item_metadata
from app.forms import get_form_class
from app.models import (
    TV,
    Anime,
    BasicMedia,
    Book,
    Episode,
    Item,
    MediaTypes,
    Movie,
    Season,
    Sources,
    Status,
)
from app.providers import services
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

    def test_enabled_media_types_follow_allowed_order(self):
        """Sidebar and search order follows ALLOWED_MEDIA_TYPES."""
        with self.settings(ALLOWED_MEDIA_TYPES=["movie", "tv", "anime", "book"]):
            self.assertEqual(
                self.user.get_enabled_media_types(),
                ["movie", "tv", "anime", "book"],
            )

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


@override_settings(START_DATE_MEDIA_TYPES=["tv", "season", "anime", "book"])
class DatesTests(TestCase):
    """Movies have no start date; dates are labeled Started and Finished."""

    def setUp(self):
        """Create a user with a started movie and log in."""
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
        self.movie = Movie.objects.create(
            item=self.item,
            user=self.user,
            status=Status.IN_PROGRESS.value,
            start_date=datetime(2021, 3, 4, 12, tzinfo=UTC),
            end_date=datetime(2022, 5, 6, 12, tzinfo=UTC),
            notes="Some notes",
        )

    def test_movie_form_without_start_date(self):
        """Movie form has no start date field, anime and book keep it."""
        self.assertNotIn("start_date", get_form_class("movie")().fields)
        for media_type in ("anime", "book"):
            self.assertIn("start_date", get_form_class(media_type)().fields)

    def test_form_date_labels(self):
        """Forms label dates as Started and Finished."""
        for media_type in ("movie", "anime", "book"):
            fields = get_form_class(media_type)().fields
            self.assertEqual(fields["end_date"].label, "Finished")
        start_field = get_form_class("anime")().fields["start_date"]
        self.assertEqual(start_field.label, "Started")

    def test_form_save_keeps_existing_start_date(self):
        """Saving the movie form does not wipe the stored start date."""
        form = get_form_class("movie")(
            {
                "media_type": "movie",
                "source": Sources.TMDB.value,
                "media_id": "238",
                "status": Status.COMPLETED.value,
            },
            instance=self.movie,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.movie.refresh_from_db()
        self.assertEqual(self.movie.start_date, datetime(2021, 3, 4, 12, tzinfo=UTC))

    def test_movie_table_has_no_start_date(self):
        """Movie table layout has no Start Date column."""
        response = self.client.get(
            reverse("medialist", args=[self.user.username, "movie"]),
            {"layout": "table"},
        )
        self.assertContains(response, '<th class="p-2 text-center">Finished</th>')
        self.assertNotContains(response, "End Date")
        self.assertNotContains(response, "Started")
        self.assertNotContains(response, "Start Date")
        self.assertNotContains(response, "2021-03-04")

    def test_selected_start_date_sort_stays_in_choices(self):
        """A saved start date sort keeps its option so the label still renders."""
        url = reverse("medialist", args=[self.user.username, "movie"])
        response = self.client.get(url)
        self.assertNotIn("start_date", dict(response.context["sort_choices"]))
        self.assertEqual(dict(response.context["sort_choices"])["end_date"], "Finished")
        response = self.client.get(url, {"sort": "start_date"})
        self.assertIn("start_date", dict(response.context["sort_choices"]))

    def test_tv_sort_labels(self):
        """TV sort options use Started and Finished."""
        response = self.client.get(
            reverse("medialist", args=[self.user.username, "tv"]),
        )
        choices = dict(response.context["sort_choices"])
        self.assertEqual(choices["start_date"], "Started")
        self.assertEqual(choices["end_date"], "Finished")

    def test_tv_table_has_start_date(self):
        """TV table layout has Started and Finished columns."""
        item = Item.objects.create(
            media_id="1668",
            source=Sources.TMDB.value,
            media_type=MediaTypes.TV.value,
            title="Test Show",
            image="http://example.com/image.jpg",
        )
        TV.objects.bulk_create(
            [TV(item=item, user=self.user, status=Status.IN_PROGRESS.value)],
        )
        response = self.client.get(
            reverse("medialist", args=[self.user.username, "tv"]),
            {"layout": "table"},
        )
        self.assertContains(response, '<th class="p-2 text-center">Started</th>')
        self.assertContains(response, '<th class="p-2 text-center">Finished</th>')
        self.assertNotContains(response, "Start Date")
        self.assertNotContains(response, "End Date")

    def test_movie_card_has_no_start_date(self):
        """Movie grid card does not show the start date."""
        response = self.client.get(
            reverse("medialist", args=[self.user.username, "movie"]),
            {"layout": "grid"},
        )
        self.assertContains(response, "Test Movie")
        self.assertNotContains(response, "2021-03-04")

    @patch("app.providers.services.get_media_metadata")
    def test_movie_details_has_no_start_date(self, mock_get_metadata):
        """Movie details page does not show the start date."""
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
        self.assertContains(response, "Some notes")
        self.assertContains(response, "Finished:")
        self.assertNotContains(response, "Ended:")
        self.assertNotContains(response, "2021-03-04")
        self.assertNotContains(response, "Started")

    def test_create_entry_hides_start_date_for_movie(self):
        """Manual entry shows Start Date only for allowed types."""
        response = self.client.get(reverse("create_entry"))
        self.assertContains(
            response,
            "startDateTypes: [&#x27;tv&#x27;, &#x27;season&#x27;, &#x27;anime&#x27;, "
            "&#x27;book&#x27;]",
        )
        self.assertContains(response, ">Started</label>")
        self.assertContains(response, ">Finished</label>")


@override_settings(STATISTICS_PROGRESS_CARDS=False)
class StatisticsCardsTests(TestCase):
    """Statistics page shows only the average rating card."""

    def setUp(self):
        """Create a user and log in."""
        self.credentials = {"username": "test", "password": "12345"}
        self.user = get_user_model().objects.create_user(**self.credentials)
        self.client.login(**self.credentials)

    def test_only_average_rating_card(self):
        """Completed, In Progress and % Rated cards are hidden."""
        response = self.client.get(reverse("statistics"))
        self.assertContains(response, "Average Rating")
        self.assertNotContains(response, "Completed Items")
        self.assertNotContains(response, "In Progress</h3>")
        self.assertNotContains(response, "% Rated")


ALL_TIME = {"start-date": "all", "end-date": "all"}


@override_settings(
    STATISTICS_SEASONS=False,
    CONSUMPTION_ITEM_COUNTS=["tv", "season", "anime", "book"],
)
class StatisticsWithoutSeasonsTests(TestCase):
    """Statistics charts count a TV show once, without its seasons."""

    def setUp(self):
        """Create a show with one rated season and a watched episode."""
        self.credentials = {"username": "test", "password": "12345"}
        self.user = get_user_model().objects.create_user(**self.credentials)
        self.client.login(**self.credentials)
        common = {
            "media_id": "1668",
            "source": Sources.TMDB.value,
            "title": "Show",
            "image": "none.jpg",
        }
        # bulk_create skips save() hooks that fetch metadata from TMDB
        [tv] = TV.objects.bulk_create(
            [
                TV(
                    item=Item.objects.create(media_type=MediaTypes.TV.value, **common),
                    user=self.user,
                    status=Status.IN_PROGRESS.value,
                    score=7,
                ),
            ],
        )
        [season] = Season.objects.bulk_create(
            [
                Season(
                    item=Item.objects.create(
                        media_type=MediaTypes.SEASON.value,
                        season_number=1,
                        **common,
                    ),
                    related_tv=tv,
                    user=self.user,
                    status=Status.IN_PROGRESS.value,
                    score=9,
                ),
            ],
        )
        Episode.objects.bulk_create(
            [
                Episode(
                    item=Item.objects.create(
                        media_type=MediaTypes.EPISODE.value,
                        season_number=1,
                        episode_number=1,
                        **common,
                    ),
                    related_season=season,
                    end_date=datetime(2025, 1, 1, tzinfo=UTC),
                ),
            ],
        )

    def test_charts_without_seasons(self):
        """Distribution charts, average and top rated skip seasons."""
        context = self.client.get(reverse("statistics"), ALL_TIME).context
        self.assertEqual(context["media_type_distribution"]["labels"], ["TV Show"])
        self.assertNotIn("TV Season", context["status_distribution"]["labels"])
        score_labels = [d["label"] for d in context["score_distribution"]["datasets"]]
        self.assertNotIn("TV Season", score_labels)
        self.assertEqual(context["score_distribution"]["average_score"], 7)
        self.assertEqual(len(context["top_rated"]), 1)

    def test_average_by_type(self):
        """Average rating per media type, seasons and unscored types skipped."""
        Movie.objects.bulk_create(
            [
                Movie(
                    item=Item.objects.create(
                        media_id=media_id,
                        source=Sources.TMDB.value,
                        media_type=MediaTypes.MOVIE.value,
                        title=media_id,
                        image="none.jpg",
                    ),
                    user=self.user,
                    status=Status.COMPLETED.value,
                    score=score,
                )
                for media_id, score in (("1", 8), ("2", 5), ("3", None))
            ],
        )
        context = self.client.get(reverse("statistics"), ALL_TIME).context
        self.assertEqual(
            [(a["label"], a["average"]) for a in context["average_by_type"]],
            [("TV", 7), ("Movies", 6.5)],
        )

    def test_all_time_includes_shows_without_episodes(self):
        """A rated show with no watched episodes still counts for all time."""
        TV.objects.bulk_create(
            [
                TV(
                    item=Item.objects.create(
                        media_id="1396",
                        source=Sources.TMDB.value,
                        media_type=MediaTypes.TV.value,
                        title="Dropped Show",
                        image="none.jpg",
                    ),
                    user=self.user,
                    status=Status.DROPPED.value,
                    score=5,
                ),
            ],
        )
        context = self.client.get(reverse("statistics"), ALL_TIME).context
        self.assertEqual(context["media_count"]["tv"], 2)
        self.assertEqual(context["score_distribution"]["average_score"], 6)

        context = self.client.get(reverse("statistics")).context
        self.assertNotIn("Dropped Show", str(context["top_rated"]))

    def test_consumption_counts(self):
        """Consumption counts shows, seasons, anime and books, grouped by type."""
        # season goes first in get_active_media_types when its flag is off
        self.user.season_enabled = False
        self.user.save()
        Anime.objects.bulk_create(
            [
                Anime(
                    item=Item.objects.create(
                        media_id="1535",
                        source=Sources.MAL.value,
                        media_type=MediaTypes.ANIME.value,
                        title="Death Note",
                        image="none.jpg",
                    ),
                    user=self.user,
                    status=Status.COMPLETED.value,
                    progress=0,
                ),
            ],
        )
        Book.objects.bulk_create(
            [
                Book(
                    item=Item.objects.create(
                        media_id="OL1W",
                        source=Sources.OPENLIBRARY.value,
                        media_type=MediaTypes.BOOK.value,
                        title="Dune",
                        image="none.jpg",
                    ),
                    user=self.user,
                    status=Status.COMPLETED.value,
                    progress=228,
                ),
            ],
        )
        response = self.client.get(reverse("statistics"), ALL_TIME)
        self.assertEqual(
            [
                (s["value"], s["noun"], s["group_label"], s["descriptor"])
                for s in response.context["consumption_stats"]
            ],
            [
                (1, "show", "TV", "TV Show watched"),
                (1, "season", "TV", "TV Season watched"),
                (1, "episode", "TV", "TV episode watched"),
                (1, "anime", "Anime", "Anime watched"),
                (1, "book", "Books", "Book read"),
                (228, "pages", "Books", "Book pages read"),
            ],
        )
        for label in ("TV", "Anime", "Books"):
            self.assertContains(response, f">{label}</h3>", count=1)


MOVIE_METADATA = {
    "media_id": "238",
    "source": Sources.TMDB.value,
    "media_type": MediaTypes.MOVIE.value,
    "title": "The Godfather",
    "image": "http://example.com/image.jpg",
    "genres": ["Drama", "Crime"],
    "score": 8.7,
    "max_progress": 1,
}


class ItemMetadataTests(TestCase):
    """Genres and provider score are stored on Item."""

    def setUp(self):
        """Create a user and log in."""
        self.credentials = {"username": "test", "password": "12345"}
        self.user = get_user_model().objects.create_user(**self.credentials)
        self.client.login(**self.credentials)

    def _item(self, media_type=MediaTypes.MOVIE.value, **kwargs):
        return Item.objects.create(
            media_id=kwargs.pop("media_id", "238"),
            source=kwargs.pop("source", Sources.TMDB.value),
            media_type=media_type,
            title="Item",
            image="http://example.com/image.jpg",
            **kwargs,
        )

    def test_update_from_metadata(self):
        """Genres and score are copied; unknown TMDB score (0) becomes None."""
        item = self._item()
        item.update_from_metadata(MOVIE_METADATA)
        item.refresh_from_db()
        self.assertEqual(item.genres, ["Drama", "Crime"])
        self.assertEqual(float(item.provider_score), 8.7)

        item.update_from_metadata({"genres": None, "score": 0.0})
        item.refresh_from_db()
        self.assertEqual(item.genres, [])
        self.assertIsNone(item.provider_score)

    def test_update_from_metadata_normalizes_book_tags(self):
        """Book tags: capitalized, deduplicated, five most popular kept."""
        item = self._item(MediaTypes.BOOK.value, source=Sources.HARDCOVER.value)
        tags = ["Biography", "biography", "Adventure", "travel", "Classics"]
        tags += ["non-fiction", "Memoir", "emotional"]
        item.update_from_metadata({"genres": tags, "score": 7.7})
        item.refresh_from_db()
        self.assertEqual(
            item.genres,
            ["Biography", "Adventure", "Travel", "Classics", "Non-fiction"],
        )

    @patch("app.providers.services.get_media_metadata")
    def test_details_page_normalizes_genres(self, mock_metadata):
        """Book details page shows the same normalized genres as the list."""
        mock_metadata.return_value = {
            "media_id": "368611",
            "source": Sources.HARDCOVER.value,
            "media_type": MediaTypes.BOOK.value,
            "title": "Into the Wild",
            "image": "http://example.com/image.jpg",
            "genres": [
                "Biography",
                "biography",
                "travel",
                "Classics",
                "Memoir",
                "non-fiction",
                "emotional",
            ],
        }
        response = self.client.get(
            reverse(
                "media_details",
                kwargs={
                    "source": Sources.HARDCOVER.value,
                    "media_type": MediaTypes.BOOK.value,
                    "media_id": "368611",
                    "title": "into-the-wild",
                },
            ),
        )
        self.assertEqual(
            response.context["media"]["genres"],
            ["Biography", "Travel", "Classics", "Memoir", "Non-fiction"],
        )

    def test_update_from_metadata_keeps_all_movie_genres(self):
        """Other media types keep every genre."""
        item = self._item()
        genres = ["Action", "Adventure", "Comedy", "Drama", "Fantasy", "Thriller"]
        item.update_from_metadata({"genres": genres, "score": 7})
        item.refresh_from_db()
        self.assertEqual(item.genres, genres)

    def test_update_from_metadata_skips_seasons(self):
        """Seasons keep empty genres, the TV show holds them."""
        item = self._item(MediaTypes.SEASON.value, season_number=1)
        item.update_from_metadata(MOVIE_METADATA)
        item.refresh_from_db()
        self.assertEqual(item.genres, [])

    @patch("app.models.Item.update_russian_title")
    @patch("app.models.Item.fetch_releases")
    @patch("app.providers.services.get_media_metadata", return_value=MOVIE_METADATA)
    def test_media_save_stores_metadata(self, _mock_metadata, _mock_releases, _ru):
        """Tracking a new movie stores its genres and score."""
        self.client.post(
            reverse("media_save"),
            {
                "media_id": "238",
                "source": Sources.TMDB.value,
                "media_type": MediaTypes.MOVIE.value,
                "status": Status.PLANNING.value,
            },
        )
        item = Item.objects.get(media_id="238", media_type=MediaTypes.MOVIE.value)
        self.assertEqual(item.genres, ["Drama", "Crime"])
        self.assertEqual(float(item.provider_score), 8.7)

    @patch("app.models.Item.update_russian_title")
    @patch("app.models.Item.fetch_releases")
    @patch("app.providers.services.get_media_metadata", return_value=MOVIE_METADATA)
    def test_sync_metadata_stores_metadata(self, _mock_metadata, _mock_releases, _ru):
        """Manual metadata sync refreshes genres and score."""
        item = self._item()
        self.client.post(
            reverse(
                "sync_metadata",
                kwargs={
                    "source": Sources.TMDB.value,
                    "media_type": MediaTypes.MOVIE.value,
                    "media_id": "238",
                },
            ),
        )
        item.refresh_from_db()
        self.assertEqual(item.genres, ["Drama", "Crime"])

    @patch("app.item_metadata.update_kinopoisk_ratings", return_value=0)
    @patch("app.item_metadata.update_imdb_ratings", return_value=0)
    @patch("app.models.Item.update_russian_title")
    @patch("app.providers.services.get_media_metadata")
    def test_backfill_command(self, mock_metadata, _ru, _imdb, _kp):
        """Backfill fills items without genres and skips the rest."""
        missing = self._item()
        failing = self._item(media_id="404")
        filled = self._item(media_id="1", genres=["Comedy"], year=1999)
        season = self._item(MediaTypes.SEASON.value, season_number=1)
        manual = self._item(source=Sources.MANUAL.value, media_id="m1")

        def metadata(media_type, media_id, source):  # noqa: ARG001
            if media_id == "404":
                msg = "not found"
                raise services.ProviderAPIError(source, msg)
            return MOVIE_METADATA

        mock_metadata.side_effect = metadata
        logger = "app.management.commands.backfill_item_metadata"
        with self.assertLogs(logger, level="ERROR"):
            call_command("backfill_item_metadata", stdout=StringIO())

        missing.refresh_from_db()
        self.assertEqual(missing.genres, ["Drama", "Crime"])
        self.assertEqual(float(missing.provider_score), 8.7)
        called_ids = {call.args[1] for call in mock_metadata.call_args_list}
        self.assertEqual(called_ids, {missing.media_id, failing.media_id})
        for item in (filled, season, manual):
            item.refresh_from_db()
        self.assertEqual(filled.genres, ["Comedy"])
        self.assertEqual(season.genres, [])
        self.assertEqual(manual.genres, [])

    @patch("app.item_metadata.update_kinopoisk_ratings", return_value=0)
    @patch("app.item_metadata.update_imdb_ratings", return_value=0)
    @patch("app.models.Item.update_russian_title")
    @patch("app.providers.services.get_media_metadata")
    def test_backfill_completed_anime_progress(self, mock_metadata, _ru, _imdb, _kp):
        """Completed anime imported with progress 0 get the full episode count."""
        mock_metadata.return_value = {"genres": ["Mystery"], "max_progress": 37}
        statuses = {
            "1": (Status.COMPLETED.value, 0),
            "2": (Status.IN_PROGRESS.value, 0),
            "3": (Status.COMPLETED.value, 5),
        }
        Anime.objects.bulk_create(
            [
                Anime(
                    item=self._item(
                        MediaTypes.ANIME.value,
                        media_id=media_id,
                        source=Sources.MAL.value,
                    ),
                    user=self.user,
                    status=status,
                    progress=progress,
                )
                for media_id, (status, progress) in statuses.items()
            ],
        )
        call_command("backfill_item_metadata", stdout=StringIO())

        progress = dict(Anime.objects.values_list("item__media_id", "progress"))
        self.assertEqual(progress, {"1": 37, "2": 0, "3": 5})
        self.assertFalse(Anime.history.exists())


class MediaListFiltersTests(TestCase):
    """Genre, score and public rating filters on media lists."""

    def setUp(self):
        """Create a public user with scored and rated movies."""
        self.credentials = {"username": "test", "password": "12345"}
        self.user = get_user_model().objects.create_user(
            **self.credentials,
            profile_private=False,
        )
        movies = [
            ("Heat", ["Drama", "Crime"], 9, 8.3, 1995),
            ("Up", ["Drama", "Animation"], 7, 7.9, 2009),
            ("Airplane!", ["Comedy"], 5, 6.5, 1980),
            ("Unscored", ["Comedy"], None, None, None),
        ]
        Movie.objects.bulk_create(
            [
                Movie(
                    item=Item.objects.create(
                        media_id=str(index),
                        source=Sources.TMDB.value,
                        media_type=MediaTypes.MOVIE.value,
                        title=title,
                        image="none.jpg",
                        genres=genres,
                        provider_score=rating,
                        year=year,
                    ),
                    user=self.user,
                    status=Status.COMPLETED.value,
                    score=score,
                )
                for index, (title, genres, score, rating, year) in enumerate(movies)
            ],
        )
        self.url = reverse("medialist", args=[self.user.username, "movie"])

    def titles(self, **params):
        """Return the titles listed for the given query params."""
        response = self.client.get(self.url, params)
        return sorted(media.item.title for media in response.context["media_list"])

    def test_genre_filter_matches_all_selected(self):
        """Several genres narrow the list to items having all of them."""
        self.assertEqual(self.titles(genre=["Drama"]), ["Heat", "Up"])
        self.assertEqual(self.titles(genre=["Drama", "Crime"]), ["Heat"])

    def test_score_range(self):
        """My score range keeps scored items within bounds."""
        self.assertEqual(self.titles(score_min="6", score_max="8"), ["Up"])

    def test_rating_min(self):
        """Public rating filter uses the provider score."""
        self.assertEqual(self.titles(rating_min="7.5"), ["Heat", "Up"])

    def test_year_range(self):
        """Release year range keeps items within bounds."""
        self.assertEqual(self.titles(year_min="1990"), ["Heat", "Up"])
        self.assertEqual(self.titles(year_min="1990", year_max="2000"), ["Heat"])

    def test_invalid_values_ignored(self):
        """Non-numeric bounds are ignored."""
        self.assertEqual(len(self.titles(score_min="abc", rating_min="NaN")), 4)

    def test_guest_sees_filtered_list(self):
        """Filters work for anonymous visitors of a public profile."""
        self.assertEqual(self.titles(genre=["Comedy"]), ["Airplane!", "Unscored"])

    def test_genre_options_and_layout_query(self):
        """Genre options come from the list; active filters are kept in links."""
        response = self.client.get(
            self.url,
            {"genre": ["Drama"], "score_min": "7", "year_max": "2000"},
        )
        self.assertEqual(
            response.context["genre_options"],
            ["Animation", "Comedy", "Crime", "Drama"],
        )
        self.assertEqual(
            response.context["filter_query"],
            "&genre=Drama&score_min=7&year_max=2000",
        )
        self.assertEqual(response.context["active_filter_count"], 3)

    def test_next_page_keeps_filters(self):
        """Infinite scroll requests apply the same filters."""
        response = self.client.get(
            self.url,
            {"genre": ["Comedy"], "page": "1", "layout": "grid"},
            headers={"HX-Request": "true"},
        )
        titles = sorted(media.item.title for media in response.context["media_list"])
        self.assertEqual(titles, ["Airplane!", "Unscored"])


@override_settings(ALLOWED_MEDIA_TYPES=FORK_MEDIA_TYPES)
@patch(
    "app.providers.services.get_media_metadata",
    return_value={"synopsis": "A mafia family.", "score": 8.7, "score_count": 2000},
)
class PublicEntryTests(TestCase):
    """Read-only entry page with the owner's review for guests."""

    def setUp(self):
        """Create a public owner with a reviewed movie and another user."""
        self.owner = get_user_model().objects.create_user(
            username="owner",
            profile_private=False,
        )
        self.other = get_user_model().objects.create_user(
            username="other",
            profile_private=False,
        )
        [self.movie] = Movie.objects.bulk_create(
            [
                Movie(
                    item=Item.objects.create(
                        media_id="238",
                        source=Sources.TMDB.value,
                        media_type=MediaTypes.MOVIE.value,
                        title="The Godfather",
                        image="none.jpg",
                        genres=["Crime", "Drama"],
                    ),
                    user=self.owner,
                    status=Status.COMPLETED.value,
                    score=9,
                    notes="Great family saga.",
                ),
            ],
        )

    def entry_url(self, username="owner", media_type="movie", pk=None):
        """Return the public entry URL."""
        return reverse(
            "public_media",
            args=[username, media_type, pk or self.movie.pk],
        )

    def test_guest_sees_review_without_edit_actions(self, _mock_metadata):
        """Guests see score, review and synopsis, but no editing links."""
        response = self.client.get(self.entry_url())
        self.assertContains(response, "Great family saga.")
        self.assertContains(response, "The Godfather")
        self.assertContains(response, "A mafia family.")
        for edit_url in ("track_modal", "history_modal", "media_save", "/details/"):
            self.assertNotContains(response, edit_url)

    def test_provider_error_still_renders(self, mock_metadata):
        """The page falls back to stored data when the provider fails."""
        mock_metadata.side_effect = services.ProviderAPIError("tmdb", "down")
        response = self.client.get(self.entry_url())
        self.assertContains(response, "Great family saga.")

    def test_private_profile_404(self, _mock_metadata):
        """Private profiles don't expose entries."""
        self.owner.profile_private = True
        self.owner.save()
        self.assertEqual(self.client.get(self.entry_url()).status_code, 404)

    def test_other_users_entry_404(self, _mock_metadata):
        """An entry can't be read through another user's URL."""
        response = self.client.get(self.entry_url(username="other"))
        self.assertEqual(response.status_code, 404)

    def test_hidden_media_type_404(self, _mock_metadata):
        """Media types outside ALLOWED_MEDIA_TYPES have no entry pages."""
        response = self.client.get(self.entry_url(media_type="game"))
        self.assertEqual(response.status_code, 404)

    def test_list_links_guests_to_entry_page(self, _mock_metadata):
        """Guests are linked to the entry page, the owner to the details page."""
        list_url = reverse("medialist", args=["owner", "movie"])
        for layout in ("grid", "table"):
            response = self.client.get(list_url, {"layout": layout})
            self.assertContains(response, f'href="{self.entry_url()}"')
            self.assertNotContains(response, "/details/")
        self.client.force_login(self.owner)
        response = self.client.get(list_url, {"layout": "grid"})
        self.assertNotContains(response, f'href="{self.entry_url()}"')


@override_settings(PUBLIC_USERNAME="owner")
class PublicHomeTests(TestCase):
    """Anonymous visitors of / land on the public user's movie list."""

    def setUp(self):
        """Create the public user."""
        self.owner = get_user_model().objects.create_user(
            username="owner",
            profile_private=False,
        )

    def test_guest_redirected_to_public_list(self):
        """Guests go to the public movie list."""
        response = self.client.get(reverse("home"))
        self.assertRedirects(
            response,
            reverse("medialist", args=["owner", "movie"]),
            fetch_redirect_response=False,
        )

    def test_private_profile_goes_to_login(self):
        """A private public user keeps the default login redirect."""
        self.owner.profile_private = True
        self.owner.save()
        response = self.client.get(reverse("home"))
        self.assertTrue(response.url.startswith(reverse("account_login")))

    @override_settings(PUBLIC_USERNAME="")
    def test_no_public_user_goes_to_login(self):
        """Without PUBLIC_USERNAME guests are sent to login as before."""
        response = self.client.get(reverse("home"))
        self.assertTrue(response.url.startswith(reverse("account_login")))

    @override_settings(HOME_ENABLED=False, ALLOWED_MEDIA_TYPES=FORK_MEDIA_TYPES)
    def test_owner_redirected_when_home_disabled(self):
        """Without the home page logged-in users land on their first list."""
        self.client.force_login(self.owner)
        response = self.client.get(reverse("home"))
        self.assertRedirects(
            response,
            reverse("medialist", args=["owner", "tv"]),
            fetch_redirect_response=False,
        )

    def test_owner_keeps_home(self):
        """Logged-in users still get the normal home page."""
        self.client.force_login(self.owner)
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "app/home.html")


def _gzip_tsv(rows):
    """Return a gzip stream with an IMDb ratings TSV."""
    lines = ["tconst\taverageRating\tnumVotes", *("\t".join(row) for row in rows)]
    return BytesIO(gzip.compress("\n".join(lines).encode()))


class ExtraMetadataTests(TestCase):
    """Year, Russian title and IMDb rating stored on items."""

    def _item(self, media_type=MediaTypes.MOVIE.value, **kwargs):
        return Item.objects.create(
            media_id=kwargs.pop("media_id", "157336"),
            source=kwargs.pop("source", Sources.TMDB.value),
            media_type=media_type,
            title=kwargs.pop("title", "Interstellar"),
            image="none.jpg",
            **kwargs,
        )

    def test_year_from_metadata(self):
        """The year comes from the first known date field."""
        cases = [
            ({"details": {"release_date": "2014-11-05"}}, 2014),
            ({"details": {"first_air_date": "2008-01-20"}}, 2008),
            ({"details": {"publish_date": "January 19, 2001"}}, 2001),
            ({"details": {"release_date": None}}, None),
            ({}, None),
        ]
        for metadata, year in cases:
            self.assertEqual(item_metadata.year_from_metadata(metadata), year)

    def test_update_from_metadata_stores_year_and_imdb_id(self):
        """Year and IMDb id are stored from TMDB metadata."""
        item = self._item()
        item.update_from_metadata(
            {
                "details": {"release_date": "2014-11-05"},
                "external_links": {
                    "IMDb": "https://www.imdb.com/title/tt0816692/",
                },
            },
        )
        item.refresh_from_db()
        self.assertEqual((item.year, item.imdb_id), (2014, "tt0816692"))

    @patch("app.providers.services.api_request")
    def test_russian_title_from_tmdb(self, mock_request):
        """Movies take the Russian TMDB translation."""
        mock_request.return_value = {
            "translations": [
                {"iso_639_1": "de", "data": {"title": "Interstellar"}},
                {"iso_639_1": "ru", "data": {"title": "Интерстеллар"}},
            ],
        }
        item = self._item()
        item.update_russian_title()
        item.refresh_from_db()
        self.assertEqual(item.title_ru, "Интерстеллар")
        self.assertIn("/movie/157336/translations", mock_request.call_args.args[2])

    @patch("app.providers.services.api_request")
    def test_russian_title_same_as_title_is_empty(self, mock_request):
        """A translation equal to the original title isn't stored."""
        mock_request.return_value = {
            "translations": [{"iso_639_1": "ru", "data": {"title": "Interstellar"}}],
        }
        item = self._item()
        item.update_russian_title()
        self.assertEqual(item.title_ru, "")

    @patch("app.providers.services.api_request")
    def test_russian_title_translation_without_title(self, mock_request):
        """A Russian translation without a title gives an empty title."""
        mock_request.return_value = {
            "translations": [{"iso_639_1": "ru", "data": {"overview": "..."}}],
        }
        item = self._item()
        item.update_russian_title()
        item.refresh_from_db()
        self.assertEqual(item.title_ru, "")

    @patch("app.providers.services.api_request")
    def test_russian_title_from_shikimori(self, mock_request):
        """Anime take the Russian title from Shikimori by MAL id."""
        mock_request.return_value = {"russian": "Тетрадь смерти"}
        item = self._item(
            MediaTypes.ANIME.value,
            media_id="1535",
            source=Sources.MAL.value,
            title="Death Note",
        )
        item.update_russian_title()
        self.assertEqual(item.title_ru, "Тетрадь смерти")
        self.assertIn("/api/animes/1535", mock_request.call_args.args[2])

    @patch("app.providers.services.api_request")
    def test_russian_title_failure_keeps_empty(self, mock_request):
        """Provider errors leave the title empty instead of failing."""
        mock_request.side_effect = requests.exceptions.ConnectionError
        item = self._item()
        with self.assertLogs("app.models", level="WARNING"):
            item.update_russian_title()
        self.assertEqual(item.title_ru, "")

    @patch("app.item_metadata.requests.get")
    def test_update_imdb_ratings(self, mock_get):
        """Ratings from the IMDb dataset update items with a matching id."""
        matched = self._item(imdb_id="tt0816692")
        unmatched = self._item(media_id="1", imdb_id="tt0000001")
        mock_get.return_value.raw = _gzip_tsv(
            [("tt0000002", "5.0", "10"), ("tt0816692", "8.7", "2300000")],
        )
        self.assertEqual(item_metadata.update_imdb_ratings(), 1)
        matched.refresh_from_db()
        unmatched.refresh_from_db()
        self.assertEqual(
            (float(matched.imdb_rating), matched.imdb_votes),
            (8.7, 2300000),
        )
        self.assertIsNone(unmatched.imdb_rating)

    def test_public_rating(self):
        """IMDb for movies/TV with TMDB fallback, provider score otherwise."""
        movie = self._item(imdb_rating=8.7, provider_score=8.4)
        no_imdb = self._item(media_id="2", provider_score=6.1)
        anime = self._item(
            MediaTypes.ANIME.value,
            media_id="1535",
            source=Sources.MAL.value,
            provider_score=8.6,
        )
        ratings = [item_metadata.public_rating(i) for i in (movie, no_imdb, anime)]
        self.assertEqual(
            [(r["label"], float(r["value"])) for r in ratings],
            [("IMDb", 8.7), ("TMDB", 6.1), ("MAL", 8.6)],
        )

    def test_rating_filter_prefers_imdb(self):
        """The public rating filter uses IMDb before the provider score."""
        user = get_user_model().objects.create_user(
            username="test",
            profile_private=False,
        )
        Movie.objects.bulk_create(
            [
                Movie(item=self._item(imdb_rating=8.7, provider_score=6.0), user=user),
                Movie(
                    item=self._item(media_id="2", imdb_rating=5.0, provider_score=9),
                    user=user,
                ),
            ],
        )
        response = self.client.get(
            reverse("medialist", args=["test", "movie"]),
            {"rating_min": "8"},
        )
        titles = [media.item.imdb_rating for media in response.context["media_list"]]
        self.assertEqual([float(t) for t in titles], [8.7])

    @patch("app.item_metadata.update_kinopoisk_ratings", return_value=0)
    @patch("app.item_metadata.update_imdb_ratings", return_value=0)
    @patch("app.models.Item.update_russian_title")
    @patch("app.providers.services.get_media_metadata")
    def test_backfill_fills_new_fields(self, mock_metadata, mock_ru, mock_imdb, _kp):
        """Backfill processes items without a year and refreshes IMDb ratings."""
        mock_metadata.return_value = {
            "genres": ["Drama"],
            "details": {"release_date": "2014-11-05"},
        }
        item = self._item(genres=["Drama"])
        call_command("backfill_item_metadata", stdout=StringIO())
        item.refresh_from_db()
        self.assertEqual(item.year, 2014)
        mock_ru.assert_called_once()
        mock_imdb.assert_called_once()


def _kinopoisk_response(*args, **kwargs):
    """Fake Kinopoisk API: search by IMDb id and film details."""
    url = args[2]
    if url.endswith("/films/258687"):
        return {"ratingKinopoisk": 8.6, "ratingKinopoiskVoteCount": 900000}
    imdb_id = kwargs["params"]["imdbId"]
    if imdb_id == "tt0816692":
        return {"items": [{"kinopoiskId": 409424, "ratingKinopoisk": 8.4}]}
    if imdb_id == "tt9999999":
        error = requests.exceptions.HTTPError()
        error.response = Mock(status_code=402)
        raise error
    return {"items": []}


@override_settings(KINOPOISK_API_KEY="key", KINOPOISK_DAILY_REQUESTS=10)
class KinopoiskTests(TestCase):
    """Kinopoisk ratings fetched within a daily request budget."""

    def _item(self, media_id, **kwargs):
        return Item.objects.create(
            media_id=media_id,
            source=Sources.TMDB.value,
            media_type=MediaTypes.MOVIE.value,
            title=media_id,
            image="none.jpg",
            **kwargs,
        )

    @patch("app.providers.services.api_request", side_effect=_kinopoisk_response)
    def test_new_item_found_by_imdb_id(self, mock_request):
        """Items without a Kinopoisk id are looked up by IMDb id."""
        item = self._item("157336", imdb_id="tt0816692")
        self.assertEqual(item_metadata.update_kinopoisk_ratings(), 1)
        item.refresh_from_db()
        self.assertEqual(
            (item.kinopoisk_id, float(item.kinopoisk_rating)),
            (409424, 8.4),
        )
        self.assertIsNotNone(item.kinopoisk_updated_at)
        self.assertEqual(mock_request.call_args.kwargs["headers"], {"X-API-KEY": "key"})

    @patch("app.providers.services.api_request", side_effect=_kinopoisk_response)
    def test_known_item_refreshed_by_id(self, _mock_request):
        """Items with a Kinopoisk id get rating and votes from the film page."""
        item = self._item("238", imdb_id="tt0068646", kinopoisk_id=258687)
        item_metadata.update_kinopoisk_ratings()
        item.refresh_from_db()
        self.assertEqual(
            (float(item.kinopoisk_rating), item.kinopoisk_votes),
            (8.6, 900000),
        )

    @patch("app.providers.services.api_request", side_effect=_kinopoisk_response)
    def test_not_found_moves_to_queue_end(self, _mock_request):
        """Titles missing on Kinopoisk are marked so they aren't retried first."""
        item = self._item("1", imdb_id="tt0000001")
        item_metadata.update_kinopoisk_ratings()
        item.refresh_from_db()
        self.assertIsNone(item.kinopoisk_id)
        self.assertIsNotNone(item.kinopoisk_updated_at)

    @override_settings(KINOPOISK_DAILY_REQUESTS=1)
    @patch("app.providers.services.api_request", side_effect=_kinopoisk_response)
    def test_budget_and_order(self, mock_request):
        """Never checked items go first and the daily budget is respected."""
        old = self._item(
            "238",
            imdb_id="tt0068646",
            kinopoisk_id=258687,
            kinopoisk_updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        )
        new = self._item("157336", imdb_id="tt0816692")
        item_metadata.update_kinopoisk_ratings()
        self.assertEqual(mock_request.call_count, 1)
        new.refresh_from_db()
        old.refresh_from_db()
        self.assertEqual(new.kinopoisk_id, 409424)
        self.assertIsNone(old.kinopoisk_rating)

    @patch("app.providers.services.api_request", side_effect=_kinopoisk_response)
    def test_quota_exceeded_stops(self, mock_request):
        """A 402 response stops the run until the next day."""
        self._item("1", imdb_id="tt9999999")
        self._item("2", imdb_id="tt0816692")
        with self.assertLogs("app.item_metadata", level="WARNING"):
            self.assertEqual(item_metadata.update_kinopoisk_ratings(), 0)
        self.assertEqual(mock_request.call_count, 1)

    @override_settings(KINOPOISK_API_KEY="")
    @patch("app.providers.services.api_request")
    def test_disabled_without_key(self, mock_request):
        """Without an API key nothing is requested."""
        self._item("157336", imdb_id="tt0816692")
        self.assertEqual(item_metadata.update_kinopoisk_ratings(), 0)
        mock_request.assert_not_called()

    def test_kinopoisk_filter(self):
        """Media lists can be filtered by Kinopoisk rating."""
        user = get_user_model().objects.create_user(
            username="test",
            profile_private=False,
        )
        Movie.objects.bulk_create(
            [
                Movie(item=self._item("1", kinopoisk_rating=8.4), user=user),
                Movie(item=self._item("2", kinopoisk_rating=6.0), user=user),
            ],
        )
        response = self.client.get(
            reverse("medialist", args=["test", "movie"]),
            {"kp_min": "8"},
        )
        titles = [media.item.title for media in response.context["media_list"]]
        self.assertEqual(titles, ["1"])


class TvSeasonDatesTests(TestCase):
    """TV shows and seasons store Started/Finished like other media."""

    def setUp(self):
        """Create a user and log in."""
        self.user = get_user_model().objects.create_user(
            username="test",
            profile_private=False,
        )
        self.client.force_login(self.user)

    def _show(self, media_id, start=None, end=None, *, episode_day=None):
        """Create a show with one season; episodes only when episode_day is set."""
        common = {"media_id": media_id, "source": Sources.TMDB.value, "title": media_id}
        [tv] = TV.objects.bulk_create(
            [
                TV(
                    item=Item.objects.create(media_type=MediaTypes.TV.value, **common),
                    user=self.user,
                    status=Status.COMPLETED.value,
                    score=7,
                    start_date=start,
                    end_date=end,
                ),
            ],
        )
        [season] = Season.objects.bulk_create(
            [
                Season(
                    item=Item.objects.create(
                        media_type=MediaTypes.SEASON.value,
                        season_number=1,
                        **common,
                    ),
                    related_tv=tv,
                    user=self.user,
                    status=Status.COMPLETED.value,
                ),
            ],
        )
        if episode_day:
            Episode.objects.bulk_create(
                [
                    Episode(
                        item=Item.objects.create(
                            media_type=MediaTypes.EPISODE.value,
                            season_number=1,
                            episode_number=1,
                            **common,
                        ),
                        related_season=season,
                        end_date=datetime(2025, 1, episode_day, tzinfo=UTC),
                    ),
                ],
            )
        return tv

    def test_forms_have_dates(self):
        """TV and season forms edit Started and Finished."""
        for media_type in ("tv", "season"):
            fields = get_form_class(media_type)().fields
            self.assertEqual(fields["start_date"].label, "Started")
            self.assertEqual(fields["end_date"].label, "Finished")

    def test_dates_are_stored_not_from_episodes(self):
        """Stored dates win over episode watch dates."""
        start = datetime(2024, 5, 1, tzinfo=UTC)
        tv = self._show("1", start, None, episode_day=3)
        tv = TV.objects.get(pk=tv.pk)
        self.assertEqual(tv.start_date, start)
        self.assertIsNone(tv.end_date)

    def test_sort_by_finished_uses_stored_dates(self):
        """Sorting by Finished orders by the stored dates, empty last."""
        self._show("old", end=datetime(2020, 1, 1, tzinfo=UTC), episode_day=9)
        self._show("none", episode_day=20)
        self._show("new", end=datetime(2024, 1, 1, tzinfo=UTC), episode_day=1)
        queryset = BasicMedia.objects.get_media_list(
            user=self.user,
            media_type=MediaTypes.TV.value,
            status_filter="All",
            sort_filter="end_date",
        )
        self.assertEqual(
            [tv.item.media_id for tv in queryset],
            ["new", "old", "none"],
        )

    def test_statistics_range_uses_stored_dates(self):
        """A show finished inside the range counts even without dated episodes."""
        today = timezone.now()
        self._show("in", end=today)
        self._show("out", end=today.replace(year=today.year - 3))
        context = self.client.get(reverse("statistics")).context
        self.assertEqual(context["media_count"]["tv"], 1)


class RussianSearchTests(TestCase):
    """List search matches Russian titles and reviews in any case."""

    def setUp(self):
        """Create a public user with a movie with a Russian title and review."""
        user = get_user_model().objects.create_user(
            username="test",
            profile_private=False,
        )
        Movie.objects.bulk_create(
            [
                Movie(
                    item=Item.objects.create(
                        media_id="157336",
                        source=Sources.TMDB.value,
                        media_type=MediaTypes.MOVIE.value,
                        title="Interstellar",
                        title_ru="Интерстеллар",
                        image="none.jpg",
                    ),
                    user=user,
                    notes="Отличная музыка",
                ),
                Movie(
                    item=Item.objects.create(
                        media_id="1",
                        source=Sources.TMDB.value,
                        media_type=MediaTypes.MOVIE.value,
                        title="Other",
                        image="none.jpg",
                    ),
                    user=user,
                ),
            ],
        )
        self.url = reverse("medialist", args=["test", "movie"])

    def titles(self, search):
        """Return titles found by the list search."""
        response = self.client.get(self.url, {"search": search})
        return [media.item.title for media in response.context["media_list"]]

    def test_search_russian_title_any_case(self):
        """Russian title, lower case and partial words match."""
        for search in ("Интерстеллар", "интер", "ИНТЕРСТЕЛЛАР"):
            self.assertEqual(self.titles(search), ["Interstellar"])

    def test_search_review_any_case(self):
        """Cyrillic text in the review matches in any case."""
        self.assertEqual(self.titles("отличная"), ["Interstellar"])

    def test_search_english_title(self):
        """English titles still match."""
        self.assertEqual(self.titles("stellar"), ["Interstellar"])


class RussianAnimeSearchTests(TestCase):
    """Anime search with a Russian query goes through Shikimori."""

    def setUp(self):
        """Create a user and log in."""
        self.user = get_user_model().objects.create_user(username="test")
        self.client.force_login(self.user)

    @patch("app.providers.services.search")
    @patch("app.providers.services.api_request")
    def test_cyrillic_query_uses_shikimori(self, mock_request, mock_search):
        """Results keep MyAnimeList ids and sources."""
        mock_request.return_value = [
            {
                "id": 1535,
                "name": "Death Note",
                "russian": "Тетрадь смерти",
                "image": {"original": "/system/animes/original/1535.jpg"},
            },
        ]
        response = self.client.get(
            reverse("search"),
            {"media_type": "anime", "q": "тетрадь смерти"},
        )
        mock_search.assert_not_called()
        self.assertIn("/api/animes", mock_request.call_args.args[2])
        result = response.context["data"]["results"][0]["item"]
        self.assertEqual(
            (result["media_id"], result["source"], result["title"]),
            (1535, Sources.MAL.value, "Death Note"),
        )
        self.assertEqual(
            result["image"],
            "https://shikimori.io/system/animes/original/1535.jpg",
        )

    @patch("app.providers.services.search")
    def test_latin_query_uses_mal(self, mock_search):
        """Latin queries keep the MyAnimeList search."""
        mock_search.return_value = {"page": 1, "total_pages": 1, "results": []}
        self.client.get(reverse("search"), {"media_type": "anime", "q": "death"})
        mock_search.assert_called_once()
