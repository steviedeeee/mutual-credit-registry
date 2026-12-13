"""Web tests for the bulletin board.

Covers posting, browsing, filtering, expiry, editing, archiving and the
member's own list.
"""

from __future__ import annotations

from datetime import date, timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection as django_connection

from mlets.web.core.testing import CommunityConfiguredTestCase
from mlets.web.listings.models import Announcement, Listing, ListingCategory


class ListingTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.member_user = get_user_model().objects.create_user(
            "alice",
            "alice@example.org",
            "correct-horse-battery-staple",
            member=self.alice_member.id,
        )
        self.client.force_login(self.member_user)

    def _listing(
        self,
        author,
        title,
        *,
        kind="offer",
        category=None,
        expires_on=None,
        status="active",
    ):
        return Listing.objects.create(
            community=self.community_id(),
            author_id=author.id,
            category_id=category.id if category else None,
            kind=kind,
            title=title,
            body="Details",
            published_on=date.today(),
            expires_on=expires_on,
            status=status,
        )

    def test_a_member_can_post_a_listing(self):
        response = self.client.post(
            "/bulletin/new/",
            {
                "kind": "offer",
                "title": "Fresh bread",
                "body": "Saturdays",
                "idempotency_key": "first-post",
            },
        )

        self.assertEqual(response.status_code, 302)
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT title, community_id, author_id FROM listing")
            row = cursor.fetchone()

        self.assertIsNotNone(row)
        self.assertEqual(row[0], "Fresh bread")
        self.assertEqual(str(row[1]), str(self.community_id()))
        self.assertEqual(str(row[2]), str(self.alice_member.id))

    def test_a_login_without_a_member_record_cannot_post(self):
        admin = get_user_model().objects.create_superuser(
            "admin", "admin@example.org", "correct-horse-battery-staple"
        )
        self.client.force_login(admin)

        response = self.client.post(
            "/bulletin/new/", {"kind": "offer", "title": "Fresh bread"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "not linked to a member record")
        with django_connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM listing")
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_the_board_carries_the_quality_disclaimer(self):
        response = self.client.get("/bulletin/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "The System is not responsible for the quality of goods or services exchanged.",
        )

    def test_the_board_separates_offers_and_requests(self):
        self._listing(self.alice_member, "Fresh bread", kind="offer")
        self._listing(self.alice_member, "Need a ladder", kind="request")

        response = self.client.get("/bulletin/")

        self.assertContains(response, "Fresh bread")
        self.assertContains(response, "Need a ladder")
        self.assertContains(response, "Offers")
        self.assertContains(response, "Requests")

    def test_the_board_can_filter_by_kind(self):
        self._listing(self.alice_member, "Fresh bread", kind="offer")
        self._listing(self.alice_member, "Need a ladder", kind="request")

        response = self.client.get("/bulletin/?kind=offer")

        self.assertContains(response, "Fresh bread")
        self.assertNotContains(response, "Need a ladder")

    def test_the_board_can_filter_by_category(self):
        food = ListingCategory.objects.create(
            community=self.community_id(),
            name="Food",
            slug="food",
        )
        self._listing(self.alice_member, "Fresh bread", category=food)
        self._listing(self.alice_member, "Need a ladder")

        response = self.client.get(f"/bulletin/?category={food.id}")

        self.assertContains(response, "Fresh bread")
        self.assertNotContains(response, "Need a ladder")

    def test_an_expired_listing_is_not_shown(self):
        self._listing(
            self.alice_member,
            "Old bread",
            expires_on=date.today() - timedelta(days=1),
        )

        response = self.client.get("/bulletin/")

        self.assertNotContains(response, "Old bread")

    def test_a_member_can_edit_their_own_listing(self):
        listing = self._listing(self.alice_member, "Old title")

        response = self.client.post(
            f"/bulletin/{listing.id}/edit/",
            {
                "kind": "request",
                "title": "New title",
                "body": "New body",
                "category": "",
                "expires_on": "",
            },
        )

        self.assertEqual(response.status_code, 302)
        listing.refresh_from_db()
        self.assertEqual(listing.title, "New title")
        self.assertEqual(listing.kind, "request")
        self.assertEqual(listing.body, "New body")

    def test_a_member_cannot_edit_someone_elses_listing(self):
        listing = self._listing(self.bob_member, "Bob's ladder")

        response = self.client.post(
            f"/bulletin/{listing.id}/edit/",
            {"kind": "offer", "title": "Stolen", "body": ""},
        )

        self.assertEqual(response.status_code, 404)
        listing.refresh_from_db()
        self.assertEqual(listing.title, "Bob's ladder")

    def test_a_member_can_archive_their_own_listing(self):
        listing = self._listing(self.alice_member, "Fresh bread")

        response = self.client.post(f"/bulletin/{listing.id}/archive/")

        self.assertEqual(response.status_code, 302)
        listing.refresh_from_db()
        self.assertEqual(listing.status, "archived")
        board = self.client.get("/bulletin/")
        self.assertNotContains(board, "Fresh bread")

    def test_a_member_cannot_archive_someone_elses_listing(self):
        listing = self._listing(self.bob_member, "Bob's ladder")

        response = self.client.post(f"/bulletin/{listing.id}/archive/")

        self.assertEqual(response.status_code, 404)
        listing.refresh_from_db()
        self.assertEqual(listing.status, "active")

    def test_my_listings_shows_only_my_listings(self):
        self._listing(self.alice_member, "Alice bread")
        self._listing(self.bob_member, "Bob ladder")

        response = self.client.get("/bulletin/mine/")

        self.assertContains(response, "Alice bread")
        self.assertNotContains(response, "Bob ladder")

    def test_the_expire_command_marks_past_listings_expired(self):
        past = self._listing(
            self.alice_member,
            "Old bread",
            expires_on=date.today() - timedelta(days=1),
        )
        future = self._listing(
            self.alice_member,
            "New bread",
            expires_on=date.today() + timedelta(days=1),
        )

        call_command("expire_listings", stdout=StringIO())

        past.refresh_from_db()
        future.refresh_from_db()
        self.assertEqual(past.status, "expired")
        self.assertEqual(future.status, "active")


class AnnouncementTests(CommunityConfiguredTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.member_user = get_user_model().objects.create_user(
            "alice-announcements",
            "alice-announcements@example.org",
            "correct-horse-battery-staple",
            member=self.alice_member.id,
        )
        self.client.force_login(self.member_user)

    def test_a_member_can_read_a_community_announcement(self):
        Announcement.objects.create(
            community=self.community_id(),
            title="Annual General Meeting",
            body="Saturday at noon in the hall.",
            published_on=date.today(),
            author_id=self.alice_member.id,
        )

        response = self.client.get("/announcements/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Annual General Meeting")
        self.assertContains(response, "Saturday at noon in the hall.")

    def test_announcements_require_login(self):
        self.client.logout()

        response = self.client.get("/announcements/")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

    def test_announcements_are_scoped_to_the_community(self):
        with django_connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO community (slug, name, unit_name) "
                "VALUES (%s, %s, %s) RETURNING id",
                ["other-announcements", "Other Community", "Other Units"],
            )
            other_id = cursor.fetchone()[0]
            cursor.execute(
                "INSERT INTO announcement (community_id, title, body, published_on) "
                "VALUES (%s, %s, %s, CURRENT_DATE)",
                [other_id, "Other notice", "Not for this community"],
            )

        response = self.client.get("/announcements/")

        self.assertNotContains(response, "Other notice")

    def test_announcements_keep_their_history_newest_first(self):
        Announcement.objects.create(
            community=self.community_id(),
            title="First notice",
            body="One",
            published_on=date.today() - timedelta(days=1),
            author_id=self.alice_member.id,
        )
        Announcement.objects.create(
            community=self.community_id(),
            title="Second notice",
            body="Two",
            published_on=date.today(),
            author_id=self.alice_member.id,
        )

        response = self.client.get("/announcements/")
        content = response.content.decode()

        self.assertLess(
            content.index("Second notice"),
            content.index("First notice"),
        )
        self.assertContains(response, "Previous announcements")

    def test_an_administrator_sees_the_new_announcement_link(self):
        admin = get_user_model().objects.create_superuser(
            "admin-announcements",
            "admin-announcements@example.org",
            "correct-horse-battery-staple",
        )
        self.client.force_login(admin)

        response = self.client.get("/announcements/")

        self.assertContains(response, "/admin/listings/announcement/add/")

    def test_a_member_does_not_see_the_new_announcement_link(self):
        response = self.client.get("/announcements/")

        self.assertNotContains(response, "/admin/listings/announcement/add/")
