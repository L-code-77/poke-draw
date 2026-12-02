#!/usr/bin/env python3
"""Scrape Mega Evolution forms from 52poke and merge them into the species index."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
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
        INFOBOX_NAMES,
        STAT_TEMPLATE_NAMES,
        ScrapeError,
        clean_value,
        find_template_calls,
        first_template,
        parse_base_stats,
        parse_number,
        parse_template_body,
        parse_type_names,
        slugify,
    )
except ModuleNotFoundError:
    from scrape_pokemon import (  # type: ignore[no-redef]
        DEFAULT_API_URL,
        DEFAULT_USER_AGENT,
        INFOBOX_NAMES,
        STAT_TEMPLATE_NAMES,
        ScrapeError,
        clean_value,
        find_template_calls,
        first_template,
        parse_base_stats,
        parse_number,
        parse_template_body,
        parse_type_names,
        slugify,
    )


MEGA_PAGE = "超级进化"
MEGA_SECTION_START = "== 超级进化列表 =="
MEGA_SECTION_END = "==超级进化后的变化=="
FILE_PATTERN = re.compile(r"\[\[File:([^|\]\n]+?\.png)", re.IGNORECASE)
MEGA_FILE_PATTERN = re.compile(
    r"^(\d{3})([A-Za-z0-9]+)(.*)\.png$",
    re.IGNORECASE,
)
MEGA_SUFFIX_PATTERN = re.compile(r"(?:^|[- ])Mega(?:[ _-]|$)", re.IGNORECASE)
ABILITY_SLOTS = (
    ("ability1", "first", "第一特性"),
    ("ability2", "second", "第二特性"),
    ("abilityd", "hidden", "隐藏特性"),
)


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


def normalized_image_title(value: str) -> str:
    return value.replace("_", " ").strip().casefold()


def normalized_label(value: str) -> str:
    value = unicodedata.normalize("NFKC", clean_value(value))
    return re.sub(r"[^0-9a-z\u3400-\u9fff]+", "", value.lower())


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
        "titles": MEGA_PAGE,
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
        raise ScrapeError(f"Unable to fetch wikitext for {MEGA_PAGE}")
    return {
        "content": content,
        "pageId": page.get("pageid"),
        "title": page.get("title", MEGA_PAGE),
        "revisionId": revision.get("revid"),
        "revisionTimestamp": revision.get("timestamp"),
    }


def parse_mega_manifest(text: str) -> list[dict[str, Any]]:
    start = text.find(MEGA_SECTION_START)
    if start < 0:
        raise ScrapeError(f"Missing section: {MEGA_SECTION_START}")
    end = text.find(MEGA_SECTION_END, start)
    if end < 0:
        raise ScrapeError(f"Missing section terminator: {MEGA_SECTION_END}")
    section = text[start:end]

    forms: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in FILE_PATTERN.finditer(section):
        title = clean_value(match.group(1))
        parsed = MEGA_FILE_PATTERN.match(title)
        if parsed is None:
            continue
        suffix = parsed.group(3).strip(" -")
        if not MEGA_SUFFIX_PATTERN.search(suffix):
            continue
        key = normalized_image_title(title)
        if key in seen:
            continue
        seen.add(key)
        forms.append(
            {
                "artworkTitle": title,
                "nationalDex": int(parsed.group(1)),
                "englishToken": parsed.group(2),
                "formSlug": slugify(suffix),
            }
        )
    if not forms:
        raise ScrapeError("No Mega Evolution artwork entries found")
    return forms


def file_title(value: str) -> str | None:
    match = FILE_PATTERN.search(value or "")
    return clean_value(match.group(1)) if match else None


def form_number_for_artwork(
    named: dict[str, str],
    artwork_title: str,
) -> int | None:
    wanted = normalized_image_title(artwork_title)
    for number in range(1, 13):
        key = "imagecode" if number == 1 else f"imagecode{number}"
        candidate = file_title(named.get(key, ""))
        if candidate and normalized_image_title(candidate) == wanted:
            return number
    return None


def form_value(
    named: dict[str, str],
    key: str,
    number: int,
    *,
    fallback: bool = True,
) -> str | None:
    candidates = [f"{key}-{number}"]
    if not key.endswith("-"):
        candidates.append(f"{key}{number}")
    if number == 1:
        candidates.insert(0, key)
    for candidate in candidates:
        if candidate in named:
            return named[candidate]
    if fallback and number > 1:
        return named.get(key)
    return None


def form_types(
    named: dict[str, str],
    number: int,
) -> tuple[list[str], list[str]]:
    values = [
        form_value(named, "type1", number),
        form_value(named, "type2", number),
    ]
    type_ids, type_names, _ = parse_type_names(
        value or "" for value in values
    )
    return type_ids, type_names


def form_abilities(
    named: dict[str, str],
    number: int,
) -> list[dict[str, str]]:
    form_specific = [
        key
        for key, _slot, _slot_name in ABILITY_SLOTS
        for candidate in (f"{key}-{number}", f"{key}{number}")
        if candidate in named
    ]
    abilities: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for key, slot, slot_name in ABILITY_SLOTS:
        value = None
        if number == 1:
            value = named.get(key)
        elif form_specific:
            value = named.get(f"{key}-{number}")
            if value is None:
                value = named.get(f"{key}{number}")
        else:
            value = named.get(key)
        value = clean_value(value or "")
        marker = (value, slot)
        if not value or marker in seen:
            continue
        seen.add(marker)
        abilities.append(
            {"name": value, "slot": slot, "slotName": slot_name}
        )
    return abilities


def stat_templates(text: str) -> tuple[list[str], list[dict[str, Any]]]:
    headers = find_template_calls(text, ["Toggle/Header"])
    contents = find_template_calls(text, ["Toggle/Content"])
    for header in headers:
        content = next(
            (item for item in contents if item[0] >= header[1]),
            None,
        )
        if content is None:
            continue
        _positional, header_named = parse_template_body(header[3])
        if header_named.get("set") != "base":
            continue
        header_positional, _ = parse_template_body(header[3])
        labels = [
            clean_value(label)
            for label in header_positional
            if clean_value(label)
        ]
        stat_calls = find_template_calls(content[3], STAT_TEMPLATE_NAMES)
        stats = []
        for _start, _end, _name, body in stat_calls:
            _stats_positional, stats_named = parse_template_body(body)
            parsed = parse_base_stats(stats_named)
            if parsed["values"]:
                stats.append(parsed)
        if stats:
            return labels, stats

    fallback = []
    for _start, _end, _name, body in find_template_calls(
        text,
        STAT_TEMPLATE_NAMES,
    ):
        _positional, named = parse_template_body(body)
        parsed = parse_base_stats(named)
        if parsed["values"]:
            fallback.append(parsed)
    return [], fallback


def suffix_tokens(value: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", value).upper()
    return set(re.findall(r"(?<![A-Z])[XYZ](?![A-Z])", normalized))


def select_form_stats(
    text: str,
    *,
    form_name: str,
    form_slug: str,
    form_number: int,
) -> dict[str, Any]:
    labels, stats = stat_templates(text)
    if not stats:
        raise ScrapeError("No base-stat templates found")
    if len(stats) == 1:
        return stats[0]

    wanted_tokens = suffix_tokens(form_name) | suffix_tokens(form_slug)
    wanted_label = normalized_label(form_name)
    best_index = None
    best_score = -1
    for index, label in enumerate(labels[: len(stats)]):
        normalized = normalized_label(label)
        label_tokens = suffix_tokens(label)
        score = 0
        if "超级" in label or "进化" in label:
            score += 20
        if normalized and (
            normalized in wanted_label or wanted_label in normalized
        ):
            score += 40
        if wanted_tokens:
            score += 30 if label_tokens == wanted_tokens else -20
        elif label_tokens:
            score -= 10
        if score > best_score:
            best_index = index
            best_score = score
    if best_index is not None and best_score > 0:
        return stats[best_index]
    if form_number <= len(stats):
        return stats[form_number - 1]
    return stats[-1]


def home_form_code(
    named: dict[str, str],
    *,
    form_number: int,
    form_slug: str,
) -> str:
    configured = clean_value(
        form_value(
            named,
            "formcode",
            form_number,
            fallback=False,
        )
        or ""
    )
    if configured:
        return configured
    tokens = unicodedata.normalize("NFKC", form_slug).upper().split("-")
    if tokens == ["MEGA"]:
        return "M"
    if tokens in (["MEGA", "X"], ["MEGA", "Y"], ["MEGA", "Z"]):
        return f"M{tokens[-1]}"
    if "ORIGINAL" in tokens and "COLOR" in tokens and "MEGA" in tokens:
        return "OM"
    if tokens in (["CURLY", "MEGA"],):
        return "M"
    if tokens in (["DROOPY", "MEGA"],):
        return "DM"
    if tokens in (["STRETCHY", "MEGA"],):
        return "SM"
    return "M"


def english_form_name(base_name: str, form_slug: str) -> str:
    words = [word.upper() if word in {"x", "y", "z"} else word.title()
             for word in form_slug.split("-") if word]
    if not words:
        return f"{base_name} Mega"
    if words[0] == "Mega":
        return " ".join([base_name, *words])
    return " ".join([base_name, *words])


def build_mega_record(
    manifest: dict[str, Any],
    *,
    base_species: dict[str, Any],
    profile: dict[str, Any],
    wikitext: str,
    source_meta: dict[str, Any],
) -> dict[str, Any]:
    infobox = first_template(wikitext, INFOBOX_NAMES)
    if infobox is None:
        raise ScrapeError(
            f"No infobox found for Dex {manifest['nationalDex']}"
        )
    _template_name, named = infobox
    form_number = form_number_for_artwork(
        named,
        manifest["artworkTitle"],
    )
    if form_number is None:
        raise ScrapeError(
            "Artwork is not present in species infobox: "
            f"{manifest['artworkTitle']}"
        )
    form_name = clean_value(named.get(f"form{form_number}", ""))
    if not form_name:
        raise ScrapeError(
            f"Missing form{form_number} for {manifest['artworkTitle']}"
        )
    type_ids, type_names = form_types(named, form_number)
    if len(type_ids) not in {1, 2}:
        raise ScrapeError(
            f"Invalid types for {manifest['artworkTitle']}: {type_ids}"
        )
    abilities = form_abilities(named, form_number)
    if not abilities:
        raise ScrapeError(
            f"No abilities found for {manifest['artworkTitle']}"
        )
    stats = select_form_stats(
        wikitext,
        form_name=form_name,
        form_slug=manifest["formSlug"],
        form_number=form_number,
    )
    if set(stats["values"]) != {
        "hp",
        "attack",
        "defense",
        "specialAttack",
        "specialDefense",
        "speed",
    }:
        raise ScrapeError(
            f"Incomplete stats for {manifest['artworkTitle']}: "
            f"{stats['values']}"
        )

    suffix = manifest["formSlug"]
    species_id = f"{base_species['baseSpeciesId']}-{suffix}"
    configured_home_code = home_form_code(
        named,
        form_number=form_number,
        form_slug=suffix,
    )
    tag_codes = list(dict.fromkeys([
        *[
            code
            for code in base_species.get("tagCodes", [])
            if code != "gigantamax"
        ],
        "mega-evolution",
    ]))
    tags = list(dict.fromkeys([
        *[
            tag
            for tag in base_species.get("tags", [])
            if tag != "超极巨化"
        ],
        "超级进化",
    ]))
    height = form_value(named, "height", form_number)
    weight = form_value(named, "weight", form_number)
    return {
        "speciesId": species_id,
        "baseSpeciesId": base_species["baseSpeciesId"],
        "nationalDex": base_species["nationalDex"],
        "formCode": suffix,
        "homeFormCode": configured_home_code,
        "formNumber": form_number,
        "form": form_name,
        "isDefaultForm": False,
        "isMegaEvolution": True,
        "names": {
            "zh": form_name,
            "ja": base_species["names"]["ja"],
            "en": english_form_name(
                base_species["names"]["en"],
                suffix,
            ),
        },
        "types": type_ids,
        "typeNames": type_names,
        "generation": base_species["generation"],
        "primaryRegion": base_species["primaryRegion"],
        "primaryRegionId": base_species["primaryRegionId"],
        "formRegion": None,
        "formRegionId": None,
        "tags": tags,
        "tagCodes": tag_codes,
        "note": None,
        "sortOrder": 100000 + base_species["nationalDex"],
        "artworkTitle": manifest["artworkTitle"],
        "heightM": parse_number(height),
        "weightKg": parse_number(weight),
        "abilities": abilities,
        "baseStats": stats,
        "category": profile.get("category"),
        "summary": profile.get("summary"),
        "flavorTexts": profile.get("flavorTexts", []),
        "evolution": profile.get("evolution"),
        "source": {
            "site": "52poke",
            "page": base_species["names"]["zh"],
            "megaPage": MEGA_PAGE,
            "artworkTitle": manifest["artworkTitle"],
            **source_meta,
        },
    }


def raw_path_for(data_dir: Path, species: dict[str, Any]) -> Path:
    return data_dir / "raw" / (
        f"{species['nationalDex']:04d}-{species['baseSpeciesId']}.wikitext"
    )


def profile_path_for(data_dir: Path, species: dict[str, Any]) -> Path:
    return data_dir / "profiles" / (
        f"{species['nationalDex']:03d}-{species['baseSpeciesId']}.json"
    )


def merge_species_index(
    index: dict[str, Any],
    mega_records: list[dict[str, Any]],
) -> dict[str, Any]:
    base_records = [
        record
        for record in index["species"]
        if not record.get("isMegaEvolution")
    ]
    records = [*base_records, *mega_records]
    records.sort(
        key=lambda record: (
            int(record["nationalDex"]),
            bool(record.get("isDefaultForm")),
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
        raise ValueError(f"Duplicate species IDs after Mega merge: {duplicates}")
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
    merged = {
        **index,
        "generatedAt": utc_now(),
        "counts": {
            **index.get("counts", {}),
            "records": len(records),
            "baseSpecies": base_count,
            "forms": len(records) - base_count,
            "megaForms": len(mega_records),
            "tags": dict(sorted(tag_counts.items())),
            "types": dict(sorted(type_counts.items())),
            "formCodes": dict(sorted(form_counts.items())),
        },
        "species": records,
    }
    return merged


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scrape and merge 52poke Mega Evolution forms."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument(
        "--cached-mega-page",
        type=Path,
        help="Use a saved Mega Evolution wikitext page instead of fetching it.",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Fetch the Mega Evolution page even when a cache exists.",
    )
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    data_dir = args.data.resolve()
    cache_path = data_dir / "raw" / "mega-evolutions.wikitext"
    if args.cached_mega_page:
        mega_page = {
            "content": args.cached_mega_page.read_text(encoding="utf-8"),
            "pageId": None,
            "title": MEGA_PAGE,
            "revisionId": None,
            "revisionTimestamp": None,
        }
    elif cache_path.exists() and not args.refresh:
        mega_page = {
            "content": cache_path.read_text(encoding="utf-8"),
            "pageId": None,
            "title": MEGA_PAGE,
            "revisionId": None,
            "revisionTimestamp": None,
        }
    else:
        mega_page = fetch_page_wikitext(
            api_url=args.api_url,
            user_agent=args.user_agent,
            timeout=args.timeout,
        )
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(mega_page["content"], encoding="utf-8")

    manifest = parse_mega_manifest(mega_page["content"])
    index = load_json(data_dir / "species-index.json")
    base_by_dex = {
        int(record["nationalDex"]): record
        for record in index["species"]
        if record["isDefaultForm"]
    }
    records: list[dict[str, Any]] = []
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
        raw_path = raw_path_for(data_dir, base)
        profile_path = profile_path_for(data_dir, base)
        if not raw_path.exists() or not profile_path.exists():
            failures.append(
                {
                    "title": item["artworkTitle"],
                    "reason": f"Missing source files for {base['speciesId']}",
                }
            )
            continue
        try:
            records.append(
                build_mega_record(
                    item,
                    base_species=base,
                    profile=load_json(profile_path),
                    wikitext=raw_path.read_text(encoding="utf-8"),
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

    species_ids = [record["speciesId"] for record in records]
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

    records.sort(key=lambda record: (record["nationalDex"], record["speciesId"]))
    output = {
        "schemaVersion": 1,
        "generatedAt": utc_now(),
        "source": {
            "site": "52poke",
            "page": MEGA_PAGE,
            "url": "https://wiki.52poke.com/wiki/超级进化",
            "api": args.api_url,
            "revisionId": mega_page.get("revisionId"),
            "revisionTimestamp": mega_page.get("revisionTimestamp"),
        },
        "counts": {
            "forms": len(records),
            "baseSpecies": len({record["baseSpeciesId"] for record in records}),
            "dualMegaSpecies": len({
                record["baseSpeciesId"]
                for record in records
                if sum(
                    other["baseSpeciesId"] == record["baseSpeciesId"]
                    for other in records
                ) > 1
            }),
            "withSecondaryType": sum(len(record["types"]) == 2 for record in records),
        },
        "forms": records,
    }
    write_json(data_dir / "mega-evolutions.json", output)
    write_json(
        data_dir / "species-index.json",
        merge_species_index(index, records),
    )
    print(json.dumps(output["counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
