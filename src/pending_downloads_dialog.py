"""Non-blocking dialog for reviewing downloads parked until they become available."""

from .record_table_dialog import RecordTableDialog
from .release_status import format_release_at, parse_release_at


class PendingDownloadsDialog(RecordTableDialog):
    """
    Non-blocking dialog listing pending downloads.

    The dialog is deliberately dumb: it renders whatever records it is handed and
    emits intent signals. All store mutation is owned by MyWindow, which pushes
    refreshed record lists back via set_records(). Every action applies to all
    selected rows; a row without a usable URL is skipped and never blocks the rest.
    """

    WINDOW_TITLE = "Pending Downloads"
    COLUMNS = ("Available At", "Kind", "Type", "Title")
    STRETCH_COLUMN = 3

    def _sort_key(self, record: dict) -> tuple[int, float]:
        """Soonest release first; records with no known release time go last."""
        parsed = parse_release_at(record.get("release_at"))
        if parsed is None:
            return (1, 0.0)
        return (0, parsed.timestamp())

    def _row_values(self, record: dict) -> tuple[str, ...]:
        return (
            format_release_at(record.get("release_at")),
            record.get("kind", ""),
            record.get("source", ""),
            record.get("title", ""),
        )

    def _tooltip(self, record: dict) -> str:
        # The error string is the only place the user learns *why* nothing has
        # downloaded yet.
        return record.get("last_error") or record.get("url", "")

    def _count_text(self, count: int) -> str:
        return f"{count} pending download(s)"
