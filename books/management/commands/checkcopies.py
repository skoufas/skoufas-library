"""List imported books whose number of copies looks wrong, with links to correct them in the admin."""

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Prefetch
from django.db.models import QuerySet
from django.urls import reverse

from books.models import BookEntry
from books.models import DbfEntry
from books.models import DbfEntryRow

# Fields of the original card where the number of copies was written
CARD_COPIES_CODES = (17, 18, 30)


def default_site_url() -> str:
    """Guess the address of the site from the first full host name it is served under."""
    for host in settings.ALLOWED_HOSTS:
        if host and not host.startswith((".", "*")) and host not in ("localhost", "127.0.0.1", "[::1]"):
            return f"https://{host}"
    return "http://localhost:8000"


def imported_books() -> QuerySet[BookEntry]:
    """Return the books that came from the DBF import and have a number of copies."""
    rows = DbfEntryRow.objects.filter(code__in=CARD_COPIES_CODES).exclude(value="").order_by("code")
    cards = DbfEntry.objects.order_by("dbf_sequence").prefetch_related(Prefetch("dbfentryrow_set", queryset=rows))
    return (
        BookEntry.objects.filter(copies__isnull=False, dbfentry__isnull=False)
        .distinct()
        .order_by("pk")
        .prefetch_related("entrynumber_set", Prefetch("dbfentry_set", queryset=cards))
    )


def count_before_import_bug(total: int | None, entry_copies: list[int]) -> int | None:
    """Return the number of copies on the card if the import raised the total, otherwise None.

    The import stored the number from the card as the total, gave the same number to every entry number, and then
    added it to the total once more for each of them.
    """
    if len(set(entry_copies)) != 1:
        return None
    card_copies = entry_copies[0]
    if card_copies > 1 and total == card_copies * (1 + len(entry_copies)):
        return card_copies
    return None


class Command(BaseCommand):
    """List imported books whose number of copies looks wrong. Changes nothing."""

    help = "List imported books whose number of copies looks wrong, with links to the admin. Changes nothing."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--site-url",
            default=default_site_url(),
            metavar="URL",
            help="Address of the site, used for the links (default: %(default)s)",
        )

    def _print_book(self, book: BookEntry, site_url: str, card_copies: int | None) -> None:
        """Print one book, what is stored for it and what its card says."""
        numbers = ", ".join(f"{entry.entry_number} ({entry.copies or 0})" for entry in book.entrynumber_set.all())
        likely = f", probably {card_copies}" if card_copies else ""
        self.stdout.write(f"\n{book.title}")
        self.stdout.write(f"  {site_url}{reverse('admin:books_bookentry_change', args=[book.pk])}")
        self.stdout.write(f"  Total copies: {book.copies}{likely}")
        self.stdout.write(f"  Entry numbers (copies): {numbers or 'none'}")
        for card in book.dbfentry_set.all():
            text = " | ".join(row.value for row in card.dbfentryrow_set.all())
            self.stdout.write(f"  Card {card.dbf_sequence}: {text or '-'}")

    def handle(self, *args: Any, **options: Any) -> None:
        """Sort the books into those the import got wrong and those that need a closer look."""
        site_url = options["site_url"].rstrip("/")
        raised = []
        unclear = []
        for book in imported_books():
            entry_copies = [entry.copies or 0 for entry in book.entrynumber_set.all()]
            card_copies = count_before_import_bug(book.copies, entry_copies)
            if card_copies:
                raised.append((book, card_copies))
            elif book.copies != sum(entry_copies):
                unclear.append((book, None))

        for heading, books in (
            ("Total raised by the import", raised),
            ("Total differs from the entry numbers, check by hand", unclear),
        ):
            self.stdout.write(self.style.MIGRATE_HEADING(f"\n{heading}: {len(books)}"))
            for book, card_copies in books:
                self._print_book(book, site_url, card_copies)

        self.stdout.write(
            f"\nRaised by the import: {len(raised)}, to check by hand: {len(unclear)}. Nothing was changed."
        )
