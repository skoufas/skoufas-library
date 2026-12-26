"""Rebuild the local development database with a small set of sample data."""

import datetime
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from django.db import connection

from books.models import BookEntry
from books.models import BookEntryImage
from books.models import EntryNumber
from loaning.models import Customer
from loaning.models import Loan

# "db" is the database service in .devcontainer/docker-compose.yml.
LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1", "db"}
# The sample has about 20 books and the real catalogue over 18,000.
MAX_BOOKS = 500
SAMPLE_COVER = Path(__file__).resolve().parents[2] / "fixtures" / "sample_cover.png"
BOOKS_WITH_COVERS = 2


def count_books() -> int:
    """Return the number of books in the current database, 0 if it has no tables yet."""
    if "books_bookentry" not in connection.introspection.table_names():
        return 0
    return BookEntry.objects.count()


def check_safe_to_reset() -> int:
    """Raise CommandError unless this is a small local database, else return its number of books."""
    if not settings.DEBUG:
        raise CommandError("Refusing to reset: DJANGO_DEBUG is not set, so this may be production.")
    host = settings.DATABASES["default"]["HOST"] or ""
    if host not in LOCAL_HOSTS:
        raise CommandError(f"Refusing to reset: database host {host!r} is not local.")
    books = count_books()
    if books > MAX_BOOKS:
        raise CommandError(f"Refusing to reset: {books} books looks like the real catalogue, not sample data.")
    return books


def add_covers():
    """Attach the sample cover to a couple of books."""
    for book_entry in BookEntry.objects.order_by("pk")[:BOOKS_WITH_COVERS]:
        cover = BookEntryImage(book_entry=book_entry, caption="Sample cover")
        # Reuse the file left by an earlier reset instead of piling up copies.
        name = cover.image.field.generate_filename(cover, SAMPLE_COVER.name)
        cover.image.storage.delete(name)
        with SAMPLE_COVER.open("rb") as image:
            cover.image.save(SAMPLE_COVER.name, File(image))


def add_loans():
    """Add a current, an overdue and a returned loan, dated relative to today."""
    first, second = Customer.objects.order_by("pk")[:2]
    entry_numbers = EntryNumber.objects.order_by("pk")[:3]
    today = datetime.date.today()
    loans = [
        (first, Loan.STATUS_ACTIVE, 7, -14, None),
        (second, Loan.STATUS_ACTIVE, 60, 30, None),
        (first, Loan.STATUS_RETURNED, 90, 60, 65),
    ]
    for entry_number, (customer, status, start, expected_end, end) in zip(entry_numbers, loans, strict=True):
        Loan.objects.create(
            customer=customer,
            entry_number=entry_number,
            status=status,
            start=today - datetime.timedelta(days=start),
            expected_end=today - datetime.timedelta(days=expected_end),
            end=None if end is None else today - datetime.timedelta(days=end),
        )


def load_sample_data():
    """Fill an empty, migrated database with sample books, covers, borrowers and loans."""
    call_command("loaddata", "sample_data", verbosity=0)
    add_covers()
    add_loans()
    call_command("buildwatson", verbosity=0)


class Command(BaseCommand):
    """Rebuild the local development database."""

    help = "Drop the local development database and recreate it with sample data"

    def add_arguments(self, parser):
        """Allow skipping the confirmation prompt."""
        parser.add_argument("--no-input", action="store_true", help="do not ask for confirmation")

    def handle(self, *args, **options):
        """Check that the database is a local one, then rebuild it."""
        books = check_safe_to_reset()
        database = settings.DATABASES["default"]
        target = f"database {database['NAME']!r} on {database['HOST'] or 'the local socket'!r}"
        if not options["no_input"]:
            answer = input(f"This deletes everything in {target} ({books} books). Type 'yes' to continue: ")
            if answer != "yes":
                raise CommandError("Reset cancelled.")

        connection.close()
        call_command("reset_db", interactive=False, close_sessions=True, verbosity=0)
        call_command("migrate", verbosity=0)
        call_command("installwatson", verbosity=0)
        load_sample_data()
        get_user_model().objects.create_superuser("admin", password="admin")  # nosec B106
        self.stdout.write(self.style.SUCCESS(f"Recreated {target}. Log in as admin / admin."))
