#!/usr/bin/env python3
"""Build structured Pokemon data from 52poke wikitext.

The crawler uses the public MediaWiki query endpoint, not the parse endpoint
that requires authentication for page text. It supports offline imports,
incremental batched crawling, and a local wikitext cache.
"""

from __future__ import annotations

import argparse
import gzip
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from scripts.text_cleanup import (
    clean_display_value,
    clean_scraped_text,
    remove_html_comments,
    remove_wikitext_tables,
)


SCHEMA_VERSION = 1
SOURCE_SITE = "52poke"
SOURCE_URL = "https://wiki.52poke.com"
DEFAULT_API_URL = f"{SOURCE_URL}/api.php"
DEFAULT_USER_AGENT = "poke-draw-data-importer/1.0 (+local research project)"

GENERATIONS = {
    "一": (1, "关都", "kanto"),
    "二": (2, "城都", "johto"),
    "三": (3, "丰缘", "hoenn"),
    "四": (4, "神奥", "sinnoh"),
    "五": (5, "合众", "unova"),
    "六": (6, "卡洛斯", "kalos"),
    "七": (7, "阿罗拉", "alola"),
    "八": (8, "伽勒尔", "galar"),
    "九": (9, "帕底亚", "paldea"),
}

TYPE_IDS = {
    "一般": "normal",
    "火": "fire",
    "水": "water",
    "草": "grass",
    "电": "electric",
    "電": "electric",
    "冰": "ice",
    "格斗": "fighting",
    "格鬥": "fighting",
    "毒": "poison",
    "地面": "ground",
    "飞行": "flying",
    "飛行": "flying",
    "超能力": "psychic",
    "虫": "bug",
    "蟲": "bug",
    "岩石": "rock",
    "幽灵": "ghost",
    "幽靈": "ghost",
    "龙": "dragon",
    "龍": "dragon",
    "恶": "dark",
    "惡": "dark",
    "钢": "steel",
    "鋼": "steel",
    "妖精": "fairy",
}

TAG_MAP = {
    "初": ("最初的伙伴", "starter"),
    "传": ("传说的宝可梦", "legendary"),
    "傳": ("传说的宝可梦", "legendary"),
    "幻": ("幻之宝可梦", "mythical"),
    "地": ("地区形态", "regional-form"),
    "超": ("超级进化", "mega-evolution"),
    "巨": ("超极巨化", "gigantamax"),
    "极": ("超极巨化", "gigantamax"),
    "極": ("超极巨化", "gigantamax"),
    "究": ("究极异兽", "ultra-beast"),
    "悖": ("悖谬宝可梦", "paradox"),
    "準": ("大器晚成", "pseudo-legendary"),
    "准": ("大器晚成", "pseudo-legendary"),
    "石": ("化石复原", "fossil"),
    "Z": ("专属Z招式", "exclusive-z-move"),
    "鼠": ("脸颊上有电囊", "electric-cheek-pouch"),
}

FORM_MAP = {
    "阿罗拉": ("alola", "阿罗拉", "alola"),
    "伽勒尔": ("galar", "伽勒尔", "galar"),
    "洗翠": ("hisui", "洗翠", "hisui"),
    "帕底亚": ("paldea", "帕底亚", "paldea"),
    "帕底亞": ("paldea", "帕底亚", "paldea"),
    "斗战种": ("combat-breed", "帕底亚", "paldea"),
    "斗戰種": ("combat-breed", "帕底亚", "paldea"),
    "火炽种": ("blaze-breed", "帕底亚", "paldea"),
    "火熾種": ("blaze-breed", "帕底亚", "paldea"),
    "水澜种": ("aqua-breed", "帕底亚", "paldea"),
    "水瀾種": ("aqua-breed", "帕底亚", "paldea"),
}

PAGE_TITLE_ALIASES = {
    "保母曼波": "保姆曼波",
    "穿著熊": "穿着熊",
}

STAT_KEYS = {
    "HP": ("hp", "HP"),
    "攻击": ("attack", "攻击"),
    "攻擊": ("attack", "攻击"),
    "防御": ("defense", "防御"),
    "防禦": ("defense", "防御"),
    "特攻": ("specialAttack", "特攻"),
    "特防": ("specialDefense", "特防"),
    "速度": ("speed", "速度"),
    "特殊": ("special", "特殊"),
}

ABILITY_KEYS = {
    "ability1": ("first", "第一特性"),
    "ability2": ("second", "第二特性"),
    "abilityd": ("hidden", "隐藏特性"),
    "abilityh": ("hidden", "隐藏特性"),
}

GENERATION_RE = re.compile(
    r"(?m)^==[^\S\r\n]*第([一二三四五六七八九])世代宝可梦[^\S\r\n]*==[^\S\r\n]*$"
)
INFOBOX_NAMES = (
    "寶可夢信息框/形態",
    "寶可夢信息框/形态",
    "宝可梦信息框/形态",
    "宝可梦信息框/形態",
    "寶可夢信息框",
    "宝可梦信息框",
)
STAT_TEMPLATE_NAMES = ("种族值", "種族值")
FLAVOR_TEMPLATE_NAMES = ("图鉴", "圖鑑")
EVOLUTION_TEMPLATE_NAMES = ("进化框", "進化框")
EVENT_TEMPLATE_NAMES = (
    "活动赠送列表/header",
    "活动赠送列表/footer",
    "活动赠送列表/main",
    "活动获得/header",
    "活动获得/footer",
    "活动获得/main",
)
EVENT_PAGE_TEMPLATE_NAMES = (
    "活动赠送宝可梦/Champ",
    "活動贈送寶可夢/Champ",
    "活动赠送宝可梦",
    "活動贈送寶可夢",
)

CHAMPIONS_STAT_KEYS = {
    "STHP": "hp",
    "STAtk": "attack",
    "STDef": "defense",
    "STSpA": "spAttack",
    "STSpD": "spDefense",
    "STSp": "speed",
}

CHAMPIONS_MOVE_TYPES = {
    "物理": "physical",
    "特殊": "special",
    "变化": "status",
    "變化": "status",
}

EVENT_IV_KEYS = {
    "IVHP": "hp",
    "IVAtk": "attack",
    "IVDef": "defense",
    "IVSpA": "specialAttack",
    "IVSpD": "specialDefense",
    "IVSp": "speed",
}

EVENT_EV_KEYS = {
    "EVHP": "hp",
    "EVAtk": "attack",
    "EVDef": "defense",
    "EVSpA": "specialAttack",
    "EVSpD": "specialDefense",
    "EVSp": "speed",
}

EVENT_GO_KEYS = {
    "GOHP": "hp",
    "GOAtk": "attack",
    "GODef": "defense",
    "GOSpA": "specialAttack",
    "GOSpD": "specialDefense",
    "GOSp": "speed",
}

EVENT_EFFORT_LEVEL_KEYS = {
    "ELHP": "hp",
    "ELAtk": "attack",
    "ELDef": "defense",
    "ELSpA": "specialAttack",
    "ELSpD": "specialDefense",
    "ELSp": "speed",
}

