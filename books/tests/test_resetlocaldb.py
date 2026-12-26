"""Tests for the resetlocaldb command."""

import tempfile
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase
from django.test import TestCase
from django.test import override_settings
from django.urls import reverse

from books.management.commands import resetlocaldb
from books.models import BookEntry
from books.models import BookEntryImage
from loaning.models import Loan


class ResetGuardTests(SimpleTestCase):
    """The command must not touch anything that could be a real database."""

    def setUp(self):
        """Replace everything that would reach a database, and start from a resettable setup."""
        self.enterContext(override_settings(DEBUG=True))
        self.use_host("localhost")
        self.call_command = self.enterContext(patch.object(resetlocaldb, "call_command"))
        self.count_books = self.enterContext(patch.object(resetlocaldb, "count_books", return_value=0))

    def use_host(self, host: str):
        """Point the database setting at another host."""
        self.enterContext(patch.dict(settings.DATABASES["default"], HOST=host))

    def assert_refused(self, message, **options):
        """Run the command and check that it stopped before changing anything."""
        with self.assertRaisesMessage(CommandError, message):
            call_command("resetlocaldb", **options)
        self.call_command.assert_not_called()

    def test_refuses_without_debug(self):
        """Production does not run with DEBUG."""
        self.enterContext(override_settings(DEBUG=False))
        self.assert_refused("DJANGO_DEBUG is not set", no_input=True)

    def test_refuses_remote_host(self):
        """Only local databases can be reset."""
        self.use_host("db.example.com")
        self.assert_refused("is not local", no_input=True)

    def test_refuses_large_catalogue(self):
        """A full catalogue is kept even when it is local, e.g. through a tunnel."""
        self.count_books.return_value = resetlocaldb.MAX_BOOKS + 1
        self.assert_refused("looks like the real catalogue", no_input=True)

    def test_needs_confirmation(self):
        """Anything but "yes" cancels."""
        with patch("builtins.input", return_value="y"):
            self.assert_refused("Reset cancelled")


class SampleDataTests(TestCase):
    """The sample data loads into the current schema and the pages work with it."""

    @classmethod
    def setUpTestData(cls):
        """Load the sample data, keeping its cover files out of the real media folder."""
        media = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.enterClassContext(override_settings(MEDIA_ROOT=media))
        resetlocaldb.load_sample_data()

    def test_every_book_page_renders(self):
        """Each sample book has a working page."""
        self.client.force_login(User.objects.create_superuser("tester"))
        books = BookEntry.objects.all()
        self.assertGreater(len(books), 10)
        for book in books:
            with self.subTest(book=book.pk):
                self.assertEqual(self.client.get(book.get_absolute_url()).status_code, 200)

    def test_covers_have_thumbnails(self):
        """The sample cover can be resized like a real photo."""
        images = BookEntryImage.objects.all()
        self.assertEqual(len(images), resetlocaldb.BOOKS_WITH_COVERS)
        for image in images:
            self.assertGreater(image.thumbnail.width, 0)

    def test_loans_cover_each_state(self):
        """There is a current, an overdue and a returned loan."""
        loans = Loan.objects.all()
        self.assertCountEqual(
            [(loan.status, loan.is_overdue) for loan in loans],
            [(Loan.STATUS_ACTIVE, False), (Loan.STATUS_ACTIVE, True), (Loan.STATUS_RETURNED, False)],
        )

    def test_search_finds_sample_books(self):
        """The search index is built."""
        response = self.client.get(reverse("watson:search"), {"q": "ΣΑΜΑΡΚΑΝΔΗ"})
        self.assertContains(response, reverse("books:book-by-id", kwargs={"pk": 14}))
