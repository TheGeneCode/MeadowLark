"""Classify a stored failed-download error message into a short, user-facing reason label."""

import re
from typing import Final

OTHER: Final = "Other"

# Order matters: first match wins. "Sign in to confirm your age" must hit Age-restricted
# before the generic sign-in/bot rule; "Video unavailable. This video is private" must hit
# Private before anything matching "unavailable".
_RULES: Final[tuple[tuple[str, re.Pattern[str]], ...]] = tuple(
    (label, re.compile(pattern, re.IGNORECASE))
    for label, pattern in (
        ("Members only", r"members[- ]only|channel'?s members|join this channel"),
        ("Private", r"\bprivate video\b|this video is private"),
        (
            "Removed",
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
