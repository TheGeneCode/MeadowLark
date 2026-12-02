"""Non-blocking dialog listing dropped videos held until SponsorBlock has segments."""

from .record_table_dialog import RecordTableDialog
from .release_status import format_release_at, parse_release_at


class HeldDownloadsDialog(RecordTableDialog):
    """Held videos, soonest-to-download first. Store mutation is owned by SponsorBlockHoldMixin."""

    WINDOW_TITLE = "SponsorBlock Holds"
    COLUMNS = ("Title", "Dropped At", "Downloads By", "Target")
    STRETCH_COLUMN = 0

    def _row_values(self, record: dict) -> tuple[str, ...]:
        return (
            record.get("title") or record.get("url", ""),
            (record.get("first_seen") or "")[:16],
            format_release_at(record.get("release_after")),
            record.get("source", ""),
        )

    def _sort_key(self, record: dict) -> tuple[int, float]:
        parsed = parse_release_at(record.get("release_after"))
        if parsed is None:
            return (1, 0.0)
        return (0, parsed.timestamp())

    def _tooltip(self, record: dict) -> str:
        return (
            f"{record.get('url', '')}\n"
            f"Last SponsorBlock check: {record.get('last_checked') or 'not yet'}"
        )

    def _count_text(self, count: int) -> str:
        return f"{count} video(s) held for SponsorBlock"
