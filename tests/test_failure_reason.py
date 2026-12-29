"""Tests for classify_failure."""

import pytest

from src.failure_reason import classify_failure, is_unavailable_failure


@pytest.mark.parametrize(
    ("error", "label"),
    [
        ("Video unavailable. This video is private", "Private"),
        (
            (
                "This video is available to this channel's members on level: Headphones On "
                "(or any higher level). Join this channel"
            ),
            "Members only",
        ),
        ("Video unavailable. This video has been removed by the uploader", "Removed"),
        (
            "Sign in to confirm your age. This video may be inappropriate for some users.",
            "Age-restricted",
        ),
        ("The uploader has not made this video available in your country", "Region-blocked"),
        ("Sign in to confirm you're not a bot", "Sign-in / bot check"),
        ("HTTP Error 403: Forbidden", "HTTP 403"),
        ("<urlopen error [Errno 11001] getaddrinfo failed>", "Network"),
        (
            "This video contains content from X, who has blocked it on copyright grounds",
            "Copyright",
        ),
        ("Requested format is not available", "Other"),
    ],
)
def test_classify_label_table(error: str, label: str) -> None:
    assert classify_failure(error) == label


@pytest.mark.parametrize("error", ["", "   ", None, 123, ["x"]])
def test_classify_blank_and_non_string(error: object) -> None:
    assert classify_failure(error) == ""


@pytest.mark.parametrize(
    ("error", "label"),
    [
        ("HTTP Error 503: Service Unavailable", "Network"),
        ("The read operation timed out", "Network"),
        ("Join this channel to get access. Sign in to confirm", "Members only"),
        ("Private video. Sign in if you've been granted access", "Private"),
        ("This video is no longer available due to a copyright claim", "Removed"),
        ("ERROR 4030 something", "Other"),
    ],
)
def test_classify_rule_priority_and_word_boundaries(error: str, label: str) -> None:
    assert classify_failure(error) == label


def test_postprocessing_error_quoting_a_private_title_is_not_unavailable() -> None:
    assert not is_unavailable_failure("Postprocessing: cannot open 'My private video.mp4'")