GENDER_VALUES = {
    "m": "male",
    "male": "male",
    "♂": "male",
    "f": "female",
    "female": "female",
    "♀": "female",
    "both": "genderless",
}


class ScrapeError(RuntimeError):
    """Raised when source data cannot be fetched or parsed safely."""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    raise ScrapeError(f"Unable to decode source file: {path}")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_wikitext_cache(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".gz":
        with gzip.open(path, "wt", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        return
    path.write_text(content, encoding="utf-8")


def read_wikitext_cache(path: Path) -> str:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return handle.read()
    return path.read_text(encoding="utf-8")


def clean_value(value: str) -> str:
    return clean_display_value(value).replace("\u200e", "").strip()


def slugify(value: str) -> str:
    value = value.strip()
    value = value.replace("♀", " female ").replace("♂", " male ")
    value = value.replace("&", " and ")
    value = value.replace("'", "")
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-") or "unknown"


def split_top_level(text: str, delimiter: str) -> list[str]:
    """Split on a delimiter while ignoring template and wiki-link nesting."""
    parts: list[str] = []
    start = 0
    curly_depth = 0
    square_depth = 0
    index = 0
    while index < len(text):
        if text.startswith("{{", index):
            curly_depth += 1
            index += 2
            continue
        if text.startswith("}}", index):
            curly_depth = max(0, curly_depth - 1)
            index += 2
            continue
        if text.startswith("[[", index):
            square_depth += 1
            index += 2
            continue
        if text.startswith("]]", index):
            square_depth = max(0, square_depth - 1)
            index += 2
            continue
        if text[index] == delimiter and curly_depth == 0 and square_depth == 0:
            parts.append(text[start:index])
            start = index + 1
        index += 1
    parts.append(text[start:])
    return parts


def split_top_level_once(text: str, delimiter: str) -> tuple[str, str] | None:
    parts = split_top_level(text, delimiter)
    if len(parts) < 2:
        return None
    return parts[0], delimiter.join(parts[1:])


def find_template_calls(
    text: str,
    template_names: Iterable[str],
) -> list[tuple[int, int, str, str]]:
    """Return (start, end, template_name, body) for nested-safe template calls."""
    names = sorted(template_names, key=len, reverse=True)
    pattern = re.compile(
        r"\{\{\s*(" + "|".join(re.escape(name) for name in names) + r")(?=\s*[|}\s])"
    )
    calls: list[tuple[int, int, str, str]] = []
    for match in pattern.finditer(text):
        start = match.start()
        index = start + 2
        depth = 1
        while index < len(text) and depth > 0:
            if text.startswith("{{", index):
                depth += 1
                index += 2
            elif text.startswith("}}", index):
                depth -= 1
                if depth == 0:
                    break
                index += 2
            else:
                index += 1
        if depth != 0:
            raise ScrapeError(f"Unclosed template {match.group(1)} at offset {start}")
        end = index + 2
        inner = text[start + 2 : end - 2]
        separator = inner.find("|")
        if separator == -1:
            body = ""
        else:
            body = inner[separator + 1 :]
        calls.append((start, end, match.group(1), body))
    return calls


def parse_template_body(
    body: str,
) -> tuple[list[str], dict[str, str]]:
    positional: list[str] = []
    named: dict[str, str] = {}
    for segment in split_top_level(body, "|"):
        segment = segment.strip()
        if not segment:
            continue
        pair = split_top_level_once(segment, "=")
        if pair is None:
            positional.append(clean_value(segment))
            continue
        raw_key, raw_value = pair
        key = clean_value(raw_key)
        if not key or any(char.isspace() for char in key):
            positional.append(clean_value(segment))
            continue
        named[key] = clean_value(raw_value)
    return positional, named


def parse_type_names(values: Iterable[str]) -> tuple[list[str], list[str], list[str]]:
    ids: list[str] = []
    names: list[str] = []
    unknown: list[str] = []
    for value in values:
        value = clean_value(value)
        if not value:
            continue
        type_id = TYPE_IDS.get(value)
        if type_id is None:
            unknown.append(value)
            type_id = f"unknown-{slugify(value)}"
        if type_id not in ids:
            ids.append(type_id)
            names.append(value)
    return ids, names, unknown


def form_metadata(form_name: str) -> tuple[str, str | None, str | None]:
    form_name = clean_value(form_name)
    if not form_name or form_name in {"默认", "默認", "一般形态", "一般形態"}:
        return "default", None, None
    mapped = FORM_MAP.get(form_name)
    if mapped:
        return mapped
    return slugify(form_name), form_name, slugify(form_name)


def parse_species_index(text: str, source_name: str) -> dict[str, Any]:
    headings = [
        (match.start(), *GENERATIONS[match.group(1)])
        for match in GENERATION_RE.finditer(text)
    ]
    calls = find_template_calls(text, ["Rdexn"])
    if not calls:
        raise ScrapeError("No Rdexn entries found in the national Pokedex source")

    records: list[dict[str, Any]] = []
    heading_index = 0
    current_generation = 1
    current_region = "关都"
    current_region_id = "kanto"
    unknown_types: set[str] = set()
    unknown_tags: set[str] = set()
    warnings: list[str] = []

    for order, (start, _end, _name, body) in enumerate(calls, start=1):
        while heading_index < len(headings) and headings[heading_index][0] < start:
            _, current_generation, current_region, current_region_id = headings[heading_index]
            heading_index += 1

        positional, named = parse_template_body(body)
        if len(positional) < 4:
            raise ScrapeError(f"Rdexn entry {order} has fewer than four positional fields")

        national_dex = int(positional[0])
        zh_name = clean_value(positional[1])
        ja_name = clean_value(positional[2])
        en_name = clean_value(positional[3])
        type_values = positional[4:] if len(positional) > 4 else []
        type_ids, type_names, unknown = parse_type_names(type_values)
        unknown_types.update(unknown)

        base_species_id = slugify(en_name)
        raw_form = clean_value(named.get("形态") or named.get("形態") or "默认")
        form_code, form_region, form_region_id = form_metadata(raw_form)
        species_id = (
            base_species_id
            if form_code == "default"
            else f"{base_species_id}-{form_code}"
        )

        tag_codes: list[str] = []
        tags: list[str] = []
        raw_filter = clean_value(named.get("filter", ""))
        for code in raw_filter.split(":"):
            code = code.strip()
            if not code:
                continue
            mapped = TAG_MAP.get(code)
            if mapped is None:
                unknown_tags.add(code)
                tag_code = f"unknown-{slugify(code)}"
                tag_name = code
            else:
                tag_name, tag_code = mapped
            if tag_code not in tag_codes:
                tag_codes.append(tag_code)
                tags.append(tag_name)

        note = clean_value(named.get("註", ""))
        record = {
            "nationalDex": national_dex,
            "speciesId": species_id,
            "baseSpeciesId": base_species_id,
            "formCode": form_code,
            "form": raw_form,
            "isDefaultForm": form_code == "default",
            "names": {
                "zh": zh_name,
                "ja": ja_name,
                "en": en_name,
            },
            "types": type_ids,
            "typeNames": type_names,
            "generation": current_generation,
            "primaryRegion": current_region,
            "primaryRegionId": current_region_id,
            "formRegion": form_region,
            "formRegionId": form_region_id,
            "tags": tags,
            "tagCodes": tag_codes,
            "note": note or None,
            "sortOrder": order,
            "source": {
                "site": SOURCE_SITE,
                "page": "宝可梦列表（按全国图鉴编号）",
                "sourceName": source_name,
            },
        }
        records.append(record)

    species_ids = [record["speciesId"] for record in records]
    duplicate_ids = sorted(
        species_id for species_id, count in Counter(species_ids).items() if count > 1
    )
    if duplicate_ids:
        raise ScrapeError(f"Duplicate species IDs generated: {', '.join(duplicate_ids)}")

    dex_numbers = {record["nationalDex"] for record in records}
    expected_dex = set(range(1, max(dex_numbers) + 1))
    missing_dex = sorted(expected_dex - dex_numbers)
    if missing_dex:
        warnings.append(f"Missing national Dex numbers: {missing_dex[:20]}")

    generation_counts = Counter(record["generation"] for record in records)
    tag_counts = Counter(
        tag for record in records for tag in record.get("tagCodes", [])
    )
    type_counts = Counter(
        type_id for record in records for type_id in record.get("types", [])
    )
    form_counts = Counter(
        record["formCode"] for record in records if not record["isDefaultForm"]
    )

    if unknown_types:
        warnings.append(f"Unknown type labels: {sorted(unknown_types)}")
    if unknown_tags:
        warnings.append(f"Unknown tag labels: {sorted(unknown_tags)}")

    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": utc_now(),
        "source": {
            "site": SOURCE_SITE,
            "url": f"{SOURCE_URL}/wiki/宝可梦列表（按全国图鉴编号）",
            "sourceName": source_name,
        },
        "counts": {
            "records": len(records),
            "baseSpecies": len(dex_numbers),
            "forms": len(records) - len(dex_numbers),
            "generations": {
                str(generation): generation_counts.get(generation, 0)
                for generation in range(1, 10)
            },
            "tags": dict(sorted(tag_counts.items())),
            "types": dict(sorted(type_counts.items())),
            "formCodes": dict(sorted(form_counts.items())),
        },
        "warnings": warnings,
        "species": records,
    }


def clean_wiki_text(value: str) -> str:
    value = html.unescape(value)
    value = remove_html_comments(value)
    value = value.replace("{{!}}", "|")
    value = re.sub(r"<ref[^>]*>.*?</ref>", "", value, flags=re.DOTALL | re.IGNORECASE)
    value = re.sub(r"<ref[^>]*/>", "", value, flags=re.IGNORECASE)
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.IGNORECASE)
    value = re.sub(r"<[^>]+>", "", value)
    value = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", value)
    value = re.sub(r"\[\[([^\]]+)\]\]", r"\1", value)
    value = re.sub(r"'{2,}", "", value)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return clean_scraped_text(value)


