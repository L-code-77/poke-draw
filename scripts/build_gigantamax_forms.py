#!/usr/bin/env python3
"""Scrape Gigantamax forms from 52poke and merge them into the species index."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from scripts.scrape_pokemon import (
        DEFAULT_API_URL,
        DEFAULT_USER_AGENT,
        ScrapeError,
        clean_value,
        parse_type_names,
        slugify,
    )
except ModuleNotFoundError:
    from scrape_pokemon import (  # type: ignore[no-redef]
        DEFAULT_API_URL,
        DEFAULT_USER_AGENT,
        ScrapeError,
        clean_value,
        parse_type_names,
        slugify,
    )


GIGANTAMAX_PAGE = "极巨化"
SECTION_START = "==超极巨化=="
SECTION_END = "==無極巨化=="
TABLE_MARKERS = (
    ("剑／盾", "======{{game|SWSH}}起======"),
    ("铠之孤岛", "======{{game|Ar}}起======"),
)
GIGANTAMAX_FILE_PATTERN = re.compile(
    r"File:([^|\]\n]*Gigantamax[^|\]\n]*?\.png)",
    re.IGNORECASE,
)
DEX_PATTERN = re.compile(r"#\s*(\d{3,4})")
FORM_STYLE_PATTERN = re.compile(r"\{\{形态变化\|([^}]+)\}\}")
GIGANTAMAX_MOVE_PATTERN = re.compile(r"\[\[(超极巨[^\]|#]+)")
TYPE_LINK_PATTERN = re.compile(r"\{\{typelink\|([^}|]+)")

FORM_STYLE_SLUGS = {
    "一击流": "single-strike",
    "连击流": "rapid-strike",
}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def fetch_page_wikitext(
    *,
    api_url: str,
    user_agent: str,
    timeout: int,
) -> dict[str, Any]:
    params = {
        "action": "query",
        "prop": "revisions",
        "rvprop": "content|ids|timestamp",
        "rvslots": "main",
        "format": "json",
        "formatversion": "2",
        "titles": GIGANTAMAX_PAGE,
    }
    request = urllib.request.Request(
        f"{api_url}?{urllib.parse.urlencode(params)}",
        headers={
            "Accept": "application/json",
            "User-Agent": user_agent,
        },
    )
    payload = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = json.load(response)
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1.2 * (attempt + 1))
    page = (payload or {}).get("query", {}).get("pages", [{}])[0]
    revision = (page.get("revisions") or [{}])[0]
    content = revision.get("slots", {}).get("main", {}).get("content")
    if not isinstance(content, str) or not content:
        raise ScrapeError(f"Unable to fetch wikitext for {GIGANTAMAX_PAGE}")
    return {
        "content": content,
        "pageId": page.get("pageid"),
        "title": page.get("title", GIGANTAMAX_PAGE),
        "revisionId": revision.get("revid"),
        "revisionTimestamp": revision.get("timestamp"),
    }


def table_segments(text: str) -> list[tuple[str, str]]:
    start = text.find(SECTION_START)
    if start < 0:
        raise ScrapeError(f"Missing section: {SECTION_START}")
    end = text.find(SECTION_END, start)
    if end < 0:
        raise ScrapeError(f"Missing section terminator: {SECTION_END}")
    section = text[start:end]

    positions = [
        (section.find(marker), availability)
        for availability, marker in TABLE_MARKERS
    ]
    positions = [
        (position, availability)
        for position, availability in positions
        if position >= 0
    ]
    if len(positions) != len(TABLE_MARKERS):
        raise ScrapeError("Unable to locate both Gigantamax source tables")
    positions.sort()
    segments = []
    for index, (position, availability) in enumerate(positions):
        next_position = (
            positions[index + 1][0]
            if index + 1 < len(positions)
            else len(section)
        )
        segments.append((availability, section[position:next_position]))
    return segments


def types_for_row(
    row: str,
) -> tuple[list[str], list[str], str | None]:
    type_values = [
        clean_value(value)
        for value in TYPE_LINK_PATTERN.findall(row)
    ]
    type_ids, type_names, _unknown = parse_type_names(type_values)
    move_type = type_values[-1] if type_values else None
    return type_ids, type_names, move_type


def parse_manifest(text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen: set[tuple[int, str, str, str | None]] = set()
    for availability, segment in table_segments(text):
        current_dex: int | None = None
        last_artwork: str | None = None
        for row in re.split(r"\n\|-", segment):
            dex_match = DEX_PATTERN.search(row)
            if dex_match:
                current_dex = int(dex_match.group(1))
            if current_dex is None:
                continue

            artwork_match = GIGANTAMAX_FILE_PATTERN.search(row)
            if artwork_match:
                last_artwork = clean_value(artwork_match.group(1))
            move_match = GIGANTAMAX_MOVE_PATTERN.search(row)
            move = clean_value(move_match.group(1)) if move_match else None
            style_match = FORM_STYLE_PATTERN.search(row)
            style = clean_value(style_match.group(1)) if style_match else ""
            artwork = (
                clean_value(artwork_match.group(1))
                if artwork_match
                else last_artwork
            )

            # Rowspans repeat a style without introducing another G-Max form.
            if not artwork_match and not move_match:
                continue
            if not artwork:
                continue

            marker = (current_dex, style, artwork, move)
            if marker in seen:
                continue
            seen.add(marker)
            type_ids, type_names, move_type = types_for_row(row)
            entries.append(
                {
                    "nationalDex": current_dex,
                    "artworkTitle": artwork,
                    "gigantamaxMove": move,
                    "style": style or None,
                    "availability": availability,
                    "typeIds": type_ids,
                    "typeNames": type_names,
                    "moveType": move_type,
                }
            )
    if not entries:
        raise ScrapeError("No Gigantamax entries found in source tables")
    return entries


def profile_path_for(data_dir: Path, base_species: dict[str, Any]) -> Path:
    return data_dir / "profiles" / (
        f"{base_species['nationalDex']:03d}-"
        f"{base_species['baseSpeciesId']}.json"
    )


def form_suffix(style: str | None) -> str:
    style_slug = FORM_STYLE_SLUGS.get(style or "")
    if not style_slug:
        return "gigantamax"
    return f"gigantamax-{style_slug}"


def home_form_code(style: str | None) -> str:
    if style == "连击流":
        return "RGM"
    return "GM"


def build_gigantamax_record(
    manifest: dict[str, Any],
    *,
    base_species: dict[str, Any],
    profile: dict[str, Any],
    source_meta: dict[str, Any],
) -> dict[str, Any]:
    suffix = form_suffix(manifest.get("style"))
    style = manifest.get("style")
    style_label = (
        f"（{style}）"
        if style in FORM_STYLE_SLUGS
        else ""
    )
    form_name = f"超极巨化{base_species['names']['zh']}{style_label}"
    english_style = {
        "一击流": "Single Strike",
        "连击流": "Rapid Strike",
    }.get(style, "")
    english_name = " ".join(
        value
        for value in (
            base_species["names"]["en"],
            english_style,
            "Gigantamax",
        )
        if value
    )

    base_stats = profile.get("baseStats", {})
    stats = base_stats.get("values")
    if not isinstance(stats, dict) or len(stats) != 6:
        raise ScrapeError(
            f"Missing base stats for {base_species['speciesId']}"
        )

    type_ids = list(manifest.get("typeIds") or base_species["types"])
    type_names = list(
        manifest.get("typeNames") or base_species["typeNames"]
    )

    tag_codes = [
        code
        for code in base_species.get("tagCodes", [])
        if code not in {"mega-evolution"}
    ]
    if "gigantamax" not in tag_codes:
        tag_codes.append("gigantamax")
    tags = [
        tag
        for tag in base_species.get("tags", [])
        if tag != "超级进化"
    ]
    if "超极巨化" not in tags:
        tags.append("超极巨化")

    move_type_ids, move_type_names, _unknown = parse_type_names([
        manifest.get("moveType") or "",
    ])

    return {
        "speciesId": f"{base_species['baseSpeciesId']}-{suffix}",
        "baseSpeciesId": base_species["baseSpeciesId"],
        "nationalDex": base_species["nationalDex"],
        "formCode": suffix,
        "homeFormCode": home_form_code(style),
        "form": form_name,
        "isDefaultForm": False,
        "isGigantamax": True,
        "isMegaEvolution": False,
        "names": {
            "zh": form_name,
            "ja": base_species["names"]["ja"],
            "en": english_name,
        },
        "types": type_ids,
        "typeNames": type_names,
        "generation": base_species["generation"],
        "formDebutGeneration": 8,
        "formDebutGenerationLabel": "第八世代",
        "primaryRegion": base_species["primaryRegion"],
        "primaryRegionId": base_species["primaryRegionId"],
        "formRegion": None,
        "formRegionId": None,
        "tags": tags,
        "tagCodes": tag_codes,
        "note": (
            f"{manifest['availability']}起可进行超极巨化"
            + (f"；形态：{style}" if style else "")
        ),
        "sortOrder": 200000 + base_species["nationalDex"],
        "artworkTitle": manifest["artworkTitle"],
        "gigantamaxMove": manifest.get("gigantamaxMove"),
        "gigantamaxMoveType": (
            move_type_ids[0] if move_type_ids else None
        ),
        "gigantamaxMoveTypeName": (
            move_type_names[0] if move_type_names else None
        ),
        "gigantamaxAvailability": manifest["availability"],
        "abilities": profile.get("abilities", []),
        "baseStats": {
            **base_stats,
            "total": sum(int(value) for value in stats.values()),
        },
        "category": profile.get("category"),
        "summary": profile.get("summary"),
        "flavorTexts": profile.get("flavorTexts", []),
        "evolution": profile.get("evolution"),
        "source": {
            "site": "52poke",
            "gigantamaxPage": GIGANTAMAX_PAGE,
            "artworkTitle": manifest["artworkTitle"],
            **source_meta,
        },
    }


def merge_species_index(
    index: dict[str, Any],
    gigantamax_records: list[dict[str, Any]],
) -> dict[str, Any]:
    base_records = [
        record
        for record in index["species"]
        if not record.get("isGigantamax")
    ]
    records = [*base_records, *gigantamax_records]
    records.sort(
        key=lambda record: (
            int(record["nationalDex"]),
            bool(record.get("isDefaultForm")),
            bool(record.get("isMegaEvolution")),
            record["speciesId"],
        )
    )
    species_ids = [record["speciesId"] for record in records]
    duplicates = sorted(
        species_id
        for species_id, count in Counter(species_ids).items()
        if count > 1
    )
    if duplicates:
        raise ValueError(
            f"Duplicate species IDs after Gigantamax merge: {duplicates}"
        )
    type_counts = Counter(
        type_id for record in records for type_id in record.get("types", [])
    )
    tag_counts = Counter(
        tag for record in records for tag in record.get("tagCodes", [])
    )
    form_counts = Counter(
        record["formCode"]
        for record in records
        if not record.get("isDefaultForm")
    )
    base_count = sum(bool(record.get("isDefaultForm")) for record in records)
    return {
        **index,
        "generatedAt": utc_now(),
        "counts": {
            **index.get("counts", {}),
            "records": len(records),
            "baseSpecies": base_count,
            "forms": len(records) - base_count,
            "megaForms": sum(
                bool(record.get("isMegaEvolution")) for record in records
            ),
            "gigantamaxForms": len(gigantamax_records),
            "tags": dict(sorted(tag_counts.items())),
            "types": dict(sorted(type_counts.items())),
            "formCodes": dict(sorted(form_counts.items())),
        },
        "species": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scrape and merge 52poke Gigantamax forms."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument(
        "--cached-gigantamax-page",
        type=Path,
        help="Use a saved Gigantamax wikitext page instead of fetching it.",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Fetch the Gigantamax page even when a cache exists.",
    )
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    data_dir = args.data.resolve()
    cache_path = data_dir / "raw" / "gigantamax.wikitext"
    if args.cached_gigantamax_page:
        gigantamax_page = {
            "content": args.cached_gigantamax_page.read_text(encoding="utf-8"),
            "pageId": None,
            "title": GIGANTAMAX_PAGE,
            "revisionId": None,
            "revisionTimestamp": None,
        }
    elif cache_path.exists() and not args.refresh:
        gigantamax_page = {
            "content": cache_path.read_text(encoding="utf-8"),
            "pageId": None,
            "title": GIGANTAMAX_PAGE,
            "revisionId": None,
            "revisionTimestamp": None,
        }
    else:
        gigantamax_page = fetch_page_wikitext(
            api_url=args.api_url,
            user_agent=args.user_agent,
            timeout=args.timeout,
        )
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            gigantamax_page["content"],
            encoding="utf-8",
        )

    manifest = parse_manifest(gigantamax_page["content"])
    index = load_json(data_dir / "species-index.json")
    base_by_dex = {
        int(record["nationalDex"]): record
        for record in index["species"]
        if record["isDefaultForm"]
    }
    forms: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for item in manifest:
        base = base_by_dex.get(item["nationalDex"])
        if base is None:
            failures.append(
                {
                    "title": item["artworkTitle"],
                    "reason": f"Dex {item['nationalDex']} has no base species",
                }
            )
            continue
        profile_path = profile_path_for(data_dir, base)
        if not profile_path.exists():
            failures.append(
                {
                    "title": item["artworkTitle"],
                    "reason": f"Missing profile for {base['speciesId']}",
                }
            )
            continue
        try:
            forms.append(
                build_gigantamax_record(
                    item,
                    base_species=base,
                    profile=load_json(profile_path),
                    source_meta={
                        "site": "52poke",
                        "page": base["names"]["zh"],
                    },
                )
            )
        except Exception as error:
            failures.append(
                {"title": item["artworkTitle"], "reason": str(error)}
            )

    species_ids = [record["speciesId"] for record in forms]
    duplicate_ids = sorted(
        species_id
        for species_id, count in Counter(species_ids).items()
        if count > 1
    )
    if duplicate_ids:
        failures.append(
            {
                "title": "species-id",
                "reason": f"Duplicate IDs: {duplicate_ids}",
            }
        )
    if failures:
        print(
            json.dumps(failures, ensure_ascii=False, indent=2),
            file=sys.stderr,
        )
        return 1

    forms.sort(key=lambda record: (record["nationalDex"], record["speciesId"]))
    output = {
        "schemaVersion": 1,
        "generatedAt": utc_now(),
        "source": {
            "site": "52poke",
            "page": GIGANTAMAX_PAGE,
            "url": "https://wiki.52poke.com/wiki/极巨化",
            "api": args.api_url,
            "revisionId": gigantamax_page.get("revisionId"),
            "revisionTimestamp": gigantamax_page.get("revisionTimestamp"),
        },
        "counts": {
            "forms": len(forms),
            "baseSpecies": len({record["baseSpeciesId"] for record in forms}),
            "multiFormSpecies": len({
                record["baseSpeciesId"]
                for record in forms
                if sum(
                    other["baseSpeciesId"] == record["baseSpeciesId"]
                    for other in forms
                ) > 1
            }),
            "withSecondaryType": sum(
                len(record["types"]) == 2 for record in forms
            ),
        },
        "forms": forms,
    }
    write_json(data_dir / "gigantamax-forms.json", output)
    write_json(
        data_dir / "species-index.json",
        merge_species_index(index, forms),
    )
    print(json.dumps(output["counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
