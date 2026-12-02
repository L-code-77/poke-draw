#!/usr/bin/env python3
"""Shared cleanup for human-readable text scraped from 52poke."""

from __future__ import annotations

import re


HTML_COMMENT_PATTERN = re.compile(r"<!--.*?(?:-->|$)", re.DOTALL)
TEMPLATE_PATTERN = re.compile(r"\{\{([^{}]*)\}\}")

DISPLAY_TEXT_REPLACEMENTS = {
    "妖火紅狐": "妖火红狐",
}

TEMPLATE_KEEP_FIRST = {
    "tt",
    "tooltip",
}
TEMPLATE_KEEP_LAST = {
    "an",
    "game",
    "game2",
    "i",
    "item",
    "p",
    "type",
    "typelink",
    "wp",
    "wp2",
}
TEMPLATE_DROP = {
    "PAGENAME",
    "DISPLAYTITLE",
    "DEFAULTSORT",
    "color",
    "color2",
    "roundy",
    "roundytl",
    "roundytr",
    "roundybl",
    "roundybr",
}


def remove_html_comments(value: str) -> str:
    """Remove complete comments and dangling ``<!--`` fragments."""
    return HTML_COMMENT_PATTERN.sub("", value)


def apply_display_replacements(value: str) -> str:
    for source, replacement in DISPLAY_TEXT_REPLACEMENTS.items():
        value = value.replace(source, replacement)
    return value


def _split_template_arguments(value: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    brace_depth = 0
    link_depth = 0
    for index, character in enumerate(value):
        if value.startswith("{{", index):
            brace_depth += 1
        elif value.startswith("}}", index):
            brace_depth = max(0, brace_depth - 1)
        elif value.startswith("[[", index):
            link_depth += 1
        elif value.startswith("]]", index):
            link_depth = max(0, link_depth - 1)
        if character == "|" and brace_depth == 0 and link_depth == 0:
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(character)
    parts.append("".join(current).strip())
    return parts


def _render_template(match: re.Match[str]) -> str:
    parts = _split_template_arguments(match.group(1))
    if not parts:
        return ""
    name = parts[0].strip()
    arguments = [part for part in parts[1:] if part]
    normalized_name = name.replace("_", " ")
    if normalized_name in TEMPLATE_DROP:
        return ""
    if normalized_name.lower() in TEMPLATE_KEEP_FIRST:
        return arguments[0] if arguments else ""
    if normalized_name.lower() in TEMPLATE_KEEP_LAST:
        return arguments[-1] if arguments else ""
    if name.startswith(("sup", "sub")):
        return ""
    if name.upper() in {"SM", "XY", "BW", "DP", "AG", "GS", "RS", "SV"}:
        return ""
    return arguments[-1] if len(arguments) == 1 else ""


def render_inline_wikitext(value: str) -> str:
    """Resolve common inline templates without leaking template markup."""
    text = value
    for _ in range(20):
        updated = TEMPLATE_PATTERN.sub(_render_template, text)
        if updated == text:
            break
        text = updated
    return text


def remove_wikitext_tables(value: str) -> str:
    """Remove complete or unterminated MediaWiki table blocks."""
    kept: list[str] = []
    table_depth = 0
    for line in value.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("{|"):
            table_depth += 1
            continue
        if table_depth:
            if stripped.startswith("|}"):
                table_depth = max(0, table_depth - 1)
            continue
        kept.append(line)
    return "\n".join(kept)


def clean_scraped_text(value: str) -> str:
    """Convert scraped 52poke Wikitext into safe, readable display text."""
    text = remove_html_comments(str(value or ""))
    text = remove_wikitext_tables(text)
    text = re.sub(
        r"<ref[^>]*>.*?</ref>",
        "",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    text = re.sub(r"<ref[^>]*/>", "", text, flags=re.IGNORECASE)
    text = render_inline_wikitext(text)
    text = re.sub(
        r"\[\[(?:File|Image|文件|檔案|图像|圖像|Category|分类|分類):[^\]]*\]\]",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[https?://[^\s\]]+\s*([^\]]*)\]", r"\1", text)
    text = re.sub(r"\[https?://[^\]]+\]", "", text)
    text = re.sub(r"'{2,}", "", text)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("{|", "|}", "|", "!", "*", "#")):
            continue
        stripped = re.sub(r"^(?:class|style)=\"[^\"]*\"\s*", "", stripped)
        stripped = re.sub(r"\b(?:class|style)=\"[^\"]*\"", "", stripped)
        if stripped:
            lines.append(stripped)
    text = " ".join(lines)
    text = re.sub(r"[\u0000-\u0008\u000B\u000C\u000E-\u001F]", "", text)
    text = re.sub(r"\s+", " ", text)
    return apply_display_replacements(text).strip()


def clean_display_value(value: str) -> str:
    return clean_scraped_text(value)
