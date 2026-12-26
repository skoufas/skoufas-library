"""Tests for the checkcopies command."""

from io import StringIO

from django.core.management import call_command
from django.test import SimpleTestCase
from django.test import TestCase
from django.test import override_settings
from django.utils import timezone

from books.management.commands.checkcopies import default_site_url
from books.models import BookEntry
from books.models import DbfEntry
from books.models import EntryNumber


class CheckCopiesTests(TestCase):
    """The command separates the totals raised by the import from the other mismatches."""

    def setUp(self):
        """Start numbering cards and entry numbers."""
        self.next_number = 1

    def add_book(self, total, entry_copies, card_text="", imported=True):
        """Create a book with one entry number for each number of copies."""
        book = BookEntry.objects.create(
            title=f"Book {self.next_number}", copies=total, offprint=False, has_cd=False, has_dvd=False
        )
        if imported:
            card = DbfEntry.objects.create(book_entry=book, dbf_sequence=self.next_number, import_time=timezone.now())
            card.dbfentryrow_set.create(code=17, value=card_text)
        self.next_number += 1
        for copies in entry_copies:
            EntryNumber.objects.create(entry_number=self.next_number, copies=copies, book_entry=book)
            self.next_number += 1
        return book

    def run_check(self):
        """Run the command and return the part about raised totals, and the part to check by hand."""
        output = StringIO()
        call_command("checkcopies", site_url="https://library.example/", stdout=output, no_color=True)
        raised, _, unclear = output.getvalue().partition("Total differs from the entry numbers")
        return raised, unclear

    def test_total_raised_by_import(self):
        """The book is listed with an admin link, the likely total and the text of the card."""
        book = self.add_book(36, [9, 9, 9], "9 ΑΝΤΙΤΥΠΑ")
        raised, unclear = self.run_check()
        self.assertIn(f"  https://library.example/admin/books/bookentry/{book.pk}/change/\n", raised)
        self.assertIn("Total copies: 36, probably 9", raised)
        self.assertIn("Card 1: 9 ΑΝΤΙΤΥΠΑ", raised)
        self.assertNotIn(book.title, unclear)

    def test_other_mismatch(self):
        """A total that does not fit the import error is listed without a guess."""
        book = self.add_book(4, [1])
        raised, unclear = self.run_check()
        self.assertNotIn(book.title, raised)
        self.assertIn(f"/admin/books/bookentry/{book.pk}/change/", unclear)
        self.assertNotIn("probably", unclear)

    def test_books_left_out(self):
        """Correct totals, unknown totals and books that were not imported are not listed."""
        self.add_book(2, [2])
        self.add_book(2, [1, 1])
        self.add_book(None, [1])
        self.add_book(4, [2], imported=False)
        raised, unclear = self.run_check()
        self.assertNotIn("/admin/", raised + unclear)

    def test_changes_nothing(self):
        """The stored numbers stay as they were."""
        book = self.add_book(4, [2])
        self.run_check()
        book.refresh_from_db()
        self.assertEqual((book.copies, book.entrynumber_set.get().copies), (4, 2))


class DefaultSiteUrlTests(SimpleTestCase):
    """The links point to the public address when it is configured."""

    def test_default_site_url(self):
        """Local names and wildcards are not usable as the public address."""
        for hosts, expected in (
            (["localhost", ".example.com", "library.example"], "https://library.example"),
            (["*"], "http://localhost:8000"),
            ([""], "http://localhost:8000"),
        ):
            with self.subTest(hosts=hosts), override_settings(ALLOWED_HOSTS=hosts):
                self.assertEqual(default_site_url(), expected)