def render_wiki_value(value: str) -> str:
    """Render common inline templates while preserving useful label text."""
    text = value.replace("{{!}}", "|")
    innermost = re.compile(r"\{\{([^{}]*)\}\}")
    for _ in range(20):
        match = innermost.search(text)
        if match is None:
            break
        parts = [part.strip() for part in split_top_level(match.group(1), "|")]
        name = parts[0] if parts else ""
        args = parts[1:] if len(parts) > 1 else []
        if name == "tt":
            replacement = args[0] if args else ""
        elif name in {"type", "typelink"}:
            replacement = args[-1] if args else ""
        elif name in {"male"}:
            replacement = "雄性"
        elif name in {"female"}:
            replacement = "雌性"
        elif name in {"gender unknown", "unknown"}:
            replacement = "未知性别"
        elif name in {"a", "m", "i"}:
            replacement = args[0] if args else ""
        elif name in {"DL", "wp"}:
            replacement = args[-1] if args else ""
        elif name.startswith("GameIcon"):
            replacement = args[-1] if args else ""
        elif args:
            replacement = args[-1]
        else:
            replacement = name
        text = text[: match.start()] + replacement + text[match.end() :]
    return clean_wiki_text(text)


def extract_language_variant(value: str, language: str) -> str | None:
    marker = f"{language}:"
    marker_index = value.find(marker)
    if marker_index == -1:
        return None
    start = marker_index + len(marker)
    remaining = value[start:]
    end_candidates = [
        index
        for token in (";zh-hans:", ";zh-hant:", "}-")
        if (index := remaining.find(token)) >= 0
    ]
    end = min(end_candidates) if end_candidates else len(remaining)
    return clean_wiki_text(remaining[:end])


def parse_number(value: str | None) -> int | float | None:
    if value is None:
        return None
    match = re.search(r"-?\d+(?:,\d{3})*(?:\.\d+)?", value)
    if not match:
        return None
    cleaned = match.group(0).replace(",", "")
    number = float(cleaned)
    return int(number) if number.is_integer() else number


def first_template(text: str, names: Iterable[str]) -> tuple[str, dict[str, str]] | None:
    calls = find_template_calls(text, names)
    if not calls:
        return None
    _, _, template_name, body = calls[0]
    _, named = parse_template_body(body)
    return template_name, named


def extract_section_paragraph(text: str, heading: str) -> str | None:
    pattern = re.compile(
        rf"(?ms)^==[^\S\r\n]*{re.escape(heading)}[^\S\r\n]*==[^\S\r\n]*\n"
        rf"(.*?)(?=^==[^=]|\Z)"
    )
    match = pattern.search(text)
    if not match:
        return None
    body = remove_wikitext_tables(match.group(1))
    for block in re.split(r"\n\s*\n", body):
        block = block.strip()
        if not block or block.startswith(("{|", "{{", "|", "!", "*", "[[File:", "[[文件:")):
            continue
        cleaned = clean_wiki_text(block)
        if cleaned:
            return cleaned
    return None


def parse_abilities(named: dict[str, str]) -> list[dict[str, str]]:
    abilities: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for key, (slot, slot_name) in ABILITY_KEYS.items():
        name = clean_value(named.get(key, ""))
        if not name:
            continue
        marker = (name, slot)
        if marker in seen:
            continue
        seen.add(marker)
        abilities.append({"name": name, "slot": slot, "slotName": slot_name})
    return abilities


def parse_base_stats(named: dict[str, str]) -> dict[str, Any]:
    stats: dict[str, int] = {}
    labels: dict[str, str] = {}
    for raw_key, (field, label) in STAT_KEYS.items():
        value = parse_number(named.get(raw_key))
        if isinstance(value, int):
            stats[field] = value
            labels[field] = label
    if "special" in stats and (
        "specialAttack" in stats or "specialDefense" in stats
    ):
        stats.pop("special", None)
        labels.pop("special", None)
    total = sum(stats.values())
    return {"values": stats, "labels": labels, "total": total or None}


