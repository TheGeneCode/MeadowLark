"""Classify a stored failed-download error message into a short, user-facing reason label."""

import re
from typing import Final

OTHER: Final = "Other"

# Starts the failure text of a whole run, which quotes the video title.
RUN_ERROR_PREFIX: Final = "Error downloading"
# Starts yt-dlp's error for a video that did download; it can quote the file name.
_POSTPROCESSING_PREFIX: Final = "Postprocessing:"
# Starts the match_filter reason for a video skipped as known to be unavailable.
UNAVAILABLE_SKIP_PREFIX: Final = "Skipping unavailable video"

_MEMBERS_ONLY: Final = "Members only"
_PRIVATE: Final = "Private"
_REMOVED: Final = "Removed"
_UNAVAILABLE_LABELS: Final = frozenset({_MEMBERS_ONLY, _PRIVATE, _REMOVED})

# Order matters: first match wins. "Sign in to confirm your age" must hit Age-restricted
# before the generic sign-in/bot rule; "Video unavailable. This video is private" must hit
# Private before anything matching "unavailable".
_RULES: Final[tuple[tuple[str, re.Pattern[str]], ...]] = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        (_MEMBERS_ONLY, r"members[- ]only|channel'?s members|join this channel"),
        (_PRIVATE, r"\bprivate video\b|this video is private"),
        (
            _REMOVED,
            (
                r"removed by the uploader|has been removed|no longer available|"
                r"account associated with this video has been terminated|"
                r"violating youtube'?s"
            ),
        ),
        ("Copyright", r"copyright"),
        ("Age-restricted", r"confirm your age|age[- ]restricted|inappropriate for some users"),
        (
            "Region-blocked",
            r"in your country|geo[- ]?restrict|not available in your (?:location|region)",
        ),
        (
            "Sign-in / bot check",
            (
                r"not a bot|sign in to confirm|sign in to view|login required|use --cookies|"
                # The gated_warnings hint, and yt-dlp's raw warning it stands in for.
                r"sign-in required|asked to sign in"
            ),
        ),
        ("HTTP 403", r"\b403\b|page needs to be reloaded"),
        (
            "Network",
            (
                r"timed out|unable to download webpage|getaddrinfo|name resolution|"
                r"connection (?:reset|refused|aborted)|remote end closed|"
                r"http error 5\d\d|network is unreachable"
            ),
        ),
    )
)


def classify_failure(error: object) -> str:
    """
    Return a short label for why a download failed.

    Records come from a user-editable JSON file, so non-string input is tolerated.

    >>> classify_failure("Video unavailable. This video is private")
    'Private'
    >>> classify_failure("")
    ''
    """
    if not isinstance(error, str) or not error.strip():
        return ""
    for label, pattern in _RULES:
        if pattern.search(error):
            return label
    return OTHER


def is_unavailable_failure(error: object) -> bool:
    """
    Say whether a stored failure means the video is private, removed or members-only.

    Run-level text never counts: it quotes the title, so a 403 on a video called
    "My private video" would match and the video would then be skipped. A postprocessing
    error can quote the file name, and the video did download.

    >>> is_unavailable_failure("Video unavailable. This video is private")
    True
    >>> is_unavailable_failure("Error downloading 'My private video' (...): HTTP Error 403")
    False
    """
    if isinstance(error, str) and error.startswith((RUN_ERROR_PREFIX, _POSTPROCESSING_PREFIX)):
        return False
    return classify_failure(error) in _UNAVAILABLE_LABELS
