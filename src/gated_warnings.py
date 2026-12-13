"""
Track YouTube's gated-video warnings so a failure they explain is not retried and is labelled.

When YouTube gates a video (age restriction, account age verification, a sign-in
wall), yt-dlp strips the affected clients' formats and warns through
``params["logger"].warning`` as ``[youtube] <id>: This video is age-restricted; some
(or all) formats may be missing ...``. Since yt-dlp 2026.12.12 these are warnings, not
info lines. If no format survives, the run then fails with ``[youtube] <id>: Requested
format is not available``. Retrying at a lower resolution cannot help: every rung's
selector ends in an unconstrained catch-all, so "not available" means *no* format
survived, and re-extracting with the same auth state is gated the same way.

Only "Requested format is not available" is short-circuited. An HTTP 403 after a gated
warning may still be the per-format PO-token gating (yt-dlp #12482) that a lower rung
can dodge, so it keeps the normal descent.
"""

import re
from typing import Any, Final

# Most specific first: a video can trigger both the sign-in and the age warning, and the
# lowest index wins. The hint is prefixed to the failure text, so it survives the
# failed-download store's length cap and matches a failure_reason rule.
_GATED_RULES: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    (
        re.compile(r"age-restricted and YouTube is requiring account age-verification"),
        "Age-restricted: YouTube requires an age-verified account for this video.",
    ),
    (
        re.compile(r"This video is age-restricted"),
        "Age-restricted: YouTube requires sign-in cookies for this video.",
    ),
    (
        re.compile(r"player clients are being asked to sign in"),
        "Sign-in required: YouTube asked to sign in for this video.",
    ),
)

_WARNING_RE: Final = re.compile(r"\[youtube\]\s+(?P<vid>[\w-]+):\s+(?P<text>.+)", re.DOTALL)

# Lookahead, so the match ends exactly where a hint is spliced in.
_FORMAT_FAILURE_RE: Final = re.compile(
    r"\[[^\]\s]+\]\s+(?P<vid>[\w-]+):\s+(?=Requested format is not available)",
)


class GatedWarnings:
    """
    Per-run record of which video ids YouTube gated, fed by yt-dlp's warning lines.

    >>> gated = GatedWarnings()
    >>> gated.observe("[youtube] abc: This video is age-restricted; some formats ...")
    >>> gated.hint_for_failure("ERROR: [youtube] abc: Requested format is not available")
    'Age-restricted: YouTube requires sign-in cookies for this video.'
    >>> gated.hint_for_failure("ERROR: [youtube] xyz: Requested format is not available")
    """

    def __init__(self) -> None:
        """Start with no gated videos seen."""
        self._rule_by_vid: dict[str, int] = {}

    def observe(self, message: object) -> None:
        """Remember the video a gated warning names; ignore every other line."""
        match = _WARNING_RE.match(str(message).strip())
        if match is None:
            return
        text = match.group("text")
        for index, (pattern, _hint) in enumerate(_GATED_RULES):
            if pattern.search(text):
                vid = match.group("vid")
                self._rule_by_vid[vid] = min(index, self._rule_by_vid.get(vid, index))
                return

    def hint_for_failure(self, error: object) -> str | None:
        """Return the hint when *error* is a format-unavailable failure of a gated video."""
        match = _FORMAT_FAILURE_RE.search(str(error))
        if match is None:
            return None
        index = self._rule_by_vid.get(match.group("vid"))
        return None if index is None else _GATED_RULES[index][1]

    def annotate(self, error: object) -> str:
        """Splice the gated hint in front of the failure reason; other text is unchanged."""
        text = str(error)
        match = _FORMAT_FAILURE_RE.search(text)
        hint = self.hint_for_failure(text)
        if match is None or hint is None:
            return text
        return f"{text[: match.end()]}{hint} {text[match.end() :]}"

    def attach(self, options: dict) -> dict:
        """
        Return a copy of *options* whose logger feeds this tracker; *options* is not touched.

        Without a logger yt-dlp prints warnings to stderr, where they cannot be seen, so
        the options come back unchanged.
        """
        inner = options.get("logger")
        if inner is None:
            return options
        return {**options, "logger": GatedWarningLogger(inner, self)}


class GatedWarningLogger:
    """
    yt-dlp logger proxy that feeds warnings to a GatedWarnings and annotates error lines.

    The hint goes into the ERROR line itself, so every consumer downstream (the status
    line, ``ErrorCapturingLogger``'s per-entry failure records) sees it. Everything else
    is delegated to the wrapped logger untouched.
    """

    def __init__(self, inner: Any, gated: GatedWarnings) -> None:  # noqa: ANN401 - duck-typed logger
        """Wrap *inner*, reporting to *gated*."""
        self._inner = inner
        self._gated = gated

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401 - delegates to arbitrary logger attrs
        """Delegate debug and any other logger method to the wrapped logger."""
        return getattr(self._inner, name)

    def warning(self, msg: str) -> None:
        """Record a gated warning, then log it as usual."""
        self._gated.observe(msg)
        self._inner.warning(msg)

    def error(self, msg: str) -> None:
        """Log the error line, with the gated hint spliced in when one applies."""
        self._inner.error(self._gated.annotate(msg))