def parse_flavor_texts(text: str) -> list[dict[str, Any]]:
    calls = find_template_calls(text, FLAVOR_TEMPLATE_NAMES)
    if not calls:
        return []
    _, _, _, body = calls[0]
    _, named = parse_template_body(body)
    flavors: list[dict[str, Any]] = []
    for key, raw_value in named.items():
        if not key.lower().endswith("dex"):
            continue
        zh_hans = extract_language_variant(raw_value, "zh-hans")
        zh_hant = extract_language_variant(raw_value, "zh-hant")
        plain = clean_wiki_text(
            re.sub(r"-\{.*?\}-", "", raw_value, flags=re.DOTALL)
            if raw_value.startswith("-{")
            else raw_value
        )
        text_value = zh_hans or plain
        if not text_value:
            continue
        flavors.append(
            {
                "sourceCode": key,
                "text": {
                    "zhHans": zh_hans,
                    "zhHant": zh_hant,
                    "plain": plain or None,
                },
            }
        )
    return flavors


def parse_artworks(text: str, national_dex: int) -> list[str]:
    filenames = re.findall(r"\[\[File:([^|\]]+)", text, flags=re.IGNORECASE)
    prefix = f"{national_dex:03d}"
    candidates = []
    for filename in filenames:
        filename = clean_value(filename)
        if filename.startswith(prefix) and filename not in candidates:
            candidates.append(filename)
    return candidates


def parse_evolution(text: str) -> dict[str, Any] | None:
    template = first_template(text, EVOLUTION_TEMPLATE_NAMES)
    if template is None:
        return None
    _, named = template
    stages: list[dict[str, Any]] = []
    for stage in range(1, 10):
        name = clean_value(named.get(f"name{stage}", ""))
        if not name:
            continue
        type_ids, type_names, _ = parse_type_names(
            [named.get(f"type1-{stage}", ""), named.get(f"type2-{stage}", "")]
        )
        stage_data = {
            "stage": stage,
            "name": name,
            "sprite": clean_value(named.get(f"sprite{stage}", "")) or None,
            "types": type_ids,
            "typeNames": type_names,
            "evolutionMethod": None,
        }
        if stage > 1:
            source_stage = stage - 1
            stage_data["evolutionMethod"] = {
                "type": clean_value(named.get(f"evotype{source_stage}", "")) or None,
                "level": parse_number(named.get(f"level{source_stage}")),
                "item": clean_value(named.get(f"item{source_stage}", "")) or None,
                "condition": (
                    clean_value(named.get(f"condition{source_stage}", "")) or None
                ),
            }
        stages.append(stage_data)
    if not stages:
        return None
    return {
        "family": clean_value(named.get("family", "")) or None,
        "stages": stages,
    }


def parse_event_distributions(text: str, species_id: str) -> list[dict[str, Any]]:
    calls = find_template_calls(text, EVENT_TEMPLATE_NAMES)
    if not calls:
        return []

    events: list[dict[str, Any]] = []
    context: list[str] = []
    for _start, _end, template_name, body in calls:
        positional, _named = parse_template_body(body)
        rendered_fields = [render_wiki_value(field) for field in positional]

        if template_name.endswith("/header"):
            context = [field for field in rendered_fields if field]
            continue
        if template_name.endswith("/footer"):
            context = []
            continue
        if not template_name.endswith("/main"):
            continue

        kind = (
            "gift"
            if template_name.startswith("活动赠送列表")
            else "event-encounter"
        )
        fields = rendered_fields
        if kind == "gift":
            title = fields[0] if fields else ""
            level_text = fields[1] if len(fields) > 1 else ""
            original_trainer = fields[2] if len(fields) > 2 else ""
            games_text = fields[3] if len(fields) > 3 else ""
            region = fields[4] if len(fields) > 4 else ""
            period = fields[5] if len(fields) > 5 else ""
            details = fields[6] if len(fields) > 6 else ""
        else:
            title = fields[1] if len(fields) > 1 else ""
            level_text = ""
            original_trainer = ""
            games_text = fields[0] if fields else ""
            region = ""
            period = fields[3] if len(fields) > 3 else ""
            details = fields[4] if len(fields) > 4 else ""

        event = {
            "eventId": f"{species_id}-{kind}-{len(events) + 1:03d}",
            "kind": kind,
            "kindName": "活动赠送" if kind == "gift" else "活动遭遇",
            "title": title or None,
            "levelText": level_text or None,
            "originalTrainer": original_trainer or None,
            "games": games_text or None,
            "region": region or None,
            "period": period or None,
            "details": details or None,
            "contextLabels": list(context),
            "fields": fields,
            "cardPoolTags": [
                "event-distribution",
                "event-gift" if kind == "gift" else "event-encounter",
            ],
        }
        events.append(event)
    return events


def parse_named_stat_values(
    named: dict[str, str],
    keys: dict[str, str],
) -> dict[str, Any] | None:
    values: dict[str, int] = {}
    missing: list[str] = []
    for source_key, stat_key in keys.items():
        value = parse_number(named.get(source_key))
        if isinstance(value, int):
            values[stat_key] = value
        else:
            missing.append(source_key)
    if not values:
        return None
    return {
        "complete": not missing,
        "values": values,
        "missingFields": missing,
    }


