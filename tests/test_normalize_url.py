"""Tests for URL cleaning and validation (no network needed)."""

import pytest

from checker import InvalidURLError, normalize_url


@pytest.mark.parametrize(
    "raw",
    [
        "google.com",
        "google.com   ",
        "   google.com",
        "\tgoogle.com\n",
        "google.com ",        # non-breaking space
        "google.com​",        # zero-width space (common when copy-pasting)
        "﻿google.com",        # byte-order mark
        '"google.com"',
        '"google.com',             # unclosed quote
        " 'google.com ' ",
        "“google.com”",  # curly quotes
        "<https://google.com>",
    ],
)
def test_surrounding_junk_is_trimmed(raw):
    assert normalize_url(raw) == "https://google.com"


def test_parentheses_inside_url_are_kept():
    url = "en.wikipedia.org/wiki/Python_(language)"
    assert normalize_url(url) == "https://" + url


def test_scheme_is_kept():
    assert normalize_url(" http://example.com/path ") == "http://example.com/path"


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("", "Please enter a URL."),
        ("   ", "Please enter a URL."),
        ("hello", "'hello' is not a valid website address"),
        ("hello  ", "'hello' is not a valid website address"),
        ("goo gle.com", "URLs can't contain spaces."),
        ("ftp://example.com", "Only http:// and https://"),
    ],
)
def test_invalid_input(raw, message):
    with pytest.raises(InvalidURLError, match=message.replace(".", r"\.").replace("/", "/")):
        normalize_url(raw)
