#!/usr/bin/env python3
"""Shared cleanup for human-readable text scraped from 52poke."""

from __future__ import annotations

import re


HTML_COMMENT_PATTERN = re.compile(r"<!--.*?(?:-->|$)", re.DOTALL)

DISPLAY_TEXT_REPLACEMENTS = {
    "妖火紅狐": "妖火红狐",
}


def remove_html_comments(value: str) -> str:
    """Remove complete comments and dangling ``<!--`` fragments."""
    return HTML_COMMENT_PATTERN.sub("", value)


def apply_display_replacements(value: str) -> str:
    for source, replacement in DISPLAY_TEXT_REPLACEMENTS.items():
        value = value.replace(source, replacement)
    return value


def clean_display_value(value: str) -> str:
    return apply_display_replacements(remove_html_comments(value))