def parse_event_page(
    text: str,
    source_name: str,
    index_by_dex: dict[int, dict[str, Any]],
    source_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    calls = find_template_calls(text, EVENT_PAGE_TEMPLATE_NAMES)
    if not calls:
        raise ScrapeError("Event distribution template not found")

    _start, _end, template_name, body = calls[0]
    _positional, named = parse_template_body(body)
    national_dex = parse_number(named.get("ndex"))
    if not isinstance(national_dex, int):
        raise ScrapeError("Event distribution page has no national Dex number")

    index_record = index_by_dex.get(national_dex)
    if index_record is None:
        raise ScrapeError(f"No species index record for national Dex {national_dex}")

    page_title_match = re.search(r"'''(.+?)'''", text)
    page_title = (
        clean_value(page_title_match.group(1))
        if page_title_match
        else clean_value(named.get("pokemon", ""))
    )
    if not page_title:
        raise ScrapeError("Event distribution page has no title")

    type_values = [named.get("type1", ""), named.get("type2", "")]
    type_ids, type_names, unknown_types = parse_type_names(type_values)
    if not type_ids:
        type_ids = list(index_record["types"])
        type_names = list(index_record["typeNames"])

    stat_values: dict[str, int] = {}
    for source_key, stat_key in CHAMPIONS_STAT_KEYS.items():
        value = parse_number(named.get(source_key))
        if isinstance(value, int):
            stat_values[stat_key] = value
    fixed_stats = None
    if len(stat_values) == len(CHAMPIONS_STAT_KEYS):
        fixed_stats = {
            "system": "champions-training-points",
            "maxPerStat": 32,
            "total": sum(stat_values.values()),
            "values": stat_values,
        }

    iv_group = parse_named_stat_values(named, EVENT_IV_KEYS)
    ev_group = parse_named_stat_values(named, EVENT_EV_KEYS)
    go_stat_group = parse_named_stat_values(named, EVENT_GO_KEYS)
    effort_level_group = parse_named_stat_values(
        named,
        EVENT_EFFORT_LEVEL_KEYS,
    )
    fixed_ivs = (
        iv_group["values"]
        if iv_group and iv_group["complete"]
        else None
    )
    fixed_evs = (
        ev_group["values"]
        if ev_group and ev_group["complete"]
        else None
    )

    moves: list[dict[str, Any]] = []
    for index in range(1, 5):
        move_name = clean_value(named.get(f"move{index}", ""))
        if not move_name:
            continue
        raw_move_type = clean_value(named.get(f"move{index}type", ""))
        move_type_id, move_type_name, _unknown = parse_type_names([raw_move_type])
        raw_category = clean_value(named.get(f"move{index}cat", ""))
        moves.append(
            {
                "slot": index,
                "name": move_name,
                "type": move_type_id[0] if move_type_id else None,
                "typeName": move_type_name[0] if move_type_name else None,
                "category": CHAMPIONS_MOVE_TYPES.get(raw_category, raw_category or None),
                "categoryName": raw_category or None,
            }
        )

    gender_text = clean_value(named.get("gender", ""))
    gender = GENDER_VALUES.get(gender_text.lower(), gender_text or None)
    rewards = []
    for suffix in ("", "2"):
        ribbon_name = clean_value(named.get(f"ribbonname{suffix}", ""))
        if ribbon_name:
            rewards.append(
                {
                    "kind": "ribbon",
                    "name": ribbon_name,
                    "note": clean_value(named.get(f"ribbonnote{suffix}", "")) or None,
                    "image": clean_value(named.get(f"ribbonimage{suffix}", "")) or None,
                }
            )
        mark_name = clean_value(named.get(f"markname{suffix}", ""))
        if mark_name:
            rewards.append(
                {
                    "kind": "mark",
                    "name": mark_name,
                    "note": clean_value(named.get(f"marknote{suffix}", "")) or None,
                    "image": clean_value(named.get(f"markimage{suffix}", "")) or None,
                }
            )

    period = clean_value(named.get("time", "")) or None
    region = clean_value(named.get("region", "")) or None
    if region is None and period and "全球" in period:
        region = "全球"

    details = []
    if gender:
        gender_labels = {
            "male": "雄性",
            "female": "雌性",
            "genderless": "无性别",
        }
        details.append(f"性别：{gender_labels.get(gender, gender)}")
    if named.get("ability"):
        details.append(f"特性：{clean_value(named['ability'])}")
    if named.get("held"):
        details.append(f"携带：{clean_value(named['held'])}")

    level = parse_number(
        named.get("level")
        or named.get("met")
        or named.get("等级")
    )
    level = level if isinstance(level, int) else None
    original_trainer = (
        clean_value(named.get("parent", ""))
        or clean_value(named.get("owner", ""))
        or None
    )
    games = (
        clean_value(named.get("receivegame", ""))
        or clean_value(named.get("game", ""))
        or None
    )

    event = {
        "eventId": f"{index_record['baseSpeciesId']}-gift-detail-001",
        "speciesId": index_record["baseSpeciesId"],
        "nationalDex": national_dex,
        "names": index_record["names"],
        "types": type_ids,
        "typeNames": type_names,
        "generation": index_record.get("generation"),
        "primaryRegion": index_record.get("primaryRegion"),
        "primaryRegionId": index_record.get("primaryRegionId"),
        "kind": "gift",
        "kindName": "活动赠送",
        "title": page_title,
        "levelText": str(level) if level is not None else None,
        "originalTrainer": original_trainer,
        "games": games,
        "region": region,
        "period": period,
        "details": "，".join(details) or None,
        "contextLabels": type_names,
        "fields": [],
        "cardPoolTags": ["event-distribution", "event-gift", "event-fixed"],
        "gender": gender,
        "ability": clean_value(named.get("ability", "")) or None,
        "heldItem": clean_value(named.get("held", "")) or None,
        "pokeball": clean_value(named.get("pokeball", "")) or None,
        "nature": clean_value(named.get("性格", "")) or None,
        "obtainMethod": clean_value(named.get("inhand", "")) or None,
        "language": clean_value(named.get("lang", "")) or None,
        "shiny": clean_value(named.get("shiny", "")).lower()
        not in {"", "0", "false", "no", "否"},
        "teraType": clean_value(named.get("teratype", "")) or None,
        "ownerId": clean_value(named.get("ownerid", "")) or None,
        "fixedIVs": fixed_ivs,
        "fixedEVs": fixed_evs,
        "partialIVs": (
            iv_group
            if iv_group and not iv_group["complete"]
            else None
        ),
        "partialEVs": (
            ev_group
            if ev_group and not ev_group["complete"]
            else None
        ),
        "fixedStats": fixed_stats,
        "goStats": (
            go_stat_group["values"]
            if go_stat_group and go_stat_group["complete"]
            else go_stat_group
        ),
        "effortLevels": (
            effort_level_group["values"]
            if effort_level_group and effort_level_group["complete"]
            else effort_level_group
        ),
        "moves": moves,
        "rewards": rewards,
        "source": {
            "site": SOURCE_SITE,
            "page": page_title,
            "sourceName": source_name,
            "template": template_name,
            **(source_meta or {}),
        },
    }
    if unknown_types:
        event["warnings"] = [f"Unknown event types: {sorted(set(unknown_types))}"]
    return event


def load_event_page_inputs(
    paths: list[Path],
    index_by_dex: dict[int, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    events: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for path in paths:
        try:
            text = read_text(path)
            events.append(
                parse_event_page(
                    text,
                    str(path),
                    index_by_dex,
                    {"sourceName": path.name},
                )
            )
        except Exception as error:
            failures.append({"title": str(path), "reason": str(error)})
    return events, failures


def parse_profile(
    text: str,
    page_title: str,
    index_record: dict[str, Any] | None,
    source_meta: dict[str, Any],
) -> dict[str, Any]:
    infobox = first_template(text, INFOBOX_NAMES)
    if infobox is None:
        raise ScrapeError("Pokemon infobox not found")
    _, named = infobox

    fallback_names = (
        index_record["names"]
        if index_record
        else {"zh": page_title, "ja": None, "en": None}
    )
    names = {
        "zh": clean_value(named.get("name", "")) or fallback_names.get("zh"),
        "ja": clean_value(named.get("jname", "")) or fallback_names.get("ja"),
        "en": clean_value(named.get("enname", "")) or fallback_names.get("en"),
    }
    english_name = names["en"]
    if not english_name:
        base_species_id = (
            index_record["baseSpeciesId"]
            if index_record
            else f"dex-{int(parse_number(named.get('ndex')) or 0):04d}"
        )
    else:
        base_species_id = slugify(english_name)

    national_dex_number = parse_number(named.get("ndex"))
    if index_record:
        national_dex = index_record["nationalDex"]
    elif isinstance(national_dex_number, int):
        national_dex = national_dex_number
    else:
        match = re.search(r"\d+", page_title)
        if not match:
            raise ScrapeError("National Dex number not found")
        national_dex = int(match.group(0))

    raw_type_values = [named.get("type1", ""), named.get("type2", "")]
    type_ids, type_names, unknown_types = parse_type_names(raw_type_values)
    if not type_ids and index_record:
        type_ids = list(index_record["types"])
        type_names = list(index_record["typeNames"])

    species_label = clean_value(named.get("species", ""))
    category = species_label
    if category and not category.endswith(("宝可梦", "寶可夢")):
        category = f"{category}宝可梦"

    stats_template = first_template(text, STAT_TEMPLATE_NAMES)
    stats = parse_base_stats(stats_template[1] if stats_template else {})
    abilities = parse_abilities(named)
    egg_groups = [
        clean_value(named.get(f"egggroup{index}", ""))
        for index in range(1, 4)
        if clean_value(named.get(f"egggroup{index}", ""))
    ]
    artworks = parse_artworks(text, national_dex)
    flavors = parse_flavor_texts(text)
    event_distributions = parse_event_distributions(text, base_species_id)

    warnings: list[str] = []
    if unknown_types:
        warnings.append(f"Unknown profile types: {sorted(set(unknown_types))}")
    if not stats["values"]:
        warnings.append("Base stats not found")
    if not flavors:
        warnings.append("Pokedex flavor text not found")

    return {
        "schemaVersion": SCHEMA_VERSION,
        "speciesId": base_species_id,
        "nationalDex": national_dex,
        "pageTitle": page_title,
        "names": names,
        "category": category or None,
        "types": type_ids,
        "typeNames": type_names,
        "heightM": parse_number(named.get("height")),
        "weightKg": parse_number(named.get("weight")),
        "abilities": abilities,
        "eggGroups": egg_groups,
        "catchRate": parse_number(named.get("catchrate")),
        "baseExperience": parse_number(named.get("expyield")),
        "eggCycles": parse_number(named.get("eggcycles")),
        "genderCode": parse_number(named.get("gendercode")),
        "color": clean_value(named.get("color", "")) or None,
        "summary": extract_section_paragraph(text, "概述"),
        "baseStats": stats,
        "flavorTexts": flavors,
        "evolution": parse_evolution(text),
        "eventDistributions": event_distributions,
        "artworks": artworks,
        "rarityInputs": {
            "baseStats": stats["values"],
            "baseStatTotal": stats["total"],
            "abilityPool": [ability["name"] for ability in abilities],
            "speciesTags": (
                list(index_record["tagCodes"]) if index_record else []
            )
            + (
                ["event-distribution"]
                if event_distributions
                else []
            ),
            "rule": "Final card rarity combines species base potential, generated IVs, talent grade, and card variant.",
        },
        "warnings": warnings,
        "source": {
            "site": SOURCE_SITE,
            "page": page_title,
            **source_meta,
        },
    }


def load_profile_inputs(
    paths: list[Path],
    index_by_name: dict[str, dict[str, Any]],
    index_by_dex: dict[int, dict[str, Any]],
    cache_dir: Path | None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    profiles: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for path in paths:
        text = read_text(path)
        page_title = path.stem
        infobox = first_template(text, INFOBOX_NAMES)
        infobox_fields = infobox[1] if infobox else {}
        candidates = [
            clean_value(infobox_fields.get("name", "")),
            clean_value(infobox_fields.get("enname", "")),
        ]
        match = next((name for name in candidates if name in index_by_name), None)
        if match is None:
            ndex_match = re.search(r"\|ndex=(\d+)", text)
            index_record = (
                index_by_dex.get(int(ndex_match.group(1)))
                if ndex_match
                else None
            )
        else:
            index_record = index_by_name[match]
            page_title = match
        if index_record:
            page_title = index_record["names"]["zh"]
        source_meta = {
            "sourceName": path.name,
            "fetchedAt": utc_now(),
            "revisionId": None,
            "revisionTimestamp": None,
        }
        try:
            profile = parse_profile(text, page_title, index_record, source_meta)
        except Exception as error:
            failures.append({"title": page_title, "reason": str(error)})
            continue
        profiles.append(profile)
        if cache_dir:
            cache_name = f"{profile['nationalDex']:04d}-{profile['speciesId']}.wikitext"
            write_wikitext_cache(cache_dir / cache_name, text)
    return profiles, failures


def chunked(values: list[str], size: int) -> Iterable[list[str]]:
    for index in range(0, len(values), size):
        yield values[index : index + size]


def resolve_title(title: str, aliases: dict[str, str]) -> str:
    seen: set[str] = set()
    while title in aliases and title not in seen:
        seen.add(title)
        title = aliases[title]
    return title


def fetch_wikitext_batch(
    titles: list[str],
    api_url: str,
    user_agent: str,
    cookie: str | None,
    timeout: int,
) -> dict[str, dict[str, Any]]:
    params = {
        "action": "query",
        "prop": "revisions",
        "rvprop": "content|ids|timestamp",
        "rvslots": "main",
        "titles": "|".join(titles),
        "redirects": "1",
        "format": "json",
        "formatversion": "2",
    }
    request = urllib.request.Request(
        api_url,
        data=urllib.parse.urlencode(params).encode("utf-8"),
        method="POST",
        headers={
            "User-Agent": user_agent,
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        },
    )
    if cookie:
        request.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise ScrapeError(f"52poke API request failed: {error}") from error

    if "error" in payload:
        error = payload["error"]
        code = error.get("code", "unknown")
        info = error.get("info", "")
        raise ScrapeError(f"52poke API error {code}: {info}")

    query = payload.get("query", {})
    aliases: dict[str, str] = {}
    for item in query.get("normalized", []):
        aliases[item["from"]] = item["to"]
    for item in query.get("redirects", []):
        aliases[item["from"]] = item["to"]

    pages_by_title: dict[str, dict[str, Any]] = {}
    for page in query.get("pages", []):
        title = page.get("title")
        if title:
            pages_by_title[title] = page

    results: dict[str, dict[str, Any]] = {}
    for original_title in titles:
        resolved = resolve_title(original_title, aliases)
        page = pages_by_title.get(resolved)
        if page is None:
            results[original_title] = {
                "error": "Page not returned by API",
                "resolvedTitle": resolved,
            }
            continue
        if page.get("missing"):
            results[original_title] = {
                "error": "Page does not exist",
                "resolvedTitle": resolved,
            }
            continue
        revisions = page.get("revisions") or []
        if not revisions:
            results[original_title] = {
                "error": "Page has no revisions",
                "resolvedTitle": resolved,
            }
            continue
        revision = revisions[0]
        content = revision.get("slots", {}).get("main", {}).get("content")
        if not content:
            results[original_title] = {
                "error": "Revision has no main content",
                "resolvedTitle": resolved,
            }
            continue
        results[original_title] = {
            "content": content,
            "resolvedTitle": resolved,
            "revisionId": revision.get("revid"),
            "revisionTimestamp": revision.get("timestamp"),
        }
    return results


def select_online_pages(
    species_index: dict[str, Any],
    requested_pages: list[str],
    limit: int,
) -> list[dict[str, Any]]:
    species = species_index["species"]
    if requested_pages:
        by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for record in species:
            by_name[record["names"]["zh"]].append(record)
            by_name[record["names"]["en"]].append(record)
        selected = []
        for page in requested_pages:
            records = by_name.get(page)
            page_title = PAGE_TITLE_ALIASES.get(page, page)
            if not records:
                selected.append({"pageTitle": page_title, "indexRecord": None})
            else:
                selected.append({"pageTitle": page_title, "indexRecord": records[0]})
    else:
        selected = [
            {
                "pageTitle": PAGE_TITLE_ALIASES.get(
                    record["names"]["zh"],
                    record["names"]["zh"],
                ),
                "indexRecord": record,
            }
            for record in species
            if record["isDefaultForm"]
        ]
        selected.sort(key=lambda item: item["indexRecord"]["nationalDex"])
    if limit > 0:
        return selected[:limit]
    return selected


def crawl_online(
    species_index: dict[str, Any],
    output_dir: Path,
    cache_dir: Path | None,
    requested_pages: list[str],
    limit: int,
    batch_size: int,
    delay: float,
    timeout: int,
    api_url: str,
    user_agent: str,
    cookie: str | None,
    refresh: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], int]:
    selected = select_online_pages(species_index, requested_pages, limit)
    profiles: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    fetched_batches = 0

    def cache_path_for(item: dict[str, Any]) -> Path | None:
        if cache_dir is None:
            return None
        index_record = item["indexRecord"]
        if index_record:
            filename = (
                f"{index_record['nationalDex']:04d}-"
                f"{index_record['baseSpeciesId']}.wikitext"
            )
        else:
            filename = f"page-{slugify(item['pageTitle'])}.wikitext"
        return cache_dir / filename

    def fetch_with_recovery(
        titles: list[str],
        depth: int = 0,
    ) -> dict[str, dict[str, Any]]:
        nonlocal fetched_batches
        try:
            results = fetch_wikitext_batch(
                titles=titles,
                api_url=api_url,
                user_agent=user_agent,
                cookie=cookie,
                timeout=timeout,
            )
            fetched_batches += 1
            if delay > 0:
                time.sleep(delay)
            return results
        except ScrapeError as error:
            if len(titles) > 1:
                midpoint = len(titles) // 2
                print(
                    f"[retry] batch failed ({error}); splitting {len(titles)} pages",
                    flush=True,
                )
                left = fetch_with_recovery(titles[:midpoint], depth + 1)
                right = fetch_with_recovery(titles[midpoint:], depth + 1)
                return {**left, **right}
            if depth < 3:
                wait = min(8, 2 ** (depth + 1))
                print(f"[retry] {titles[0]} in {wait}s: {error}", flush=True)
                time.sleep(wait)
                return fetch_with_recovery(titles, depth + 1)
            return {titles[0]: {"error": str(error)}}

    pending: list[dict[str, Any]] = []
    for item in selected:
        cache_path = cache_path_for(item)
        if cache_path and cache_path.exists() and not refresh:
            try:
                text = read_wikitext_cache(cache_path)
                source_meta = {
                    "sourceName": cache_path.name,
                    "fetchedAt": None,
                    "revisionId": None,
                    "revisionTimestamp": None,
                }
                profiles.append(
                    parse_profile(
                        text,
                        item["pageTitle"],
                        item["indexRecord"],
                        source_meta,
                    )
                )
                continue
            except Exception as error:
                failures.append(
                    {
                        "title": item["pageTitle"],
                        "reason": f"Invalid cache, refetching: {error}",
                    }
                )
                failures.pop()
        pending.append(item)

    for batch in chunked(pending, batch_size):
        titles = [item["pageTitle"] for item in batch]
        print(
            f"[fetch] {fetched_batches + 1}: {titles[0]} ... {titles[-1]} "
            f"({len(titles)} pages)",
            flush=True,
        )
        results = fetch_with_recovery(titles)
        for item in batch:
            result = results[item["pageTitle"]]
            if "error" in result:
                failures.append({"title": item["pageTitle"], "reason": result["error"]})
                continue
            text = result["content"]
            source_meta = {
                "sourceName": cache_path_for(item).name if cache_path_for(item) else None,
                "fetchedAt": utc_now(),
                "revisionId": result["revisionId"],
                "revisionTimestamp": result["revisionTimestamp"],
                "resolvedTitle": result["resolvedTitle"],
            }
            cache_path = cache_path_for(item)
            if cache_path:
                write_wikitext_cache(cache_path, text)
            try:
                profile = parse_profile(
                    text,
                    item["pageTitle"],
                    item["indexRecord"],
                    source_meta,
                )
                profiles.append(profile)
            except Exception as error:
                failures.append({"title": item["pageTitle"], "reason": str(error)})
                continue
    return profiles, failures, fetched_batches


def profile_filename(profile: dict[str, Any]) -> str:
    return f"{profile['nationalDex']:03d}-{profile['speciesId']}.json"


def write_profiles(output_dir: Path, profiles: list[dict[str, Any]]) -> None:
    profiles_dir = output_dir / "profiles"
    profiles_dir.mkdir(parents=True, exist_ok=True)
    for profile in profiles:
        write_json(profiles_dir / profile_filename(profile), profile)


def build_event_index(
    profiles: list[dict[str, Any]],
    species_index: dict[str, Any] | None,
    event_details: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    species_by_id: dict[str, dict[str, Any]] = {}
    if species_index:
        species_by_id = {
            record["baseSpeciesId"]: record
            for record in species_index["species"]
            if record["isDefaultForm"]
        }

    events: list[dict[str, Any]] = []
    for profile in profiles:
        species = species_by_id.get(profile["speciesId"], {})
        for event in profile.get("eventDistributions", []):
            events.append(
                {
                    "eventId": event["eventId"],
                    "speciesId": profile["speciesId"],
                    "nationalDex": profile["nationalDex"],
                    "names": profile["names"],
                    "types": profile["types"],
                    "typeNames": profile["typeNames"],
                    "generation": species.get("generation"),
                    "primaryRegion": species.get("primaryRegion"),
                    "primaryRegionId": species.get("primaryRegionId"),
                    **event,
                    "source": {
                        "site": SOURCE_SITE,
                        "page": profile["pageTitle"],
                    },
                }
            )

    details_by_match = {
        (detail["speciesId"], detail["title"]): detail
        for detail in (event_details or [])
    }
    matched_detail_keys: set[tuple[str, str]] = set()
    for event in events:
        key = (event["speciesId"], event["title"])
        detail = details_by_match.get(key)
        if detail is None:
            continue
        matched_detail_keys.add(key)
        event.update(
            {
                field: value
                for field, value in detail.items()
                if field not in {"eventId", "speciesId", "title", "source"}
                and value is not None
            }
        )
        event["detailSource"] = detail["source"]

    unmatched_details = [
        detail
        for key, detail in details_by_match.items()
        if key not in matched_detail_keys
    ]
    events.extend(unmatched_details)

    kind_counts = Counter(event["kind"] for event in events)
    species_ids = {event["speciesId"] for event in events}
    fixed_stats_count = sum(bool(event.get("fixedStats")) for event in events)
    fixed_ivs_count = sum(bool(event.get("fixedIVs")) for event in events)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": utc_now(),
        "source": {
            "site": SOURCE_SITE,
            "pageSection": "活动赠送宝可梦",
        },
        "counts": {
            "events": len(events),
            "species": len(species_ids),
            "gift": kind_counts.get("gift", 0),
            "eventEncounter": kind_counts.get("event-encounter", 0),
            "withFixedStats": fixed_stats_count,
            "withFixedIVs": fixed_ivs_count,
        },
        "events": events,
    }


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build structured Pokemon data from 52poke wikitext."
    )
    parser.add_argument(
        "--index-input",
        type=Path,
        help="Wikitext file containing the national Pokedex Rdexn list.",
    )
    parser.add_argument(
        "--profile-input",
        type=Path,
        action="append",
        default=[],
        help="Offline Pokemon detail-page wikitext. May be specified multiple times.",
    )
    parser.add_argument(
        "--event-page-input",
        type=Path,
        action="append",
        default=[],
        help="Offline event detail-page wikitext. May be specified multiple times.",
    )
    parser.add_argument(
        "--online",
        action="store_true",
        help="Fetch base-species detail pages from the public 52poke query API.",
    )
    parser.add_argument(
        "--pages",
        nargs="*",
        default=[],
        help="Explicit page titles for online crawling. Defaults to all base species.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Maximum online pages to process; 0 means all selected pages.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=20,
        help="Titles per MediaWiki query request.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.75,
        help="Delay in seconds between online requests.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=90,
        help="Network timeout in seconds.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data"),
        help="Output data directory.",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        help="Directory for raw wikitext cache. Use .wikitext or .wikitext.gz files.",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Ignore existing online cache and fetch pages again.",
    )
    parser.add_argument(
        "--api-url",
        default=DEFAULT_API_URL,
        help="MediaWiki API URL.",
    )
    parser.add_argument(
        "--user-agent",
        default=DEFAULT_USER_AGENT,
        help="HTTP User-Agent used for requests.",
    )
    parser.add_argument(
        "--cookie-env",
        default="POKE52_COOKIE",
        help="Environment variable containing an optional Cookie header.",
    )
    return parser


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = build_argument_parser()
    args = parser.parse_args()
    if not args.index_input and not args.online:
        parser.error("Specify --index-input, --online, or both")
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")
    if args.limit < 0:
        parser.error("--limit cannot be negative")
    if args.delay < 0:
        parser.error("--delay cannot be negative")

    output_dir = args.output.resolve()
    cache_dir = args.cache.resolve() if args.cache else None
    warnings: list[str] = []
    failures: list[dict[str, str]] = []
    species_index: dict[str, Any] | None = None

    if args.index_input:
        index_text = read_text(args.index_input)
        species_index = parse_species_index(index_text, args.index_input.name)
        write_json(output_dir / "species-index.json", species_index)
        if cache_dir:
            write_wikitext_cache(cache_dir / "national-dex.wikitext", index_text)
        print(
            f"[index] {species_index['counts']['records']} records, "
            f"{species_index['counts']['baseSpecies']} base species, "
            f"{species_index['counts']['forms']} forms",
            flush=True,
        )

    if species_index is None and args.profile_input:
        parser.error("--profile-input requires --index-input")
    if species_index is None and args.event_page_input:
        parser.error("--event-page-input requires --index-input")

    index_by_name: dict[str, dict[str, Any]] = {}
    index_by_dex: dict[int, dict[str, Any]] = {}
    if species_index:
        for record in species_index["species"]:
            index_by_dex.setdefault(record["nationalDex"], record)
            if record["isDefaultForm"]:
                index_by_name[record["names"]["zh"]] = record
                index_by_name[record["names"]["en"]] = record

    profiles: list[dict[str, Any]] = []
    if args.profile_input:
        offline_profiles, offline_failures = load_profile_inputs(
            paths=args.profile_input,
            index_by_name=index_by_name,
            index_by_dex=index_by_dex,
            cache_dir=cache_dir,
        )
        profiles.extend(offline_profiles)
        failures.extend(offline_failures)
        print(f"[offline] parsed {len(offline_profiles)} detail pages", flush=True)

    event_details: list[dict[str, Any]] = []
    if args.event_page_input:
        event_details, event_failures = load_event_page_inputs(
            paths=args.event_page_input,
            index_by_dex=index_by_dex,
        )
        failures.extend(event_failures)
        print(
            f"[event] parsed {len(event_details)} event detail pages",
            flush=True,
        )

    if args.online:
        if species_index is None:
            parser.error("--online requires --index-input to map page titles")
        cookie = os.environ.get(args.cookie_env) or None
        online_profiles, online_failures, request_count = crawl_online(
            species_index=species_index,
            output_dir=output_dir,
            cache_dir=cache_dir,
            requested_pages=args.pages,
            limit=args.limit,
            batch_size=args.batch_size,
            delay=args.delay,
            timeout=args.timeout,
            api_url=args.api_url,
            user_agent=args.user_agent,
            cookie=cookie,
            refresh=args.refresh,
        )
        profiles.extend(online_profiles)
        failures.extend(online_failures)
        print(
            f"[online] parsed {len(online_profiles)} detail pages "
            f"using {request_count} requests",
            flush=True,
        )

    profiles_by_id = {profile["speciesId"]: profile for profile in profiles}
    deduplicated_profiles = sorted(
        profiles_by_id.values(),
        key=lambda profile: (profile["nationalDex"], profile["speciesId"]),
    )
    write_profiles(output_dir, deduplicated_profiles)
    event_index = build_event_index(
        deduplicated_profiles,
        species_index,
        event_details,
    )
    write_json(output_dir / "event-pokemon.json", event_index)

    if species_index:
        expected_default_ids = {
            record["baseSpeciesId"]
            for record in species_index["species"]
            if record["isDefaultForm"]
        }
        found_ids = set(profiles_by_id)
        missing_profiles = sorted(expected_default_ids - found_ids)
    else:
        missing_profiles = []
    if missing_profiles:
        warnings.append(
            f"{len(missing_profiles)} base species profiles are not yet available"
        )

    report = {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAt": utc_now(),
        "counts": {
            "speciesRecords": (
                species_index["counts"]["records"] if species_index else None
            ),
            "baseSpecies": (
                species_index["counts"]["baseSpecies"] if species_index else None
            ),
            "profiles": len(deduplicated_profiles),
            "eventDistributions": event_index["counts"]["events"],
            "eventSpecies": event_index["counts"]["species"],
            "eventDetails": len(event_details),
            "eventsWithFixedStats": event_index["counts"]["withFixedStats"],
            "failures": len(failures),
            "missingProfiles": len(missing_profiles),
        },
        "warnings": warnings
        + (species_index["warnings"] if species_index else []),
        "missingProfiles": missing_profiles[:100],
        "failures": failures,
    }
    write_json(output_dir / "scrape-report.json", report)
    print(json.dumps(report["counts"], ensure_ascii=False), flush=True)
    if failures:
        print(f"[warn] {len(failures)} pages failed; see {output_dir / 'scrape-report.json'}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
